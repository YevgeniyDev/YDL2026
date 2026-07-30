"""RAG over the travel-policy markdown docs (visa / baggage / insurance).

Mirrors the day_4 ``rag_workshop`` pattern (chunk 700/100, all-MiniLM-L6-v2 normalized
embeddings, persistent Chroma with cosine space) but reads markdown directly and uses a
dedicated collection + chroma dir under day_5 so it never collides with day_4.
The collection is built lazily on first query and cached.
"""

import chromadb
from agents import function_tool
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sentence_transformers import SentenceTransformer

from travel_workshop.config import settings

_RUNTIME: dict = {}


def ingest_travel_docs(reset: bool = False):
    """Build (or rebuild) the travel_docs Chroma collection. Returns (model, collection)."""
    docs_dir = settings.travel_docs_dir
    files = sorted(docs_dir.glob("*.md")) + sorted(docs_dir.glob("*.txt"))
    if not files:
        raise FileNotFoundError(f"No travel docs found in {docs_dir}")

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.rag_chunk_size, chunk_overlap=settings.rag_chunk_overlap,
        add_start_index=True, separators=["\n\n", "\n", ". ", " ", ""])
    ids, texts, metas = [], [], []
    for f in files:
        for i, chunk in enumerate(splitter.split_text(f.read_text(encoding="utf-8"))):
            ids.append(f"{f.name}:c{i}")
            texts.append(chunk)
            metas.append({"source": f.name, "chunk": i})

    model = SentenceTransformer(settings.embedding_model)
    embeddings = model.encode(texts, normalize_embeddings=True).tolist()
    settings.chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(settings.chroma_dir))
    if reset:
        try:
            client.delete_collection(settings.rag_collection)
        except Exception:
            pass
    collection = client.get_or_create_collection(
        settings.rag_collection, metadata={"hnsw:space": "cosine"})
    if collection.count() == 0:
        collection.add(ids=ids, documents=texts, embeddings=embeddings, metadatas=metas)
    return model, collection


def _runtime():
    if "model" not in _RUNTIME:
        model, collection = ingest_travel_docs(reset=False)
        _RUNTIME["model"], _RUNTIME["collection"] = model, collection
    return _RUNTIME["model"], _RUNTIME["collection"]


def _retrieve_travel_docs(query: str) -> str:
    """Look up grounded facts in official travel-policy documents (airline baggage &
    cancellation policy, visa rules, travel-insurance/refund policy). Use this for any
    visa, baggage, cancellation, refund or insurance question, and quote the source.

    Args:
        query: the policy question, e.g. "economy checked baggage allowance".
    """
    try:
        model, collection = _runtime()
    except Exception as exc:  # missing docs / model download issue
        return f"Error: travel-docs index unavailable ({exc})."
    q = model.encode(query, normalize_embeddings=True).tolist()
    res = collection.query(query_embeddings=[q], n_results=settings.rag_top_k,
                           include=["documents", "metadatas"])
    docs = res["documents"][0]
    if not docs:
        return "No relevant policy text found in the travel documents."
    return "\n\n---\n\n".join(
        f"[source={m['source']} chunk={m['chunk']}]\n{t}"
        for t, m in zip(docs, res["metadatas"][0]))


retrieve_travel_docs = function_tool(_retrieve_travel_docs)
