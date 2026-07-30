"""One-shot CLI: turn a free-text request into a trip brief.

    poetry run python day_5/scripts/plan.py "4-day trip Almaty to Istanbul 2026-08-15..2026-08-19 for 2, mid budget, food and history"

Prints the markdown brief (and saves it under outputs/). If critical info is missing,
prints the follow-up questions instead of guessing.
"""

import argparse
import asyncio
import sys

from agents.exceptions import InputGuardrailTripwireTriggered

from travel_workshop import plan_from_request, render_markdown, settings


async def _run(request: str) -> int:
    try:
        prefs, itinerary = await plan_from_request(request)
    except InputGuardrailTripwireTriggered:
        print("Blocked: I can only help with planning travel and trips.", file=sys.stderr)
        return 1
    if itinerary is None:
        print("I need a bit more before planning. Please provide:")
        for m in prefs.missing_information:
            print(f"  - {m}")
        return 2
    brief = render_markdown(itinerary)
    settings.outputs_dir.mkdir(parents=True, exist_ok=True)
    slug = "".join(c if c.isalnum() else "_" for c in itinerary.destination.lower()).strip("_")
    path = settings.outputs_dir / f"trip_brief_{slug or 'trip'}.md"
    path.write_text(brief, encoding="utf-8")
    print(brief)
    print(f"\n[saved to {path}]", file=sys.stderr)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Plan a trip from a free-text request.")
    ap.add_argument("request", help="What you want, in plain English.")
    args = ap.parse_args()
    try:
        return asyncio.run(_run(args.request))
    except Exception as exc:  # noqa: BLE001
        print(f"Agent error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
