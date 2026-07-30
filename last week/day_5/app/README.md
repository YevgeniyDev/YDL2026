# TripCouncil — web app (Day 5 capstone v2)

A FastAPI + HTML/JS travel planner powered by the `travel_workshop` package
(`day_5/src/travel_workshop`). It gathers preferences (form + follow-up questions), runs a
multi-agent OpenAI-Agents-SDK pipeline, and returns flights, stays, activities and a
budget — with clickable booking/map links, photos, and every price in the destination
currency + USD + KZT.

## What it uses
- **Agents SDK** multi-agent orchestration: a preference agent (with a blocking travel
  guardrail), four concurrent specialists (flights / stays / activities / logistics), and a
  tool-less synthesizer that returns a structured `TripItinerary`.
- **Free data only:** keyless deep-links (Google Flights, Skyscanner, Booking.com, Airbnb,
  Google Maps), Tavily (images + links), Wikipedia (descriptions + photos), Open-Meteo
  (weather), countriesnow/Warnely (facts + safety), open.er-api.com (FX incl. KZT), and a
  small RAG over `travel_workshop/rag_docs/*.md` (visa/baggage/refund).
- **Memory:** a per-browser `sid` cookie → persistent `SQLiteSession`, so "make it cheaper"
  style follow-ups remember the current trip.

## Run locally
From the **repo root** (`D:\practical_ai_engineering`), with the env installed and `.env`
containing `OPENAI_API_KEY` and `TAVILY_API_KEY`:

```bash
# Poetry
poetry run uvicorn day_5.app.main:app --reload --port 8000
# or conda
conda run -n practical-ai-engineering uvicorn day_5.app.main:app --reload --port 8000
```

Open http://127.0.0.1:8000 , fill the form, and plan. No `RAPIDAPI_KEY` needed.

## Deploy (free-ish tiers)
The app is a standard ASGI app (`day_5.app.main:app`).

- **Render / Fly / Railway:** start command `uvicorn day_5.app.main:app --host 0.0.0.0 --port $PORT`;
  set env secrets `OPENAI_API_KEY`, `TAVILY_API_KEY` (optionally `OPENAI_MODEL`,
  `OPENAI_TRACING_API_KEY`). Install deps from the repo (`pip install -e .`).
- **Docker:** a minimal image:

```dockerfile
FROM python:3.13-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -e .
ENV PORT=8000
CMD ["sh", "-c", "uvicorn day_5.app.main:app --host 0.0.0.0 --port ${PORT}"]
```

Notes: SQLite session files and the Chroma index are written under `day_5/`; on ephemeral
hosts they reset on redeploy (fine for a demo). Never commit `.env` — set secrets in the
host's dashboard. Prices are estimates; exact fares/rates are behind the booking links.
