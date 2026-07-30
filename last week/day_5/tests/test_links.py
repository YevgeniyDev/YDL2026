"""Deep-link builders are pure string functions — assert current formats."""

from travel_workshop.tools.links import (
    airbnb_url,
    booking_url,
    google_flights_url,
    maps_search_url,
    skyscanner_url,
)


def test_google_flights_url():
    u = google_flights_url("ALA", "IST", "2026-08-15", "2026-08-19")
    assert u.startswith("https://www.google.com/travel/flights?q=")
    assert "ALA" in u and "IST" in u and "2026-08-15" in u and "returning" in u


def test_skyscanner_url_dates_yymmdd():
    u = skyscanner_url("ALA", "IST", "2026-08-15", "2026-08-19", adults=2)
    assert "/ala/ist/260815/260819/" in u and "adults=2" in u


def test_booking_url_params():
    u = booking_url("Istanbul", "2026-08-15", "2026-08-19", adults=2)
    assert u.startswith("https://www.booking.com/searchresults.html?")
    assert "ss=Istanbul" in u and "checkin=2026-08-15" in u and "group_adults=2" in u


def test_airbnb_url():
    u = airbnb_url("Istanbul", "2026-08-15", "2026-08-19", adults=2)
    assert "/s/Istanbul/homes" in u and "checkin=2026-08-15" in u


def test_maps_search_url():
    assert maps_search_url("Hagia Sophia").startswith("https://www.google.com/maps/search/?api=1&query=")
