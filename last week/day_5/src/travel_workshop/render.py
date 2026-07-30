"""Rendering: a markdown brief (baseline-compatible) and a JSON view for the web app.

Every monetary amount is shown in the destination currency + USD + KZT, using live rates
from ``currency._fx_rates`` (keyless open.er-api.com). The markdown escapes ``$`` so the
viewer never mis-parses prices as LaTeX math (a lesson from the baseline).
"""

from datetime import datetime

from travel_workshop.config import settings
from travel_workshop.schemas import TripItinerary
from travel_workshop.tools.currency import _fx_rates


def _pretty_dt(s: str, with_time: bool = True) -> str:
    s = (s or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
            out = f"{dt.strftime('%B')} {dt.day}, {dt.year}"
            if with_time and "T" in s:
                out += f" - {dt.strftime('%H:%M')}"
            return out
        except ValueError:
            continue
    return s


def fmt_prices(usd: float, dest_ccy: str, rates: dict | None = None) -> str:
    """Format a USD amount as '<local> / USD / KZT' using live rates."""
    rates = rates if rates is not None else _fx_rates("USD")
    dc = (dest_ccy or "").upper()
    parts = []
    if dc and dc not in ("USD", settings.home_currency) and rates.get(dc):
        parts.append(f"{usd * rates[dc]:,.0f} {dc}")
    parts.append(f"{usd:,.0f} USD")
    home = settings.home_currency.upper()
    if rates.get(home):
        parts.append(f"{usd * rates[home]:,.0f} {home}")
    return " / ".join(parts)


def _cost_or_free(usd: float, dest_ccy: str, rates: dict) -> str:
    return "Free" if not usd else fmt_prices(usd, dest_ccy, rates)


def itinerary_view(it: TripItinerary) -> dict:
    """A JSON-serialisable dict with pre-formatted multi-currency strings for the frontend."""
    rates = _fx_rates("USD")
    dc = it.dest_currency

    def money(usd):
        return fmt_prices(usd, dc, rates)

    return {
        "origin": it.origin,
        "destination": it.destination,
        "dest_currency": it.dest_currency,
        "home_currency": it.home_currency,
        "start_date": _pretty_dt(it.start_date, False),
        "end_date": _pretty_dt(it.end_date, False),
        "nights": it.nights,
        "travelers": it.travelers,
        "summary": it.summary,
        "preferences_echo": it.preferences_echo,
        "flights": [{
            "airline": f.airline,
            "flight_number": f.flight_number,
            "route": f"{f.depart_airport} -> {f.arrive_airport}",
            "depart": _pretty_dt(f.depart_time),
            "arrive": _pretty_dt(f.arrive_time),
            "stops": "Direct" if f.stops == 0 else f"{f.stops} stop(s)",
            "duration": f.duration,
            "cabin": f.cabin,
            "baggage": f.baggage,
            "price": money(f.price_usd),
            "booking_url": f.booking_url,
        } for f in it.flights],
        "accommodation": [{
            "name": h.name,
            "region": h.region,
            "region_description": h.region_description,
            "rating": h.rating,
            "per_night": money(h.price_per_night_usd),
            "nights": h.nights,
            "total": money(h.total_usd),
            "summary": h.summary,
            "facilities": h.facilities,
            "included_services": h.included_services,
            "additional_services": [{"label": a.label, "price": money(a.amount_usd),
                                     "covers": a.covers} for a in h.additional_services],
            "booking_url": h.booking_url,
            "image_url": h.image_url,
        } for h in it.accommodation],
        "planned_activities": [_place_view(a, dc, rates) for a in it.planned_activities],
        "optional_places": [_place_view(a, dc, rates) for a in it.optional_places],
        "daily_plan": [{"day": d.day, "date": _pretty_dt(d.date, False), "items": d.items}
                       for d in it.daily_plan],
        "budget": {
            "lines": [{"label": ln.label, "price": money(ln.amount_usd), "covers": ln.covers}
                      for ln in it.budget.lines],
            "flights": money(it.budget.flights_usd),
            "lodging": money(it.budget.lodging_usd),
            "activities": money(it.budget.activities_usd),
            "total": money(it.budget.total_usd),
            "per_person": money(it.budget.per_person_usd),
            "notes": it.budget.notes,
        },
        "weather_summary": it.weather_summary,
        "safety_summary": it.safety_summary,
        "country_facts": it.country_facts,
        "visa_and_policy_notes": it.visa_and_policy_notes,
        "packing_suggestions": it.packing_suggestions,
    }


def _place_view(a, dc, rates) -> dict:
    return {
        "name": a.name,
        "category": a.category,
        "description": a.description,
        "why_recommended": a.why_recommended,
        "cost": _cost_or_free(a.approx_cost_usd, dc, rates),
        "area": a.area,
        "image_url": a.image_url,
        "map_url": a.map_url,
        "info_url": a.info_url,
    }


def render_markdown(it: TripItinerary) -> str:
    """A shareable markdown trip brief (tables, multi-currency, links, escaped '$')."""
    rates = _fx_rates("USD")
    dc = it.dest_currency
    L = [f"# Trip Brief - {it.origin} to {it.destination}", ""]
    L.append(f"**{_pretty_dt(it.start_date, False)} -> {_pretty_dt(it.end_date, False)}**  |  "
             f"**{it.travelers} traveller(s)**  |  **{it.nights} nights**  |  "
             f"Prices in {dc.upper()} / USD / {it.home_currency.upper()}")
    L += ["", it.summary, "", f"_Preferences honoured: {it.preferences_echo}_", ""]

    L += ["## Flight options", "",
          "| # | Airline | Route | Departs | Arrives | Stops | Baggage | Price | Book |",
          "|---|---------|-------|---------|---------|-------|---------|-------|------|"]
    for i, f in enumerate(it.flights, 1):
        stops = "Direct" if f.stops == 0 else f"{f.stops} stop(s)"
        airline = f"{f.airline} {f.flight_number}".strip()
        L.append(f"| {i} | {airline} | {f.depart_airport} -> {f.arrive_airport} "
                 f"| {_pretty_dt(f.depart_time)} | {_pretty_dt(f.arrive_time)} | {stops} "
                 f"| {f.baggage or '-'} | {fmt_prices(f.price_usd, dc, rates)} "
                 f"| [book]({f.booking_url}) |")

    L += ["", "## Accommodation options", ""]
    for i, h in enumerate(it.accommodation, 1):
        L.append(f"### {i}. {h.name}  ({h.rating})")
        L.append(f"- **Area:** {h.region} - {h.region_description}")
        L.append(f"- **Price:** {fmt_prices(h.price_per_night_usd, dc, rates)} / night  ->  "
                 f"{fmt_prices(h.total_usd, dc, rates)} total for {h.nights} nights")
        if h.summary:
            L.append(f"- {h.summary}")
        if h.facilities:
            L.append(f"- **Facilities:** {', '.join(h.facilities)}")
        if h.included_services:
            L.append(f"- **Included:** {', '.join(h.included_services)}")
        for a in h.additional_services:
            L.append(f"- **Add-on:** {a.label} - {fmt_prices(a.amount_usd, dc, rates)} ({a.covers})")
        L.append(f"- **Book:** [{h.name}]({h.booking_url})")
        if h.image_url:
            L.append(f"- ![{h.name}]({h.image_url})")
        L.append("")

    L += ["## Planned activities", ""]
    for a in it.planned_activities:
        cost = _cost_or_free(a.approx_cost_usd, dc, rates)
        L.append(f"- **{a.name}** ({a.category}, {cost}) - {a.description} "
                 f"[map]({a.map_url})")
    L += ["", "## Optional places (swap-ins)", ""]
    for a in it.optional_places:
        cost = _cost_or_free(a.approx_cost_usd, dc, rates)
        L.append(f"- **{a.name}** ({a.category}, {cost}) - {a.description} [map]({a.map_url})")

    L += ["", "## Day-by-day plan", ""]
    for d in it.daily_plan:
        L.append(f"### Day {d.day} - {_pretty_dt(d.date, False)}")
        L += [f"- {item}" for item in d.items]
        L.append("")

    b = it.budget
    L += ["## Estimated budget", "", "| Item | Cost | Covers |", "|------|------|--------|"]
    for ln in b.lines:
        L.append(f"| {ln.label} | {fmt_prices(ln.amount_usd, dc, rates)} | {ln.covers} |")
    L += [f"| **Total** | **{fmt_prices(b.total_usd, dc, rates)}** | "
          f"per person {fmt_prices(b.per_person_usd, dc, rates)} |", ""]
    if b.notes:
        L += [f"_{b.notes}_", ""]

    L += ["## Know before you go", "",
          f"- **Weather:** {it.weather_summary}",
          f"- **Safety:** {it.safety_summary}",
          f"- **Country facts:** {it.country_facts}",
          f"- **Visa & policies:** {it.visa_and_policy_notes}",
          "", "## Packing", ""]
    L += [f"- {p}" for p in it.packing_suggestions]

    return "\n".join(L).replace("$", "\\$")
