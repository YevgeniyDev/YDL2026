"""Keyless deep-link builders.

These construct clickable search URLs to the big travel sites — no API key, always
"works" (they open a live search the user can act on). They are plain functions used by
both the specialists (as tools) and the renderer/app to attach a booking/map link to
every option. Each builder is tiny and unit-tested so a URL-format change is a one-line fix.

Date args accept a ``YYYY-MM-DD`` string; helpers reformat where a site needs it.
"""

from datetime import datetime
from urllib.parse import quote, quote_plus, urlencode

from agents import function_tool


def _yymmdd(date_str: str) -> str:
    """'2026-08-15' -> '260815' (Skyscanner path format). Returns '' on parse failure."""
    try:
        return datetime.strptime(date_str.strip(), "%Y-%m-%d").strftime("%y%m%d")
    except (ValueError, AttributeError):
        return ""


def google_flights_url(origin: str, destination: str, depart_date: str, return_date: str = "") -> str:
    """Google Flights natural-language search link (robust across their URL changes)."""
    q = f"Flights from {origin} to {destination} on {depart_date}"
    if return_date:
        q += f" returning {return_date}"
    return f"https://www.google.com/travel/flights?q={quote_plus(q)}"


def skyscanner_url(origin: str, destination: str, depart_date: str,
                   return_date: str = "", adults: int = 1) -> str:
    """Skyscanner consumer search link. origin/destination best as IATA codes."""
    o, d = origin.strip().lower(), destination.strip().lower()
    dep = _yymmdd(depart_date)
    base = f"https://www.skyscanner.net/transport/flights/{o}/{d}/{dep}/"
    ret = _yymmdd(return_date)
    if ret:
        base += f"{ret}/"
    return base + "?" + urlencode({"adults": adults, "cabinclass": "economy"})


def booking_url(city: str, checkin: str, checkout: str, adults: int = 2,
                rooms: int = 1, children: int = 0) -> str:
    """Booking.com hotel search link."""
    return "https://www.booking.com/searchresults.html?" + urlencode({
        "ss": city, "checkin": checkin, "checkout": checkout,
        "group_adults": adults, "no_rooms": rooms, "group_children": children})


def airbnb_url(location: str, checkin: str, checkout: str, adults: int = 2) -> str:
    """Airbnb stays search link."""
    return (f"https://www.airbnb.com/s/{quote(location)}/homes?"
            + urlencode({"checkin": checkin, "checkout": checkout, "adults": adults}))


def maps_search_url(query: str) -> str:
    """Google Maps place/search link (official Maps URLs API, keyless)."""
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(query)}"


def trip_com_flights_url(origin: str, destination: str, depart_date: str,
                         return_date: str = "", adults: int = 1, cabin: str = "y",
                         curr: str = "USD", locale: str = "en-US") -> str:
    """Trip.com flight-search deep-link (keyless). origin/destination = IATA or city slug.
    Verified working ``showfarefirst`` pattern; pin us.trip.com for deterministic English."""
    p = {"dcity": (origin or "").lower(), "acity": (destination or "").lower(),
         "ddate": depart_date, "triptype": "rt" if return_date else "ow",
         "class": cabin, "quantity": max(adults, 1), "curr": curr, "locale": locale,
         "lowpricesource": "searchform", "searchboxarg": "t"}
    if return_date:
        p["rdate"] = return_date
    return "https://us.trip.com/flights/showfarefirst?" + urlencode(p)


def _booking_links(origin: str, destination: str, depart_date: str, return_date: str = "",
                   checkin: str = "", checkout: str = "", travelers: int = 2) -> str:
    """Build a bundle of booking/search deep-links for a trip.

    Args:
        origin: departure city or IATA code.
        destination: destination city.
        depart_date: outbound date YYYY-MM-DD.
        return_date: return date YYYY-MM-DD, or "" for one-way.
        checkin: hotel check-in YYYY-MM-DD (defaults to depart_date).
        checkout: hotel check-out YYYY-MM-DD (defaults to return_date).
        travelers: number of travellers.

    Returns:
        A newline list of labelled, clickable URLs (flights, hotels, stays, map).
    """
    ci = checkin or depart_date
    co = checkout or return_date or depart_date
    lines = [
        f"Google Flights: {google_flights_url(origin, destination, depart_date, return_date)}",
        f"Skyscanner: {skyscanner_url(origin, destination, depart_date, return_date, travelers)}",
        f"Booking.com hotels: {booking_url(destination, ci, co, travelers)}",
        f"Airbnb stays: {airbnb_url(destination, ci, co, travelers)}",
        f"Map of {destination}: {maps_search_url(destination)}",
    ]
    return "\n".join(lines)


# Agent-facing tool (specialists can request the canonical links for a trip).
booking_links = function_tool(_booking_links)
