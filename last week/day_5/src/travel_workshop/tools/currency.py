"""Currency conversion via the keyless open.er-api.com (includes KZT + TRY, unlike
Frankfurter/ECB). Drives the destination / USD / KZT display used everywhere.
"""

import httpx
from agents import function_tool

from travel_workshop.tools._http import get_json

ER_API = "https://open.er-api.com/v6/latest/{base}"
_FX_CACHE: dict[str, dict] = {}


def _fx_rates(base: str = "USD") -> dict:
    """Live rates keyed by currency code (cached per base). Empty dict on failure."""
    base = base.upper()
    if base in _FX_CACHE:
        return _FX_CACHE[base]
    try:
        rates = get_json(ER_API.format(base=base)).get("rates") or {}
    except httpx.HTTPError:
        rates = {}
    if rates:
        _FX_CACHE[base] = rates
    return rates


def convert(amount_usd: float, target: str) -> float | None:
    """Convert a USD amount to ``target`` currency, or None if the rate is unavailable."""
    rate = _fx_rates("USD").get(target.upper())
    return round(amount_usd * rate, 2) if rate else None


def _convert_currency(amount: float, from_currency: str, to_currency: str) -> str:
    """Convert an amount between two currencies (supports KZT, TRY, and 170+ others).

    Args:
        amount: the amount to convert.
        from_currency: ISO code, e.g. "USD".
        to_currency: ISO code, e.g. "KZT".
    """
    rates = _fx_rates(from_currency.upper())
    if not rates:
        return f"Error: could not fetch rates for base {from_currency.upper()}."
    rate = rates.get(to_currency.upper())
    if rate is None:
        return f"Error: no rate for {to_currency.upper()}."
    return f"{amount:,.2f} {from_currency.upper()} = {amount * rate:,.2f} {to_currency.upper()}"


convert_currency = function_tool(_convert_currency)
