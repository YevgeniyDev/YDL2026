# Supervisor Finder (YDL 2026 · Day 4)

Match your research interests — in **English, Russian, or Kazakh** — to faculty across
universities. A two-stage transformer matcher:

1. **Bi-encoder** (multilingual MiniLM) embeds faculty profiles and your statement → cosine recall.
2. **LoRA cross-encoder** (fine-tuned `distilbert-base-multilingual-cased`) reranks the shortlist → precision.
3. **RAG** grounds a *why-this-fits* explanation in each researcher's own abstracts; the model then drafts a cold email.
4. **UMAP** maps the research landscape with a "you are here" dot.

Data: recent CS + Engineering papers from the free [OpenAlex](https://openalex.org) API (no key).

## Run it

**Easiest — the notebook (Colab, free T4 GPU):** open `supervisor_finder.ipynb`, turn on the
GPU (Runtime → Change runtime type → T4), run top to bottom. It fetches, embeds, trains the
reranker, reports the bi-encoder-vs-reranker finding, and exports the app artifacts.

**Local — the build scripts + app:**

```bash
# extend the shared nn-lab env:
pip install requests sentence-transformers transformers peft faiss-cpu accelerate umap-learn plotly streamlit

python build_supervisor_index.py     # fetch -> profiles -> embeddings -> UMAP  (writes data/ + outputs/)
python build_reranker.py             # synth labels -> LoRA train -> eval        (writes data/ + outputs/)
streamlit run app.py                 # the interactive finder
```

`build_supervisor_index.py --stage profiles` runs just the network/profile layer on a plain
numpy+requests env (no ML deps).

## Layout

- `supervisor_finder.ipynb` — narrated, Colab-ready (sections S0–S10). The main deliverable.
- `build_supervisor_index.py` — offline index builder (fetch, profiles, embeddings, landscape).
- `build_reranker.py` — label synthesis, LoRA training, and the evaluation finding.
- `app.py` — Streamlit app; loads only precomputed artifacts (degrades gracefully without the reranker/generator).
- `data/` — regenerable caches, embeddings, and the LoRA adapter (git-ignored).
- `outputs/` — shareable deliverables: `research_landscape.png/html`, `reranker_vs_biencoder.png`, `eval_metrics.csv`.

## The finding

`outputs/reranker_vs_biencoder.png` + `eval_metrics.csv` compare the two systems on held-out
queries (MRR, Recall@5, nDCG@10), broken down by English vs Kazakh/Russian. Training labels are
synthesized with no human annotation (LLM-written student statements as positives, bi-encoder-mined
hard negatives), with a strict source-disjoint train/eval split so the comparison isn't leaked.
