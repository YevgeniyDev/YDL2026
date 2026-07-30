"""trip.com deep-link builder + flights-sky (RapidAPI) parsing."""

from travel_workshop.tools import tripcom as tc
from travel_workshop.tools.links import trip_com_flights_url


def test_trip_com_deeplink_roundtrip():
    u = trip_com_flights_url("ALA", "IST", "2026-08-15", "2026-08-19", adults=2)
    assert u.startswith("https://us.trip.com/flights/showfarefirst?")
    assert "dcity=ala" in u and "acity=ist" in u
    assert "ddate=2026-08-15" in u and "rdate=2026-08-19" in u
    assert "triptype=rt" in u and "quantity=2" in u


def test_trip_com_deeplink_oneway():
    u = trip_com_flights_url("ALA", "IST", "2026-08-15")
    assert "triptype=ow" in u and "rdate=" not in u


def test_tripcom_fetch_empty_without_key(mocker):
    mocker.patch("travel_workshop.tools.tripcom.settings.rapidapi_key", "")
    assert tc.fetch_flights("ALA", "IST", "2026-08-15") == []


_ITINS = {"data": {"itineraries": {"results": [{
    "price": {"raw": 305, "formatted": "$305"},
    "legs": [{
        "origin": {"displayCode": "ALA"}, "destination": {"displayCode": "IST"},
        "departure": "2026-08-15T05:25:00", "arrival": "2026-08-15T09:35:00",
        "stopCount": 0, "durationInMinutes": 250,
        "carriers": {"marketing": [{"name": "Air Astana"}]},
        "segments": [{"flightNumber": "KC 913"}],
    }],
}]}}}


def test_tripcom_parses_and_sets_tripcom_booking(mocker):
    mocker.patch("travel_workshop.tools.tripcom.settings.rapidapi_key", "k")
    mocker.patch("travel_workshop.tools.tripcom._place_id", side_effect=["P1", "P2"])
    mocker.patch("travel_workshop.tools.tripcom._get", return_value=_ITINS)
    out = tc.fetch_flights("ALA", "IST", "2026-08-15", "2026-08-19", priority="cheapest")
    assert len(out) == 1
    f = out[0]
    assert f.airline == "Air Astana" and f.flight_number == "KC 913"
    assert f.depart_time == "2026-08-15T05:25:00" and f.price_usd == 305.0 and f.stops == 0
    assert "us.trip.com/flights/showfarefirst" in f.booking_url


# --- Firecrawl trip.com fare scrape (real prices) ---------------------------
def test_tripcom_scrape_parses_firecrawl_json(mocker):
    from travel_workshop.tools import tripcom_scrape as ts
    mocker.patch("travel_workshop.tools.tripcom_scrape.settings.firecrawl_api_key", "fc")
    resp = mocker.Mock()
    resp.status_code = 200
    resp.json.return_value = {"data": {"json": {"flights": [
        {"airline": "China Eastern Airlines", "depart_time": "7:00 AM", "arrive_time": "10:10 AM",
         "stops": 0, "duration": "3h 10m", "price_usd": 233,
         "depart_airport": "HRB", "arrive_airport": "PVG"},
        {"airline": "China Southern Airlines", "depart_time": "7:25 AM", "arrive_time": "10:40 AM",
         "stops": 0, "price_usd": 230, "depart_airport": "HRB", "arrive_airport": "PVG"},
    ]}}}
    mocker.patch("travel_workshop.tools.tripcom_scrape.httpx.post", return_value=resp)
    out = ts.fetch_flights("HRB", "SHA", "2026-07-25", "2026-07-30", adults=2, priority="cheapest")
    assert len(out) == 2
    assert out[0].price_usd == 230.0            # cheapest first
    assert out[0].airline == "China Southern Airlines"
    assert "us.trip.com/flights/showfarefirst" in out[0].booking_url


def test_tripcom_scrape_empty_without_key(mocker):
    from travel_workshop.tools import tripcom_scrape as ts
    mocker.patch("travel_workshop.tools.tripcom_scrape.settings.firecrawl_api_key", "")
    assert ts.fetch_flights("HRB", "SHA", "2026-07-25") == []
