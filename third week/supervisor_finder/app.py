"""
Supervisor Finder - Streamlit app (YDL 2026, Day 4).

Type your research interests (English / Russian / Kazakh) and get ranked faculty
across universities, a grounded reason for each match, a drafted outreach email, and
a "you are here" dot on the research landscape.

Loads only the precomputed artifacts from build_supervisor_index.py + build_reranker.py.
Degrades gracefully: works with just the embedder; the reranker, the grounded WHY, and
the email turn on if their models/artifacts are present.

Run locally:
    pip install streamlit sentence-transformers transformers peft faiss-cpu
    streamlit run app.py
"""
import os, json, pickle, urllib.parse, html
import numpy as np
import streamlit as st

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE_DIR, "data")
FACULTY_JSON = os.path.join(DATA, "faculty.json")
FACULTY_EMB = os.path.join(DATA, "faculty_emb.npy")
UMAP_COORDS = os.path.join(DATA, "umap_coords.npy")
UMAP_REDUCER = os.path.join(DATA, "umap_reducer.pkl")
ADAPTER_DIR = os.path.join(DATA, "reranker_lora")

RERANK_POOL_N = 50

# ISO-3166 alpha-2 -> display name (only the ones that show up in the corpus need to resolve;
# anything unmapped falls back to the raw code).
COUNTRY_NAMES = {
    "US": "United States", "GB": "United Kingdom", "CN": "China", "KR": "South Korea",
    "JP": "Japan", "DE": "Germany", "FR": "France", "CA": "Canada", "AU": "Australia",
    "IN": "India", "IL": "Israel", "SG": "Singapore", "HK": "Hong Kong", "AE": "UAE",
    "CH": "Switzerland", "NL": "Netherlands", "SE": "Sweden", "IT": "Italy", "ES": "Spain",
    "CZ": "Czechia", "KZ": "Kazakhstan", "RU": "Russia", "TR": "Turkey", "BR": "Brazil",
    "SA": "Saudi Arabia", "TW": "Taiwan", "FI": "Finland", "DK": "Denmark", "BE": "Belgium",
    "AT": "Austria", "NO": "Norway", "IR": "Iran", "PL": "Poland", "PT": "Portugal",
}

def country_flag(cc):
    "turn a 2-letter ISO code into its flag emoji (regional indicator letters)"
    if not cc or len(cc) != 2:
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in cc.upper())

def country_label(cc):
    if not cc:
        return "—"
    return f"{country_flag(cc)} {COUNTRY_NAMES.get(cc, cc)}"

st.set_page_config(page_title="Supervisor Finder", layout="wide")


# --------------------------------------------------------------- cached loaders
@st.cache_data
def load_faculty():
    if not os.path.exists(FACULTY_JSON) or not os.path.exists(FACULTY_EMB):
        return None, None
    profiles = json.load(open(FACULTY_JSON, encoding="utf-8"))
    emb = np.load(FACULTY_EMB).astype("float32")
    emb = emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9)   # unit rows for cosine
    return profiles, emb


@st.cache_data
def load_coords():
    "just the precomputed 2D coords; we place the query by its matches, not umap.transform()"
    if not os.path.exists(UMAP_COORDS):
        return None
    return np.load(UMAP_COORDS)


@st.cache_resource
def load_embedder():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")


@st.cache_resource
def load_reranker():
    "base + LoRA adapter; returns None if the adapter wasn't trained"
    if not os.path.isdir(ADAPTER_DIR):
        return None
    try:
        import torch
        from transformers import AutoTokenizer, AutoModelForSequenceClassification
        from peft import PeftModel
        device = "cuda" if torch.cuda.is_available() else "cpu"
        tok = AutoTokenizer.from_pretrained(ADAPTER_DIR)
        base = AutoModelForSequenceClassification.from_pretrained(
            "distilbert-base-multilingual-cased", num_labels=2)
        model = PeftModel.from_pretrained(base, ADAPTER_DIR).to(device).eval()
        return model, tok, device
    except Exception as e:
        st.sidebar.warning(f"reranker unavailable: {type(e).__name__}")
        return None


@st.cache_resource
def load_generator():
    "local keyless chat model for WHY + email; None if transformers/torch missing"
    try:
        import torch, transformers
        from transformers import pipeline
        transformers.logging.set_verbosity_error()
        gen = pipeline("text-generation", model="Qwen/Qwen2.5-0.5B-Instruct",
                       torch_dtype="auto", device=0 if torch.cuda.is_available() else -1)
        gen.model.generation_config.max_length = None
        return gen
    except Exception as e:
        st.sidebar.info(f"generator off ({type(e).__name__}); ranking still works")
        return None


def gen_chat(gen, prompt, system, max_new_tokens=128):
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    out = gen(msgs, max_new_tokens=max_new_tokens, do_sample=False)
    return out[0]["generated_text"][-1]["content"].strip()


# --------------------------------------------------------------- matching logic
def rerank_scores(reranker, query, cand_summaries):
    import torch
    model, tok, device = reranker
    enc = tok([query] * len(cand_summaries), list(cand_summaries), truncation=True,
              padding=True, max_length=256, return_tensors="pt").to(device)
    with torch.no_grad():
        probs = torch.softmax(model(**enc).logits, dim=-1)[:, 1]
    return probs.float().cpu().numpy()


def explain_fit(gen, embedder, statement, profile):
    "grounded WHY: retrieve the profile's own sentences closest to the statement, then explain"
    sents = [s.strip() for s in profile["abstract_text"].replace("\n", " ").split(". ") if len(s) > 30]
    if not sents:
        return "(no abstract text to ground an explanation)"
    svecs = embedder.encode(sents, convert_to_numpy=True, normalize_embeddings=True)
    qv = embedder.encode([statement], convert_to_numpy=True, normalize_embeddings=True)[0]
    top = [sents[i] for i in np.argsort(-(svecs @ qv))[:3]]
    excerpts = "\n".join(f"- {s}" for s in top)
    prompt = (f"Student interest: {statement}\n\nResearcher's work (excerpts):\n{excerpts}\n\n"
              "In 2 sentences, explain why this researcher fits the student's interest. "
              "Quote one short phrase from the excerpts.")
    return gen_chat(gen, prompt, "You explain research-fit concisely and honestly.", 120)


def draft_email(gen, statement, profile, why):
    prompt = (f"Student statement: {statement}\n"
              f"Professor: {profile['name']} at {profile['institutions'][0] if profile['institutions'] else 'their university'}\n"
              f"Why they fit: {why}\n\n"
              "Write a concise (<=140 words) cold email from the student requesting to discuss "
              "PhD/research supervision. Reference the specific shared interest. Plain text.")
    return gen_chat(gen, prompt, "You draft concise, specific academic cold emails.", 220)


def split_email(text):
    "pull a Subject line off the top; the rest is the body"
    subject, body = "Research supervision inquiry", text.strip()
    for line in text.splitlines():
        if line.lower().startswith("subject:"):
            subject = line.split(":", 1)[1].strip()
            body = text.split(line, 1)[1].lstrip("\n")
            break
    return subject, body


def render_email(subject, body, profile):
    "styled, word-wrapped email card + a one-click 'Open in Gmail' compose link (new tab)"
    gmail = ("https://mail.google.com/mail/?view=cm&fs=1&to="
             + "&su=" + urllib.parse.quote(subject)
             + "&body=" + urllib.parse.quote(body))
    to_hint = profile["name"] + (f" · {profile['institutions'][0]}" if profile["institutions"] else "")
    st.markdown(f"""
<div style="border:1px solid #2b3440;border-radius:12px;overflow:hidden;background:#0f141b;
            font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:720px;">
  <div style="background:#171e27;padding:12px 18px;border-bottom:1px solid #2b3440;">
    <div style="color:#8b98a5;font-size:12px;">To</div>
    <div style="color:#e6edf3;font-size:14px;">{html.escape(to_hint)}
      <span style="color:#6b7784;">(add their email in Gmail)</span></div>
    <div style="color:#8b98a5;font-size:12px;margin-top:6px;">Subject</div>
    <div style="color:#e6edf3;font-size:15px;font-weight:600;">{html.escape(subject)}</div>
  </div>
  <div style="padding:16px 18px;color:#cdd7e1;font-size:14px;line-height:1.55;
              white-space:pre-wrap;word-wrap:break-word;">{html.escape(body)}</div>
  <div style="padding:12px 18px;border-top:1px solid #2b3440;display:flex;gap:10px;">
    <a href="{gmail}" target="_blank" rel="noopener"
       style="background:#c5221f;color:#fff;padding:8px 16px;border-radius:8px;
              text-decoration:none;font-size:14px;font-weight:600;">✉ Open in Gmail</a>
  </div>
</div>""", unsafe_allow_html=True)


# --------------------------------------------------------------- UI
st.title("🎓 Supervisor Finder")
st.caption("Match your research interests to faculty worldwide — in English, Russian, or Kazakh.")

profiles, emb = load_faculty()
if profiles is None:
    st.error("Missing `data/faculty.json` or `data/faculty_emb.npy`. "
             "Run `python build_supervisor_index.py` (or the notebook) first.")
    st.stop()

coords = load_coords()
embedder = load_embedder()
reranker = load_reranker()
generator = load_generator()

with st.sidebar:
    st.header("Options")
    top_k = st.slider("How many matches", 3, 20, 8)
    use_reranker = st.checkbox("Use LoRA reranker", value=reranker is not None,
                               disabled=reranker is None,
                               help="Reorders the top candidates with the fine-tuned cross-encoder.")
    # country filter: codes present in the corpus, most-common first, shown with flag + name
    from collections import Counter as _Counter
    _cc = _Counter(p.get("country", "") for p in profiles if p.get("country"))
    country_opts = [c for c, _ in _cc.most_common()]
    sel_countries = st.multiselect(
        "Country (optional)", country_opts, default=[],
        format_func=lambda c: f"{country_label(c)}  ({_cc[c]})",
        help="Restrict matches to these countries. Leave empty for worldwide.")
    st.markdown(f"**Corpus:** {len(profiles)} researchers  \n"
                f"**Reranker:** {'loaded' if reranker else 'not trained'}  \n"
                f"**Generator:** {'loaded' if generator else 'off'}")

statement = st.text_area(
    "Your research interests / statement of purpose",
    "I want to study how neural networks can understand images and video, "
    "especially self-supervised learning for visual perception in robotics.",
    height=120)

if st.button("Find supervisors", type="primary"):
    qv = embedder.encode([statement], convert_to_numpy=True, normalize_embeddings=True)[0]
    sims = emb @ qv                                          # cosine, one matmul
    order = np.argsort(-sims)
    if sel_countries:                                        # structured filter, not semantic
        keep = set(sel_countries)
        order = np.array([j for j in order if profiles[int(j)].get("country") in keep])

    if len(order) == 0:
        st.session_state["ranked"] = []
    elif use_reranker and reranker is not None:
        pool = order[:RERANK_POOL_N]
        rs = rerank_scores(reranker, statement, [profiles[j]["summary"] for j in pool])
        ranked = list(pool[np.argsort(-rs)])
        st.session_state["ranked"] = ranked[:top_k]
        st.session_state["scores"] = {int(j): float(s) for j, s in zip(pool, rs)}
        st.session_state["score_label"] = "reranker P(fit)"
    else:
        ranked = list(order)
        st.session_state["ranked"] = ranked[:top_k]
        st.session_state["scores"] = {int(j): float(sims[j]) for j in ranked[:top_k]}
        st.session_state["score_label"] = "cosine"
    st.session_state["statement"] = statement
    st.session_state["qv"] = qv

if "ranked" in st.session_state:
    ranked = st.session_state["ranked"]
    if not ranked:
        st.warning("No researchers from the selected country in this corpus. "
                   "Remove the country filter or choose another country.")
        st.stop()
    score_of = st.session_state["scores"]
    stmt = st.session_state["statement"]
    left, right = st.columns([3, 2])

    with left:
        st.subheader("Top matches")
        score_label = st.session_state["score_label"]

        def th(text, align="left"):
            return (f'<th style="text-align:{align};padding:8px 10px;color:#8b98a5;'
                    f'font-weight:600;font-size:13px;border-bottom:1px solid #2b3440;">'
                    f'{html.escape(str(text))}</th>')

        def td(inner, align="left"):
            return (f'<td style="text-align:{align};padding:8px 10px;color:#cdd7e1;'
                    f'font-size:14px;vertical-align:top;border-bottom:1px solid #1c242e;">'
                    f'{inner}</td>')

        header = (th("#") + th("researcher") + th("institution") + th("country")
                  + th("subfield") + th("find email", "center") + th(score_label, "right"))
        body = ""
        for i, j in enumerate(ranked):
            p = profiles[int(j)]
            inst = p["institutions"][0] if p["institutions"] else "—"
            q = urllib.parse.quote(f"{p['name']} {inst if inst != '—' else ''}".strip())
            name_link = (f'<a href="{html.escape(p["author_id"])}" target="_blank" rel="noopener" '
                         f'style="color:#6cb6ff;text-decoration:none;font-weight:600;">'
                         f'{html.escape(p["name"])}</a>')
            email_link = (f'<a href="https://www.google.com/search?q={q}+email" target="_blank" '
                          f'rel="noopener" style="color:#8b98a5;text-decoration:none;">🔎 find</a>')
            body += ("<tr>" + td(str(i + 1)) + td(name_link) + td(html.escape(inst))
                     + td(html.escape(country_label(p.get("country"))))
                     + td(html.escape(p["subfield"]))
                     + td(email_link, "center")
                     + td(f"{score_of.get(int(j), 0.0):.3f}", "right") + "</tr>")
        st.markdown(f'<table style="width:100%;border-collapse:collapse;">'
                    f'<thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>',
                    unsafe_allow_html=True)

        top_j = int(ranked[0])
        top_p = profiles[top_j]
        st.markdown(f"### Top match: {top_p['name']}")
        c1, c2 = st.columns(2)
        if c1.button("Explain fit"):
            if generator:
                with st.spinner("grounding an explanation in their papers..."):
                    st.session_state["why"] = explain_fit(generator, embedder, stmt, top_p)
                    st.session_state["why_for"] = top_j
            else:
                st.warning("Generator is off — install transformers+torch to enable.")
        if c2.button("Draft email"):
            if generator:
                with st.spinner("writing a cold email..."):
                    why = (st.session_state.get("why") if st.session_state.get("why_for") == top_j
                           else explain_fit(generator, embedder, stmt, top_p))
                    subj, body = split_email(draft_email(generator, stmt, top_p, why))
                    st.session_state["email"] = (subj, body)
                    st.session_state["email_for"] = top_j
            else:
                st.warning("Generator is off — install transformers+torch to enable.")

        # persist results so one button doesn't wipe the other
        if st.session_state.get("why_for") == top_j and st.session_state.get("why"):
            st.info(st.session_state["why"])
        if st.session_state.get("email_for") == top_j and st.session_state.get("email"):
            render_email(*st.session_state["email"], top_p)

    with right:
        if coords is not None:
            import matplotlib.pyplot as plt
            sel = [int(j) for j in ranked]
            qxy = coords[sel].mean(axis=0)        # place you at the centre of your matches
            fig, ax = plt.subplots(figsize=(6, 5))
            ax.scatter(coords[:, 0], coords[:, 1], s=6, c="#c9c9c9", alpha=0.5)
            ax.scatter(coords[sel, 0], coords[sel, 1], s=40, c="#e4572e", label="matches")
            ax.scatter([qxy[0]], [qxy[1]], s=180, marker="*", c="#1e88e5", label="you")
            ax.legend(); ax.set_title("Research landscape"); ax.set_xticks([]); ax.set_yticks([])
            st.pyplot(fig)
        else:
            st.caption("UMAP map unavailable (run the index builder to generate it).")
