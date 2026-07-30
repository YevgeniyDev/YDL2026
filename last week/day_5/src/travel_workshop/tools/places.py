"""Place descriptions + photos from the keyless Wikipedia REST API, with a Tavily
image fallback. Gives every suggested place a real description and a hero photo.
"""

from urllib.parse import quote

import httpx
from agents import function_tool

from travel_workshop.tools._http import get_json, USER_AGENT
from travel_workshop.tools.images import place_image

WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"


def place_summary(name: str, city: str = "") -> dict:
    """Return {description, image_url, info_url} for a place. Never raises.

    Description + info link come from Wikipedia; the image comes from the guaranteed
    image chain (Wikipedia -> Wikidata -> Commons -> Openverse -> AI fallback).
    """
    try:
        data = get_json(WIKI_SUMMARY.format(title=quote(name.strip().replace(" ", "_"))),
                        headers={"User-Agent": USER_AGENT})
    except httpx.HTTPError:
        data = {}
    extract = (data.get("extract") or "").strip()
    info_url = ((data.get("content_urls") or {}).get("desktop") or {}).get("page", "")
    return {"description": extract, "image_url": place_image(name, city), "info_url": info_url}


def _place_info(name: str) -> str:
    """Look up a description + photo + info link for a place, landmark or attraction.

    Args:
        name: the place name, e.g. "Hagia Sophia" or "Blue Mosque Istanbul".

    Returns:
        A short description followed by an image URL and an info URL (Wikipedia), or a
        note if nothing was found. Never fails hard.
    """
    info = place_summary(name)
    if not info["description"] and not info["image_url"]:
        return f"No encyclopaedic entry found for '{name}'. Use web_search / web_images instead."
    lines = [f"{name}: {info['description'] or '(no description available)'}"]
    if info["image_url"]:
        lines.append(f"Photo: {info['image_url']}")
    if info["info_url"]:
        lines.append(f"More: {info['info_url']}")
    return "\n".join(lines)


place_info = function_tool(_place_info)
