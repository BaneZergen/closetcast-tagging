"""Vercel entry point. The API itself is in src/closetcast/api.py."""
import os
import sys
from pathlib import Path

# Works whether or not the package has been installed.
sys.path.insert(0, str(Path(__file__).parent / "src"))

from closetcast.api import app  # noqa: E402,F401

# On a laptop this server also serves the front end. On Vercel, public/ is served by its CDN.
# The mount comes after every API route, so it only answers paths the API does not have.
public = Path(__file__).parent / "public"
if not os.environ.get("VERCEL") and public.exists():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=public, html=True))
