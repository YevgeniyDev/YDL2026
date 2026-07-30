"""Country + safety tools — mock the HTTP helpers in the module namespace."""

from travel_workshop.tools.country import _country_danger, _get_country_facts


def test_country_facts_ok(mocker):
    mocker.patch("travel_workshop.tools.country.get_json", side_effect=[
        {"error": False, "data": {"name": "Turkey", "capital": "Ankara", "iso2": "TR"}},
        {"error": False, "data": {"currency": "TRY"}},
    ])
    out = _get_country_facts("Turkey")
    assert "Ankara" in out and "TR" in out and "TRY" in out


def test_country_facts_missing(mocker):
    mocker.patch("travel_workshop.tools.country.get_json",
                 side_effect=[{"error": True, "data": None}, {"error": True, "data": None}])
    assert _get_country_facts("Nowhereland").startswith("Error")


def test_country_danger_ok(mocker):
    mocker.patch("travel_workshop.tools.country.get_json",
                 return_value={"country": {"risk_tier": "High Risk"}})
    assert "High Risk" in _country_danger("TR")


def test_country_danger_missing(mocker):
    mocker.patch("travel_workshop.tools.country.get_json", return_value={"country": None})
    assert _country_danger("ZZ").startswith("Error")
