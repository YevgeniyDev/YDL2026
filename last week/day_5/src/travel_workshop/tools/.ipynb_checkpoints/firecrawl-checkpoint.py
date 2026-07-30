"""Firecrawl — resolve the exact Booking.com hotel-page URL for a hotel.

We use Firecrawl's /search (web search as a service; handles the pages APIs can't link to
directly) to find the canonical ``booking.com/hotel/...`` page for a named hotel. Returns
"" on no-key / quota / miss so the caller can fall back to the SerpAPI link or a Booking
search deep-link. Plain httpx REST — no extra dependency.
"""

import httpx

from travel_workshop.config import settings

FIRECRAWL_SEARCH = "https://api.firecrawl.dev/v2/search"


def booking_com_url(hotel_name: str, city: str) -> str:
    """Return the direct booking.com/hotel/... URL for a hotel, or "" if not found."""
    if not settings.firecrawl_api_key or not hotel_name:
        return ""
    try:
        resp = httpx.post(
            FIRECRAWL_SEARCH,
            headers={"Authorization": f"Bearer {settings.firecrawl_api_key}"},
            json={"query": f"{hotel_name} {city} site:booking.com", "limit": 5},
            timeout=settings.default_http_timeout * 2,
        )
        if resp.status_code == 429:
            return ""
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return ""
    # Firecrawl v2 returns {"success": true, "data": {"web": [{"url": ...}, ...]}} or
    # {"data": [{"url": ...}]}. Handle both shapes.
    results = data.get("data")
    if isinstance(results, dict):
        results = results.get("web") or results.get("results") or []
    for item in results or []:
        url = (item.get("url") if isinstance(item, dict) else str(item)) or ""
        if "booking.com/hotel/" in url:
            return url.split("?")[0]
    return ""
