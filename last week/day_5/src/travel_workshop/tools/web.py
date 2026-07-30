"""Web search + image search via Tavily (we already have TAVILY_API_KEY).

Upgraded vs the day_2 ``agent_workshop.tools.search`` (which posts ``api_key`` in the body
and returns no images): uses the ``Authorization: Bearer`` header, ``search_depth="advanced"``,
and ``include_images``/``include_image_descriptions`` so specialists get real options,
source links AND pictures. Returns ``"Error: ..."`` strings on failure.
"""

import httpx
from agents import function_tool

from travel_workshop.config import settings

TAVILY_SEARCH_URL = "https://api.tavily.com/search"


def _tavily(query: str, *, max_results: int, include_images: bool):
    """Low-level Tavily call. Returns parsed JSON dict, or an 'Error: ...' string."""
    if not query or not query.strip():
        return "Error: search query cannot be empty."
    if not settings.tavily_api_key:
        return "Error: TAVILY_API_KEY is not set."
    try:
        resp = httpx.post(
            TAVILY_SEARCH_URL,
            headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
            json={
                "query": query,
                "search_depth": "advanced",
                "topic": "general",
                "max_results": max(1, min(max_results, 15)),
                "include_images": include_images,
                "include_image_descriptions": include_images,
                "include_answer": "advanced",
            },
            timeout=settings.default_http_timeout * 1.5,
        )
        resp.raise_for_status()
        return resp.json()
    except httpx.TimeoutException:
        return "Error: web search timed out. Try again in a few seconds."
    except httpx.HTTPError as exc:
        return f"Error: web search failed. Reason: {exc}"
    except ValueError as exc:
        return f"Error: web search returned unexpected data. Reason: {exc}"


def _web_search(query: str, max_results: int = 6) -> str:
    """Search the web for up-to-date travel info and return titles, URLs and snippets.

    Use this for live flight/hotel options, prices, opening hours, and anything current.
    Always cite the URLs you use.

    Args:
        query: a clear, specific search query.
        max_results: how many results (1-15).

    Returns:
        A formatted list of results (title, url, snippet), or an error string.
    """
    data = _tavily(query, max_results=max_results, include_images=False)
    if isinstance(data, str):
        return data
    results = data.get("results", [])
    answer = (data.get("answer") or "").strip()
    if not results and not answer:
        return f"No results found for: {query}"
    parts = []
    if answer:
        parts.append(f"Summary: {answer}")
    for r in results:
        parts.append(f"- {r.get('title', '(no title)')}\n  {r.get('url', '')}\n  "
                     f"{(r.get('content') or '')[:220]}")
    return "\n".join(parts)


def _web_images(query: str, max_results: int = 5) -> str:
    """Find real photo URLs for a place/landmark (for illustrating suggestions).

    Args:
        query: e.g. "Hagia Sophia Istanbul".
        max_results: how many images (1-15).

    Returns:
        A newline list of image URLs (optionally with descriptions), or an error string.
    """
    data = _tavily(query, max_results=max_results, include_images=True)
    if isinstance(data, str):
        return data
    images = data.get("images", []) or []
    if not images:
        return f"No images found for: {query}"
    lines = []
    for img in images:
        if isinstance(img, dict):
            desc = img.get("description", "")
            lines.append(f"{img.get('url', '')}" + (f" — {desc}" if desc else ""))
        else:
            lines.append(str(img))
    return "\n".join(lines)


def first_image_url(query: str) -> str:
    """Convenience (non-tool): return the single best image URL for a query, or ''."""
    data = _tavily(query, max_results=3, include_images=True)
    if isinstance(data, str):
        return ""
    for img in (data.get("images") or []):
        if isinstance(img, dict) and img.get("url"):
            return img["url"]
        if isinstance(img, str) and img:
            return img
    return ""


web_search = function_tool(_web_search)
web_images = function_tool(_web_images)
