"""Vercel entry point. The API itself is in src/closetcast/api.py."""
import sys
from pathlib import Path

# Works whether or not the package has been installed.
sys.path.insert(0, str(Path(__file__).parent / "src"))

from closetcast.api import app  # noqa: E402,F401
