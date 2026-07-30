"""
Supervisor Finder - LoRA cross-encoder reranker + evaluation (YDL 2026, Day 4).

Turns the bi-encoder shortlist into a precise ranking, and measures the gain.

Pipeline (the fine-tuning affordance of the day's toolbox):
  5. synthesize (query, faculty, relevance) triples with NO human labels:
       - positives : an LLM writes a student statement FROM each faculty profile (InPars-style)
       - hard negs : bi-encoder neighbours in a DIFFERENT subfield (close but wrong)
       - easy negs : random faculty from another subfield
     with a strict source-disjoint train/eval split (no leakage)   (-> data/rerank_*.jsonl)
  6. train a LoRA cross-encoder on distilbert-base-multilingual-cased (-> data/reranker_lora/)
  7. evaluate bi-encoder vs bi-encoder+reranker on held-out queries  (-> outputs/*.png, *.csv)

Run once (needs a GPU for comfort):  python build_reranker.py
Requires data/faculty.json + data/faculty_emb.npy from build_supervisor_index.py first.

Extends the shared `nn-lab` conda env:
  pip install transformers peft sentence-transformers accelerate
"""
import os, json, re, random, math
from collections import defaultdict
import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "outputs")

FACULTY_JSON = os.path.join(DATA, "faculty.json")
FACULTY_EMB = os.path.join(DATA, "faculty_emb.npy")
TRAIN_JSONL = os.path.join(DATA, "rerank_train.jsonl")
EVAL_TRIPLES = os.path.join(DATA, "rerank_eval.jsonl")
EVAL_QUERIES = os.path.join(DATA, "eval_queries.jsonl")
ADAPTER_DIR = os.path.join(DATA, "reranker_lora")

# ------------------------------------------------------------------ config knobs
EMBED_MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
RERANK_BASE_ID = "distilbert-base-multilingual-cased"    # multilingual -> KZ/RU queries ok
GEN_MODEL_ID = "Qwen/Qwen2.5-0.5B-Instruct"              # keyless local statement generator
EVAL_FRAC = 0.2            # fraction of faculty reserved as EVAL query sources
N_POS_PER_FACULTY = 1      # synthetic student statements per faculty
HARD_NEG_K = 3
EASY_NEG_K = 2
TRANSLATE_FRAC = 0.0       # English-only training (set >0 to also emit RU + KZ statements)
RERANK_POOL_N = 50         # bi-encoder hits the reranker re-scores at inference
RERANK_MAX_LEN = 256
LORA_R = 8
BATCH_SIZE = 16
FINETUNE_EPOCHS = 2
SEED = 0

_rng = random.Random(SEED)


# ================================================================== shared model handles
_embedder = None
def getEmbedder():
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer
        _embedder = SentenceTransformer(EMBED_MODEL_ID)
    return _embedder


def embedText(texts):
    "embed a list of strings into a normalized numpy array (rows are unit vectors)"
    return getEmbedder().encode(list(texts), batch_size=64, convert_to_numpy=True,
                                normalize_embeddings=True, show_progress_bar=False)


# local keyless chat model (mirrors the toolbox queryModel); upgrades if OPENAI_API_KEY set
_api_key = os.environ.get("OPENAI_API_KEY")
_local_gen = None
def _getLocalGen():
    global _local_gen
    if _local_gen is None:
        import torch
        import transformers
        from transformers import pipeline
        transformers.logging.set_verbosity_error()   # quiet repeated max_length warnings
        _local_gen = pipeline("text-generation", model=GEN_MODEL_ID, torch_dtype="auto",
                              device=0 if torch.cuda.is_available() else -1)
        _local_gen.model.generation_config.max_length = None
    return _local_gen


def queryModel(prompt, system="You are a helpful assistant.", max_new_tokens=128):
    "answer a prompt; hosted api if a key is set, else the local model"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    if _api_key:
        try:
            from openai import OpenAI
            resp = OpenAI(api_key=_api_key).chat.completions.create(
                model="gpt-4o-mini", messages=messages)
            return resp.choices[0].message.content.strip()
        except Exception as e:
            print("hosted call failed, using local:", type(e).__name__)
    out = _getLocalGen()(messages, max_new_tokens=max_new_tokens, do_sample=False)
    return out[0]["generated_text"][-1]["content"].strip()


# ================================================================== 5. synth labels
def genStatement(profile):
    "InPars-style: the LLM writes a naive first-person student statement FROM a profile"
    # feed topics + titles (NOT the name, NOT the raw abstract) so we learn research fit
    seed = f"Topics: {', '.join(profile['topics'][:4])}\nExample papers: {' | '.join(profile['titles'][:3])}"
    prompt = (
        "Write a 3-4 sentence first-person statement of research interest from a graduate "
        "student who would want to work on the topics below. Paraphrase in a student's own "
        "plain words; do NOT copy the technical paper phrases verbatim; do not mention names.\n\n"
        "Example ->\n"
        "Topics: Reinforcement Learning, Robotic Manipulation\n"
        "Statement: I'm fascinated by how robots can learn to handle objects by trial and "
        "error. I'd love to study how an arm figures out grasping on its own, and make that "
        "learning safe and sample-efficient for real hardware.\n\n"
        f"{seed}\nStatement:"
    )
    return queryModel(prompt, system="You are a graduate student describing your interests.",
                      max_new_tokens=120)


def translate(text, language):
    "translate an English statement to Kazakh or Russian for multilingual training/eval"
    out = queryModel(f"Translate to {language}, output only the translation:\n{text}",
                     system="You are a professional translator.", max_new_tokens=160)
    return out


def _good_query(q, titles):
    "drop degenerate LLM output: too short, or a near-copy of a title"
    if len(q.split()) < 8:
        return False
    ql = q.lower()
    return not any(t.lower()[:40] in ql for t in titles if len(t) > 20)


def synthesizeLabels(profiles, emb):
    "build source-disjoint train/eval triples; returns nothing, writes the jsonl artifacts"
    idx_by_id = {p["author_id"]: i for i, p in enumerate(profiles)}
    order = list(range(len(profiles)))
    _rng.shuffle(order)
    n_eval = int(len(order) * EVAL_FRAC)
    eval_src = set(order[:n_eval])
    train_src = set(order[n_eval:])
    print(f"query sources: {len(train_src)} train / {len(eval_src)} eval (disjoint)")

    def mineHardNegatives(qvec, src_subfield, k):
        sims = emb @ qvec                                    # cosine (rows are unit vectors)
        neg = []
        for j in np.argsort(-sims):
            if profiles[j]["subfield"] != src_subfield:      # close in space, wrong subfield
                neg.append(int(j))
            if len(neg) >= k:
                break
        return neg

    def easyNegatives(src_subfield, k):
        pool = [j for j, p in enumerate(profiles) if p["subfield"] != src_subfield]
        return _rng.sample(pool, min(k, len(pool)))

    train_rows, eval_triples, eval_queries = [], [], []
    all_src = sorted(train_src) + sorted(eval_src)
    from tqdm.auto import tqdm
    # generate statements first, batch-embed them, then mine negatives
    gen = []                                                 # (src_i, statement, lang)
    for si in tqdm(all_src, desc="gen statements"):
        p = profiles[si]
        for _ in range(N_POS_PER_FACULTY):
            stmt = genStatement(p)
            if not _good_query(stmt, p["titles"]):
                continue
            gen.append((si, stmt, "en"))
            if si in train_src and _rng.random() < TRANSLATE_FRAC:
                gen.append((si, translate(stmt, "Kazakh"), "kk"))
                gen.append((si, translate(stmt, "Russian"), "ru"))

    qvecs = embedText([g[1] for g in gen]) if gen else np.zeros((0, emb.shape[1]))
    for (si, stmt, lang), qvec in zip(gen, qvecs):
        p = profiles[si]
        gold = p["author_id"]
        if si in eval_src:
            eval_queries.append({"query": stmt, "gold_author_id": gold, "lang": lang})
            # eval triples (for a quick classifier-accuracy read), still source-disjoint
            eval_triples.append({"query": stmt, "cand_author_id": gold,
                                 "cand_summary": p["summary"], "label": 1, "lang": lang})
            for j in easyNegatives(p["subfield"], EASY_NEG_K):
                eval_triples.append({"query": stmt, "cand_author_id": profiles[j]["author_id"],
                                     "cand_summary": profiles[j]["summary"], "label": 0, "lang": lang})
        else:
            rows = [{"query": stmt, "cand_author_id": gold, "cand_summary": p["summary"],
                     "label": 1, "lang": lang}]
            for j in mineHardNegatives(qvec, p["subfield"], HARD_NEG_K):
                rows.append({"query": stmt, "cand_author_id": profiles[j]["author_id"],
                             "cand_summary": profiles[j]["summary"], "label": 0, "lang": lang})
            for j in easyNegatives(p["subfield"], EASY_NEG_K):
                rows.append({"query": stmt, "cand_author_id": profiles[j]["author_id"],
                             "cand_summary": profiles[j]["summary"], "label": 0, "lang": lang})
            train_rows.extend(rows)

    _dump_jsonl(TRAIN_JSONL, train_rows)
    _dump_jsonl(EVAL_TRIPLES, eval_triples)
    _dump_jsonl(EVAL_QUERIES, eval_queries)
    # leakage guard: no eval query was generated from a training source
    assert train_src.isdisjoint(eval_src), "train/eval query sources overlap!"
    print(f"wrote {len(train_rows)} train triples, {len(eval_queries)} eval queries "
          f"({sum(q['lang']!='en' for q in eval_queries)} non-English)")


def _dump_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _load_jsonl(path):
    return [json.loads(l) for l in open(path, encoding="utf-8")]


# ================================================================== 6. train LoRA reranker
def makeRerankLoader(rows, tokenizer, shuffle):
    "tokenize (query, candidate) PAIRS into padded tensors; wrap in a DataLoader"
    import torch
    from torch.utils.data import DataLoader, TensorDataset
    enc = tokenizer([r["query"] for r in rows], [r["cand_summary"] for r in rows],
                    truncation=True, padding="max_length", max_length=RERANK_MAX_LEN,
                    return_tensors="pt")
    y = torch.tensor([r["label"] for r in rows])
    data = TensorDataset(enc["input_ids"], enc["attention_mask"], y)
    return DataLoader(data, batch_size=BATCH_SIZE, shuffle=shuffle)


def trainReranker():
    "fit a LoRA cross-encoder on the synthesized triples; save the adapter"
    import time, torch
    from transformers import AutoTokenizer, AutoModelForSequenceClassification
    from peft import LoraConfig, get_peft_model, TaskType

    device = "cuda" if torch.cuda.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(RERANK_BASE_ID)
    base = AutoModelForSequenceClassification.from_pretrained(RERANK_BASE_ID, num_labels=2)
    # distilbert attention linears are q_lin / v_lin (same as the toolbox LoRA section)
    cfg = LoraConfig(task_type=TaskType.SEQ_CLS, r=LORA_R, lora_alpha=2 * LORA_R,
                     lora_dropout=0.05, target_modules=["q_lin", "v_lin"])
    model = get_peft_model(base, cfg).to(device)
    model.print_trainable_parameters()

    loader = makeRerankLoader(_load_jsonl(TRAIN_JSONL), tokenizer, shuffle=True)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=2e-5)
    from tqdm.auto import tqdm
    start = time.time()
    for epoch in range(FINETUNE_EPOCHS):
        model.train()
        for ids, mask, y in tqdm(loader, desc=f"epoch {epoch+1}/{FINETUNE_EPOCHS}"):
            ids, mask, y = ids.to(device), mask.to(device), y.to(device)
            loss = model(input_ids=ids, attention_mask=mask, labels=y).loss
            opt.zero_grad(); loss.backward(); opt.step()
    print(f"trained reranker in {time.time()-start:.1f}s")
    model.save_pretrained(ADAPTER_DIR)
    tokenizer.save_pretrained(ADAPTER_DIR)
    print(f"saved adapter -> {ADAPTER_DIR}")
    return model, tokenizer, device


def loadReranker():
    "load base + LoRA adapter for scoring"
    import torch
    from transformers import AutoTokenizer, AutoModelForSequenceClassification
    from peft import PeftModel
    device = "cuda" if torch.cuda.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(ADAPTER_DIR)
    base = AutoModelForSequenceClassification.from_pretrained(RERANK_BASE_ID, num_labels=2)
    model = PeftModel.from_pretrained(base, ADAPTER_DIR).to(device).eval()
    return model, tokenizer, device


def rerankerScore(model, tokenizer, device, query, cand_summaries):
    "P(relevant) for each (query, candidate) pair (batched, no grad)"
    import torch
    enc = tokenizer([query] * len(cand_summaries), list(cand_summaries),
                    truncation=True, padding=True, max_length=RERANK_MAX_LEN,
                    return_tensors="pt").to(device)
    with torch.no_grad():
        logits = model(**enc).logits
        probs = torch.softmax(logits, dim=-1)[:, 1]          # class 1 = relevant
    return probs.float().cpu().numpy()


# ================================================================== 7. evaluate
def rankMetrics(ranked_ids, gold_id):
    "single-gold ranking metrics for one query given an ordered candidate id list"
    if gold_id not in ranked_ids:                            # gold absent -> everything misses
        return {"rr": 0.0, "hit@1": 0.0, "hit@5": 0.0, "hit@10": 0.0, "ndcg@10": 0.0}
    rank = ranked_ids.index(gold_id) + 1
    return {
        "rr": 1.0 / rank,
        "hit@1": float(rank <= 1),
        "hit@5": float(rank <= 5),
        "hit@10": float(rank <= 10),
        "ndcg@10": (1.0 / math.log2(rank + 1)) if rank <= 10 else 0.0,
    }


def evaluateSystems(profiles, emb):
    "compare bi-encoder vs bi-encoder+reranker on the held-out eval queries"
    model, tokenizer, device = loadReranker()
    ids = [p["author_id"] for p in profiles]
    summ = [p["summary"] for p in profiles]
    queries = _load_jsonl(EVAL_QUERIES)
    qvecs = embedText([q["query"] for q in queries])

    agg = defaultdict(lambda: defaultdict(list))             # system -> lang-bucket -> metric list
    from tqdm.auto import tqdm
    for q, qvec in tqdm(list(zip(queries, qvecs)), desc="eval"):
        sims = emb @ qvec
        order = np.argsort(-sims)
        bi_ranked = [ids[j] for j in order]
        # reranker: reorder the top-N bi-encoder pool by cross-encoder probability
        pool = order[:RERANK_POOL_N]
        scores = rerankerScore(model, tokenizer, device, q["query"], [summ[j] for j in pool])
        rr_order = pool[np.argsort(-scores)]
        re_ranked = [ids[j] for j in rr_order] + [ids[j] for j in order[RERANK_POOL_N:]]
        lang_bucket = "en" if q["lang"] == "en" else "kk/ru"
        for sysname, ranked in [("bi-encoder", bi_ranked), ("bi+reranker", re_ranked)]:
            m = rankMetrics(ranked, q["gold_author_id"])
            for k, v in m.items():
                agg[sysname]["all:" + k].append(v)
                agg[sysname][f"{lang_bucket}:{k}"].append(v)

    rows = []
    for sysname in ("bi-encoder", "bi+reranker"):
        row = {"system": sysname}
        for key, vals in agg[sysname].items():
            row[key] = round(float(np.mean(vals)), 4)
        rows.append(row)
    _write_metrics(rows)
    return rows


def _write_metrics(rows):
    import csv
    keys = ["system"] + sorted({k for r in rows for k in r if k != "system"})
    csv_path = os.path.join(OUT, "eval_metrics.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print(f"wrote {csv_path}")
    for r in rows:
        print(f"  {r['system']:12s} MRR={r.get('all:rr')}  Recall@5={r.get('all:hit@5')}  "
              f"nDCG@10={r.get('all:ndcg@10')}")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        metrics = [("all:rr", "MRR"), ("all:hit@5", "Recall@5"), ("all:ndcg@10", "nDCG@10")]
        x = np.arange(len(metrics)); w = 0.35
        plt.figure(figsize=(8, 5))
        for i, r in enumerate(rows):
            plt.bar(x + (i - 0.5) * w, [r.get(m[0], 0) for m in metrics], w, label=r["system"])
        plt.xticks(x, [m[1] for m in metrics]); plt.ylim(0, 1)
        plt.ylabel("score"); plt.title("Bi-encoder vs LoRA reranker (held-out queries)")
        plt.legend(); plt.tight_layout()
        png = os.path.join(OUT, "reranker_vs_biencoder.png")
        plt.savefig(png, dpi=140); plt.close()
        print(f"wrote {png}")
    except Exception as e:
        print("skipped chart:", type(e).__name__, e)


# ================================================================== main
def main():
    profiles = json.load(open(FACULTY_JSON, encoding="utf-8"))
    emb = np.load(FACULTY_EMB)
    assert len(profiles) == emb.shape[0], "faculty.json and faculty_emb.npy are out of sync"
    if not os.path.exists(TRAIN_JSONL):
        synthesizeLabels(profiles, emb)
    trainReranker()
    evaluateSystems(profiles, emb)
    print("done. adapter in data/reranker_lora/, finding in outputs/")


if __name__ == "__main__":
    main()
