"""Country facts (countriesnow.space) + travel-safety risk tier (Warnely).

Ported from the baseline notebook. countriesnow.space also returns the ISO-2 code that
the Warnely safety tool needs, so ``get_country_facts`` hands it off explicitly.
"""

import httpx
from agents import function_tool

from travel_workshop.tools._http import get_json

COUNTRIESNOW = "https://countriesnow.space/api/v0.1/countries"
WARNELY = "https://www.warnely.com/api/v1/countries/{iso2}"


def _get_country_facts(country: str) -> str:
    """Key facts about a country: capital, ISO-2 code, and currency (for budgeting).

    The ISO-2 code returned here is what the safety-risk tool expects.

    Args:
        country: country name, e.g. "Turkey".
    """
    try:
        cap = get_json(f"{COUNTRIESNOW}/capital/q", params={"country": country})
        cur = get_json(f"{COUNTRIESNOW}/currency/q", params={"country": country})
    except httpx.HTTPError as exc:
        return f"Error: country facts lookup failed for {country} ({exc})."
    if cap.get("error") or not cap.get("data"):
        return f"Error: no country facts found for {country!r}."
    d = cap["data"]
    currency = (cur.get("data") or {}).get("currency", "?")
    iso2 = d.get("iso2", "?")
    return (f"{d.get('name', country)} (ISO {iso2}): capital {d.get('capital', '?')}; "
            f"currency {currency}. Use ISO code {iso2} for the safety-risk tool.")


def _country_danger(country: str) -> str:
    """Get a country's travel-safety risk tier.

    Args:
        country: ISO 3166-1 alpha-2 country code (e.g. "TR" for Turkey).
    """
    try:
        data = get_json(WARNELY.format(iso2=country))
    except httpx.HTTPError as exc:
        return f"Error: could not reach Warnely ({exc})."
    country_data = data.get("country")
    if not country_data:
        return f"Error: no danger level identified for {country}."
    risk = country_data.get("risk_tier")
    if risk is None:
        return f"Error: no danger level identified for {country}."
    return f"The danger level for {country} is {risk}."


get_country_facts = function_tool(_get_country_facts)
country_danger = function_tool(_country_danger)
