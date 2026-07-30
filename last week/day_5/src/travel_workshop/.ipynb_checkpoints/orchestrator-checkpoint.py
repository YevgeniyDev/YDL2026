"""Orchestration (v3): Python owns the numbers, the LLM owns the words.

Flights & hotels are fetched by Python from SerpAPI (real times/prices/links); the exact
Booking.com hotel page is resolved via Firecrawl. Places are proposed by the LLM (names
only) then enriched with real images/descriptions/links. The budget is computed in Python
from real numbers. A tool-less narrative synthesizer writes prose only, checked by a
grounding output guardrail. If no SerpAPI key is set, a labelled web-search estimator
fills the option lists so the app still runs. Every run is wrapped in ``trace(...)``.
"""

import asyncio
from datetime import datetime

from agents import Runner, trace
from agents.exceptions import OutputGuardrailTripwireTriggered

from travel_workshop.agents import (
    PlanContext,
    build_activities_agent,
    build_estimator_agent,
    build_logistics_agent,
    build_narrative_synthesizer,
    build_preference_agent,
)
from travel_workshop.config import settings
from travel_workshop.schemas import (
    Budget,
    FlightOption,
    HotelOption,
    MoneyExplained,
    PlaceCard,
    PlaceStub,
    TravelPreferences,
    TripItinerary,
)
from travel_workshop.tools.firecrawl import booking_com_url
from travel_workshop.tools.links import booking_url, google_flights_url, maps_search_url
from travel_workshop.tools.places import place_summary
from travel_workshop.tools.serpapi import fetch_flights, fetch_hotels

# session_id -> {"prefs": TravelPreferences} — lets refine remember the trip.
_LAST_PLAN: dict[str, dict] = {}


def _nights(start: str, end: str) -> int:
    try:
        d0 = datetime.strptime(start, "%Y-%m-%d").date()
        d1 = datetime.strptime(end, "%Y-%m-%d").date()
        return max((d1 - d0).days, 0)
    except (ValueError, TypeError):
        return 0


def preferences_brief(p: TravelPreferences) -> str:
    nights = _nights(p.start_date, p.end_date)
    interests = ", ".join(p.activity_types) or "unspecified"
    budget = f"{p.budget_tier}" + (f" (~{p.budget_amount_usd:.0f} USD total)" if p.budget_amount_usd else "")
    return (
        f"Plan a trip.\nOrigin: {p.origin or 'unspecified'} ({p.origin_iata or '?'})\n"
        f"Destination: {p.destination} ({p.destination_iata or '?'})\n"
        f"Dates: {p.start_date} to {p.end_date} ({nights} nights)\nTravellers: {p.travelers}\n"
        f"Budget: {budget}\nInterests: {interests}\n"
        f"Flight priority: {p.flight_priority}\nHotel priority: {p.hotel_priority}\n"
        f"Place priority: {p.place_priority}\nPace: {p.pace}\n"
        f"Dietary: {p.dietary or 'none'}\nOther notes: {p.notes or 'none'}\n"
    )


async def gather_preferences(user_request: str, form_prefs: dict | None = None,
                             session=None) -> TravelPreferences:
    agent = build_preference_agent()
    payload = user_request or ""
    if form_prefs:
        lines = [f"{k}: {v}" for k, v in form_prefs.items() if v not in (None, "", [], 0)]
        if lines:
            payload = (payload + "\n\nForm data:\n" + "\n".join(lines)).strip()
    with trace("travel_preferences"):
        result = await Runner.run(agent, payload or "Plan a trip.", session=session)
    return result.final_output


# --- Options: real (SerpAPI + Firecrawl) with an estimator fallback ---------
async def _get_options(prefs: TravelPreferences) -> tuple[list[FlightOption], list[HotelOption], bool]:
    """Return (flights, hotels, live). ``live`` = sourced from the real API."""
    flights: list[FlightOption] = []
    hotels: list[HotelOption] = []
    live = False
    if settings.serpapi_api_key:
        flights = await asyncio.to_thread(
            fetch_flights, prefs.origin_iata, prefs.destination_iata, prefs.start_date,
            prefs.end_date, max(prefs.travelers, 1), "economy", prefs.flight_priority)
        hotels = await asyncio.to_thread(
            fetch_hotels, prefs.destination, prefs.start_date, prefs.end_date,
            max(prefs.travelers, 1), prefs.hotel_priority)
        live = bool(flights or hotels)

    if not (flights or hotels):
        # Fallback: estimates from the model's knowledge (labelled downstream).
        est_res = await Runner.run(build_estimator_agent(), preferences_brief(prefs), max_turns=4)
        est = est_res.final_output
        flights, hotels = est.flights, est.accommodation
        for f in flights:
            f.booking_url = f.booking_url or google_flights_url(
                prefs.origin_iata or prefs.origin, prefs.destination_iata or prefs.destination,
                prefs.start_date, prefs.end_date)
        for h in hotels:
            if not h.image_url:
                h.image_url = await asyncio.to_thread(_hotel_image, h.name, prefs.destination)

    # Resolve the exact Booking.com hotel page for BOTH paths (Firecrawl, best effort);
    # fall back to the SerpAPI link, then a Booking.com search deep-link.
    for h in hotels:
        fc = await asyncio.to_thread(booking_com_url, h.name, prefs.destination)
        if fc:
            h.booking_url = fc
        elif not h.booking_url:
            h.booking_url = booking_url(prefs.destination, prefs.start_date,
                                        prefs.end_date, max(prefs.travelers, 1))
    return flights, hotels, live


def _hotel_image(name: str, city: str) -> str:
    from travel_workshop.tools.images import place_image
    return place_image(f"{name} hotel", city)


# --- Places enrichment (real images/descriptions/links) ---------------------
def _enrich_place(stub: PlaceStub, destination: str) -> PlaceCard:
    info = place_summary(stub.name, destination)
    return PlaceCard(
        name=stub.name, category=stub.category,
        description=info["description"] or stub.why_recommended,
        why_recommended=stub.why_recommended, approx_cost_usd=stub.approx_cost_usd,
        area=stub.area, image_url=info["image_url"],
        map_url=maps_search_url(f"{stub.name} {destination}"), info_url=info["info_url"])


async def _enrich_places(stubs: list[PlaceStub], destination: str) -> list[PlaceCard]:
    return list(await asyncio.gather(
        *[asyncio.to_thread(_enrich_place, s, destination) for s in stubs]))


# --- Budget (Python, from real numbers) -------------------------------------
def _build_budget(flights, hotels, places, travelers, live) -> Budget:
    fprice = flights[0].price_usd if flights else 0.0
    hpn = hotels[0].price_per_night_usd if hotels else 0.0
    hnights = hotels[0].nights if hotels else 0
    htotal = hotels[0].total_usd if hotels else hpn * hnights
    act = round(sum(p.approx_cost_usd for p in places) * max(travelers, 1), 2)
    total = round(fprice + htotal + act, 2)
    lines = [
        MoneyExplained(label=f"Flights ({flights[0].airline})" if flights else "Flights",
                       amount_usd=fprice,
                       covers=f"featured option, round trip for {travelers} traveller(s)"),
        MoneyExplained(label=f"Hotel ({hotels[0].name})" if hotels else "Lodging",
                       amount_usd=htotal,
                       covers=f"{hpn:.0f} USD/night x {hnights} night(s), featured option"),
        MoneyExplained(label="Activities", amount_usd=act,
                       covers=f"approx entry/activity costs for {travelers} traveller(s)"),
    ]
    note = "Budget uses the featured (first) flight & hotel; compare the other options above."
    if not live:
        note = "ESTIMATED (no live API key set) — " + note
    return Budget(lines=lines, flights_usd=fprice, lodging_usd=htotal, activities_usd=act,
                  total_usd=total, per_person_usd=round(total / max(travelers, 1), 2), notes=note)


# --- Narrative (prose only) + grounding guardrail ---------------------------
def _allowed_values(flights, hotels, budget) -> list[str]:
    vals: list[str] = []
    for f in flights:
        vals += [str(f.price_usd), str(int(f.price_usd)), f.booking_url]
    for h in hotels:
        vals += [str(h.price_per_night_usd), str(h.total_usd), h.booking_url, h.image_url]
    for ln in budget.lines:
        vals += [str(ln.amount_usd), str(int(ln.amount_usd))]
    vals += [str(budget.total_usd), str(budget.per_person_usd)]
    return [v for v in vals if v]


def _narrative_context(prefs, brief, flights, hotels, planned, logistics_text) -> str:
    fl = "; ".join(f"{f.airline} {f.depart_airport}->{f.arrive_airport}" for f in flights) or "none"
    ho = "; ".join(h.name for h in hotels) or "none"
    pl = ", ".join(p.name for p in planned) or "none"
    return (
        f"{brief}\n"
        f"Flights already chosen (do NOT restate prices/times/URLs): {fl}\n"
        f"Hotels already chosen (write ONE hotel_area_note for EACH, by name): {ho}\n"
        f"Planned places to build the day plan around: {pl}\n"
        f"Logistics findings to summarise (weather/safety/country/visa):\n{logistics_text}\n\n"
        f"Write the narrative now. Remember: no numbers, prices, or URLs in any field."
    )


async def _run_narrative(context_text: str, allowed: list[str]):
    ctx = PlanContext(allowed_values=allowed)
    for attempt in range(2):
        try:
            res = await Runner.run(
                build_narrative_synthesizer(enforce=True),
                context_text + ("" if attempt == 0
                                else "\n\nSTRICT REMINDER: remove every number, price and URL."),
                context=ctx, max_turns=3)
            return res.final_output
        except OutputGuardrailTripwireTriggered:
            continue
    res = await Runner.run(build_narrative_synthesizer(enforce=False), context_text,
                           context=ctx, max_turns=3)
    return res.final_output


def _apply_area_notes(hotels: list[HotelOption], notes) -> list[HotelOption]:
    """Attach region + region_description to each hotel. Match by name (fuzzy, since
    Google names include room types), then fall back to positional order."""
    def _key(s: str) -> str:
        return " ".join(s.split(" - ")[0].split()).casefold()

    for i, h in enumerate(hotels):
        hk = _key(h.name)
        match = None
        for n in notes:
            nk = _key(n.hotel_name)
            if nk and (nk in hk or hk in nk):
                match = n
                break
        if match is None and i < len(notes):   # positional fallback (one note per hotel, in order)
            match = notes[i]
        if match:
            h.region = h.region or match.region
            h.region_description = h.region_description or match.region_description
    return hotels


# --- Top-level plan ---------------------------------------------------------
async def plan_trip(prefs: TravelPreferences, session=None, session_id: str | None = None) -> TripItinerary:
    brief = preferences_brief(prefs)
    with trace("travel_plan"):
        (flights, hotels, live), logistics_res, activities_res = await asyncio.gather(
            _get_options(prefs),
            Runner.run(build_logistics_agent(), brief, max_turns=12),
            Runner.run(build_activities_agent(), brief, max_turns=8),
        )
        logistics_text = logistics_res.final_output
        plan = activities_res.final_output
        planned, optional = await asyncio.gather(
            _enrich_places(plan.planned, prefs.destination),
            _enrich_places(plan.optional, prefs.destination),
        )
        budget = _build_budget(flights, hotels, planned, prefs.travelers, live)
        narrative = await _run_narrative(
            _narrative_context(prefs, brief, flights, hotels, planned, logistics_text),
            _allowed_values(flights, hotels, budget))

    hotels = _apply_area_notes(hotels, narrative.hotel_area_notes)
    itinerary = TripItinerary(
        origin=prefs.origin, destination=prefs.destination,
        dest_currency=prefs.dest_currency or "", home_currency=settings.home_currency,
        start_date=prefs.start_date, end_date=prefs.end_date,
        nights=_nights(prefs.start_date, prefs.end_date), travelers=prefs.travelers,
        summary=narrative.summary + ("" if live else "  (Prices are ESTIMATES — set SERPAPI_API_KEY for live data.)"),
        preferences_echo=narrative.preferences_echo,
        flights=flights, accommodation=hotels,
        planned_activities=planned, optional_places=optional,
        daily_plan=narrative.daily_plan, budget=budget,
        weather_summary=narrative.weather_summary, safety_summary=narrative.safety_summary,
        country_facts=narrative.country_facts, visa_and_policy_notes=narrative.visa_and_policy_notes,
        packing_suggestions=narrative.packing_suggestions,
    )
    if session_id is not None:
        _LAST_PLAN[session_id] = {"prefs": prefs}
    return itinerary


async def refine_trip(instruction: str, session_id: str, session=None) -> TripItinerary | None:
    """Adjust the remembered trip. Applies the instruction to the last preferences, then
    re-plans with real data (so prices/links stay accurate)."""
    last = _LAST_PLAN.get(session_id)
    if not last:
        prefs = await gather_preferences(instruction, session=session)
        return None if prefs.missing_information else await plan_trip(prefs, session=session, session_id=session_id)
    current = last["prefs"]
    adjusted = await gather_preferences(
        f"Current trip preferences:\n{current.model_dump()}\n\nApply this adjustment and "
        f"return the full updated preferences:\n{instruction}", session=session)
    # Preserve core fields the adjustment shouldn't silently drop.
    for keep in ("origin", "destination", "origin_iata", "destination_iata",
                 "start_date", "end_date", "dest_currency"):
        if not getattr(adjusted, keep):
            setattr(adjusted, keep, getattr(current, keep))
    if not adjusted.travelers:
        adjusted.travelers = current.travelers
    return await plan_trip(adjusted, session=session, session_id=session_id)


async def plan_from_request(user_request: str, session=None):
    """CLI/notebook convenience: preferences (guardrail) then plan if complete."""
    prefs = await gather_preferences(user_request, session=session)
    if prefs.missing_information:
        return prefs, None
    return prefs, await plan_trip(prefs, session=session, session_id="cli")
