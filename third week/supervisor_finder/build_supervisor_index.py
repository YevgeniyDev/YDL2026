"""
Supervisor Finder - offline index builder (YDL 2026, Day 4).

Pipeline (uses the day's transformer toolbox on data we gather):
  1. fetch recent CS/Engineering works from the OpenAlex API   (-> data/works_raw.jsonl)
  2. group works by author into faculty profiles                (-> data/faculty.json)
  3. embed each profile with a multilingual sentence-transformer (-> data/faculty_emb.npy)
  4. UMAP the embeddings into a research-landscape map           (-> outputs/ + data/umap_*)

Run once:  python build_supervisor_index.py
Re-run to refresh. The network is only touched if data/works_raw.jsonl is missing;
embedding/UMAP always recompute from the cached works.

ML deps (sentence-transformers, umap-learn, matplotlib) are imported lazily inside the
stages that need them, so the fetch/profile layer runs on a plain numpy+requests env.
Extends the shared `nn-lab` conda env:  pip install sentence-transformers umap-learn
"""
import os, re, json, time, argparse
from collections import defaultdict, Counter
import requests

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "outputs")
for d in (DATA, OUT):
    os.makedirs(d, exist_ok=True)

WORKS_CACHE = os.path.join(DATA, "works_raw.jsonl")
FACULTY_JSON = os.path.join(DATA, "faculty.json")
FACULTY_EMB = os.path.join(DATA, "faculty_emb.npy")
UMAP_COORDS = os.path.join(DATA, "umap_coords.npy")
UMAP_REDUCER = os.path.join(DATA, "umap_reducer.pkl")

# ------------------------------------------------------------------ config knobs
MAILTO = "dikun.zheka123@gmail.com"        # OpenAlex "polite pool": faster, kinder
EMBED_MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
FROM_DATE = "2021-01-01"                   # recent work -> currently-active faculty
# balanced coverage: fetch a batch PER research area (title+abstract search) so no single
# subfield dominates. The search phrase constrains topicality; each area gets ~N_PER_TOPIC works.
TOPICS = {
    "NLP": "natural language processing",
    "Computer Vision": "computer vision",
    "Robotics": "robotics",
    "Machine Learning": "machine learning",
    "Reinforcement Learning": "reinforcement learning",
    "Deep Learning": "deep learning",
    "Electrical Engineering": "electrical engineering",
    "Control Theory": "control systems theory",
    "Chemical Engineering": "chemical engineering",
    "Biomedical Engineering": "biomedical engineering",
    "Computer Networks": "computer networks",
    "Human-Computer Interaction": "human computer interaction",
    "Computer Graphics": "computer graphics",
    "Signal Processing": "signal processing",
    "Data Mining": "data mining",
    "Speech Recognition": "speech recognition",
}
N_PER_TOPIC = 600                          # works fetched per area
MIN_WORKS_PER_AUTHOR = 3                   # drop one-off authors
N_FACULTY_CAP = 2000                       # keep the most-published, bound compute
SUMMARY_ABSTRACT_WORDS = 60                # words of abstract text kept in the summary
SUMMARY_N_TITLES = 3                       # representative titles kept in the summary


# ================================================================== 1. fetch
def invertAbstract(inv_index):
    "reconstruct abstract text from OpenAlex's {word: [positions]} inverted index"
    if not inv_index:
        return ""
    n = max(p for ps in inv_index.values() for p in ps) + 1
    words = [""] * n
    for word, positions in inv_index.items():
        for p in positions:
            words[p] = word
    return " ".join(w for w in words if w)


def _fetchTopic(phrase, n, seen):
    "fetch up to n de-duplicated works matching a search phrase (cursor pagination + backoff)"
    params = {
        "filter": f"title_and_abstract.search:{phrase},has_abstract:true,"
                  f"from_publication_date:{FROM_DATE}",
        "select": "id,title,abstract_inverted_index,authorships,topics,publication_year",
        "per-page": 200, "cursor": "*", "mailto": MAILTO,
    }
    out, cursor = [], "*"
    while cursor and len(out) < n:
        params["cursor"] = cursor
        for attempt in range(6):
            try:
                r = requests.get("https://api.openalex.org/works", params=params,
                                 headers={"User-Agent": f"YDL2026-lab/1.0 (mailto:{MAILTO})"},
                                 timeout=30)
            except requests.RequestException:
                time.sleep(2 * (attempt + 1)); continue
            if r.status_code in (429, 500, 502, 503):    # heavy load: back off and retry
                time.sleep(2 * (attempt + 1)); continue
            r.raise_for_status(); break
        else:
            print("    (OpenAlex kept timing out for this area; skipping the rest)")
            return out
        page = r.json()
        for w in page["results"]:
            if w["id"] in seen:
                continue
            seen.add(w["id"]); out.append(w)
            if len(out) >= n:
                break
        cursor = page["meta"]["next_cursor"]
        time.sleep(0.2)
    return out


def fetchWorks(topics=TOPICS, n_per_topic=N_PER_TOPIC):
    "fetch a balanced batch per research area; cache raw JSON to works_raw.jsonl"
    if os.path.exists(WORKS_CACHE):
        works = [json.loads(l) for l in open(WORKS_CACHE, encoding="utf-8") if l.strip()]
        print(f"loaded {len(works)} cached works from {os.path.basename(WORKS_CACHE)}")
        return works

    works, seen = [], set()
    for area, phrase in topics.items():
        got = _fetchTopic(phrase, n_per_topic, seen)
        works.extend(got)
        print(f"  {area:26s} +{len(got):4d}  (total {len(works)})")
    with open(WORKS_CACHE, "w", encoding="utf-8") as fh:
        for w in works:
            fh.write(json.dumps(w, ensure_ascii=False) + "\n")
    print(f"fetched {len(works)} works across {len(topics)} areas -> {os.path.basename(WORKS_CACHE)}")
    return works


# ================================================================== 2. profiles
def buildProfiles(works, min_works=MIN_WORKS_PER_AUTHOR, cap=N_FACULTY_CAP):
    "group works by author.id into faculty profiles (name-free summary + metadata)"
    acc = defaultdict(lambda: {"name": None, "institutions": set(), "countries": [],
                               "field": None, "subfields": [], "topics": [], "titles": [],
                               "abstracts": []})
    for w in works:
        abstract = invertAbstract(w.get("abstract_inverted_index"))
        title = w.get("title") or ""
        if not abstract:                                 # no abstract -> no signal
            continue
        for a in w.get("authorships", []):
            author = a.get("author") or {}
            aid = author.get("id")
            if not aid:                                  # some authorships lack an id
                continue
            p = acc[aid]
            p["name"] = p["name"] or author.get("display_name")
            for inst in a.get("institutions", []):
                if inst.get("display_name"):
                    p["institutions"].add(inst["display_name"])
                if inst.get("country_code"):
                    p["countries"].append(inst["country_code"])
            for t in w.get("topics", []) or []:
                fld = (t.get("field") or {}).get("display_name")
                if fld and p["field"] is None:
                    p["field"] = fld                     # first topic's field = primary field
                sub = (t.get("subfield") or {}).get("display_name")
                if sub:
                    p["subfields"].append(sub)
                if t.get("display_name"):
                    p["topics"].append(t["display_name"])
            if title:
                p["titles"].append(title)
            p["abstracts"].append(abstract)

    profiles = []
    for aid, p in acc.items():
        n_works = len(p["abstracts"])
        if n_works < min_works:
            continue
        # most-common topics for this author (order-preserving dedupe on frequency)
        topic_freq = defaultdict(int)
        for t in p["topics"]:
            topic_freq[t] += 1
        top_topics = [t for t, _ in sorted(topic_freq.items(), key=lambda kv: -kv[1])[:5]]
        # dominant subfield = the fine-grained label (Robotics, NLP, CV, ...) used for
        # colouring the map and mining hard negatives; falls back to the broad field.
        sub_freq = defaultdict(int)
        for s in p["subfields"]:
            sub_freq[s] += 1
        subfield = max(sub_freq, key=sub_freq.get) if sub_freq else (p["field"] or "Other")
        country = Counter(p["countries"]).most_common(1)[0][0] if p["countries"] else ""
        profiles.append({
            "author_id": aid,
            "name": p["name"] or "(unknown)",
            "institutions": sorted(p["institutions"]),
            "country": country,
            "field": p["field"] or "Other",
            "subfield": subfield,
            "topics": top_topics,
            "titles": p["titles"][:8],
            "abstract_text": " ".join(p["abstracts"]),
            "n_works": n_works,
        })
    # keep the most-published, bound compute
    profiles.sort(key=lambda p: -p["n_works"])
    profiles = profiles[:cap]
    for p in profiles:
        p["summary"] = summarizeProfile(p)
    print(f"built {len(profiles)} faculty profiles (>= {min_works} works) across "
          f"{len(set(p['field'] for p in profiles))} fields, "
          f"{len(set(p['subfield'] for p in profiles))} subfields")
    return profiles


def summarizeProfile(p):
    "compact NAME-FREE string for the reranker input + UI (research fit, not name)"
    topics = ", ".join(p["topics"][:3]) or p["field"]
    titles = " | ".join(p["titles"][:SUMMARY_N_TITLES])
    abstract_head = " ".join(p["abstract_text"].split()[:SUMMARY_ABSTRACT_WORDS])
    return f"{topics} || {titles} || {abstract_head}"


# ================================================================== 3. embeddings
def embedProfiles(profiles):
    "embed each profile's abstract text into normalized vectors (multilingual MiniLM)"
    import numpy as np
    from sentence_transformers import SentenceTransformer
    embedder = SentenceTransformer(EMBED_MODEL_ID)
    texts = [p["abstract_text"] for p in profiles]
    emb = embedder.encode(texts, batch_size=64, convert_to_numpy=True,
                          normalize_embeddings=True, show_progress_bar=True)
    np.save(FACULTY_EMB, emb.astype("float32"))
    print(f"embedded {emb.shape[0]} profiles into {emb.shape[1]} dims -> {os.path.basename(FACULTY_EMB)}")
    return emb


# ================================================================== 4. UMAP map
def buildLandscape(profiles, emb):
    "UMAP the profile embeddings, colour by field, save the fitted reducer + figures"
    import numpy as np, pickle
    import umap
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    reducer = umap.UMAP(n_components=2, random_state=42)
    coords = reducer.fit_transform(emb)
    np.save(UMAP_COORDS, coords)
    with open(UMAP_REDUCER, "wb") as f:
        pickle.dump(reducer, f)

    # colour by subfield (Robotics, NLP, CV, ...); collapse the long tail to "other"
    from collections import Counter
    subs = [p["subfield"] for p in profiles]
    top_subs = {s for s, _ in Counter(subs).most_common(12)}
    labels = [s if s in top_subs else "other" for s in subs]
    uniq = sorted(set(labels))
    plt.figure(figsize=(10, 7))
    for lab in uniq:
        idx = [i for i, s in enumerate(labels) if s == lab]
        plt.scatter(coords[idx, 0], coords[idx, 1], s=12, label=lab, alpha=0.7)
    plt.legend(markerscale=2, fontsize=7, loc="best", ncol=2)
    plt.title("Research landscape (UMAP of faculty embeddings, by subfield)")
    plt.tight_layout()
    png = os.path.join(OUT, "research_landscape.png")
    plt.savefig(png, dpi=140)
    plt.close()
    print(f"wrote {png}")

    # interactive plotly map (hover = name / institution / subfield), like day2 emoji_map.html
    try:
        import plotly.express as px
        insts = [(p["institutions"][0] if p["institutions"] else "") for p in profiles]
        fig = px.scatter(
            x=coords[:, 0], y=coords[:, 1], color=labels,
            hover_name=[p["name"] for p in profiles],
            hover_data={"institution": insts, "subfield": subs},
            title="Research landscape - hover for a researcher",
        )
        fig.update_traces(marker=dict(size=6, opacity=0.75))
        html = os.path.join(OUT, "research_landscape.html")
        fig.write_html(html)
        print(f"wrote {html}")
    except Exception as e:
        print("skipped interactive html (plotly not available):", type(e).__name__)
    return coords


# ================================================================== main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["fetch", "profiles", "all"], default="all",
                    help="'fetch'/'profiles' skip the ML stages (for a numpy-only env)")
    args = ap.parse_args()

    works = fetchWorks()
    profiles = buildProfiles(works)
    json.dump(profiles, open(FACULTY_JSON, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"wrote {FACULTY_JSON}")
    fields = sorted(set(p["field"] for p in profiles))
    print("fields:", fields)
    if args.stage in ("fetch", "profiles"):
        print("stopping before ML stages (--stage", args.stage + ")")
        return

    emb = embedProfiles(profiles)
    buildLandscape(profiles, emb)
    print("done. artifacts in data/ and outputs/")


if __name__ == "__main__":
    main()
