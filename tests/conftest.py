"""Fixtures for the account, closet and trip tests. None is automatic: a test asks for what it needs.

Nothing here touches the network, the Claude API or a real database. Do not import numpy or pandas.
"""
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

MAYA = {"first_name": "Maya", "last_name": "Lee", "username": "mayapacks",
        "email": "maya@example.com", "password": "correct horse 9"}
BEN = {"first_name": "Ben", "last_name": "Ortiz", "username": "ben_o",
       "email": "ben@example.com", "password": "another pass 7"}

GOOD_LABELS = {
    "category": "rain jacket", "description": "yellow rain shell", "warmth": "light",
    "waterproof": "yes", "formality": "casual", "confidence": "high", "evidence": "taped seams",
}


class FakeTagger:
    """Stands in for the Claude client. `text` is its answer, `calls` counts requests."""

    def __init__(self):
        self.text = json.dumps(GOOD_LABELS)
        self.error = None  # set to an exception to make the next calls fail
        self.calls = 0
        self.messages = self

    def create(self, **kwargs):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.text)],
            usage=SimpleNamespace(input_tokens=1500, output_tokens=120),
        )


@pytest.fixture
def maya():
    """Maya's sign-up body. Her email and password sign her in again."""
    return dict(MAYA)


@pytest.fixture
def tagger():
    return FakeTagger()


@pytest.fixture
def site(tmp_path, monkeypatch, tagger):
    """The whole app on an empty temporary SQLite file, with the tagger and the weather faked."""
    from fastapi.testclient import TestClient

    import weather
    from closetcast import api, auth

    monkeypatch.setenv("CLOSETCAST_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(auth, "SCRYPT_N", 16)  # the real cost takes 0.14 s per password
    monkeypatch.setattr(api, "get_client", lambda: tagger)

    def no_network(url, params):
        raise AssertionError("network call in a test")

    monkeypatch.setattr(weather, "fetch", no_network)
    return TestClient(api.app)


@pytest.fixture
def signed_in(site, maya):
    """`site` after signing up Maya. The client keeps her session cookie."""
    assert site.post("/api/auth/signup", json=maya).status_code == 201
    return site


@pytest.fixture
def other_user(site):
    """A second browser on the same site, signed in as Ben."""
    from fastapi.testclient import TestClient

    client = TestClient(site.app)
    assert client.post("/api/auth/signup", json=BEN).status_code == 201
    return client


@pytest.fixture
def jpeg_bytes():
    """A small solid-colour JPEG, wider than the 600 px display size."""
    out = io.BytesIO()
    Image.new("RGB", (800, 600), "navy").save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
def set_tagger(tagger):
    """set_tagger(text) changes what the fake tagger answers."""
    def change(text):
        tagger.text = text
    return change


@pytest.fixture
def set_now(monkeypatch):
    """set_now(dt) fixes db.now(). dt must carry a time zone (UTC)."""
    from closetcast import db

    return lambda dt: monkeypatch.setattr(db, "now", lambda: dt)


@pytest.fixture
def set_today(monkeypatch):
    """set_today(date) fixes db.today_in() for every time zone."""
    from closetcast import db

    return lambda day: monkeypatch.setattr(db, "today_in", lambda timezone_name: day)


@pytest.fixture
def set_weather(monkeypatch):
    """set_weather(days, source) fakes Vy's two weather functions. source is "forecast" or "typical"."""
    import weather

    def change(days, source="forecast"):
        # An empty forecast makes the caller fall back to typical weather, as the real one does.
        monkeypatch.setattr(weather, "get_forecast",
                            lambda lat, lon, start, end: days if source == "forecast" else [])
        monkeypatch.setattr(weather, "get_typical",
                            lambda lat, lon, start, end, today, years=weather.TYPICAL_YEARS: days)
    return change
