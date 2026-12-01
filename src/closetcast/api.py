"""Web API for the ClosetCast site.

    POST /api/tag    body = one photo file                    -> one wardrobe record
    POST /api/pack   {"city", "start", "end", "items"}        -> {"weather", "packing", "attribution"}
    GET  /api/health                                          -> which model and prompt are live

The API keeps nothing between requests: no photos, no labels, no accounts.
Run locally from the repo root:  uvicorn app:app --reload
"""
from __future__ import annotations

import io
import os
from datetime import date

import anthropic
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from . import prompt, tag_claude
from .trip import plan_trip
from .wardrobe import to_item

MAX_PHOTO_BYTES = 4_000_000  # Vercel rejects request bodies over 4.5 MB

app = FastAPI(title="ClosetCast API")

# The front end is on another site, so the browser needs permission to call this one.
# Set CLOSETCAST_ALLOWED_ORIGINS to the front end's address to stop other sites calling it.
origins = [o.strip() for o in os.environ.get("CLOSETCAST_ALLOWED_ORIGINS", "*").split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])

_client = None


def get_client():
    """One Claude client, reused across requests."""
    global _client
    if _client is None:
        _client = tag_claude.make_client()
    return _client


def error(status: int, message: str, retry: bool = False) -> JSONResponse:
    """Every error has the same shape, so the site can show the message as text."""
    return JSONResponse(status_code=status, content={"error": message, "retry": retry})


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    return error(400, "The request is missing a field or has the wrong shape.")


@app.get("/")
def home():
    return {"name": "ClosetCast API", "docs": "/docs"}


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "model": os.environ.get("CLOSETCAST_CLAUDE_MODEL", tag_claude.SMALL_MODEL),
        "prompt_version": prompt.PROMPT_VERSION,
    }


@app.post("/api/tag")
async def tag(request: Request, item_id: int = 1, name: str = "photo"):
    """Tag one photo. The body is the photo file itself, not a form."""
    body = await request.body()
    if not body:
        return error(400, "No photo was sent.")
    if len(body) > MAX_PHOTO_BYTES:
        return error(413, "That photo is too large. Shrink it to 1568 pixels on the long side and try again.")
    if os.environ.get("VERCEL") and not os.environ.get("ANTHROPIC_API_KEY"):
        return error(503, "The tagger has no API key yet.")
    try:
        # The Claude call takes about 2 seconds, so run it off the main loop.
        result = await run_in_threadpool(tag_claude.tag_photo, io.BytesIO(body), client=get_client())
    except anthropic.AnthropicError:
        return error(503, "Couldn't tag the photo right now. Please try again.", retry=True)
    except Exception as exc:  # the file is not a photo we can read
        result = {"valid": False, "errors": [f"{type(exc).__name__}: {exc}"]}
    return to_item(item_id, name, result)


class PackRequest(BaseModel):
    city: str
    start: str
    end: str
    items: list[dict]


@app.post("/api/pack")
def pack(req: PackRequest):
    """Confirmed wardrobe records plus a city and dates in, weather and packing list out."""
    from weather import WeatherUnavailable

    try:
        start, end = date.fromisoformat(req.start), date.fromisoformat(req.end)
    except ValueError:
        return error(400, "Dates must look like 2026-12-05.")
    try:
        result = plan_trip(req.items, req.city, start, end)
    except WeatherUnavailable as exc:
        return error(503, str(exc), retry=True)
    except ValueError as exc:  # city not found, dates in the past, end before start
        return error(400, str(exc))
    return {**result, "attribution": "Weather data by Open-Meteo"}
