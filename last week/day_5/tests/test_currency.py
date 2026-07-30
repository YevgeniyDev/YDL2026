"""Currency tool — mock the HTTP layer in the module's namespace."""

import pytest

from travel_workshop.tools import currency
from travel_workshop.tools.currency import _convert_currency, _fx_rates, convert


@pytest.fixture(autouse=True)
def _clear_cache():
    currency._FX_CACHE.clear()
    yield
    currency._FX_CACHE.clear()


def test_convert_uses_live_rate(mocker):
    mocker.patch("travel_workshop.tools.currency.get_json",
                 return_value={"rates": {"KZT": 470.0, "TRY": 46.0}})
    assert convert(100.0, "KZT") == 47000.0
    assert _fx_rates("USD")["TRY"] == 46.0


def test_convert_currency_tool_string(mocker):
    mocker.patch("travel_workshop.tools.currency.get_json",
                 return_value={"rates": {"KZT": 470.0}})
    out = _convert_currency(10, "USD", "KZT")
    assert "USD" in out and "KZT" in out and "4,700" in out


def test_convert_missing_rate_returns_none(mocker):
    mocker.patch("travel_workshop.tools.currency.get_json", return_value={"rates": {}})
    assert convert(100.0, "KZT") is None
