"""v3: SerpAPI parsing, Firecrawl link pick, image chain, budget, reconciliation."""

import pytest

from travel_workshop.tools import serpapi as sp
from travel_workshop.tools import firecrawl as fc
from travel_workshop.tools import images as im
from travel_workshop.validation import reconcile


# --- SerpAPI flight parsing -------------------------------------------------
_FLIGHTS_JSON = {
    "best_flights": [{
        "flights": [{
            "departure_airport": {"id": "ALA", "time": "2026-08-15 05:25"},
            "arrival_airport": {"id": "IST", "time": "2026-08-15 09:35"},
            "airline": "Pegasus", "flight_number": "PC 405", "travel_class": "Economy",
        }],
        "layovers": [], "total_duration": 250, "price": 237,
    }],
    "other_flights": [],
}


def test_fetch_flights_parses_real_fields(mocker):
    mocker.patch("travel_workshop.tools.serpapi.settings.serpapi_api_key", "k")
    mocker.patch("travel_workshop.tools.serpapi._serp_get", return_value=_FLIGHTS_JSON)
    out = sp.fetch_flights("ALA", "IST", "2026-08-15", priority="cheapest")
    assert len(out) == 1
    f = out[0]
    assert f.airline == "Pegasus" and f.flight_number == "PC 405"
    assert f.depart_airport == "ALA" and f.arrive_airport == "IST"
    assert f.depart_time == "2026-08-15T05:25:00" and f.price_usd == 237.0
    assert f.stops == 0 and f.duration == "4h 10m" and f.booking_url


def test_fetch_flights_empty_without_key(mocker):
    mocker.patch("travel_workshop.tools.serpapi.settings.serpapi_api_key", "")
    assert sp.fetch_flights("ALA", "IST", "2026-08-15") == []


# --- SerpAPI hotel parsing --------------------------------------------------
_HOTELS_JSON = {"properties": [{
    "name": "Gedik Hotel", "overall_rating": 4.6, "hotel_class": 3,
    "rate_per_night": {"extracted_lowest": 80}, "total_rate": {"extracted_lowest": 320},
    "amenities": ["Free Wi-Fi", "Spa", "Pool"], "description": "Central boutique hotel.",
    "images": [{"original_image": "https://img/1.jpg", "thumbnail": "https://img/t.jpg"}],
    "link": "https://www.google.com/travel/hotels/x",
}]}


def test_fetch_hotels_parses_real_fields(mocker):
    mocker.patch("travel_workshop.tools.serpapi.settings.serpapi_api_key", "k")
    mocker.patch("travel_workshop.tools.serpapi._serp_get", return_value=_HOTELS_JSON)
    out = sp.fetch_hotels("Istanbul", "2026-08-15", "2026-08-19", priority="cheapest")
    assert len(out) == 1
    h = out[0]
    assert h.name == "Gedik Hotel" and h.price_per_night_usd == 80.0 and h.total_usd == 320.0
    assert h.nights == 4 and "Free Wi-Fi" in h.facilities and h.image_url == "https://img/1.jpg"
    assert h.rating == "4.6/5"


# --- Firecrawl booking.com URL pick ----------------------------------------
def test_firecrawl_picks_booking_hotel_url(mocker):
    mocker.patch("travel_workshop.tools.firecrawl.settings.firecrawl_api_key", "fc")
    resp = mocker.Mock()
    resp.status_code = 200
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"data": {"web": [
        {"url": "https://www.tripadvisor.com/x"},
        {"url": "https://www.booking.com/hotel/tr/gedik.html?aid=1"},
    ]}}
    mocker.patch("travel_workshop.tools.firecrawl.httpx.post", return_value=resp)
    assert fc.booking_com_url("Gedik Hotel", "Istanbul") == "https://www.booking.com/hotel/tr/gedik.html"


def test_firecrawl_empty_without_key(mocker):
    mocker.patch("travel_workshop.tools.firecrawl.settings.firecrawl_api_key", "")
    assert fc.booking_com_url("Gedik Hotel", "Istanbul") == ""


# --- Image chain ------------------------------------------------------------
def test_image_chain_prefers_wikipedia(mocker):
    im._CACHE.clear()
    mocker.patch("travel_workshop.tools.images._wikipedia", return_value="https://wiki/img.jpg")
    assert im.place_image("Hagia Sophia") == "https://wiki/img.jpg"


def test_image_chain_falls_through_to_ai(mocker):
    im._CACHE.clear()
    for fn in ("_wikipedia", "_wikidata", "_commons", "_openverse"):
        mocker.patch(f"travel_workshop.tools.images.{fn}", return_value="")
    mocker.patch("travel_workshop.tools.images._ai_image", return_value="data:image/png;base64,AAA")
    assert im.place_image("Obscure Place", "Nowhere").startswith("data:image/png;base64,")


# --- Reconciliation guardrail ----------------------------------------------
def test_reconcile_flags_invented_price_and_url():
    check = reconcile("It costs $999 — book at https://evil.example/x",
                      allowed_values=["237", "https://www.google.com/travel/flights?q=x"])
    assert not check.valid
    assert any("price" in e for e in check.errors) and any("url" in e for e in check.errors)


def test_reconcile_passes_clean_prose():
    check = reconcile("A budget-friendly, culture-packed few days in the old town.",
                      allowed_values=["237"])
    assert check.valid and check.errors == []


# --- Budget from real numbers ----------------------------------------------
def test_build_budget_sums_real_numbers():
    from travel_workshop.orchestrator import _build_budget
    from travel_workshop.schemas import FlightOption, HotelOption, PlaceCard

    flights = [FlightOption(airline="Pegasus", flight_number="PC1", depart_airport="ALA",
                            arrive_airport="IST", depart_time="", arrive_time="", stops=0,
                            duration="", cabin="Economy", baggage="", price_usd=500.0,
                            booking_url="u")]
    hotels = [HotelOption(name="H", region="", region_description="", rating="4/5",
                          price_per_night_usd=80.0, nights=4, total_usd=320.0, summary="",
                          facilities=[], included_services=[], additional_services=[],
                          booking_url="u", image_url="")]
    places = [PlaceCard(name="P", category="c", description="d", why_recommended="w",
                        approx_cost_usd=10.0, area="", image_url="", map_url="", info_url="")]
    b = _build_budget(flights, hotels, places, travelers=2, live=True)
    assert b.flights_usd == 500.0 and b.lodging_usd == 320.0 and b.activities_usd == 20.0
    assert b.total_usd == 840.0 and b.per_person_usd == 420.0
    assert "ESTIMATED" not in b.notes


# --- Refine nudge: 'cheaper ... not in the center' must NOT force central --------
def test_refine_cheaper_not_center_sets_cheapest(mocker):
    import asyncio
    import travel_workshop.orchestrator as orch
    from travel_workshop.schemas import TravelPreferences

    cur = TravelPreferences(
        origin="Harbin", destination="Shanghai", origin_iata="HRB", destination_iata="SHA",
        dest_currency="CNY", start_date="2026-07-25", end_date="2026-07-30", travelers=2,
        budget_tier="comfort", budget_amount_usd=0, activity_types=["history_culture"],
        flight_priority="balanced", hotel_priority="central", place_priority="balanced",
        pace="balanced", dietary="", notes="", missing_information=[])
    orch._LAST_PLAN["t"] = {"prefs": cur}

    async def fake_gather(*a, **k):
        return cur.model_copy(deep=True)          # LLM leaves it at 'central'

    cap = {}

    async def fake_plan(prefs, session=None, session_id=None):
        cap["p"] = prefs
        return "IT"

    mocker.patch("travel_workshop.orchestrator.gather_preferences", fake_gather)
    mocker.patch("travel_workshop.orchestrator.plan_trip", fake_plan)
    asyncio.run(orch.refine_trip("choose cheaper hotel, they can be not in the center", session_id="t"))
    assert cap["p"].hotel_priority == "cheapest"   # deterministic net wins over the 'center' word
    assert cap["p"].flight_priority == "cheapest"


def test_refine_central_positive(mocker):
    import asyncio
    import travel_workshop.orchestrator as orch
    from travel_workshop.schemas import TravelPreferences

    cur = TravelPreferences(
        origin="Harbin", destination="Shanghai", origin_iata="HRB", destination_iata="SHA",
        dest_currency="CNY", start_date="2026-07-25", end_date="2026-07-30", travelers=2,
        budget_tier="mid", budget_amount_usd=0, activity_types=["history_culture"],
        flight_priority="balanced", hotel_priority="cheapest", place_priority="balanced",
        pace="balanced", dietary="", notes="", missing_information=[])
    orch._LAST_PLAN["t2"] = {"prefs": cur}

    async def fake_gather(*a, **k):
        return cur.model_copy(deep=True)

    cap = {}

    async def fake_plan(prefs, session=None, session_id=None):
        cap["p"] = prefs
        return "IT"

    mocker.patch("travel_workshop.orchestrator.gather_preferences", fake_gather)
    mocker.patch("travel_workshop.orchestrator.plan_trip", fake_plan)
    asyncio.run(orch.refine_trip("put us in a central hotel", session_id="t2"))
    assert cap["p"].hotel_priority == "central"
