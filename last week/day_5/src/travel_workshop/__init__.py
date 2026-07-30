"""travel_workshop — Day 5 capstone (v2).

A preference-aware, multi-agent travel planner on the OpenAI Agents SDK. Free data only
(keyless deep-links, Wikipedia, Open-Meteo, open.er-api.com FX, and Tavily). Public API:

    from travel_workshop import (
        settings, gather_preferences, plan_trip, refine_trip, plan_from_request,
        render_markdown, itinerary_view, TravelPreferences, TripItinerary,
    )
"""

from travel_workshop.agents import (
    build_activities_agent,
    build_estimator_agent,
    build_logistics_agent,
    build_narrative_synthesizer,
    build_preference_agent,
    travel_scope,
)
from travel_workshop.config import settings
from travel_workshop.orchestrator import (
    gather_preferences,
    plan_from_request,
    plan_trip,
    preferences_brief,
    refine_trip,
)
from travel_workshop.render import itinerary_view, render_markdown
from travel_workshop.schemas import TravelPreferences, TripItinerary

__all__ = [
    "settings",
    "gather_preferences",
    "plan_trip",
    "refine_trip",
    "plan_from_request",
    "preferences_brief",
    "render_markdown",
    "itinerary_view",
    "TravelPreferences",
    "TripItinerary",
    "build_preference_agent",
    "build_logistics_agent",
    "build_activities_agent",
    "build_narrative_synthesizer",
    "build_estimator_agent",
    "travel_scope",
]
