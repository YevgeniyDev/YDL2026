"""Configuration for the travel_workshop package.

All environment-dependent values live here in one Pydantic Settings class.
Tools, agents, scripts and the web app import ``settings`` — never read env vars
directly. Mirrors the day_2 ``agent_workshop.config`` pattern, with one twist:
because this package is installed from ``day_5/src`` (so ``parents[2]`` would be
``day_5/``, not the repo root), we resolve ``repo_root`` by walking up to the first
directory that contains ``pyproject.toml`` (the same trick the baseline notebook uses).
"""

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_repo_root() -> Path:
    """Walk up from this file until we find the repo root (has pyproject.toml)."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    # Fallback: three levels up (day_5/src/travel_workshop/config.py -> day_5/).
    return here.parents[2]


REPO_ROOT = _find_repo_root()
PACKAGE_ROOT = Path(__file__).resolve().parent


class Settings(BaseSettings):
    """Central configuration, loaded from the repo's ``.env`` file."""

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # API keys.
    openai_api_key: str = ""
    tavily_api_key: str = ""
    openai_tracing_api_key: str = ""
    # v3 accuracy engine (both free-tier). SerpAPI = real flight/hotel data + links;
    # Firecrawl = resolve the exact Booking.com hotel page URL.
    serpapi_api_key: str = ""
    firecrawl_api_key: str = ""
    # RapidAPI (flights-sky) = trip.com-style flight data (primary; SerpAPI is the fallback).
    rapidapi_key: str = ""
    # Bright Data Web Unlocker = attempt REAL trip.com fares (fetch + parse; may return the
    # loading shell -> falls back to SerpAPI). Free 5k/mo, no card.
    brightdata_api_token: str = ""
    brightdata_zone: str = ""

    # Model + embedding.
    openai_model: str = "gpt-4o-mini"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    image_model: str = "gpt-image-1-mini"   # last-resort place-image generation

    # Currencies: the traveller's home currency is always shown alongside USD + local.
    home_currency: str = "KZT"

    # Behaviour toggles.
    serpapi_fetch_booking_links: bool = False  # flights now Book via trip.com deep-link; save a search
    image_ai_fallback: bool = True             # AI-generate a place image only on total miss
    flights_provider: str = "tripcom"          # tripcom (flights-sky + trip.com links) | serpapi

    # Paths (kept under day_5 so we never collide with day_4's chroma_db).
    repo_root: Path = REPO_ROOT
    outputs_dir: Path = REPO_ROOT / "outputs"
    chroma_dir: Path = PACKAGE_ROOT.parent.parent / "chroma_db"          # day_5/chroma_db
    travel_docs_dir: Path = PACKAGE_ROOT / "rag_docs"
    sessions_db: Path = PACKAGE_ROOT.parent.parent / "travel_sessions.db"  # day_5/travel_sessions.db

    # HTTP + retrieval defaults.
    default_http_timeout: float = 20.0
    default_search_results: int = 6
    max_options: int = 5                       # cap flights/hotels shown
    rag_collection: str = "travel_docs"
    rag_chunk_size: int = 700
    rag_chunk_overlap: int = 100
    rag_top_k: int = 4


settings = Settings()

# Accept the legacy misspelled Firecrawl env var (FIRECROWL_API_KEY) from the old seed.
# pydantic-settings only reads declared fields from .env, so read the file directly.
if not settings.firecrawl_api_key:
    try:
        from dotenv import dotenv_values
        _env = dotenv_values(REPO_ROOT / ".env")
        settings.firecrawl_api_key = (_env.get("FIRECROWL_API_KEY")
                                      or os.getenv("FIRECROWL_API_KEY", "") or "")
    except Exception:
        settings.firecrawl_api_key = os.getenv("FIRECROWL_API_KEY", "")


# Make keys available to libraries that read os.environ directly (the OpenAI Agents SDK).
if settings.openai_api_key:
    os.environ["OPENAI_API_KEY"] = settings.openai_api_key
if settings.tavily_api_key:
    os.environ["TAVILY_API_KEY"] = settings.tavily_api_key
