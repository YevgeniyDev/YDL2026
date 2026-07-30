"""SerpAPI Google Flights + Google Hotels — REAL times / prices / links.

Returns structured Pydantic options populated directly from the API JSON (Python
pass-through), so the LLM never invents these numbers. Returns an empty list on missing
key / error / quota, letting the orchestrator fall back to the free web-search path.
"""

from datetime import datetime

import httpx

from travel_workshop.config import settings
from travel_workshop.schemas import FlightOption, HotelOption
from travel_workshop.tools.links import booking_url, google_flights_url

SERP_URL = "https://serpapi.com/search"
_CABIN = {"economy": "1", "premium": "2", "business": "3", "first": "4"}


def _serp_get(params: dict) -> dict | None:
    """One SerpAPI GET. Returns parsed JSON, or None on no-key / quota / error."""
    if not settings.serpapi_api_key:
        return None
    try:
        resp = httpx.get(SERP_URL, params={**params, "api_key": settings.serpapi_api_key},
                         timeout=settings.default_http_timeout * 2)
        if resp.status_code == 429:
            return None
        resp.raise_for_status()
        return resp.json()
    except (httpx.HTTPError, ValueError):
        return None


def _iso_time(t: str) -> str:
    """SerpAPI '2026-08-15 05:25' -> ISO '2026-08-15T05:25:00'."""
    t = (t or "").strip()
    if " " in t and "T" not in t:
        t = t.replace(" ", "T")
        if t.count(":") == 1:
            t += ":00"
    return t


def _nights(check_in: str, check_out: str) -> int:
    try:
        d0 = datetime.strptime(check_in, "%Y-%m-%d").date()
        d1 = datetime.strptime(check_out, "%Y-%m-%d").date()
        return max((d1 - d0).days, 0)
    except (ValueError, TypeError):
        return 0


def fetch_flights(origin_iata: str, destination_iata: str, depart_date: str,
                  return_date: str = "", adults: int = 1, cabin: str = "economy",
                  priority: str = "balanced", limit: int | None = None) -> list[FlightOption]:
    """Real flight options from Google Flights (SerpAPI). Empty list if unavailable."""
    if not (origin_iata and destination_iata and depart_date):
        return []
    limit = limit or settings.max_options
    params = {
        "engine": "google_flights",
        "departure_id": origin_iata.upper(), "arrival_id": destination_iata.upper(),
        "outbound_date": depart_date, "currency": "USD",
        "type": "1" if return_date else "2", "adults": str(max(adults, 1)),
        "travel_class": _CABIN.get(cabin.lower(), "1"),
    }
    if return_date:
        params["return_date"] = return_date
    data = _serp_get(params)
    if not data:
        return []
    itineraries = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    if not itineraries:
        return []

    def _price(it):
        return it.get("price") or 1_000_000

    def _dur(it):
        return it.get("total_duration") or 1_000_000

    if priority == "cheapest":
        itineraries.sort(key=_price)
    elif priority == "fastest":
        itineraries.sort(key=_dur)
    else:  # balanced
        itineraries.sort(key=lambda it: (_price(it), _dur(it)))

    options: list[FlightOption] = []
    for i, it in enumerate(itineraries[:limit]):
        legs = it.get("flights") or []
        if not legs:
            continue
        first, last = legs[0], legs[-1]
        dep = first.get("departure_airport") or {}
        arr = last.get("arrival_airport") or {}
        total_min = int(it.get("total_duration") or 0)
        booking = ""
        if i == 0 and settings.serpapi_fetch_booking_links and it.get("booking_token"):
            bdata = _serp_get({**params, "booking_token": it["booking_token"]})
            for opt in ((bdata or {}).get("booking_options") or []):
                req = ((opt.get("together") or opt).get("booking_request") or {})
                if req.get("url"):
                    booking = req["url"]
                    break
        if not booking:
            booking = google_flights_url(origin_iata, destination_iata, depart_date, return_date)
        options.append(FlightOption(
            airline=first.get("airline", ""),
            flight_number=first.get("flight_number", ""),
            depart_airport=dep.get("id", "") or origin_iata.upper(),
            arrive_airport=arr.get("id", "") or destination_iata.upper(),
            depart_time=_iso_time(dep.get("time", "")),
            arrive_time=_iso_time(arr.get("time", "")),
            stops=len(it.get("layovers") or []),
            duration=f"{total_min // 60}h {total_min % 60}m" if total_min else "",
            cabin=first.get("travel_class", "Economy"),
            baggage=first.get("extensions", [""])[0] if first.get("extensions") else "",
            price_usd=float(it.get("price") or 0),
            booking_url=booking,
        ))
    return options


def fetch_hotels(city: str, check_in: str, check_out: str, adults: int = 2,
                 priority: str = "central", limit: int | None = None) -> list[HotelOption]:
    """Real hotel options from Google Hotels (SerpAPI). Empty list if unavailable."""
    if not (city and check_in and check_out):
        return []
    limit = limit or settings.max_options
    data = _serp_get({
        "engine": "google_hotels", "q": city,
        "check_in_date": check_in, "check_out_date": check_out,
        "adults": str(max(adults, 1)), "currency": "USD",
    })
    if not data:
        return []
    props = data.get("properties") or []
    if not props:
        return []

    def _rate(p):
        return ((p.get("rate_per_night") or {}).get("extracted_lowest")) or 1_000_000

    if priority == "cheapest":
        props.sort(key=_rate)
    elif priority == "best_rated":
        props.sort(key=lambda p: -(p.get("overall_rating") or 0))
    # 'central' / 'by_region' keep Google's relevance order

    nights = _nights(check_in, check_out)
    out: list[HotelOption] = []
    for p in props[:limit]:
        per_night = _rate(p)
        per_night = 0.0 if per_night == 1_000_000 else float(per_night)
        total = ((p.get("total_rate") or {}).get("extracted_lowest")
                 or (per_night * nights if nights else per_night))
        imgs = p.get("images") or []
        image = ""
        if imgs:
            image = imgs[0].get("original_image") or imgs[0].get("thumbnail") or ""
        rating = (f"{p['overall_rating']}/5" if p.get("overall_rating")
                  else (f"{p['hotel_class']}" if p.get("hotel_class") else "n/a"))
        out.append(HotelOption(
            name=p.get("name", ""),
            region="",                    # filled by the narrative (HotelAreaNote)
            region_description="",
            rating=rating,
            price_per_night_usd=per_night,
            nights=nights,
            total_usd=float(total),
            summary=(p.get("description") or "")[:300],
            facilities=(p.get("amenities") or [])[:8],
            included_services=[],
            additional_services=[],
            booking_url=p.get("link", "") or booking_url(city, check_in, check_out, adults),
            image_url=image,
        ))
    return out
