"""Guaranteed place images.

For each place, try keyless real-photo sources first, then AI-generate only on a total
miss so cost stays near zero. Order: Wikipedia REST -> Wikidata P18 -> Wikimedia Commons
search -> Openverse -> gpt-image-1-mini (returned as a data URI). Cached per name.
Never raises; returns "" only if every source (incl. AI) fails.
"""

from urllib.parse import quote

import httpx

from travel_workshop.config import settings
from travel_workshop.tools._http import USER_AGENT, get_json

_CACHE: dict[str, str] = {}
WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
WIKIDATA = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
OPENVERSE = "https://api.openverse.org/v1/images/"
_HDR = {"User-Agent": USER_AGENT}


def _wikipedia(name: str) -> str:
    try:
        d = get_json(WIKI_SUMMARY.format(title=quote(name.replace(" ", "_"))), headers=_HDR)
    except httpx.HTTPError:
        return ""
    return ((d.get("originalimage") or {}).get("source")
            or (d.get("thumbnail") or {}).get("source") or "")


def _wikidata(name: str) -> str:
    try:
        ent = get_json(WIKIDATA, headers=_HDR, params={
            "action": "wbgetentities", "sites": "enwiki", "titles": name,
            "props": "claims", "format": "json"})
        pages = ent.get("entities") or {}
        for qid, entity in pages.items():
            if qid.startswith("-"):
                continue
            p18 = ((entity.get("claims") or {}).get("P18") or [])
            if p18:
                fname = p18[0]["mainsnak"]["datavalue"]["value"]
                return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(fname)}?width=800"
    except (httpx.HTTPError, KeyError, IndexError, TypeError):
        pass
    return ""


def _commons(name: str) -> str:
    try:
        d = get_json(COMMONS, headers=_HDR, params={
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": name, "gsrnamespace": "6", "gsrlimit": "3",
            "prop": "imageinfo", "iiprop": "url", "iiurlwidth": "800", "origin": "*"})
        pages = (d.get("query") or {}).get("pages") or {}
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            url = info.get("thumburl") or info.get("url")
            if url:
                return url
    except (httpx.HTTPError, KeyError, IndexError, TypeError):
        pass
    return ""


def _openverse(name: str) -> str:
    try:
        d = get_json(OPENVERSE, headers=_HDR, params={"q": name, "page_size": "3"})
        for r in (d.get("results") or []):
            if r.get("url"):
                return r["url"]
    except (httpx.HTTPError, KeyError, TypeError):
        pass
    return ""


def _ai_image(name: str, city: str) -> str:
    if not (settings.image_ai_fallback and settings.openai_api_key):
        return ""
    try:
        from openai import OpenAI
        client = OpenAI(api_key=settings.openai_api_key)
        prompt = f"A realistic, scenic daytime travel photo of {name}" + (f", {city}" if city else "")
        for model in (settings.image_model, "gpt-image-1"):
            try:
                r = client.images.generate(model=model, prompt=prompt,
                                            size="1024x1024", quality="low", n=1)
                b64 = r.data[0].b64_json
                if b64:
                    return f"data:image/png;base64,{b64}"
            except Exception:
                continue
    except Exception:
        pass
    return ""


def place_image(name: str, city: str = "") -> str:
    """Return a usable image URL (http or data URI) for a place. Cached per name."""
    name = (name or "").strip()
    if not name:
        return ""
    if name in _CACHE:
        return _CACHE[name]
    url = (_wikipedia(name) or _wikidata(name) or _commons(name)
           or _openverse(f"{name} {city}".strip()) or _ai_image(name, city))
    _CACHE[name] = url
    return url
