"""Interactive CLI: plan once, then refine with memory.

    poetry run python day_5/scripts/chat.py --session my_trip

First message plans the trip (asking follow-ups if needed); subsequent messages refine it
("make it cheaper", "more nature"). Memory persists via a SQLiteSession.
"""

import argparse
import asyncio
import sys

from agents import SQLiteSession
from agents.exceptions import InputGuardrailTripwireTriggered

from travel_workshop import (
    gather_preferences,
    plan_trip,
    refine_trip,
    render_markdown,
    settings,
)


async def _loop(session_id: str) -> None:
    session = SQLiteSession(session_id, db_path=str(settings.sessions_db))
    prefs = None
    planned = False
    print("Describe your trip (or 'quit'):")
    while True:
        try:
            msg = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if msg.lower() in {"quit", "exit"}:
            return
        if not msg:
            continue
        try:
            if not planned:
                prefs = await gather_preferences(msg, session=None)
                if prefs.missing_information:
                    print("Agent: I need a bit more — " +
                          ", ".join(prefs.missing_information) + ". Add it and resend.")
                    continue
                itinerary = await plan_trip(prefs, session=session)
                planned = True
            else:
                itinerary = await refine_trip(msg, session=session, prefs=prefs)
            print("\n" + render_markdown(itinerary) + "\n")
        except InputGuardrailTripwireTriggered:
            print("Agent: I can only help with planning travel and trips.")


def main() -> int:
    ap = argparse.ArgumentParser(description="Interactive trip planner with memory.")
    ap.add_argument("--session", default="cli_trip", help="Session id for memory.")
    args = ap.parse_args()
    try:
        asyncio.run(_loop(args.session))
    except Exception as exc:  # noqa: BLE001
        print(f"Agent error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
