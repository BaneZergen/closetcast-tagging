"""Vercel entry point. The API itself is in src/closetcast/api.py."""
import sys
from pathlib import Path

# Works whether or not the package has been installed.
sys.path.insert(0, str(Path(__file__).parent / "src"))

from closetcast.api import app  # noqa: E402,F401

# This server also serves the front end. On Vercel the CDN normally answers public/ first,
# so there this mount is only a fallback.
# The mount comes after every API route, so it only answers paths the API does not have.
public = Path(__file__).parent / "public"
if public.exists():
    from fastapi.staticfiles import StaticFiles

    class FreshStaticFiles(StaticFiles):
        """Browsers check for a newer copy on every load (a cheap 304 when nothing changed),
        so an edited page, style sheet or script shows up on a normal refresh."""

        def file_response(self, *args, **kwargs):
            response = super().file_response(*args, **kwargs)
            response.headers["Cache-Control"] = "no-cache"
            return response

    app.mount("/", FreshStaticFiles(directory=public, html=True))
