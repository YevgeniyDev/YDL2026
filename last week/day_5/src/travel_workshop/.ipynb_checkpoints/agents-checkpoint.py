"""Agent factories + guardrails.

v3 split (accuracy): flights/hotels are fetched by Python from real APIs, not the LLM.
The LLM agents here only do reasoning/prose:
  - preference agent (normalises the request, emits IATA codes) — carries the travel-scope
    input guardrail so off-topic requests are blocked early;
  - logistics agent (weather/safety/country/visa via tools);
  - activities agent (proposes place NAMES as structured stubs);
  - narrative synthesizer (prose only; `output_type=TripPlanNarrative`, NO tools) with an
    output guardrail that rejects any invented price/URL (day-4 groundedness pattern);
  - estimator agent (fallback when no live API key: web-search-sourced option estimates).
"""

from dataclasses import dataclass, field

from agents import (
    Agent,
    GuardrailFunctionOutput,
    RunContextWrapper,
    Runner,
    TResponseInputItem,
    input_guardrail,
    output_guardrail,
)

from travel_workshop.config import settings
from travel_workshop.prompts import (
    ACTIVITIES_INSTRUCTIONS,
    ESTIMATOR_INSTRUCTIONS,
    LOGISTICS_INSTRUCTIONS,
    NARRATIVE_INSTRUCTIONS,
    PREFERENCE_AGENT_INSTRUCTIONS,
    SCOPE_GUARDRAIL_INSTRUCTIONS,
)
from travel_workshop.schemas import (
    ActivityPlan,
    EstimatedOptions,
    TravelPreferences,
    TravelScopeCheck,
    TripPlanNarrative,
)
from travel_workshop.tools import (
    convert_currency,
    country_danger,
    get_country_facts,
    get_forecast,
    get_weather,
    retrieve_travel_docs,
    web_search,
)
from travel_workshop.validation import reconcile


@dataclass
class PlanContext:
    """Run context carrying the REAL values so the output guardrail can check grounding."""
    allowed_values: list[str] = field(default_factory=list)


# --- Guardrails -------------------------------------------------------------
_scope_agent: Agent | None = None


def _get_scope_agent() -> Agent:
    global _scope_agent
    if _scope_agent is None:
        _scope_agent = Agent(name="Travel Scope Classifier", model=settings.openai_model,
                             instructions=SCOPE_GUARDRAIL_INSTRUCTIONS, output_type=TravelScopeCheck)
    return _scope_agent


@input_guardrail(name="travel_scope", run_in_parallel=False)
async def travel_scope(ctx: RunContextWrapper[object], agent: Agent,
                       input_data: str | list[TResponseInputItem]) -> GuardrailFunctionOutput:
    """Reject non-travel requests before any specialist runs."""
    result = await Runner.run(_get_scope_agent(), input_data, context=ctx.context)
    check = result.final_output
    return GuardrailFunctionOutput(output_info=check,
                                   tripwire_triggered=not check.is_travel_request)


@output_guardrail(name="grounding")
async def grounding_guardrail(ctx: RunContextWrapper[object], agent: Agent,
                              output: TripPlanNarrative) -> GuardrailFunctionOutput:
    """Trip if the narrative prose contains a price/URL not present in the real data."""
    allowed = list(getattr(ctx.context, "allowed_values", []) or [])
    text_parts = [output.summary, output.notes, output.preferences_echo,
                  output.weather_summary, output.safety_summary, output.country_facts,
                  output.visa_and_policy_notes]
    text_parts += [n.region_description for n in output.hotel_area_notes]
    text_parts += [item for d in output.daily_plan for item in d.items]
    check = reconcile(" ".join(text_parts), allowed)
    return GuardrailFunctionOutput(output_info=check, tripwire_triggered=not check.valid)


# --- Factories --------------------------------------------------------------
def build_preference_agent(model: str | None = None) -> Agent:
    return Agent(
        name="Preference Agent",
        model=model or settings.openai_model,
        instructions=PREFERENCE_AGENT_INSTRUCTIONS,
        output_type=TravelPreferences,
        input_guardrails=[travel_scope],
    )


def build_logistics_agent(model: str | None = None) -> Agent:
    return Agent(
        name="LogisticsExpert",
        model=model or settings.openai_model,
        instructions=LOGISTICS_INSTRUCTIONS,
        tools=[get_weather, get_forecast, get_country_facts, country_danger,
               convert_currency, retrieve_travel_docs, web_search],
    )


def build_activities_agent(model: str | None = None) -> Agent:
    # Tool-less: a structured output_type + tools loops on gpt-4o-mini. The model knows
    # iconic places; Python enriches each with real images/descriptions afterwards.
    return Agent(
        name="ActivitiesExpert",
        model=model or settings.openai_model,
        instructions=ACTIVITIES_INSTRUCTIONS,
        output_type=ActivityPlan,
    )


def build_narrative_synthesizer(model: str | None = None, enforce: bool = True) -> Agent:
    """Tool-less prose synthesizer. When ``enforce``, an output guardrail rejects invented
    prices/URLs (retry path builds it with ``enforce=False``)."""
    return Agent(
        name="NarrativeSynthesizer",
        model=model or settings.openai_model,
        instructions=NARRATIVE_INSTRUCTIONS,
        output_type=TripPlanNarrative,
        output_guardrails=[grounding_guardrail] if enforce else [],
    )


def build_estimator_agent(model: str | None = None) -> Agent:
    """Fallback (no live API key): flight/hotel estimates from the model's knowledge.
    Tool-less so the large structured output finalizes in one turn (no loop)."""
    return Agent(
        name="OptionEstimator",
        model=model or settings.openai_model,
        instructions=ESTIMATOR_INSTRUCTIONS,
        output_type=EstimatedOptions,
    )
