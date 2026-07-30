"""Pydantic schemas — the structured contract between agents, the app and the renderer.

Design note (learned from the baseline): OpenAI structured outputs run in strict mode, so
every field is required and we avoid ``X | None`` / defaults inside models used as an
agent ``output_type``. Agents fill sentinels (``""`` / ``0``) when a value is unknown.
"""

from typing import Literal

from pydantic import BaseModel, Field

# Preference vocabularies (kept as module constants so the web form and the agent agree).
ACTIVITY_TYPES = [
    "history_culture",
    "adventure_adrenaline",
    "nature_outdoors",
    "food_nightlife",
    "shopping",
    "relaxation_wellness",
    "family",
]
BUDGET_TIERS = ["shoestring", "budget", "mid", "comfort", "luxury"]
FLIGHT_PRIORITIES = ["cheapest", "balanced", "fastest"]
HOTEL_PRIORITIES = ["cheapest", "central", "by_region", "best_rated"]
PLACE_PRIORITIES = ["max_places", "near_hotel", "nature_only", "cost_efficient", "balanced"]
PACES = ["relaxed", "balanced", "packed"]

ActivityType = Literal[
    "history_culture", "adventure_adrenaline", "nature_outdoors",
    "food_nightlife", "shopping", "relaxation_wellness", "family",
]


class TravelPreferences(BaseModel):
    """Normalised traveller preferences. ``missing_information`` drives clarifying
    follow-ups (day_1 ``RequestAnalysis`` pattern)."""

    origin: str = Field(description="Departure city or airport. Empty string if unknown.")
    destination: str = Field(description="Destination city. Empty string if unknown.")
    origin_iata: str = Field(description="Origin airport/city IATA code (e.g. 'ALA'); '' if unknown.")
    destination_iata: str = Field(description="Destination airport/city IATA code (e.g. 'IST'); '' if unknown.")
    dest_currency: str = Field(description="Destination country's ISO 4217 code (e.g. 'TRY'); '' if unknown.")
    start_date: str = Field(description="Trip start YYYY-MM-DD, or empty if unknown.")
    end_date: str = Field(description="Trip end YYYY-MM-DD, or empty if unknown.")
    travelers: int = Field(description="Number of travellers; 0 if unknown.")
    budget_tier: Literal["shoestring", "budget", "mid", "comfort", "luxury", "unknown"]
    budget_amount_usd: float = Field(description="Total trip budget in USD, or 0 if unknown.")
    activity_types: list[ActivityType] = Field(description="Interests the traveller cares about.")
    flight_priority: Literal["cheapest", "balanced", "fastest"]
    hotel_priority: Literal["cheapest", "central", "by_region", "best_rated"]
    place_priority: Literal["max_places", "near_hotel", "nature_only", "cost_efficient", "balanced"]
    pace: Literal["relaxed", "balanced", "packed"]
    dietary: str = Field(description="Dietary needs, or empty string.")
    notes: str = Field(description="Any other free-text preferences, or empty string.")
    missing_information: list[str] = Field(
        description="Critical fields still missing (e.g. 'dates', 'budget', 'interests'). "
        "Empty when enough is known to plan.")


class MoneyExplained(BaseModel):
    """A cost line that explains itself. Rendered as ``<local> / USD / KZT`` + the ``covers`` text."""

    label: str = Field(description="What this line is, e.g. 'Hotel (Gedik Hotel)'.")
    amount_usd: float = Field(description="Amount in USD.")
    covers: str = Field(description="What the price includes/excludes, e.g. "
                        "'80/night x 4 nights for 2 guests; breakfast included, city tax excluded'.")


class FlightOption(BaseModel):
    airline: str
    flight_number: str = Field(default="", description="e.g. 'PC 405', or '' if unknown.")
    depart_airport: str = Field(description="IATA code, e.g. 'ALA'.")
    arrive_airport: str
    depart_time: str = Field(description="ISO 8601 e.g. '2026-08-15T05:25:00', or a plain date.")
    arrive_time: str
    stops: int
    duration: str = Field(description="e.g. '4h 10m', or '' if unknown.")
    cabin: str = Field(description="e.g. 'Economy'.")
    baggage: str = Field(description="Baggage note, e.g. '1 x 23kg checked', or '' if unknown.")
    price_usd: float = Field(description="Estimated total price in USD for all travellers.")
    booking_url: str = Field(description="Clickable deep-link to book/compare this route.")


class HotelOption(BaseModel):
    name: str
    region: str = Field(description="Neighbourhood/area name.")
    region_description: str = Field(description="Why this area, e.g. "
                                   "'Sultanahmet - historic core, walkable to major sights, can be touristy'.")
    rating: str = Field(description="e.g. '9.0/10' or '4 stars'.")
    price_per_night_usd: float
    nights: int
    total_usd: float
    summary: str = Field(description="1-2 sentences about the property/accommodation.")
    facilities: list[str] = Field(description="e.g. ['Free WiFi', 'Pool', 'Gym'].")
    included_services: list[str] = Field(description="e.g. ['Breakfast', 'Airport shuttle'].")
    additional_services: list[MoneyExplained] = Field(description="Paid add-ons with prices.")
    booking_url: str = Field(description="Clickable deep-link to book this hotel/city.")
    image_url: str = Field(description="Photo URL, or '' if none.")


class PlaceCard(BaseModel):
    name: str
    category: str = Field(description="e.g. 'Historical Site', 'Nature', 'Food', 'Adventure'.")
    description: str = Field(description="What it is, what it's famous for, and what you can do there.")
    why_recommended: str = Field(description="Why it fits the traveller's preferences.")
    approx_cost_usd: float = Field(description="Approx entry/activity cost in USD; 0 if free.")
    area: str = Field(description="Neighbourhood/area, or '' if unknown.")
    image_url: str = Field(description="Photo URL, or '' if none.")
    map_url: str = Field(description="Google Maps link.")
    info_url: str = Field(description="Wikipedia/info link, or '' if none.")


class DayPlan(BaseModel):
    day: int
    date: str = Field(description="ISO 8601 date.")
    items: list[str] = Field(description="Ordered plan items for the day.")


class Budget(BaseModel):
    lines: list[MoneyExplained] = Field(description="Itemised, self-explaining cost lines.")
    flights_usd: float
    lodging_usd: float
    activities_usd: float
    total_usd: float
    per_person_usd: float
    notes: str = Field(description="Assumptions, e.g. 'prices are estimates; exact fares via the links'.")


class TripItinerary(BaseModel):
    origin: str
    destination: str
    dest_currency: str = Field(description="Destination ISO 4217 code, e.g. 'TRY'.")
    home_currency: str = Field(description="Traveller home currency, e.g. 'KZT'.")
    start_date: str
    end_date: str
    nights: int
    travelers: int
    summary: str
    preferences_echo: str = Field(description="One line restating the preferences honoured.")
    flights: list[FlightOption] = Field(description="3-5 options.")
    accommodation: list[HotelOption] = Field(description="3-5 options.")
    planned_activities: list[PlaceCard]
    optional_places: list[PlaceCard] = Field(description="3-5 swap-in alternatives.")
    daily_plan: list[DayPlan]
    budget: Budget
    weather_summary: str
    safety_summary: str
    country_facts: str
    visa_and_policy_notes: str
    packing_suggestions: list[str]


class TravelScopeCheck(BaseModel):
    is_travel_request: bool
    reasoning: str = Field(description="One sentence explaining the classification.")


class PlaceStub(BaseModel):
    """Lightweight place the ActivitiesExpert proposes; Python enriches it into a PlaceCard."""
    name: str
    category: str = Field(description="e.g. 'Historical Site', 'Nature', 'Food', 'Adventure'.")
    why_recommended: str = Field(description="Why it fits the traveller's preferences.")
    approx_cost_usd: float = Field(description="Approx entry/activity cost in USD; 0 if free.")
    area: str = Field(description="Neighbourhood/area, or '' if unknown.")


class ActivityPlan(BaseModel):
    """ActivitiesExpert output — place NAMES only; no prices/links invented as prose."""
    planned: list[PlaceStub]
    optional: list[PlaceStub] = Field(description="3-5 swap-in alternatives.")


class HotelAreaNote(BaseModel):
    """Prose region description for a real hotel (no prices/links)."""
    hotel_name: str
    region: str = Field(description="Neighbourhood/area name, e.g. 'Sultanahmet'.")
    region_description: str = Field(description="What the area is good for, e.g. "
                                    "'historic core, walkable to sights, can be touristy'.")


class TripPlanNarrative(BaseModel):
    """Synthesizer output — PROSE ONLY. Excludes flights/accommodation/budget numbers,
    which Python injects from real API data so the model cannot fabricate them."""
    summary: str
    preferences_echo: str = Field(description="One line naming the priorities honoured.")
    daily_plan: list[DayPlan]
    packing_suggestions: list[str]
    hotel_area_notes: list[HotelAreaNote] = Field(
        description="One entry per provided hotel: its region + what the area is good for.")
    # Logistics facts (grounded in the LogisticsExpert findings passed in as context):
    weather_summary: str
    safety_summary: str
    country_facts: str
    visa_and_policy_notes: str
    notes: str = Field(default="", description="Any extra prose notes; no prices or URLs.")


class EstimatedOptions(BaseModel):
    """Fallback estimator output when no live API key is set (web-search sourced)."""
    flights: list[FlightOption]
    accommodation: list[HotelOption]


class ReconciliationCheck(BaseModel):
    """Groundedness result (modeled on rag_workshop.validate_citations)."""
    valid: bool
    errors: list[str] = []


class JudgeResult(BaseModel):
    """LLM-as-judge accuracy verdict (day-4 evaluation pattern)."""
    grounded: bool = Field(description="True if all prices/times/links match the source data.")
    score: int = Field(description="1-5 overall accuracy/quality score.")
    explanation: str
