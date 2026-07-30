"""Trip.com-style flight data via the flights-sky RapidAPI aggregator, with trip.com
Book deep-links.

Note: trip.com has no free public flight-offers API (B2B only), so this uses the
flights-sky aggregator (which sources Google/Booking/OTA fares incl. trip.com) for the
DATA, and points every Book link at trip.com's verified search deep-link. Returns an empty
list on missing key / not-subscribed / quota / unexpected shape, so the orchestrator falls
back to SerpAPI. Parsing is deliberately defensive (the leaf schema follows Skyscanner).
"""

import httpx

from travel_workshop.config import settings
from travel_workshop.schemas import FlightOption
from travel_workshop.tools.links import trip_com_flights_url

HOST = "flights-sky.p.rapidapi.com"
BASE = f"https://{HOST}"
_CABIN = {"economy": "economy", "premium": "premium_economy",
          "business": "business", "first": "first"}


def _get(path: str, params: dict):
    if not settings.rapidapi_key:
        return None
    try:
        r = httpx.get(f"{BASE}{path}",
                      headers={"X-RapidAPI-Key": settings.rapidapi_key, "X-RapidAPI-Host": HOST},
                      params=params, timeout=settings.default_http_timeout * 2)
        if r.status_code in (401, 402, 403, 429) or r.status_code >= 500:
            return None
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


def _place_id(city_or_iata: str) -> str:
    """Resolve a city/IATA to the flights-sky entityId (Skyscanner-style)."""
    data = _get("/flights/auto-complete", {"query": city_or_iata})
    for it in (data or {}).get("data") or []:
        nav = it.get("navigation") or {}
        pid = (nav.get("entityId")
               or (nav.get("relevantFlightParams") or {}).get("entityId")
               or (it.get("presentation") or {}).get("id"))
        if pid:
            return str(pid)
    return ""


def _itineraries(data: dict) -> list:
    d = (data or {}).get("data") or {}
    itins = d.get("itineraries")
    if isinstance(itins, dict):
        return itins.get("results") or []
    if isinstance(itins, list):
        return itins
    return []


def fetch_flights(origin_iata: str, destination_iata: str, depart_date: str,
                  return_date: str = "", adults: int = 1, cabin: str = "economy",
                  priority: str = "balanced", limit: int | None = None) -> list[FlightOption]:
    """Trip.com-style flight options (flights-sky). [] if unavailable -> caller falls back."""
    if not (settings.rapidapi_key and origin_iata and destination_iata and depart_date):
        return []
    limit = limit or settings.max_options
    frm, to = _place_id(origin_iata), _place_id(destination_iata)
    if not (frm and to):
        return []
    params = {"fromEntityId": frm, "toEntityId": to, "departDate": depart_date,
              "adults": max(adults, 1), "cabinClass": _CABIN.get(cabin.lower(), "economy"),
              "currency": "USD", "market": "en-US", "countryCode": "US", "locale": "en-US"}
    if return_date:
        params["returnDate"] = return_date
        data = _get("/flights/search-roundtrip", params)
    else:
        data = _get("/flights/search-one-way", params)
    itins = _itineraries(data)
    if not itins:
        return []

    def _price(it):
        return (it.get("price") or {}).get("raw") or 1_000_000

    def _dur(it):
        legs = it.get("legs") or [{}]
        return sum(leg.get("durationInMinutes") or 0 for leg in legs) or 1_000_000

    if priority == "cheapest":
        itins.sort(key=_price)
    elif priority == "fastest":
        itins.sort(key=_dur)
    else:
        itins.sort(key=lambda it: (_price(it), _dur(it)))

    book = trip_com_flights_url(origin_iata, destination_iata, depart_date, return_date,
                                adults, curr="USD")
    out: list[FlightOption] = []
    for it in itins[:limit]:
        legs = it.get("legs") or []
        if not legs:
            continue
        leg = legs[0]
        carriers = ((leg.get("carriers") or {}).get("marketing")) or [{}]
        segs = leg.get("segments") or [{}]
        dur_min = int(leg.get("durationInMinutes") or 0)
        price = _price(it)
        out.append(FlightOption(
            airline=carriers[0].get("name", ""),
            flight_number=str(segs[0].get("flightNumber", "")),
            depart_airport=((leg.get("origin") or {}).get("displayCode")
                            or (leg.get("origin") or {}).get("id") or origin_iata.upper()),
            arrive_airport=((leg.get("destination") or {}).get("displayCode")
                            or (leg.get("destination") or {}).get("id") or destination_iata.upper()),
            depart_time=str(leg.get("departure", "")),
            arrive_time=str(leg.get("arrival", "")),
            stops=int(leg.get("stopCount") or 0),
            duration=f"{dur_min // 60}h {dur_min % 60}m" if dur_min else "",
            cabin=cabin.title(),
            baggage="",
            price_usd=float(0 if price == 1_000_000 else price),
            booking_url=book,
        ))
    return out
