"""Shared pieces of the web API: the error shape, the same-origin check and the response headers."""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, model_validator

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


class ApiError(Exception):
    """Raise this anywhere under a request. api.py turns it into the error JSON."""

    def __init__(self, status: int, message: str, retry: bool = False, fields: dict | None = None):
        super().__init__(message)
        self.status, self.message, self.retry, self.fields = status, message, retry, fields


def storable(text: str) -> bool:
    """False for text Postgres cannot store: a NUL character, or half of a surrogate pair."""
    return "\x00" not in text and not any("\ud800" <= c <= "\udfff" for c in text)


def all_text(value):
    """Every string inside a parsed JSON body, however deeply it is nested."""
    stack = [value]  # a list instead of recursion, so a deeply nested body cannot hit Python's recursion limit
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)


class Body(BaseModel):
    """Base for every JSON request body: unknown keys and wrong types get the generic 400."""

    # strict=True stops pydantic turning "yes" or 1 into True.
    model_config = ConfigDict(extra="forbid", strict=True)

    @model_validator(mode="before")
    @classmethod
    def refuse_unstorable_text(cls, data):
        # SQLite stores a NUL and Postgres refuses it, so without this the tests pass and Neon answers 500.
        if not all(storable(text) for text in all_text(data)):
            raise ValueError("text the database cannot store")  # becomes the generic 400
        return data


def error(status: int, message: str, retry: bool = False, fields: dict | None = None) -> JSONResponse:
    """Every error has the same shape, so the site can show the message as text."""
    content = {"error": message, "retry": retry}
    if fields:
        content["fields"] = fields  # one message per form field, shown next to it
    return JSONResponse(status_code=status, content=content)


def same_origin(request: Request) -> None:
    """Refuse a write that another site's page sent. A dependency on every new router."""
    if request.method not in WRITE_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is None:  # curl and the tests. Browsers always send Origin on these methods.
        return
    # "null" and other junk have no host part, so they never match.
    try:
        sender = urlsplit(origin).netloc.lower()
    except ValueError:  # urlsplit refuses a few broken values, such as "http://["
        sender = ""
    # Behind Vercel the public host may arrive as x-forwarded-host, so either one counts.
    ours = {request.headers.get(name, "").strip().lower() for name in ("host", "x-forwarded-host")}
    if not sender or sender not in ours:
        raise ApiError(403, "This request came from another site.")


def set_headers(path: str, response) -> None:
    """The two headers every /api/ answer carries."""
    if not path.startswith("/api"):
        return
    response.headers["X-Content-Type-Options"] = "nosniff"
    # JSON answers hold personal data, so no cache keeps them. Photos set their own Cache-Control.
    if response.headers.get("content-type", "").startswith("application/json"):
        response.headers.setdefault("Cache-Control", "private, no-store")


async def add_headers(request: Request, call_next):
    """Middleware: run the request, then add the headers."""
    response = await call_next(request)
    set_headers(request.url.path, response)
    return response
