"""REAL trip.com flight fares via Firecrawl.

trip.com loads fares with JavaScript behind an anti-bot wall, so a plain fetch gets the
loading shell. Firecrawl with ``waitFor`` (let the fares render) + ``proxy=stealth`` (pass
the bot wall) + JSON extraction returns the actual listed flights — prices that MATCH
trip.com's own site. Returns [] on any failure so the orchestrator falls back to SerpAPI.

Cost note: a stealth scrape is ~5 Firecrawl credits and takes ~20-40s (JS wait), so this
runs in a worker thread concurrently with the other agents.
"""

import httpx

from travel_workshop.config import settings
from travel_workshop.schemas import FlightOption
from travel_workshop.tools.links import trip_com_flights_url

FIRECRAWL_SCRAPE = "https://api.firecrawl.dev/v2/scrape"

_SCHEMA = {
    "type": "object",
    "properties": {
        "flights": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "airline": {"type": "string"},
                    "flight_number": {"type": "string"},
                    "depart_time": {"type": "string"},
                    "arrive_time": {"type": "string"},
                    "stops": {"type": "integer"},
                    "duration": {"type": "string"},
                    "price_usd": {"type": "number"},
                    "depart_airport": {"type": "string"},
                    "arrive_airport": {"type": "string"},
                },
                "required": ["airline", "price_usd"],
            },
        }
    },
}
_PROMPT = (
    "Extract the OUTBOUND flight options listed on this Trip.com results page. For each real "
    "flight option give: airline, flight number if shown, departure time, arrival time, number "
    "of stops (0 for nonstop), duration, departure/arrival airport codes, and the price shown "
    "in USD as a plain number (digits only, the price Trip.com displays for the option). "
    "Ignore the date-price calendar strip and any ads."
)


def fetch_flights(origin_iata: str, destination_iata: str, depart_date: str,
                  return_date: str = "", adults: int = 1, cabin: str = "economy",
                  priority: str = "balanced", limit: int | None = None) -> list[FlightOption]:
    """Real trip.com flight options via Firecrawl. [] if unavailable -> caller falls back."""
    if not (settings.firecrawl_api_key and origin_iata and destination_iata and depart_date):
        return []
    limit = limit or settings.max_options
    url = trip_com_flights_url(origin_iata, destination_iata, depart_date, return_date, adults, curr="USD")
    payload = {
        "url": url,
        "formats": [{"type": "json", "prompt": _PROMPT, "schema": _SCHEMA}],
        "waitFor": 15000, "proxy": "stealth", "timeout": 45000,
    }
    try:
        r = httpx.post(FIRECRAWL_SCRAPE,
                       headers={"Authorization": f"Bearer {settings.firecrawl_api_key}"},
                       json=payload, timeout=120)
        if r.status_code != 200:
            return []
        data = (r.json().get("data") or {}).get("json") or {}
    except (httpx.HTTPError, ValueError):
        return []

    raw = [f for f in (data.get("flights") or []) if isinstance(f, dict) and f.get("price_usd")]
    if not raw:
        return []

    def _price(f):
        return f.get("price_usd") or 1_000_000

    def _dur(f):
        return str(f.get("duration") or "")

    if priority == "cheapest":
        raw.sort(key=_price)
    elif priority == "fastest":
        raw.sort(key=lambda f: (f.get("stops") or 0, _price(f)))
    else:  # balanced
        raw.sort(key=lambda f: (f.get("stops") or 0, _price(f)))

    book = trip_com_flights_url(origin_iata, destination_iata, depart_date, return_date, adults)
    out: list[FlightOption] = []
    for f in raw[:limit]:
        out.append(FlightOption(
            airline=str(f.get("airline", "")),
            flight_number=str(f.get("flight_number", "") or ""),
            depart_airport=str(f.get("depart_airport", "") or origin_iata.upper()),
            arrive_airport=str(f.get("arrive_airport", "") or destination_iata.upper()),
            depart_time=str(f.get("depart_time", "") or ""),
            arrive_time=str(f.get("arrive_time", "") or ""),
            stops=int(f.get("stops") or 0),
            duration=str(f.get("duration", "") or ""),
            cabin=cabin.title(),
            baggage="",
            price_usd=float(f.get("price_usd") or 0),
            booking_url=book,
        ))
    return out
