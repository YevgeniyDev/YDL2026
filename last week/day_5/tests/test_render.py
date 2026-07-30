"""Rendering: multi-currency formatting, markdown safety, and the JSON view."""

from travel_workshop import render
from travel_workshop.render import fmt_prices, itinerary_view, render_markdown
from travel_workshop.schemas import (
    Budget,
    DayPlan,
    FlightOption,
    HotelOption,
    MoneyExplained,
    PlaceCard,
    TripItinerary,
)

RATES = {"TRY": 40.0, "KZT": 470.0}


def _itin() -> TripItinerary:
    return TripItinerary(
        origin="Almaty", destination="Istanbul", dest_currency="TRY", home_currency="KZT",
        start_date="2026-08-15", end_date="2026-08-19", nights=4, travelers=2,
        summary="A fun trip.", preferences_echo="history, food; central hotels",
        flights=[FlightOption(airline="Pegasus", depart_airport="ALA", arrive_airport="SAW",
            depart_time="2026-08-15T05:25:00", arrive_time="2026-08-15T09:35:00", stops=0,
            duration="4h10m", cabin="Economy", baggage="1x23kg", price_usd=250.0,
            booking_url="https://book/flight")],
        accommodation=[HotelOption(name="Gedik Hotel", region="Fatih",
            region_description="historic core, walkable", rating="9/10", price_per_night_usd=80.0,
            nights=4, total_usd=320.0, summary="Nice hotel.", facilities=["WiFi", "Pool"],
            included_services=["Breakfast"],
            additional_services=[MoneyExplained(label="Spa", amount_usd=40.0, covers="per visit")],
            booking_url="https://book/hotel", image_url="https://img/hotel.jpg")],
        planned_activities=[PlaceCard(name="Hagia Sophia", category="Historical",
            description="Famous former church and mosque.", why_recommended="history",
            approx_cost_usd=10.0, area="Fatih", image_url="https://img/hs.jpg",
            map_url="https://maps/hs", info_url="https://wiki/hs")],
        optional_places=[PlaceCard(name="Galata Tower", category="Historical",
            description="Panoramic views.", why_recommended="views", approx_cost_usd=0.0,
            area="Galata", image_url="", map_url="https://maps/gt", info_url="")],
        daily_plan=[DayPlan(day=1, date="2026-08-15", items=["Arrive", "Explore Sultanahmet"])],
        budget=Budget(lines=[MoneyExplained(label="Hotel (Gedik)", amount_usd=320.0,
            covers="80/night x 4 nights for 2 guests")],
            flights_usd=500.0, lodging_usd=320.0, activities_usd=50.0, total_usd=870.0,
            per_person_usd=435.0, notes="Estimates; exact prices via links."),
        weather_summary="Warm, ~30C.", safety_summary="High Risk.",
        country_facts="Turkey; capital Ankara.", visa_and_policy_notes="Check visa.",
        packing_suggestions=["Sunscreen", "Walking shoes"])


def test_fmt_prices_three_currencies():
    assert fmt_prices(100.0, "TRY", RATES) == "4,000 TRY / 100 USD / 47,000 KZT"


def test_render_markdown_has_links_no_bare_dollar(mocker):
    mocker.patch("travel_workshop.render._fx_rates", return_value=RATES)
    md = render_markdown(_itin())
    assert "https://book/flight" in md and "https://book/hotel" in md
    assert "TRY / 250 USD / " in md            # flight price rendered in 3 currencies
    assert "\\$" not in md and "$" not in md    # no raw dollar signs at all
    assert "Optional places" in md and "Day 1" in md


def test_itinerary_view_prices_and_free(mocker):
    mocker.patch("travel_workshop.render._fx_rates", return_value=RATES)
    v = itinerary_view(_itin())
    assert v["flights"][0]["price"] == "10,000 TRY / 250 USD / 117,500 KZT"
    assert v["accommodation"][0]["additional_services"][0]["price"].endswith("KZT")
    assert v["planned_activities"][0]["cost"].endswith("KZT")
    assert v["optional_places"][0]["cost"] == "Free"      # 0 cost -> Free
    assert v["budget"]["total"].startswith("34,800 TRY")  # 870 * 40
