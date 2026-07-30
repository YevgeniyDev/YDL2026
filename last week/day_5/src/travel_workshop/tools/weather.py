"""Weather + geocoding via the keyless Open-Meteo API (ported from the baseline)."""

import httpx
from agents import function_tool

from travel_workshop.tools._http import get_json

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def _geocode(city: str):
    """Return (lat, lon, name, country_code) for a city, or None."""
    data = get_json(GEOCODE_URL, params={"name": city, "count": 1, "language": "en"})
    results = data.get("results") or []
    if not results:
        return None
    g = results[0]
    return g["latitude"], g["longitude"], g.get("name", city), g.get("country_code", "")


def _get_weather(city: str) -> str:
    """Current weather and a 7-day outlook for a city (Open-Meteo, keyless).

    Args:
        city: city name, e.g. "Istanbul".
    """
    try:
        loc = _geocode(city)
        if not loc:
            return f"Error: could not geocode {city!r}."
        lat, lon, name, cc = loc
        data = get_json(FORECAST_URL, params={
            "latitude": lat, "longitude": lon, "current": "temperature_2m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 7, "timezone": "auto"})
        cur = (data.get("current") or {}).get("temperature_2m")
        daily = data.get("daily") or {}
        lines = [f"Weather for {name} ({cc}): currently {cur} C.", "7-day outlook (max/min C, precip%):"]
        for i, day in enumerate(daily.get("time", [])):
            lines.append(f"  {day}: {daily['temperature_2m_max'][i]}/"
                         f"{daily['temperature_2m_min'][i]} C, "
                         f"{daily['precipitation_probability_max'][i]}%")
        return "\n".join(lines)
    except httpx.HTTPError as exc:
        return f"Error: weather lookup failed for {city} ({exc})."


def _get_forecast(city: str, date: str) -> str:
    """Daily forecast for a specific date (only within Open-Meteo's ~16-day horizon).

    Args:
        city: city name.
        date: target date YYYY-MM-DD.
    """
    try:
        loc = _geocode(city)
        if not loc:
            return f"Error: could not geocode {city!r}."
        lat, lon, name, cc = loc
        data = get_json(FORECAST_URL, params={
            "latitude": lat, "longitude": lon,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "start_date": date, "end_date": date, "timezone": "auto"})
        daily = data.get("daily") or {}
        if not daily.get("time"):
            return (f"Forecast for {name} on {date} unavailable (beyond the ~16-day horizon). "
                    f"Use seasonal norms instead.")
        return (f"{name} ({cc}) on {date}: max {daily['temperature_2m_max'][0]} C, "
                f"min {daily['temperature_2m_min'][0]} C, "
                f"precip {daily['precipitation_probability_max'][0]}%.")
    except httpx.HTTPError as exc:
        return f"Error: forecast lookup failed for {city} ({exc})."


get_weather = function_tool(_get_weather)
get_forecast = function_tool(_get_forecast)
