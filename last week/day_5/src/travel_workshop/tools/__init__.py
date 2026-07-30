"""Agent-facing tools for the travel workshop.

Convention (from day_2): each module defines a plain ``_snake_case`` function that returns
``"Error: ..."`` strings instead of raising, plus a ``name = function_tool(_name)`` wrapper.
This module re-exports the wrapped tools; tests import the underscore-prefixed plain fns.
"""

from travel_workshop.tools.country import country_danger, get_country_facts
from travel_workshop.tools.currency import convert_currency
from travel_workshop.tools.docs import retrieve_travel_docs
from travel_workshop.tools.links import booking_links
from travel_workshop.tools.places import place_info
from travel_workshop.tools.weather import get_forecast, get_weather
from travel_workshop.tools.web import web_images, web_search

__all__ = [
    "web_search",
    "web_images",
    "place_info",
    "booking_links",
    "get_weather",
    "get_forecast",
    "get_country_facts",
    "country_danger",
    "convert_currency",
    "retrieve_travel_docs",
]
