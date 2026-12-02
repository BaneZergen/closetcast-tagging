"""Web API for the ClosetCast site.

    POST /api/tag    body = one photo file                    -> one wardrobe record
    POST /api/pack   {"city", "start", "end", "items"}        -> {"weather", "packing", "attribution"}
    GET  /api/health                                          -> which model and prompt are live
    GET  /api                                                 -> the API's name and where its docs are

The endpoints above keep nothing between requests. Accounts (accounts.py), the closet (pieces.py),
city search (places.py) and saved trips (trips.py) are separate routers. Accounts, pieces, their
photos and trips are stored in the database that db.py opens.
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
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import accounts, pieces, places, prompt, tag_claude, trips, web
from .trip import plan_trip
from .wardrobe import to_item
from .web import ApiError, error

MAX_PHOTO_BYTES = 4_000_000  # Vercel rejects request bodies over 4.5 MB
BAD_SHAPE = "The request is missing a field or has the wrong shape."

app = FastAPI(title="ClosetCast API")

# The front end is on another site, so the browser needs permission to call this one.
# Set CLOSETCAST_ALLOWED_ORIGINS to the front end's address to stop other sites calling it.
origins = [o.strip() for o in os.environ.get("CLOSETCAST_ALLOWED_ORIGINS", "*").split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])
app.middleware("http")(web.add_headers)

# New routers go here, next to this one.
app.include_router(accounts.router)
app.include_router(pieces.router)
app.include_router(places.router)
app.include_router(trips.router)

_client = None


def get_client():
    """One Claude client, reused across requests."""
    global _client
    if _client is None:
        _client = tag_claude.make_client()
    return _client


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    return error(400, BAD_SHAPE)


@app.exception_handler(ApiError)
async def api_error(request: Request, exc: ApiError):
    return error(exc.status, exc.message, exc.retry, exc.fields)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """An unknown path (404) or a wrong method (405) gets the same error shape as everything else."""
    if exc.status_code == 400:  # FastAPI could not read the body at all (bytes that are not UTF-8)
        return error(400, BAD_SHAPE)
    message = "We couldn't find that." if exc.status_code == 404 else "That request isn't supported."
    return error(exc.status_code, message)


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    response = error(500, "Something went wrong. Please try again.", retry=True)
    web.set_headers(request.url.path, response)  # this answer skips the middleware
    return response


# The front end's home page is at /, so the API's own landing answer lives here.
@app.get("/api")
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
