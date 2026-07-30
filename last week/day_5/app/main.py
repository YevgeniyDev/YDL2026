"""FastAPI backend for the travel planner.

Routes
------
GET  /                 -> the single-page UI (intake form + chat + results)
POST /api/plan         -> {request, form} -> preferences (guardrail + missing check);
                          if complete, plan the trip and return the itinerary view
POST /api/refine       -> {instruction}   -> adjust the remembered itinerary (memory)
GET  /api/config       -> option lists for the form

Per-browser memory: a ``sid`` cookie maps to a persistent ``SQLiteSession`` so follow-up
"make it cheaper" style messages remember the current trip. Off-topic requests are blocked
by the travel-scope guardrail (returned as ``status="blocked"``).

Run:  uvicorn day_5.app.main:app --reload      (from the repo root)
"""

import logging
import uuid
from pathlib import Path

from agents import SQLiteSession
from agents.exceptions import InputGuardrailTripwireTriggered
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from travel_workshop import (
    gather_preferences,
    itinerary_view,
    plan_trip,
    refine_trip,
    render_markdown,
    settings,
)
from travel_workshop.schemas import (
    ACTIVITY_TYPES,
    BUDGET_TIERS,
    FLIGHT_PRIORITIES,
    HOTEL_PRIORITIES,
    PACES,
    PLACE_PRIORITIES,
)

APP_DIR = Path(__file__).resolve().parent
app = FastAPI(title="TripCouncil")
app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
logger = logging.getLogger("uvicorn.error")


def _session(request: Request, response: Response) -> tuple[str, SQLiteSession]:
    sid = request.cookies.get("sid")
    if not sid:
        sid = uuid.uuid4().hex
        response.set_cookie("sid", sid, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 7)
    return sid, SQLiteSession(sid, db_path=str(settings.sessions_db))


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {
        "activity_types": ACTIVITY_TYPES,
        "budget_tiers": BUDGET_TIERS,
        "flight_priorities": FLIGHT_PRIORITIES,
        "hotel_priorities": HOTEL_PRIORITIES,
        "place_priorities": PLACE_PRIORITIES,
        "paces": PACES,
    })


@app.get("/api/config")
async def config():
    return {
        "activity_types": ACTIVITY_TYPES, "budget_tiers": BUDGET_TIERS,
        "flight_priorities": FLIGHT_PRIORITIES, "hotel_priorities": HOTEL_PRIORITIES,
        "place_priorities": PLACE_PRIORITIES, "paces": PACES,
    }


@app.post("/api/plan")
async def api_plan(request: Request):
    body = await request.json()
    user_request = (body.get("request") or "").strip()
    form = body.get("form") or {}
    response = JSONResponse({})
    sid, session = _session(request, response)

    try:
        prefs = await gather_preferences(user_request, form_prefs=form, session=None)
    except InputGuardrailTripwireTriggered:
        return _json(response, {"status": "blocked",
                                "message": "I can only help with planning travel and trips."})
    except Exception:
        logger.exception("gather_preferences failed")
        return _json(response, {"status": "error",
                                "message": "Couldn't reach the AI service just now. Please try again."})

    if prefs.missing_information:
        return _json(response, {
            "status": "need_more",
            "missing": prefs.missing_information,
            "questions": [f"Could you tell me your {m}?" for m in prefs.missing_information],
            "preferences": prefs.model_dump(),
        })

    try:
        itinerary = await plan_trip(prefs, session=session, session_id=sid)
    except Exception:
        logger.exception("plan_trip failed")
        return _json(response, {"status": "error",
                                "message": "The planner hit a temporary error while building your "
                                           "trip. Please try again."})
    _save_brief(itinerary)
    return _json(response, {"status": "ok", "view": itinerary_view(itinerary),
                            "preferences": prefs.model_dump()})


@app.post("/api/refine")
async def api_refine(request: Request):
    body = await request.json()
    instruction = (body.get("instruction") or "").strip()
    response = JSONResponse({})
    sid, session = _session(request, response)
    if not instruction:
        return _json(response, {"status": "error", "message": "Empty instruction."})
    try:
        itinerary = await refine_trip(instruction, session_id=sid, session=session)
    except InputGuardrailTripwireTriggered:
        return _json(response, {"status": "blocked",
                                "message": "I can only help with planning travel and trips."})
    except Exception:
        logger.exception("refine_trip failed")
        return _json(response, {"status": "error",
                                "message": "Could not refine right now — please try again."})
    if itinerary is None:
        return _json(response, {"status": "need_more",
                                "message": "Tell me the trip first (destination, dates, travellers)."})
    _save_brief(itinerary)
    return _json(response, {"status": "ok", "view": itinerary_view(itinerary)})


def _json(carrier: Response, payload: dict) -> JSONResponse:
    """Return JSON while preserving any Set-Cookie header from ``carrier``."""
    resp = JSONResponse(payload)
    if "set-cookie" in carrier.headers:
        resp.headers["set-cookie"] = carrier.headers["set-cookie"]
    return resp


def _save_brief(itinerary) -> None:
    try:
        settings.outputs_dir.mkdir(parents=True, exist_ok=True)
        slug = "".join(c if c.isalnum() else "_" for c in itinerary.destination.lower()).strip("_")
        (settings.outputs_dir / f"trip_brief_{slug or 'trip'}.md").write_text(
            render_markdown(itinerary), encoding="utf-8")
    except OSError:
        pass
