"""Trips: planning one, the weather re-check, the packing list and every edit to it.

Runs on a temporary SQLite file. The tagger and the weather service are faked, and packing.py is
the real one. The cities, dates, temperatures and sentences come from the trip mock-ups
(artboards C4, I1 to I8, I11 and I17).
"""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

import packing
import weather
from closetcast import db, pieces, tripplan, trips, wording
from test_accounts import GENERIC, OTHER_SITE, browser, rows
from test_closet import NOT_FOUND, edit, labels

SEATTLE = {"name": "Seattle", "admin1": "Washington", "latitude": 47.60621, "longitude": -122.33207,
           "timezone": "America/Los_Angeles"}
SAN_DIEGO = {"name": "San Diego", "admin1": "California", "latitude": 32.71571, "longitude": -117.16472,
             "timezone": "America/Los_Angeles"}
CHICAGO = {"name": "Chicago", "admin1": "Illinois", "latitude": 41.85003, "longitude": -87.65005,
           "timezone": "America/Chicago"}
PORTLAND = {"name": "Portland", "admin1": "Maine", "latitude": 43.65737, "longitude": -70.2589,
            "timezone": "America/New_York"}

# The closet on artboard I1, in upload order: (name, type, warmth, waterproof)
CLOSET = [
    ("Black rain shell", "rain jacket", "light", "yes"),
    ("White oxford shirt", "shirt", "light", "no"),
    ("Grey merino sweater", "sweater", "medium", "no"),
    ("Striped t-shirt", "t-shirt", "light", "no"),
    ("Dark jeans", "jeans", "medium", "no"),
    ("Navy chinos", "chinos", "light", "no"),
    ("Chelsea rain boots", "rain boots", "medium", "yes"),
    ("White sneakers", "sneakers", "light", "no"),
]
# How packing.py orders that closet for Seattle, once the list is grouped.
SEATTLE_LIST = ["Black rain shell", "White oxford shirt", "Striped t-shirt", "Grey merino sweater",
                "Dark jeans", "Navy chinos", "Chelsea rain boots", "White sneakers"]


def at(day, hour=20, minute=0) -> datetime:
    """A time in December 2026, in UTC. 20:00 UTC is midday in Seattle, so the date is the same across the US."""
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def forecast(first: date, *days) -> list[dict]:
    """Days in the shape weather.get_forecast returns, from (high, low, inches of rain)."""
    return [{"date": (first + timedelta(days=n)).isoformat(), "high_f": high, "low_f": low, "rain_in": rain}
            for n, (high, low, rain) in enumerate(days)]


def typical(first: date, *days) -> list[dict]:
    """Days in the shape weather.get_typical returns, from (high, low, rainy years, cold years) out of 5."""
    return [{"date": (first + timedelta(days=n)).isoformat(), "high_f": high, "low_f": low, "rain_in": 0.12,
             "rainy_years": rainy, "cold_years": cold, "years_checked": 5}
            for n, (high, low, rainy, cold) in enumerate(days)]


SEATTLE_DAYS = forecast(date(2026, 12, 9), (49, 42, 0.0), (47, 43, 0.42), (48, 41, 0.10))       # I1
SAN_DIEGO_DAYS = forecast(date(2026, 12, 12), (67, 53, 0.0), (66, 52, 0.0), (68, 54, 0.0))      # I7
CHICAGO_DAYS = forecast(date(2026, 12, 15), (31, 22, 0.0), (28, 19, 0.0), (33, 24, 0.0))        # I4
PORTLAND_DAYS = typical(date(2027, 1, 21), (33, 19, 1, 4), (33, 19, 3, 4), (33, 19, 0, 5), (33, 19, 1, 3))  # I6
SEATTLE_DRY = forecast(date(2026, 12, 9), (52, 44, 0.0), (51, 45, 0.0), (50, 43, 0.0))  # the rain is gone
SEATTLE_COLD = forecast(date(2026, 12, 9), (35, 28, 0.0), (34, 27, 0.0), (36, 30, 0.0))

RAIN_REASON = "Rain expected Thu Dec 10, Fri Dec 11"   # packing.py's own text for the Seattle trip
EMPTY_TRIP = {"weather_status": "unavailable", "source": None, "summary": "", "lowest_low_f": None,
              "days": [], "alerts": [], "skipped": [], "basics_message": None, "forecast_change": None,
              "items": [], "counts": {"pieces": 0, "packed": 0}, "attribution": "Weather data by Open-Meteo"}


# ---- fixtures ----

class Clock:
    """The test's clock. It starts at midday in Seattle on Dec 5, 2026, the mock-ups' "today".

    Keep it inside December 2026: Maya's session lasts 30 days.
    """

    def __init__(self, set_now):
        self.set_now = set_now
        self.to(at(5))

    def to(self, when: datetime) -> None:
        self.now = when
        self.set_now(when)

    def forward(self, **amount) -> None:
        self.to(self.now + timedelta(**amount))


@pytest.fixture
def clock(set_now):
    return Clock(set_now)


class Sky:
    """The fake weather service. sky(days) sets what it answers, sky.down() makes it fail,
    and sky.calls lists every request made. Until sky(...) is called it is down."""

    def __init__(self, monkeypatch, set_weather):
        self.monkeypatch, self.set_weather, self.calls = monkeypatch, set_weather, []
        self.down()

    def __call__(self, days, source="forecast") -> None:
        self.set_weather(days, source)
        for name in ("get_forecast", "get_typical"):
            self._count(name, getattr(weather, name))

    def down(self, error=None) -> None:
        def fail(*args, **kwargs):
            raise error or weather.WeatherUnavailable("down")
        for name in ("get_forecast", "get_typical"):
            self._count(name, fail)

    def _count(self, name, answer) -> None:
        def counted(*args, **kwargs):
            self.calls.append(name)
            return answer(*args, **kwargs)
        self.monkeypatch.setattr(weather, name, counted)


@pytest.fixture
def sky(monkeypatch, set_weather):
    return Sky(monkeypatch, set_weather)


@pytest.fixture
def own(clock, signed_in, jpeg_bytes, tagger):
    """own("Dark jeans", "jeans") uploads one piece, saves it to the closet and returns its id.

    own(..., client=other_user) uploads as someone else, text="..." sets the tagger's whole answer,
    save=False leaves the piece a draft.
    """
    def make(name="", category="other", warmth="medium", waterproof="no", client=signed_in, text=None, save=True):
        clock.forward(seconds=1)  # times are whole seconds, so each piece is a second later and the order is fixed
        tagger.text = text if text is not None else labels(category=category, description=name,
                                                           warmth=warmth, waterproof=waterproof)
        made = client.post("/api/pieces", content=jpeg_bytes)
        assert made.status_code == 201, made.text
        assert made.json()["piece"]["name"] == name
        if save:
            assert client.post("/api/pieces/save").status_code == 200
        return made.json()["piece"]["id"]
    return make


@pytest.fixture
def mine(own) -> dict:
    """Maya's closet from artboard I1, as {name: piece id}."""
    return {name: own(name, *tags) for name, *tags in CLOSET}


@pytest.fixture
def seattle(signed_in, mine, sky) -> dict:
    """Maya's Seattle trip from artboard I1, with its weather loaded."""
    sky(SEATTLE_DAYS)
    return refresh(signed_in, plan(signed_in))


# ---- helpers ----

def plan(client, place=SEATTLE, start="2026-12-09", end="2026-12-11") -> dict:
    made = client.post("/api/trips", json={"place": place, "start": start, "end": end})
    assert made.status_code == 201, made.text
    return made.json()["trip"]


def refused(client, place=SEATTLE, start="2026-12-09", end="2026-12-11", **more):
    """(status, body) of a POST /api/trips that should not make a trip."""
    response = client.post("/api/trips", json={"place": place, "start": start, "end": end, **more})
    return response.status_code, response.json()


def refresh(client, trip) -> dict:
    response = client.post(f"/api/trips/{trip['id']}/refresh")
    assert response.status_code == 200, response.text
    return response.json()["trip"]


def opened(client, trip) -> dict:
    response = client.get(f"/api/trips/{trip['id']}")
    assert response.status_code == 200, response.text
    return response.json()["trip"]


def change(client, trip, piece_id, **body) -> dict:
    """Tick, remove or undo one row, and return the trip that comes back."""
    response = client.patch(f"/api/trips/{trip['id']}/items/{piece_id}", json=body)
    assert response.status_code == 200, response.text
    return response.json()["trip"]


def add_to(client, trip, *piece_ids) -> dict:
    response = client.post(f"/api/trips/{trip['id']}/items", json={"piece_ids": list(piece_ids)})
    assert response.status_code == 200, response.text
    return response.json()["trip"]


def answer(client, trip, action) -> dict:
    """Click "Keep them" ("keep") or "Remove them" ("remove") on the I19 banner."""
    response = client.post(f"/api/trips/{trip['id']}/forecast-change", json={"action": action})
    assert response.status_code == 200, response.text
    return response.json()["trip"]


def names(trip) -> list[str]:
    return [item["name"] for item in trip["items"]]


def item(trip, name) -> dict:
    return next(item for item in trip["items"] if item["name"] == name)


def cards(client) -> list[dict]:
    response = client.get("/api/trips")
    assert response.status_code == 200, response.text
    return response.json()["trips"]


def item_rows(trip=None) -> list[dict]:
    found = rows("SELECT * FROM trip_items ORDER BY trip_id, position, piece_id")
    return [row for row in found if trip is None or row["trip_id"] == trip["id"]]


def stored(trip, piece_id) -> dict:
    return next(row for row in item_rows(trip) if row["piece_id"] == piece_id)


def a_piece(n, kind, warmth="medium", waterproof="no") -> dict:
    """A saved piece as tripplan.pack reads it, with no database."""
    return {"id": f"{n:016x}", "name": kind, "type": kind, "warmth": warmth, "waterproof": waterproof}


def trip_days(days) -> list[date]:
    return [date.fromisoformat(day["date"]) for day in days]


# ---- planning a trip ----

def test_create_saves_the_trip_without_a_weather_call(signed_in, mine, sky, clock):
    # A suggestion from GET /api/places is sent back as it came, extra keys and all.
    suggestion = {**SEATTLE, "label": "Seattle, Washington, US", "today": "2026-12-05",
                  "forecast_until": "2026-12-20"}
    made = signed_in.post("/api/trips", json={"place": suggestion, "start": "2026-12-09", "end": "2026-12-11"})
    assert made.status_code == 201 and made.headers["cache-control"] == "private, no-store"
    trip = made.json()["trip"]
    assert pieces.is_id(trip["id"])
    assert trip == {"id": trip["id"], "place_label": "Seattle, Washington", "city_name": "Seattle",
                    "start": "2026-12-09", "end": "2026-12-11", "days_away": 4, **EMPTY_TRIP}
    assert sky.calls == []  # the page calls refresh next; creating never waits on the weather service

    saved = rows("SELECT * FROM trips")
    assert len(saved) == 1
    assert {key: saved[0][key] for key in ("city_name", "admin1", "latitude", "longitude", "timezone")} == \
        {"city_name": "Seattle", "admin1": "Washington", "latitude": 47.60621, "longitude": -122.33207,
         "timezone": "America/Los_Angeles"}
    assert (saved[0]["start_date"], saved[0]["end_date"]) == ("2026-12-09", "2026-12-11")
    assert (saved[0]["weather_json"], saved[0]["weather_fetched_at"]) == (None, None)
    assert saved[0]["created_at"] == db.iso(clock.now)
    assert item_rows() == []

    # Opening it and listing it make no weather call either.
    assert opened(signed_in, trip) == trip
    assert cards(signed_in) == [{"id": trip["id"], "place_label": "Seattle, Washington", "start": "2026-12-09",
                                 "end": "2026-12-11", "days_away": 4, "kind": "unknown",
                                 "card_line": "Weather not loaded yet", "headline": "Seattle is 4 days away."}]
    assert sky.calls == []

    # A place with no state, and spaces around its name.
    city = plan(signed_in, {"name": "  Singapore ", "latitude": 1.28967, "longitude": 103.85007,
                            "timezone": "Asia/Singapore"})
    assert (city["place_label"], city["city_name"]) == ("Singapore", "Singapore")


def test_refresh_packs_from_the_saved_closet_with_piece_ids_and_photo_links(signed_in, mine, own, sky):
    draft = own("Red rain coat", "rain jacket", "heavy", "yes", save=False)  # still on the review grid
    trip = plan(signed_in)
    sky(SEATTLE_DAYS)
    response = signed_in.post(f"/api/trips/{trip['id']}/refresh")
    assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
    got = response.json()["trip"]

    assert sky.calls == ["get_forecast"]
    assert {key: got[key] for key in ("id", "place_label", "city_name", "start", "end", "days_away")} == \
        {key: trip[key] for key in ("id", "place_label", "city_name", "start", "end", "days_away")}
    assert (got["weather_status"], got["source"]) == ("ready", "forecast")
    assert (got["summary"], got["lowest_low_f"]) == ("Rain on Thursday and Friday.", 41)
    assert got["days"] == [
        {"date": "2026-12-09", "label": "Wed Dec 9", "status": "Cool, dry", "kind": "cool",
         "high_f": 49, "low_f": 42, "rain_in": 0.0, "rain_note": None},
        {"date": "2026-12-10", "label": "Thu Dec 10", "status": "Rain", "kind": "rain",
         "high_f": 47, "low_f": 43, "rain_in": 0.42, "rain_note": None},
        {"date": "2026-12-11", "label": "Fri Dec 11", "status": "Rain", "kind": "rain",
         "high_f": 48, "low_f": 41, "rain_in": 0.1, "rain_note": None}]
    assert (got["alerts"], got["skipped"], got["basics_message"], got["forecast_change"]) == ([], [], None, None)
    assert got["counts"] == {"pieces": 8, "packed": 0} and got["attribution"] == "Weather data by Open-Meteo"

    # Every row is a saved piece, known by its id, with the link to its photo.
    assert names(got) == SEATTLE_LIST
    assert [row["piece_id"] for row in got["items"]] == [mine[name] for name in SEATTLE_LIST]
    assert draft not in [row["piece_id"] for row in got["items"]]
    for row in got["items"]:
        assert row["photo_url"] == f"/api/pieces/{row['piece_id']}/photo"
        assert signed_in.get(row["photo_url"]).headers["content-type"] == "image/jpeg"
    shell = mine["Black rain shell"]
    assert item(got, "Black rain shell") == {
        "piece_id": shell, "name": "Black rain shell", "type": "rain jacket", "group": "outerwear",
        "photo_url": f"/api/pieces/{shell}/photo", "warmth": "light", "waterproof": "yes", "needs_check": False,
        "packed": False, "added_by_you": False, "stale": False,
        "reason": "Rain expected Thu Dec 10, Fri Dec 11", "reason_short": "Rain on Thu and Fri",
        "why": "Rain expected Thu Dec 10, Fri Dec 11.",
        "remove_warning": "Rain is expected Thu Dec 10 and Fri Dec 11. Without it, you won't have a waterproof"
                          " jacket on this trip."}
    jeans = item(got, "Dark jeans")
    assert (jeans["reason"], jeans["reason_short"], jeans["why"], jeans["remove_warning"]) == \
        ("Bottoms for the trip", "", "Bottoms to rewear across the trip.", None)
    boots = item(got, "Chelsea rain boots")
    assert (boots["reason"], boots["reason_short"], boots["why"]) == \
        ("Waterproof shoes for rainy days", "For the rainy days", "Waterproof shoes for rainy days.")
    assert boots["remove_warning"] == \
        "Rain is expected Thu Dec 10 and Fri Dec 11. Without them, your shoes may get wet."
    top, shoes = item(got, "Striped t-shirt"), item(got, "White sneakers")
    assert (top["reason"], top["why"]) == ("One per day", "One top for each day of the trip.")
    assert (shoes["reason"], shoes["why"]) == ("Everyday shoes", "Comfortable shoes for every day.")

    # The token that carries a piece through packing.py never reaches the browser.
    assert "piece:" not in response.text
    # What was stored: the weather as it came, and one row per packed piece.
    saved = rows("SELECT weather_json, weather_fetched_at FROM trips")[0]
    assert json.loads(saved["weather_json"]) == {"source": "forecast", "days": SEATTLE_DAYS}
    assert [(row["source"], row["removed"], row["packed"], row["stale"]) for row in item_rows()] == [("auto", 0, 0, 0)] * 8
    assert [row["position"] for row in item_rows()] == [1, 2, 3, 4, 5, 6, 7, 8]


def test_two_pieces_with_the_same_name_stay_distinct(signed_in, own, sky):
    first, second = own("White oxford shirt", "shirt", "light"), own("White oxford shirt", "shirt", "light")
    own("Dark jeans", "jeans")
    sky(SEATTLE_DAYS)
    trip = refresh(signed_in, plan(signed_in))
    assert names(trip) == ["White oxford shirt", "White oxford shirt", "Dark jeans"]
    assert [row["piece_id"] for row in trip["items"]] == [first, second, trip["items"][2]["piece_id"]]
    assert trip["items"][0]["photo_url"] != trip["items"][1]["photo_url"]

    # A tick or a removal lands on the one that was meant.
    trip = change(signed_in, trip, second, packed=True)
    assert [(row["piece_id"], row["packed"]) for row in trip["items"][:2]] == [(first, False), (second, True)]
    trip = change(signed_in, trip, first, removed=True)
    assert [(row["piece_id"], row["packed"]) for row in trip["items"]][:1] == [(second, True)]
    assert names(trip) == ["White oxford shirt", "Dark jeans"]


def test_create_needs_a_closet_and_sensible_dates(signed_in, own, sky, clock):
    no_closet = {"error": "Add a few pieces first so we can pack from your closet.", "retry": False}
    assert refused(signed_in) == (400, no_closet)
    own("Dark jeans", "jeans", save=False)  # a draft is not in the closet yet
    assert refused(signed_in) == (400, no_closet)
    assert signed_in.post("/api/pieces/save").status_code == 200

    def message(text):
        return 400, {"error": text, "retry": False}

    for start, end in (("12/09/2026", "2026-12-11"), ("2026-12-09", "Dec 11"), ("20261209", "20261211"),
                       ("2026-12-9", "2026-12-11"), ("2026-13-01", "2026-13-02"), ("", "")):
        assert refused(signed_in, start=start, end=end) == message("Dates must look like 2026-12-05."), start
    assert refused(signed_in, start="2026-12-11", end="2026-12-09") == message("The end date is before the start date.")
    assert refused(signed_in, start="2026-12-04", end="2026-12-06") == message("Those dates are in the past.")
    assert refused(signed_in, start="2026-12-09", end="2027-01-08") == message("Trips can be up to 30 days long.")
    assert refused(signed_in, start="2027-12-06", end="2027-12-07") == message("Pick dates within the next year.")

    # "Today" is today in the city. At 03:00 UTC on Dec 6 it is still Dec 5 in Seattle and already Dec 6 in Tokyo.
    clock.to(at(6, hour=3))
    tokyo = {"name": "Tokyo", "latitude": 35.6895, "longitude": 139.69171, "timezone": "Asia/Tokyo"}
    assert refused(signed_in, tokyo, start="2026-12-05", end="2026-12-07") == message("Those dates are in the past.")
    assert plan(signed_in, SEATTLE, "2026-12-05", "2026-12-07")["days_away"] == 0
    assert plan(signed_in, tokyo, "2026-12-06", "2026-12-06")["days_away"] == 0  # a one-day trip, today
    # The longest and the furthest trips that are allowed.
    assert plan(signed_in, SEATTLE, "2026-12-09", "2027-01-07")["end"] == "2027-01-07"
    assert plan(signed_in, SEATTLE, "2027-12-05", "2027-12-06")["days_away"] == 365

    # A place that breaks a rule, or a body of the wrong shape, gets the generic 400.
    bad_places = [
        {**SEATTLE, "name": ""}, {**SEATTLE, "name": "   "}, {**SEATTLE, "name": "S" * 101},
        {**SEATTLE, "admin1": "W" * 101}, {**SEATTLE, "latitude": 90.5}, {**SEATTLE, "latitude": -91},
        {**SEATTLE, "longitude": 180.5}, {**SEATTLE, "longitude": -181}, {**SEATTLE, "latitude": "47.6"},
        {**SEATTLE, "longitude": True}, {**SEATTLE, "timezone": "Mars/Olympus_Mons"}, {**SEATTLE, "timezone": ""},
        {**SEATTLE, "timezone": "../../etc/passwd"}, {**SEATTLE, "name": "Sea\x00ttle"}, {**SEATTLE, "name": None},
        {k: v for k, v in SEATTLE.items() if k != "timezone"}, {k: v for k, v in SEATTLE.items() if k != "latitude"},
        "Seattle", None, [],
    ]
    for place in bad_places:
        assert refused(signed_in, place) == (400, GENERIC), place
    assert refused(signed_in, city="Seattle") == (400, GENERIC)       # an unknown key next to place
    assert refused(signed_in, start=20261209) == (400, GENERIC)       # a number where a date goes
    for text in ('{"place": {"name": "S", "latitude": NaN, "longitude": 1, "timezone": "UTC"}, "start": "2026-12-09",'
                 ' "end": "2026-12-11"}', '{"start": "2026-12-09", "end": "2026-12-11"}', "Seattle next week"):
        response = signed_in.post("/api/trips", content=text, headers={"content-type": "application/json"})
        assert (response.status_code, response.json()) == (400, GENERIC), text
    # The longest names a trip stores are fine.
    assert plan(signed_in, {**SEATTLE, "name": "S" * 100, "admin1": "W" * 100})["city_name"] == "S" * 100

    assert len(rows("SELECT id FROM trips")) == 5  # only the five that were allowed
    assert sky.calls == []


# ---- the weather re-check ----

def test_refresh_when_weather_is_down_returns_unavailable_then_fills_later(signed_in, mine, sky, clock):
    trip = plan(signed_in)
    # The service cannot be reached, or answers in a shape nobody expected. Either way: 200 and "unavailable".
    for error in (weather.WeatherUnavailable("down"), KeyError("daily"), TypeError("NoneType"), RuntimeError("odd")):
        sky.down(error)
        assert refresh(signed_in, trip) == trip, error
        assert trip["weather_status"] == "unavailable" and trip["items"] == []
    assert sky.calls == ["get_forecast"] * 4  # each "Try again" asks again
    # An answer packing.py could not read is not stored, so it cannot break every later read.
    sky([{"date": "2026-12-09"}, {"date": "2026-12-10"}, {"date": "2026-12-11"}], "typical")
    assert refresh(signed_in, trip) == trip
    assert rows("SELECT weather_json, weather_fetched_at FROM trips") == [{"weather_json": None,
                                                                            "weather_fetched_at": None}]
    assert item_rows() == []

    sky(SEATTLE_DAYS)
    ready = refresh(signed_in, trip)
    assert (ready["weather_status"], ready["source"], ready["summary"]) == \
        ("ready", "forecast", "Rain on Thursday and Friday.")
    assert names(ready) == SEATTLE_LIST
    fetched_at = rows("SELECT weather_fetched_at FROM trips")[0]["weather_fetched_at"]
    assert fetched_at == db.iso(clock.now)

    # Later the service is down again: the earlier weather and list are shown as they were.
    clock.forward(hours=2)
    sky.down()
    before = len(sky.calls)
    assert refresh(signed_in, trip) == ready
    assert len(sky.calls) == before + 1  # it did try
    assert rows("SELECT weather_fetched_at FROM trips")[0]["weather_fetched_at"] == fetched_at
    # Still due, so the next refresh tries again and takes the new answer.
    sky(SEATTLE_DRY)
    assert refresh(signed_in, trip)["summary"] == "Cool and dry. Rain is no longer expected."  # I19's note


def test_refresh_is_skipped_when_recent_and_stops_after_the_trip_starts(signed_in, mine, sky, clock):
    trip = plan(signed_in)
    sky(SEATTLE_DAYS)
    clock.to(at(5, 20, 0))
    assert refresh(signed_in, trip)["weather_status"] == "ready" and len(sky.calls) == 1
    for minute, calls in ((1, 1), (29, 1), (30, 1), (31, 2), (45, 2)):  # only a snapshot over 30 minutes old
        clock.to(at(5, 20, minute))
        refresh(signed_in, trip)
        assert len(sky.calls) == calls, minute
    assert rows("SELECT weather_fetched_at FROM trips")[0]["weather_fetched_at"] == "2026-12-05T20:31:00Z"

    # A skipped re-check still returns the trip, merged with the closet as it is now.
    sky(SEATTLE_DRY)
    clock.to(at(5, 20, 50))
    assert refresh(signed_in, trip)["summary"] == "Rain on Thursday and Friday."
    clock.to(at(5, 21, 2))
    assert refresh(signed_in, trip)["summary"] == "Cool and dry. Rain is no longer expected." and len(sky.calls) == 3

    # The start day still re-checks. "Started" is judged in the trip's own zone:
    # 03:00 UTC on Dec 10 is the evening of Dec 9 in Seattle.
    clock.to(at(9))
    refresh(signed_in, trip)
    assert len(sky.calls) == 4
    clock.to(at(10, hour=3))
    refresh(signed_in, trip)
    assert len(sky.calls) == 5
    # Dec 10 in Seattle: the trip has started, so the list is left alone.
    clock.to(at(10))
    under_way = refresh(signed_in, trip)
    assert len(sky.calls) == 5
    assert (under_way["weather_status"], under_way["days_away"]) == ("ready", -1)

    # A trip that never got its weather still asks for it, even once it has started.
    late = plan(signed_in, SEATTLE, "2026-12-10", "2026-12-12")
    sky.down()
    assert refresh(signed_in, late)["weather_status"] == "unavailable"
    clock.to(at(11))
    sky(forecast(date(2026, 12, 10), (50, 45, 0.0), (50, 45, 0.0), (50, 45, 0.0)))
    assert refresh(signed_in, late)["weather_status"] == "ready"

    # The rule on its own.
    now, today = at(5), date(2026, 12, 5)
    row = {"start_date": "2026-12-09", "weather_json": "{}", "weather_fetched_at": db.iso(now - timedelta(minutes=31))}
    assert trips.should_fetch(row, now, today)
    assert not trips.should_fetch({**row, "weather_fetched_at": db.iso(now - timedelta(minutes=30))}, now, today)
    assert trips.should_fetch(row, now, date(2026, 12, 9)) and not trips.should_fetch(row, now, date(2026, 12, 10))
    assert trips.should_fetch({**row, "weather_json": None, "weather_fetched_at": None}, now, date(2026, 12, 10))


# ---- alerts, skipped pieces, the basics message ----

def test_rain_alert_uses_the_mockup_wording(signed_in, own, sky):
    for name, *tags in CLOSET[1:]:  # the I1 closet without the rain shell
        own(name, *tags)

    sky(SEATTLE_DAYS)
    seattle = refresh(signed_in, plan(signed_in))  # I2
    assert seattle["alerts"] == [{"type": "rain", "piece_id": None, "message":
                                  "Rain expected Thu Dec 10 and Fri Dec 11, but there's no waterproof jacket"
                                  " in your closet."}]
    assert seattle["counts"]["pieces"] == 7 and "outerwear" not in [row["group"] for row in seattle["items"]]

    sky(CHICAGO_DAYS)
    chicago = refresh(signed_in, plan(signed_in, CHICAGO, "2026-12-15", "2026-12-17"))  # I5
    assert chicago["alerts"] == [{"type": "cold", "piece_id": None, "message":
                                  "Nights below 40°F on Tue Dec 15, Wed Dec 16 and Thu Dec 17, but there's no"
                                  " heavy coat in your closet."}]
    assert chicago["counts"]["pieces"] == 6

    sky(PORTLAND_DAYS, "typical")
    portland = refresh(signed_in, plan(signed_in, PORTLAND, "2027-01-21", "2027-01-24"))  # I6
    assert portland["alerts"] == [
        {"type": "rain", "piece_id": None, "message":
         "Rain is common on these dates (Fri Jan 22), but there's no waterproof jacket in your closet."},
        {"type": "cold", "piece_id": None, "message":
         "Cold nights are common on these dates (Thu Jan 21, Fri Jan 22, Sat Jan 23, Sun Jan 24), but there's no"
         " heavy coat in your closet."}]
    assert portland["counts"]["pieces"] == 7 and item(portland, "Chelsea rain boots")["reason_short"] == "For the rainy days"


def test_check_label_alert_names_the_piece_carries_its_id_and_says_jacket_for_an_empty_name(signed_in, own, sky):
    softshell = own("Olive softshell", "softshell", "medium", "unsure")
    for name, *tags in CLOSET[1:]:
        own(name, *tags)
    sky(SEATTLE_DAYS)
    trip = refresh(signed_in, plan(signed_in))  # I3

    assert trip["alerts"] == [{"type": "check_label", "piece_id": softshell, "message":
                               "Rain expected Thu Dec 10, Fri Dec 11. Your Olive softshell may not be waterproof;"
                               " check its label."}]
    row = item(trip, "Olive softshell")  # packed anyway: it may be the only jacket there is
    assert (row["piece_id"], row["reason"], row["reason_short"]) == (softshell, RAIN_REASON, "Rain on Thu and Fri")
    assert (row["waterproof"], row["needs_check"]) == ("unsure", True)
    assert trip["counts"]["pieces"] == 8

    # The name is the user's own text. It goes into the sentence after packing.py has run, exactly as typed.
    edit(signed_in, {"id": softshell}, name='Mum\'s "best" <b>coat</b>; drop')
    assert opened(signed_in, trip)["alerts"][0]["message"] == \
        'Rain expected Thu Dec 10, Fri Dec 11. Your Mum\'s "best" <b>coat</b>; drop may not be waterproof; check its label.'
    edit(signed_in, {"id": softshell}, name="")
    response = signed_in.get(f"/api/trips/{trip['id']}")
    assert response.json()["trip"]["alerts"] == [{"type": "check_label", "piece_id": softshell, "message":
                                                  "Rain expected Thu Dec 10, Fri Dec 11. Your jacket may not be"
                                                  " waterproof; check its label."}]
    assert "piece:" not in response.text


def test_pieces_missing_tags_are_listed_as_skipped_and_accessories_are_not(signed_in, mine, own, sky):
    no_warmth = own("Black jeans", "jeans")
    edit(signed_in, {"id": no_warmth}, warmth="")
    unreadable = own(text="the model wrote no JSON")  # no name, no type, no tags
    no_waterproof = own("Brown boots", "boots")
    edit(signed_in, {"id": no_waterproof}, waterproof="")
    # Never packed, so never asked about: accessories, a dress, and Type "Other".
    own("Leather belt", "belt", "n/a"), own("Wool scarf", "scarf"), own("Red dress", "dress"), own("Odd thing", "other")
    sky(SEATTLE_DAYS)
    trip = refresh(signed_in, plan(signed_in))

    assert trip["skipped"] == [{"piece_id": no_warmth, "name": "Black jeans"}, {"piece_id": unreadable, "name": ""},
                               {"piece_id": no_waterproof, "name": "Brown boots"}]
    assert names(trip) == SEATTLE_LIST  # none of the seven is packed
    assert trip["basics_message"] is None

    # Once its tags are set, a piece leaves the skipped list and can be packed.
    edit(signed_in, {"id": no_waterproof}, waterproof="yes", checked=True)
    edit(signed_in, {"id": unreadable}, name="Grey hoodie", type="hoodie", warmth="medium", waterproof="no", checked=True)
    trip = opened(signed_in, trip)
    assert trip["skipped"] == [{"piece_id": no_warmth, "name": "Black jeans"}]
    assert set(SEATTLE_LIST) <= set(names(trip))


def test_marking_a_jacket_waterproof_clears_the_alert_and_packs_it(signed_in, own, sky):
    softshell = own("Olive softshell", "softshell", "medium", "no")
    coat = own("Camel wool coat", "wool coat", "medium", "no")
    for name, *tags in CLOSET[1:]:
        own(name, *tags)
    sky(SEATTLE_DAYS)
    seattle = refresh(signed_in, plan(signed_in))
    assert [alert["type"] for alert in seattle["alerts"]] == ["rain"] and "Olive softshell" not in names(seattle)

    # "I have one": the piece's tag changes in the closet, and the next read of the trip packs it.
    edit(signed_in, {"id": softshell}, waterproof="yes", checked=True)
    seattle = opened(signed_in, seattle)
    assert seattle["alerts"] == []
    assert (item(seattle, "Olive softshell")["reason"], item(seattle, "Olive softshell")["added_by_you"]) == \
        (RAIN_REASON, False)
    assert names(seattle)[0] == "Olive softshell" and seattle["counts"]["pieces"] == 8

    # The same for the cold alert: mark the warmest coat heavy.
    sky(CHICAGO_DAYS)
    chicago = refresh(signed_in, plan(signed_in, CHICAGO, "2026-12-15", "2026-12-17"))
    assert [alert["type"] for alert in chicago["alerts"]] == ["cold"] and "Camel wool coat" not in names(chicago)
    edit(signed_in, {"id": coat}, warmth="heavy", checked=True)
    chicago = opened(signed_in, chicago)
    assert chicago["alerts"] == []
    assert item(chicago, "Camel wool coat")["reason_short"] == "Cold nights Tue to Thu"
    assert item(chicago, "Camel wool coat")["remove_warning"] == \
        "Nights will be below 40°F on Tue Dec 15, Wed Dec 16 and Thu Dec 17. Without it, you won't have a heavy" \
        " coat on this trip."

    # A jacket that was removed from this trip earlier is not put back by its tag alone:
    # the alert clears, and the page adds the piece with one more call.
    edit(signed_in, {"id": softshell}, waterproof="no")
    seattle = add_to(signed_in, opened(signed_in, seattle), softshell)
    seattle = change(signed_in, seattle, softshell, removed=True)
    assert [alert["type"] for alert in seattle["alerts"]] == ["rain"]
    edit(signed_in, {"id": softshell}, waterproof="yes", checked=True)
    seattle = opened(signed_in, seattle)
    assert seattle["alerts"] == [] and "Olive softshell" not in names(seattle)
    seattle = add_to(signed_in, seattle, softshell)
    assert item(seattle, "Olive softshell")["reason"] == RAIN_REASON


def test_basics_message_comes_from_the_closet_not_the_list(signed_in, own, sky):
    own("Camel wool coat", "wool coat", "heavy")
    sky(CHICAGO_DAYS)
    trip = refresh(signed_in, plan(signed_in, CHICAGO, "2026-12-15", "2026-12-17"))  # I11
    assert trip["basics_message"] == "Add tops, bottoms and shoes to get a full packing list."
    assert names(trip) == ["Camel wool coat"] and trip["counts"]["pieces"] == 1
    assert trip["summary"] == "Below 40°F every night, and dry."
    assert (trip["items"][0]["reason"], trip["items"][0]["reason_short"]) == \
        ("Nights below 40°F on Tue Dec 15, Wed Dec 16, Thu Dec 17", "Cold nights Tue to Thu")

    own("White oxford shirt", "shirt", "light")
    own("Red dress", "dress", "light")  # a dress is not packed, so it is not a top here
    assert opened(signed_in, trip)["basics_message"] == "Add bottoms and shoes to get a full packing list."
    sneakers = own("White sneakers", "sneakers", "light")
    edit(signed_in, {"id": sneakers}, waterproof="")  # shoes that cannot be packed yet do not count
    assert opened(signed_in, trip)["basics_message"] == "Add bottoms and shoes to get a full packing list."
    edit(signed_in, {"id": sneakers}, waterproof="no")
    assert opened(signed_in, trip)["basics_message"] == "Add bottoms to get a full packing list."
    own("Dark jeans", "jeans")
    trip = opened(signed_in, trip)
    assert trip["basics_message"] is None and "White sneakers" in names(trip)

    # Removing the only shoes from this trip does not ask the user to add shoes: the closet has some.
    trip = change(signed_in, trip, sneakers, removed=True)
    assert "White sneakers" not in names(trip) and trip["basics_message"] is None


# ---- the weather wording ----

def test_day_status_follows_packings_rain_and_cold_days(signed_in, mine, sky, monkeypatch):
    def cards_for(source, days):
        found = {"source": source, "days": days}
        return wording.day_cards(found, *packing.weather_needs(found))

    # 0.07 in is under weather.py's 0.1 "rainy day" but over packing.py's 0.05 cut-off, and packing decides.
    days = forecast(date(2026, 12, 9), (59, 45, 0.07), (60, 40, 0.04), (70, 39, 0.0), (None, 45, 0.0),
                    (50, 30, 0.2), (59, 41, 0.0))
    made = cards_for("forecast", days)
    assert [(card["status"], card["kind"]) for card in made] == [
        ("Rain", "rain"), ("Mild, dry", "mild"),  # a low of exactly 40 is not a cold night
        ("Cold night", "cold"), ("Cool, dry", "cool"),  # a missing high reads cool
        ("Rain", "rain"),  # rain wins over cold
        ("Cool, dry", "cool")]
    assert [card["high_f"] for card in made] == [59, 60, 70, None, 50, 59]
    assert [card["rain_in"] for card in made] == [0.07, 0.04, 0.0, 0.0, 0.2, 0.0]
    assert all(card["rain_note"] is None for card in made)
    assert [card["label"] for card in made][:2] == ["Wed Dec 9", "Thu Dec 10"]

    made = cards_for("typical", typical(date(2027, 1, 21), (33, 19, 2, 5), (33, 19, 1, 2), (65, 50, 1, 1), (40, 30, 3, 0)))
    assert [(card["status"], card["kind"]) for card in made] == [
        ("Rain common", "rain"),  # rain wins over cold on a typical day too
        ("Cold night", "cold"), ("Mild, dry", "mild"), ("Rain common", "rain")]
    # A typical day shows how often it rained, not an average amount.
    assert [card["rain_note"] for card in made] == ["Rain in 2 of the last 5 years", None, None,
                                                   "Rain in 3 of the last 5 years"]
    assert all(card["rain_in"] is None for card in made)

    # The same through the API.
    sky(forecast(date(2026, 12, 9), (59, 45, 0.07), (60, 40, 0.04), (70, 39, 0.0)))
    trip = refresh(signed_in, plan(signed_in))
    assert [(day["status"], day["kind"]) for day in trip["days"]] == [("Rain", "rain"), ("Mild, dry", "mild"),
                                                                     ("Cold night", "cold")]
    assert trip["summary"] == "Rain on Wednesday, and nights below 40°F."
    # No threshold is copied: when packing.py names other days, the cards and the list follow it.
    monkeypatch.setattr(packing, "weather_needs", lambda found, rain_cutoff=None: (["2026-12-10"], []))
    trip = opened(signed_in, trip)
    assert [day["status"] for day in trip["days"]] == ["Cool, dry", "Rain", "Mild, dry"]
    assert trip["summary"] == "Rain on Thursday."
    assert item(trip, "Black rain shell")["reason"] == "Rain expected Thu Dec 10"


def test_a_typical_day_with_no_values_does_not_break_the_trip(signed_in, mine, sky):
    # What weather.get_typical returns for a day the archive has nothing for.
    blank = [{"date": day, "high_f": None, "low_f": None, "rain_in": None,
              "rainy_years": 0, "cold_years": 0, "years_checked": 0}
             for day in ("2027-01-21", "2027-01-22", "2027-01-23")]
    trip = plan(signed_in, PORTLAND, "2027-01-21", "2027-01-23")
    sky(blank, "typical")
    got = refresh(signed_in, trip)
    assert sky.calls == ["get_typical"]  # past the forecast window, so the forecast is not asked for
    assert (got["weather_status"], got["source"], got["summary"]) == ("ready", "typical", "Usually cool and dry.")
    assert got["lowest_low_f"] is None
    assert got["days"] == [{"date": day, "label": label, "status": "Cool, dry", "kind": "cool",
                            "high_f": None, "low_f": None, "rain_in": None, "rain_note": None}
                           for day, label in (("2027-01-21", "Thu Jan 21"), ("2027-01-22", "Fri Jan 22"),
                                              ("2027-01-23", "Sat Jan 23"))]
    assert got["alerts"] == [] and got["counts"]["pieces"] == 7  # the basics and a light layer
    assert item(got, "Black rain shell")["reason_short"] == "For cooler evenings"
    assert cards(signed_in)[0]["card_line"] == "Cool and dry"

    # One known low is the lowest. A missing value is never treated as zero.
    some = [dict(day) for day in blank]
    some[1].update(high_f=41, low_f=28, rain_in=0.0, cold_years=1, years_checked=5)
    found = {"source": "typical", "days": some}
    assert wording.lowest_low(found) == 28
    assert [card["low_f"] for card in wording.day_cards(found, [], [])] == [None, 28, None]
    assert wording.number(float("nan")) is None and wording.number(0) == 0


def test_summary_card_lines_and_headlines_match_the_mockups(signed_in, mine, sky, clock):
    made = {}
    for place, start, end, days, source in (
            (SEATTLE, "2026-12-09", "2026-12-11", SEATTLE_DAYS, "forecast"),
            (SAN_DIEGO, "2026-12-12", "2026-12-14", SAN_DIEGO_DAYS, "forecast"),
            (CHICAGO, "2026-12-15", "2026-12-17", CHICAGO_DAYS, "forecast"),
            (PORTLAND, "2027-01-21", "2027-01-24", PORTLAND_DAYS, "typical")):
        sky(days, source)
        made[place["name"]] = refresh(signed_in, plan(signed_in, place, start, end))

    # The sentence under the city name: I1, I7, I4 and I6.
    assert {name: (trip["summary"], trip["source"]) for name, trip in made.items()} == {
        "Seattle": ("Rain on Thursday and Friday.", "forecast"),
        "San Diego": ("Mild and dry all trip.", "forecast"),
        "Chicago": ("Below 40°F every night, and dry.", "forecast"),
        "Portland": ("Usually cold nights, rain common on Friday.", "typical")}
    assert [day["status"] for day in made["San Diego"]["days"]] == ["Mild, dry"] * 3
    assert [day["status"] for day in made["Chicago"]["days"]] == ["Cold night"] * 3
    assert [day["status"] for day in made["Portland"]["days"]] == ["Cold night", "Rain common", "Cold night", "Cold night"]
    assert made["Portland"]["days"][1]["rain_note"] == "Rain in 3 of the last 5 years"
    assert item(made["San Diego"], "Black rain shell")["reason_short"] == "For cooler evenings"

    # The home page, C4: soonest first.
    assert [{key: card[key] for key in ("place_label", "start", "end", "days_away", "kind", "card_line", "headline")}
            for card in cards(signed_in)] == [
        {"place_label": "Seattle, Washington", "start": "2026-12-09", "end": "2026-12-11", "days_away": 4,
         "kind": "rain", "card_line": "Rain on Thursday", "headline": "Seattle is 4 days away, and it might rain."},
        {"place_label": "San Diego, California", "start": "2026-12-12", "end": "2026-12-14", "days_away": 7,
         "kind": "mild", "card_line": "Mild and dry", "headline": "San Diego is 7 days away, and it looks dry."},
        {"place_label": "Chicago, Illinois", "start": "2026-12-15", "end": "2026-12-17", "days_away": 10,
         "kind": "cold", "card_line": "Cold nights", "headline": "Chicago is 10 days away, and the nights look cold."},
        {"place_label": "Portland, Maine", "start": "2027-01-21", "end": "2027-01-24", "days_away": 47,
         "kind": "rain", "card_line": "Cold nights, rain likely Friday",
         "headline": "Portland is 47 days away, and it might rain."}]
    assert [card["id"] for card in cards(signed_in)] == [made[name]["id"] for name in
                                                         ("Seattle", "San Diego", "Chicago", "Portland")]

    # A trip whose weather has not loaded says so, and its headline makes no weather claim.
    boise = plan(signed_in, {"name": "Boise", "admin1": "Idaho", "latitude": 43.6135, "longitude": -116.20345,
                             "timezone": "America/Boise"}, "2026-12-20", "2026-12-22")
    card = next(card for card in cards(signed_in) if card["id"] == boise["id"])
    assert (card["kind"], card["card_line"], card["headline"]) == \
        ("unknown", "Weather not loaded yet", "Boise is 15 days away.")

    # Tomorrow, today, and a trip under way.
    def headline(name):
        return next(card["headline"] for card in cards(signed_in) if card["id"] == made[name]["id"])

    clock.to(at(8))
    assert headline("Seattle") == "Seattle is tomorrow, and it might rain."
    clock.to(at(9))
    assert headline("Seattle") == "Seattle is today, and it might rain."
    clock.to(at(10))
    assert headline("Seattle") == "Your Seattle trip is under way."
    assert cards(signed_in)[0]["days_away"] == -1 and opened(signed_in, made["Seattle"])["days_away"] == -1

    # The rest of the wording table, without the database.
    def said(source, days):
        found = {"source": source, "days": days}
        rain, cold = packing.weather_needs(found)
        return wording.summary(found, rain, cold), wording.card_line(found, rain, cold), wording.kind(found, rain, cold)

    d = date(2026, 12, 15)  # a Tuesday
    assert said("forecast", forecast(d, (50, 45, 0.3), (50, 45, 0.2), (50, 45, 0.5))) == \
        ("Rain every day.", "Rain on Tuesday", "rain")
    assert said("forecast", forecast(d, (45, 35, 0.0), (45, 36, 0.0), (50, 45, 0.0))) == \
        ("Cold nights on Tuesday and Wednesday, and dry.", "Cold nights", "cold")
    assert said("forecast", forecast(d, (45, 35, 0.0), (45, 36, 0.0), (45, 44, 0.4))) == \
        ("Rain on Thursday, and nights below 40°F.", "Cold nights, rain on Thursday", "rain")
    # Three days in a row read "from ... to ...", never "on Tuesday to Thursday".
    assert said("forecast", forecast(d, (50, 45, 0.3), (50, 45, 0.2), (50, 45, 0.5), (50, 45, 0.0))) == \
        ("Rain from Tuesday to Thursday.", "Rain on Tuesday", "rain")
    assert said("forecast", forecast(d, (45, 35, 0.0), (45, 36, 0.0), (45, 37, 0.0), (50, 45, 0.0)))[0] == \
        "Cold nights from Tuesday to Thursday, and dry."
    assert said("forecast", forecast(d, (55, 45, 0.0), (61, 46, 0.0))) == ("Cool and dry all trip.", "Cool and dry", "mild")
    assert said("forecast", forecast(d, (45, 35, 0.2))) == ("Rain on Tuesday, and nights below 40°F.",
                                                            "Cold nights, rain on Tuesday", "rain")
    assert said("typical", typical(d, (50, 45, 0, 0), (50, 45, 1, 1), (50, 45, 0, 0), (50, 45, 2, 0))) == \
        ("Rain is common on Friday.", "Rain likely Friday", "rain")
    assert said("typical", typical(d, (35, 25, 0, 5), (50, 45, 1, 1))) == ("Usually cold nights.", "Cold nights", "cold")
    assert said("typical", typical(d, (65, 50, 0, 0), (70, 55, 1, 1))) == ("Usually mild and dry.", "Mild and dry", "mild")
    assert said("typical", typical(d, (50, 45, 0, 0), (70, 55, 1, 1))) == ("Usually cool and dry.", "Cool and dry", "mild")
    assert wording.kind(None, [], []) == "unknown" and wording.card_line(None, [], []) == "Weather not loaded yet"
    assert wording.headline("Chicago", 2, "cold") == "Chicago is 2 days away, and the nights look cold."
    assert wording.headline("Chicago", 0, "unknown") == "Chicago is today."


def test_short_reasons_match_the_mockups():
    seattle, chicago, portland = trip_days(SEATTLE_DAYS), trip_days(CHICAGO_DAYS), trip_days(PORTLAND_DAYS)
    cold_typical = "Cold nights are common on these dates (Thu Jan 21, Fri Jan 22, Sat Jan 23, Sun Jan 24)"
    table = [  # (packing.py's reason, the trip's days, the text on the row, "Why it's packed")
        (RAIN_REASON, seattle, "Rain on Thu and Fri", RAIN_REASON + "."),                                        # I1
        ("Rain expected Fri Dec 11", seattle, "Rain on Fri", "Rain expected Fri Dec 11."),
        ("Waterproof shoes for rainy days", seattle, "For the rainy days", "Waterproof shoes for rainy days."),  # I1
        ("Nights below 40°F on Tue Dec 15, Wed Dec 16, Thu Dec 17", chicago, "Cold nights Tue to Thu",
         "Nights below 40°F on Tue Dec 15, Wed Dec 16, Thu Dec 17."),                                             # I4
        ("Nights below 40°F on Tue Dec 15, Thu Dec 17", chicago, "Cold nights Tue and Thu",
         "Nights below 40°F on Tue Dec 15, Thu Dec 17."),
        ("Rain is common on these dates (Fri Jan 22)", portland, "Rain is common on Fri",
         "Rain is common on these dates (Fri Jan 22)."),                                                          # I8
        # Three rain days in a row read like I4's cold row, with no "on".
        ("Rain expected Tue Dec 15, Wed Dec 16, Thu Dec 17", chicago, "Rain Tue to Thu",
         "Rain expected Tue Dec 15, Wed Dec 16, Thu Dec 17."),
        (cold_typical, portland, "Cold nights are common", cold_typical + "."),                                   # I8
        ("Light layer for cooler evenings", seattle, "For cooler evenings", "Light layer for cooler evenings."),  # I7
        ("One per day", seattle, "", "One top for each day of the trip."),
        ("Bottoms for the trip", seattle, "", "Bottoms to rewear across the trip."),
        ("Everyday shoes", seattle, "", "Comfortable shoes for every day."),
        ("", seattle, "", "You added this piece yourself."),
        ("Because it is Tuesday", seattle, "", "Picked for this trip."),  # wording packing.py does not have today
        # One coat packed for two reasons: the short forms are joined.
        ("Rain expected Thu Dec 10; Nights below 40°F on Thu Dec 10, Fri Dec 11", seattle,
         "Rain on Thu; Cold nights Thu and Fri", "Rain expected Thu Dec 10. Nights below 40°F on Thu Dec 10, Fri Dec 11."),
    ]
    for reason, days, short, why in table:
        assert (wording.short_reason(reason, days), wording.why(reason)) == (short, why), reason
    assert wording.classify("Rain expected Thu Dec 10; Nights below 40°F on Thu Dec 10") == ["rain", "cold"]
    assert wording.classify("Waterproof shoes for rainy days") == ["rain"]
    assert wording.classify("Light layer for cooler evenings") == ["mild"]
    assert wording.classify("One per day") == ["basic"] and wording.classify("Something new") == ["none"]
    assert wording.classify("") == []

    # The days come from the reason's own text, matched to the trip's dates. Nothing here reads the weather,
    # so a row keeps its wording after the forecast changes.
    assert wording.reason_dates(RAIN_REASON, seattle) == [date(2026, 12, 10), date(2026, 12, 11)]
    assert wording.reason_dates("Rain expected Sat Dec 12", seattle) == []  # not one of this trip's days

    # Lists of weekdays.
    def day(n):
        return date(2026, 12, n)

    assert wording.weekdays([day(11)]) == "Fri"
    assert wording.weekdays([day(10), day(11)]) == "Thu and Fri"
    assert wording.weekdays([day(15), day(16), day(17)]) == "Tue to Thu"
    assert wording.weekdays([day(15), day(17), day(19)]) == "Tue, Thu and Sat"
    assert wording.weekdays([day(15), day(16), day(18)]) == "Tue, Wed and Fri"
    assert wording.weekdays(["2026-12-10", "2026-12-11"], long=True) == "Thursday and Friday"
    assert wording.weekdays([day(15), day(16), day(17)], long=True) == "Tuesday to Thursday"
    # Past a week a weekday name could mean two days, so the dates are written out.
    assert wording.weekdays([day(9), day(16)]) == "Wed Dec 9 and Wed Dec 16"
    assert wording.weekdays([]) == ""
    assert (wording.and_join([]), wording.and_join(["a"]), wording.and_join(["a", "b"]), wording.and_join(["a", "b", "c"])) \
        == ("", "a", "a and b", "a, b and c")

    # What is asked before a weather piece is removed (I17, and the boots in the prototype).
    assert wording.remove_warning(RAIN_REASON, seattle) == \
        "Rain is expected Thu Dec 10 and Fri Dec 11. Without it, you won't have a waterproof jacket on this trip."
    assert wording.remove_warning("Waterproof shoes for rainy days", seattle, ["2026-12-10", "2026-12-11"]) == \
        "Rain is expected Thu Dec 10 and Fri Dec 11. Without them, your shoes may get wet."
    assert wording.remove_warning("Nights below 40°F on Tue Dec 15, Wed Dec 16, Thu Dec 17", chicago) == \
        "Nights will be below 40°F on Tue Dec 15, Wed Dec 16 and Thu Dec 17. Without it, you won't have a heavy coat" \
        " on this trip."
    # Typical weather and a coat packed for two reasons have no artboard. The wording is ours.
    assert wording.remove_warning("Rain is common on these dates (Fri Jan 22)", portland, typical=True) == \
        "Rain is common on Fri Jan 22. Without it, you won't have a waterproof jacket on this trip."
    assert wording.remove_warning("Waterproof shoes for rainy days", portland, ["2027-01-22"], typical=True) == \
        "Rain is common on Fri Jan 22. Without them, your shoes may get wet."
    assert wording.remove_warning(cold_typical, portland, typical=True) == \
        "Cold nights are common on Thu Jan 21, Fri Jan 22, Sat Jan 23 and Sun Jan 24. Without it, you won't have" \
        " a heavy coat on this trip."
    assert wording.remove_warning("Rain expected Thu Dec 10; Nights below 40°F on Thu Dec 10, Fri Dec 11", seattle) == \
        "Rain is expected Thu Dec 10. Nights will be below 40°F on Thu Dec 10 and Fri Dec 11. Without it, you won't" \
        " have a waterproof jacket or a heavy coat on this trip."
    for reason in ("One per day", "Bottoms for the trip", "Everyday shoes", "Light layer for cooler evenings", ""):
        assert wording.remove_warning(reason, seattle, ["2026-12-10"]) is None, reason
    assert wording.basics_message({"top", "bottom", "shoes", "outerwear"}) is None
    assert wording.basics_message({"top"}) == "Add bottoms and shoes to get a full packing list."
    assert wording.basics_message(set()) == "Add tops, bottoms and shoes to get a full packing list."


def test_reason_prefixes_still_match_packing_py():
    full = [a_piece(1, "rain jacket", "light", "yes"), a_piece(2, "wool coat", "heavy"), a_piece(3, "fleece"),
            a_piece(4, "shirt", "light"), a_piece(5, "jeans"), a_piece(6, "rain boots", "medium", "yes"),
            a_piece(7, "sneakers", "light")]
    both = forecast(date(2026, 12, 9), (45, 35, 0.3), (45, 36, 0.0), (45, 44, 0.2))
    weathers = [{"source": "forecast", "days": days} for days in (SEATTLE_DAYS, CHICAGO_DAYS, SAN_DIEGO_DAYS, both)]
    weathers.append({"source": "typical", "days": PORTLAND_DAYS})

    seen = set()
    for found in weathers:
        result = tripplan.pack(full, found)
        dates = trip_days(found["days"])
        assert result["alerts"] == [] and result["skipped"] == []
        assert {pick["piece_id"] for pick in result["picked"]} <= {piece["id"] for piece in full}
        for pick in result["picked"]:
            for part in pick["reason"].split("; "):
                rule = wording.rule_for(part)
                # If this fails, packing.py's reason wording changed: update wording.REASONS to match it.
                assert rule is not None, part
                seen.add(rule[0])
                # The days a weather reason names can still be read back out of its text.
                if rule[0] in ("Rain expected", "Rain is common"):
                    assert wording.reason_dates(part, dates) == [date.fromisoformat(day) for day in result["rain_days"]]
                if rule[0] in ("Nights below", "Cold nights are common"):
                    assert wording.reason_dates(part, dates) == [date.fromisoformat(day) for day in result["cold_days"]]
    # Every wording we know is one packing.py still writes, except our own run-cold extra.
    assert seen == {rule[0] for rule in wording.REASONS if rule[1] != "comfort"}
    assert wording.rule_for(tripplan.COMFORT_REASON)[1] == "comfort"
    assert f"Nights below {wording.cold_f()}°F" in tripplan.pack(full, weathers[1])["picked"][0]["reason"]
    assert wording.cold_f() == weather.COLD_NIGHT_F

    # One coat for rain and cold carries both reasons, joined the way wording.py splits them.
    one_coat = [a_piece(1, "rain jacket", "heavy", "yes")]
    assert tripplan.pack(one_coat, weathers[3])["picked"] == [
        {"piece_id": one_coat[0]["id"],
         "reason": "Rain expected Wed Dec 9, Fri Dec 11; Nights below 40°F on Wed Dec 9, Thu Dec 10"}]

    # Her three kinds of alert, and the "check its label" message still carries the piece's token.
    nothing_warm = [a_piece(4, "shirt", "light")]
    assert [alert["type"] for alert in tripplan.pack(nothing_warm, weathers[3])["alerts"]] == ["rain", "cold"]
    assert [alert["piece_id"] for alert in tripplan.pack(nothing_warm, weathers[3])["alerts"]] == [None, None]
    unsure = a_piece(8, "softshell", "medium", "unsure")
    alert = tripplan.pack([unsure], weathers[0])["alerts"][0]
    assert (alert["type"], alert["piece_id"]) == ("check_label", unsure["id"])
    assert wording.check_label_message(alert["message"], tripplan.token(unsure["id"]), "Olive softshell") == \
        "Rain expected Thu Dec 10, Fri Dec 11. Your Olive softshell may not be waterproof; check its label."

    # Only pieces packing.py can use are handed to it, each known by its token and nothing else.
    untagged = [a_piece(9, "jeans", ""), a_piece(10, "", "", ""), a_piece(11, "belt", "n/a"), a_piece(12, "dress", "light")]
    assert tripplan.closet_rows(untagged) == []
    assert tripplan.pack(untagged, weathers[0])["skipped"] == [untagged[0]["id"], untagged[1]["id"]]
    assert tripplan.closet_rows(full[:1]) == [{"description": "piece:" + full[0]["id"], "category": "outerwear",
                                               "type": "rain jacket", "warmth": "light", "waterproof": "yes"}]


# ---- the list ----

def test_items_are_ordered_by_group_then_position(signed_in, own, sky):
    # Uploaded in no useful order.
    own("White sneakers", "sneakers", "light")
    own("Dark jeans", "jeans")
    scarf = own("Wool scarf", "scarf")
    own("Grey merino sweater", "sweater", "medium")
    own("Black rain shell", "rain jacket", "light", "yes")
    own("Striped t-shirt", "t-shirt", "light")
    own("Navy chinos", "chinos", "light")
    shorts = own("Khaki shorts", "shorts", "light")
    untyped = own(text="no JSON here")
    sky(SEATTLE_DAYS)
    trip = refresh(signed_in, plan(signed_in))

    # packing.py picks the lighter top first, so the t-shirt has the lower position though the sweater is older.
    assert names(trip) == ["Black rain shell", "Striped t-shirt", "Grey merino sweater", "Dark jeans", "Navy chinos",
                           "White sneakers"]
    # Added pieces go after what is there in their own group. Accessories come last, then a piece with no type.
    trip = add_to(signed_in, trip, untyped, untyped, scarf, shorts)  # an id sent twice counts once
    assert [(row["name"], row["group"]) for row in trip["items"]] == [
        ("Black rain shell", "outerwear"), ("Striped t-shirt", "top"), ("Grey merino sweater", "top"),
        ("Dark jeans", "bottom"), ("Navy chinos", "bottom"), ("Khaki shorts", "bottom"),
        ("White sneakers", "shoes"), ("Wool scarf", "other"), ("", "")]

    position = {row["piece_id"]: row["position"] for row in item_rows(trip)}
    assert sorted(position.values()) == list(range(1, 10))  # one after another, never renumbered
    groups = [row["group"] for row in trip["items"]]
    for a, b in zip(trip["items"], trip["items"][1:]):
        if a["group"] == b["group"]:
            assert position[a["piece_id"]] < position[b["piece_id"]]
    assert groups == sorted(groups, key=["outerwear", "top", "bottom", "shoes", "other", ""].index)
    assert opened(signed_in, trip) == trip  # the order is the same on every read


def test_tick_survives_a_refresh(signed_in, mine, seattle, sky, clock):
    boots = mine["Chelsea rain boots"]
    trip = change(signed_in, seattle, boots, packed=True)
    assert item(trip, "Chelsea rain boots")["packed"] is True
    assert trip["counts"] == {"pieces": 8, "packed": 1}
    assert [row["name"] for row in trip["items"] if row["packed"]] == ["Chelsea rain boots"]
    assert names(trip) == SEATTLE_LIST  # a tick moves nothing

    clock.forward(minutes=31)
    before = len(sky.calls)
    trip = refresh(signed_in, trip)
    assert len(sky.calls) == before + 1  # the weather really was fetched again
    assert item(trip, "Chelsea rain boots")["packed"] is True and trip["counts"] == {"pieces": 8, "packed": 1}
    assert opened(signed_in, trip) == trip

    trip = change(signed_in, trip, mine["Dark jeans"], packed=True)
    assert trip["counts"] == {"pieces": 8, "packed": 2}
    trip = change(signed_in, trip, boots, packed=False)
    assert trip["counts"] == {"pieces": 8, "packed": 1} and item(trip, "Chelsea rain boots")["packed"] is False
    # A removed piece is not counted, and it comes back with its tick.
    trip = change(signed_in, trip, mine["Dark jeans"], removed=True)
    assert trip["counts"] == {"pieces": 7, "packed": 0}
    trip = change(signed_in, trip, mine["Dark jeans"], removed=False)
    assert trip["counts"] == {"pieces": 8, "packed": 1} and item(trip, "Dark jeans")["packed"] is True

    # A body with nothing in it changes nothing. Anything but true or false is refused.
    assert change(signed_in, trip, boots) == trip
    for body in ({"packed": "yes"}, {"packed": 1}, {"removed": None}, {"packed": True, "position": 1}, {"source": "user"}):
        response = signed_in.patch(f"/api/trips/{trip['id']}/items/{boots}", json=body)
        assert (response.status_code, response.json()) == (400, GENERIC), body
    assert opened(signed_in, trip) == trip


def test_removed_piece_stays_removed_and_undo_restores_it_in_place(signed_in, mine, own, seattle, sky, clock):
    own("Khaki shorts", "shorts", "light")  # a third bottom that packing.py does not pick
    original = opened(signed_in, seattle)
    assert names(original) == SEATTLE_LIST
    jeans = mine["Dark jeans"]

    trip = change(signed_in, original, jeans, removed=True)
    without = [name for name in SEATTLE_LIST if name != "Dark jeans"]
    # Nothing is packed in its place: the shorts stay in the closet.
    assert names(trip) == without and trip["counts"] == {"pieces": 7, "packed": 0}
    assert stored(trip, jeans)["removed"] == 1 and stored(trip, jeans)["source"] == "auto"  # the row stays as a marker

    # It stays removed when the trip is opened again and when the forecast is re-checked.
    assert names(opened(signed_in, trip)) == without
    clock.forward(minutes=31)
    before = len(sky.calls)
    assert names(refresh(signed_in, trip)) == without and len(sky.calls) == before + 1

    # Undo puts it back where it was, with its reason.
    trip = change(signed_in, trip, jeans, removed=False)
    assert trip["items"] == original["items"] and trip["counts"] == original["counts"]
    assert stored(trip, jeans)["removed"] == 0 and stored(trip, jeans)["source"] == "auto"

    # Removed again, it stays away through a change of weather and back.
    trip = change(signed_in, trip, jeans, removed=True)
    for days in (SEATTLE_COLD, SEATTLE_DRY, SEATTLE_DAYS):
        sky(days)
        clock.forward(minutes=31)
        trip = refresh(signed_in, trip)
        assert "Dark jeans" not in names(trip) and "Khaki shorts" not in names(trip)
        assert [row["name"] for row in trip["items"] if row["group"] == "bottom"] == ["Navy chinos"]
    assert stored(trip, jeans)["removed"] == 1
    assert "Dark jeans" in names(change(signed_in, trip, jeans, removed=False))


def test_edits_on_one_trip_leave_other_trips_with_the_same_pieces_alone(signed_in, mine, seattle, sky, clock):
    # A second trip from the same closet, with rain on another day, so its reasons differ from Seattle's.
    sky(forecast(date(2026, 12, 15), (49, 42, 0.0), (47, 43, 0.42), (48, 44, 0.0)))
    other = refresh(signed_in, plan(signed_in, start="2026-12-15", end="2026-12-17"))
    shell, boots, jeans, chinos = (mine[name] for name in
                                   ("Black rain shell", "Chelsea rain boots", "Dark jeans", "Navy chinos"))
    assert {shell, boots, jeans, chinos} <= {row["piece_id"] for row in item_rows(other)}
    assert stored(other, shell)["reason"] != stored(seattle, shell)["reason"]
    before = item_rows(other)

    # Every kind of write on the Seattle trip: tick, remove and undo, remove and add back...
    trip = change(signed_in, seattle, jeans, packed=True)
    trip = change(signed_in, trip, chinos, removed=True)
    trip = change(signed_in, trip, chinos, removed=False)
    trip = change(signed_in, trip, boots, removed=True)
    trip = add_to(signed_in, trip, boots)
    # ...a merge that rewrites a reason (the shell becomes a light layer)...
    sky(SEATTLE_DRY)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    assert stored(trip, shell)["reason"] == "Light layer for cooler evenings"
    # ...and one that deletes a row: a cold trip takes no light layer, and "Light layer" is no rain or cold reason.
    sky(SEATTLE_COLD)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    assert "Black rain shell" not in names(trip) and shell not in [row["piece_id"] for row in item_rows(trip)]

    assert item_rows(other) == before
    assert opened(signed_in, other) == other


def test_removed_rain_piece_added_back_still_shows_the_rain_reason(signed_in, mine, seattle):
    shell = mine["Black rain shell"]
    position = stored(seattle, shell)["position"]
    trip = change(signed_in, seattle, shell, removed=True)
    assert "Black rain shell" not in names(trip) and trip["counts"]["pieces"] == 7
    # The shell is still in the closet, so there is no "no waterproof jacket" alert.
    assert trip["alerts"] == []

    trip = add_to(signed_in, trip, shell)
    row = item(trip, "Black rain shell")
    assert (row["reason"], row["reason_short"], row["added_by_you"]) == (RAIN_REASON, "Rain on Thu and Fri", False)
    assert row["remove_warning"].startswith("Rain is expected Thu Dec 10 and Fri Dec 11.")
    assert trip["items"] == seattle["items"]  # back in its place
    # It is the user's row now, so it stays whatever the forecast does.
    assert (stored(trip, shell)["source"], stored(trip, shell)["removed"], stored(trip, shell)["position"]) == \
        ("user", 0, position)
    assert opened(signed_in, trip) == trip


def test_added_pieces_stay_and_read_added_by_you(signed_in, mine, own, seattle, sky, clock):
    shorts, scarf = own("Khaki shorts", "shorts", "light"), own("Wool scarf", "scarf")
    trip = add_to(signed_in, seattle, shorts, scarf)
    assert names(trip) == SEATTLE_LIST[:6] + ["Khaki shorts"] + SEATTLE_LIST[6:] + ["Wool scarf"]
    assert trip["counts"] == {"pieces": 10, "packed": 0}
    for name in ("Khaki shorts", "Wool scarf"):
        row = item(trip, name)
        assert (row["added_by_you"], row["reason"], row["reason_short"], row["why"], row["remove_warning"]) == \
            (True, "", "", "You added this piece yourself.", None), name
    assert all(not row["added_by_you"] for row in trip["items"] if row["name"] in SEATTLE_LIST)
    assert [stored(trip, piece_id)["source"] for piece_id in (shorts, scarf)] == ["user", "user"]

    # Adding a piece that is already on the list changes nothing: the boots stay packing's own row.
    boots = mine["Chelsea rain boots"]
    before = item_rows(trip)
    assert add_to(signed_in, trip, shorts, boots, shorts) == trip
    assert add_to(signed_in, trip) == trip  # an empty list of ids
    assert item_rows(trip) == before and stored(trip, boots)["source"] == "auto"

    # They stay when the forecast changes.
    sky(SEATTLE_COLD)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    assert trip["summary"] == "Below 40°F every night, and dry. Rain is no longer expected."
    assert item(trip, "Khaki shorts")["added_by_you"] and item(trip, "Wool scarf")["added_by_you"]
    # Packing's own rain piece goes with the rain once the user answers the banner.
    assert item(trip, "Chelsea rain boots")["stale"] is True
    trip = answer(signed_in, trip, "remove")
    assert "Chelsea rain boots" not in names(trip) and trip["summary"] == "Below 40°F every night, and dry."

    # When packing.py picks an added piece too, the row shows packing's reason...
    assert signed_in.delete(f"/api/pieces/{mine['Dark jeans']}").status_code == 200
    trip = opened(signed_in, trip)
    assert (item(trip, "Khaki shorts")["reason"], item(trip, "Khaki shorts")["added_by_you"]) == \
        ("Bottoms for the trip", False)
    # ...and reads "Added by you" again once packing no longer picks it. It never leaves the list.
    black = own("Black jeans", "jeans")
    trip = opened(signed_in, trip)
    assert (item(trip, "Khaki shorts")["reason"], item(trip, "Khaki shorts")["added_by_you"]) == ("", True)
    assert item(trip, "Black jeans")["reason"] == "Bottoms for the trip"
    # A row the merge inserts goes after everything already on the trip, so it is last in its group.
    assert [row["name"] for row in trip["items"] if row["group"] == "bottom"] == \
        ["Navy chinos", "Khaki shorts", "Black jeans"]
    assert stored(trip, black)["position"] == \
        max(row["position"] for row in item_rows(trip) if row["piece_id"] != black) + 1

    # The body must be a list of ids.
    for body in ({}, {"piece_ids": shorts}, {"piece_ids": [1]}, {"piece_ids": [shorts], "source": "auto"}, {"ids": [shorts]}):
        response = signed_in.post(f"/api/trips/{trip['id']}/items", json=body)
        assert (response.status_code, response.json()) == (400, GENERIC), body


def test_swap_by_remove_and_add_then_swap_back(signed_in, mine, own, seattle):
    shorts = own("Khaki shorts", "shorts", "light")
    jeans, chinos = mine["Dark jeans"], mine["Navy chinos"]
    original = opened(signed_in, seattle)

    def bottoms(trip):
        return [row["name"] for row in trip["items"] if row["group"] == "bottom"]

    # "Use this instead": remove one piece, add the other.
    trip = add_to(signed_in, change(signed_in, original, jeans, removed=True), shorts)
    assert bottoms(trip) == ["Navy chinos", "Khaki shorts"] and trip["counts"]["pieces"] == 8
    assert item(trip, "Khaki shorts")["added_by_you"] is True
    assert opened(signed_in, trip) == trip

    # Undo: remove the new piece, restore the old one. The list is as it was.
    trip = change(signed_in, change(signed_in, trip, shorts, removed=True), jeans, removed=False)
    assert trip["items"] == original["items"]

    # Remove the jeans, then swap the chinos for the jeans.
    trip = change(signed_in, trip, jeans, removed=True)
    assert bottoms(trip) == ["Navy chinos"]
    trip = add_to(signed_in, change(signed_in, trip, chinos, removed=True), jeans)
    assert bottoms(trip) == ["Dark jeans"] and trip["counts"]["pieces"] == 7
    # The jeans are back as the user's row. packing.py picks them too, so its reason shows.
    assert (item(trip, "Dark jeans")["reason"], item(trip, "Dark jeans")["added_by_you"]) == \
        ("Bottoms for the trip", False)
    assert stored(trip, jeans)["source"] == "user" and stored(trip, chinos)["removed"] == 1
    # And swapped back once more.
    trip = change(signed_in, change(signed_in, trip, jeans, removed=True), chinos, removed=False)
    assert bottoms(trip) == ["Navy chinos"]
    assert names(opened(signed_in, trip)) == [name for name in SEATTLE_LIST if name != "Dark jeans"]


def test_ticked_piece_is_never_dropped(signed_in, mine, seattle, sky, clock):
    boots = mine["Chelsea rain boots"]
    trip = change(signed_in, seattle, boots, packed=True)

    # The rain goes. The rain shell stays only because a dry trip still takes a light layer.
    sky(SEATTLE_DRY)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    assert (trip["summary"], trip["alerts"], trip["forecast_change"]) == ("Cool and dry all trip.", [], None)
    assert item(trip, "Black rain shell")["reason"] == "Light layer for cooler evenings"
    # The boots are already in the suitcase. They keep the reason they were packed for, read from the row itself.
    row = item(trip, "Chelsea rain boots")
    assert (row["packed"], row["reason"], row["reason_short"]) == \
        (True, "Waterproof shoes for rainy days", "For the rainy days")
    assert row["remove_warning"] is None and row["added_by_you"] is False  # nothing is lost by removing them now
    assert names(trip) == SEATTLE_LIST and trip["counts"] == {"pieces": 8, "packed": 1}
    assert opened(signed_in, trip) == trip

    # The same for a ticked rain shell when the trip turns cold: its row keeps the days it was packed for.
    sky(SEATTLE_DAYS)
    clock.forward(minutes=31)
    trip = change(signed_in, refresh(signed_in, trip), mine["Black rain shell"], packed=True)
    sky(SEATTLE_COLD)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    shell = item(trip, "Black rain shell")
    assert (shell["packed"], shell["reason"], shell["reason_short"], shell["remove_warning"]) == \
        (True, RAIN_REASON, "Rain on Thu and Fri", None)
    assert [alert["type"] for alert in trip["alerts"]] == ["cold"]

    # Once it is unticked, only the banner holds a piece the weather no longer calls for.
    trip = change(signed_in, trip, boots, packed=False)
    assert trip["forecast_change"]["piece_ids"] == [boots] and item(trip, "Chelsea rain boots")["stale"] is True
    trip = answer(signed_in, trip, "remove")
    assert "Chelsea rain boots" not in names(trip) and "Black rain shell" in names(trip)
    assert [row["piece_id"] for row in item_rows(trip) if row["piece_id"] == boots] == []


def test_merge_twice_changes_nothing(signed_in, mine, own, seattle):
    def row(piece_id, source="auto", removed=0, packed=0, reason="old", stale=0):
        return {"piece_id": piece_id, "source": source, "removed": removed, "packed": packed,
                "stale": stale, "reason": reason, "position": 1}

    def apply(found, changes):
        """What the database holds after the changes are written."""
        kept = [dict(r) for r in found if r["piece_id"] not in changes["deletes"]]
        for update in changes["updates"]:
            target = next(r for r in kept if r["piece_id"] == update["piece_id"])
            target.update(reason=update["reason"], stale=update["stale"])
        return kept + [row(new["piece_id"], reason=new["reason"]) for new in changes["inserts"]]

    nothing = {"inserts": [], "updates": [], "deletes": []}
    picked = [{"piece_id": "new", "reason": "One per day"}, {"piece_id": "kept", "reason": "fresh"},
              {"piece_id": "same", "reason": "old"}, {"piece_id": "gone", "reason": "fresh"},
              {"piece_id": "mine", "reason": "fresh"}]
    found = [
        row("kept"), row("same"),                       # picked again
        row("gone", removed=1),                         # picked, but the user removed it
        row("mine", source="user", reason=""),          # the user's piece, which packing now picks too
        row("added", source="user"),                    # the user's piece, no longer picked
        row("added2", source="user", reason=""),
        row("dropped"),                                 # packing's piece, no longer picked
        row("marker", removed=1),                       # no longer picked, but removed: the marker stays
        row("ticked", packed=1),                        # no longer picked, but in the suitcase
    ]
    changes = tripplan.merge(found, picked)
    assert changes == {
        "inserts": [{"piece_id": "new", "reason": "One per day"}],
        "updates": [{"piece_id": "kept", "reason": "fresh", "stale": 0}, {"piece_id": "gone", "reason": "fresh", "stale": 0},
                    {"piece_id": "mine", "reason": "fresh", "stale": 0}, {"piece_id": "added", "reason": "", "stale": 0}],
        "deletes": ["dropped"]}
    after = apply(found, changes)
    assert tripplan.merge(after, picked) == nothing
    by_id = {r["piece_id"]: r for r in after}
    # A merge never touches who owns a row, whether it is removed, or its tick.
    assert (by_id["gone"]["removed"], by_id["mine"]["source"], by_id["ticked"]["packed"], by_id["ticked"]["reason"]) == \
        (1, "user", 1, "old")
    assert tripplan.merge([], []) == nothing and tripplan.merge(after, []) != nothing

    # Through the API: a second and third read change no row and no word of the answer.
    shorts = own("Khaki shorts", "shorts", "light")
    trip = add_to(signed_in, seattle, shorts)
    trip = change(signed_in, trip, mine["Dark jeans"], removed=True)
    trip = change(signed_in, trip, mine["Chelsea rain boots"], packed=True)
    before = item_rows(trip)
    assert len(before) == 9
    assert opened(signed_in, trip) == trip and opened(signed_in, trip) == trip
    assert refresh(signed_in, trip) == trip  # under 30 minutes old, so no weather call: a plain re-merge
    assert item_rows(trip) == before


def test_deleting_a_piece_removes_it_from_trips(signed_in, mine, own, seattle):
    shorts, scarf = own("Khaki shorts", "shorts", "light"), own("Wool scarf", "scarf")
    trip = add_to(signed_in, seattle, scarf)
    trip = change(signed_in, trip, mine["Chelsea rain boots"], packed=True)
    assert len(item_rows(trip)) == 9

    # One of packing's rows, a ticked row and a row the user added.
    for name, piece_id in (("Dark jeans", mine["Dark jeans"]), ("Chelsea rain boots", mine["Chelsea rain boots"]),
                           ("Wool scarf", scarf)):
        assert signed_in.delete(f"/api/pieces/{piece_id}").json() == {"ok": True}
        assert piece_id not in [row["piece_id"] for row in item_rows(trip)], name  # gone before the trip is read again
    trip = opened(signed_in, trip)
    assert not {"Dark jeans", "Chelsea rain boots", "Wool scarf"} & set(names(trip))
    # The list is packed again from what is left: the shorts take the jeans' place.
    assert (item(trip, "Khaki shorts")["piece_id"], item(trip, "Khaki shorts")["reason"]) == (shorts, "Bottoms for the trip")
    assert trip["counts"] == {"pieces": 7, "packed": 0}
    assert "Black rain shell" in names(trip) and trip["alerts"] == []


# ---- the trip list, ownership, deleting ----

def test_trip_list_is_soonest_first_hides_finished_trips_and_the_limit_ignores_them(signed_in, mine, sky, clock):
    chicago = plan(signed_in, CHICAGO, "2026-12-15", "2026-12-17")
    seattle = plan(signed_in, SEATTLE, "2026-12-09", "2026-12-11")
    san_diego = plan(signed_in, SAN_DIEGO, "2026-12-12", "2026-12-14")
    clock.forward(seconds=1)
    same_day = plan(signed_in, PORTLAND, "2026-12-12", "2026-12-13")  # the same start: the older trip is first
    assert [card["id"] for card in cards(signed_in)] == [seattle["id"], san_diego["id"], same_day["id"], chicago["id"]]

    later = []
    for _ in range(16):
        clock.forward(seconds=1)
        later.append(plan(signed_in, SEATTLE, "2026-12-20", "2026-12-21")["id"])
    assert [card["id"] for card in cards(signed_in)][4:] == later  # trips with one start date: oldest first
    full = {"error": "You have 20 trips saved. Delete one to plan another.", "retry": False}
    assert refused(signed_in) == (400, full)
    assert len(cards(signed_in)) == 20 == trips.TRIP_LIMIT

    # A trip is listed through its last day, judged in its own city: 03:00 UTC on Dec 12 is still Dec 11 in Seattle.
    clock.to(at(11))
    assert cards(signed_in)[0]["id"] == seattle["id"] and cards(signed_in)[0]["days_away"] == -2
    clock.to(at(12, hour=3))
    assert cards(signed_in)[0]["id"] == seattle["id"]
    assert refused(signed_in, start="2026-12-20", end="2026-12-21") == (400, full)

    # The day after, it is off the home page. It is kept, and it no longer counts towards the limit.
    clock.to(at(12))
    assert [card["id"] for card in cards(signed_in)][:2] == [san_diego["id"], same_day["id"]]
    assert len(cards(signed_in)) == 19 and len(rows("SELECT id FROM trips")) == 20
    assert opened(signed_in, seattle)["days_away"] == -3
    plan(signed_in, SEATTLE, "2026-12-20", "2026-12-21")
    assert refused(signed_in, start="2026-12-20", end="2026-12-21") == (400, full)
    # Deleting one of the listed trips makes room.
    assert signed_in.delete(f"/api/trips/{chicago['id']}").json() == {"ok": True}
    plan(signed_in, SEATTLE, "2026-12-20", "2026-12-21")
    assert sky.calls == []


def test_users_cannot_see_or_change_each_others_trips(signed_in, other_user, mine, own, seattle):
    bens_piece = own("Blue parka", "puffer", "heavy", client=other_user)
    before, saved = item_rows(), rows("SELECT * FROM trips")
    trip_id, shell = seattle["id"], mine["Black rain shell"]

    attempts = [
        ("GET", f"/api/trips/{trip_id}", None),
        ("POST", f"/api/trips/{trip_id}/refresh", None),
        ("DELETE", f"/api/trips/{trip_id}", None),
        ("POST", f"/api/trips/{trip_id}/items", {"piece_ids": [bens_piece]}),
        ("POST", f"/api/trips/{trip_id}/items", {"piece_ids": []}),
        ("PATCH", f"/api/trips/{trip_id}/items/{shell}", {"packed": True}),
        ("PATCH", f"/api/trips/{trip_id}/items/{shell}", {"removed": True}),
    ]
    for method, path, body in attempts:
        # Ben is answered exactly as if the trip did not exist, so ids cannot be probed.
        response = other_user.request(method, path, json=body)
        assert (response.status_code, response.json()) == (404, NOT_FOUND), (method, path)
        missing = other_user.request(method, path.replace(trip_id, "0" * 16), json=body)
        assert (missing.status_code, missing.json()) == (404, NOT_FOUND)
        # Signed out: 401, whatever the id.
        signed_out = browser(signed_in).request(method, path, json=body)
        assert (signed_out.status_code, signed_out.json()) == (401, {"error": "Please sign in.", "retry": False})
    assert other_user.get("/api/trips").json() == {"trips": []}
    assert browser(signed_in).get("/api/trips").status_code == 401
    assert browser(signed_in).post("/api/trips", json={"place": SEATTLE, "start": "2026-12-09",
                                                       "end": "2026-12-11"}).status_code == 401
    assert (item_rows(), rows("SELECT * FROM trips")) == (before, saved)  # nothing changed

    # Path text that cannot be an id is a 404 too, and never reaches the database.
    for odd in ("nope", "A" * 16, "0" * 15, "0" * 17, "%00", "1 OR 1=1", trip_id + "'"):
        for method, path in (("GET", f"/api/trips/{odd}"), ("DELETE", f"/api/trips/{odd}"),
                             ("POST", f"/api/trips/{odd}/refresh"), ("PATCH", f"/api/trips/{trip_id}/items/{odd}")):
            response = signed_in.request(method, path, json={"packed": True} if method == "PATCH" else None)
            assert (response.status_code, response.json()) == (404, NOT_FOUND), (method, odd)

    # Ben's own trips are his alone, and Maya cannot reach them either.
    bens_trip = plan(other_user, CHICAGO, "2026-12-15", "2026-12-17")
    assert [card["id"] for card in cards(other_user)] == [bens_trip["id"]]
    assert [card["id"] for card in cards(signed_in)] == [trip_id]
    assert signed_in.get(f"/api/trips/{bens_trip['id']}").status_code == 404
    assert signed_in.delete(f"/api/trips/{bens_trip['id']}").status_code == 404

    # A write sent by another site's page is refused before anything else is looked at.
    for origin in ("https://evil.example", "null"):
        for method, path, body in (("POST", "/api/trips", {"place": SEATTLE, "start": "2026-12-09", "end": "2026-12-11"}),
                                   ("POST", f"/api/trips/{trip_id}/refresh", None),
                                   ("DELETE", f"/api/trips/{trip_id}", None),
                                   ("POST", f"/api/trips/{trip_id}/items", {"piece_ids": [shell]}),
                                   ("PATCH", f"/api/trips/{trip_id}/items/{shell}", {"removed": True})):
            response = signed_in.request(method, path, json=body, headers={"Origin": origin})
            assert (response.status_code, response.json()) == (403, OTHER_SITE), (origin, method, path)
    assert signed_in.post(f"/api/trips/{trip_id}/refresh", headers={"Origin": "http://testserver"}).status_code == 200
    assert (item_rows(seattle), len(rows("SELECT id FROM trips"))) == (before, 2)
    assert opened(signed_in, seattle) == seattle


def test_cannot_put_another_users_piece_on_a_trip(signed_in, other_user, mine, own, seattle):
    bens = own("Bens blue parka", "puffer", "heavy", "yes", client=other_user)
    shorts = own("Khaki shorts", "shorts", "light")
    draft = own("Unsaved fleece", "fleece", save=False)  # made last: saving a later piece would save this one too
    before = item_rows()
    path = f"/api/trips/{seattle['id']}"

    # One id that is not a saved piece of Maya's refuses the whole call, the good id included.
    for ids in ([bens], [shorts, bens], [bens, shorts], [draft], ["0" * 16], ["nope"], [shorts, ""]):
        response = signed_in.post(path + "/items", json={"piece_ids": ids})
        assert (response.status_code, response.json()) == (404, NOT_FOUND), ids
        assert item_rows() == before
    for body in ({"packed": True}, {"removed": True}, {"removed": False}, {}):
        response = signed_in.patch(f"{path}/items/{bens}", json=body)
        assert (response.status_code, response.json()) == (404, NOT_FOUND), body
    # A piece of her own that is not on this trip has no row to change.
    assert signed_in.patch(f"{path}/items/{shorts}", json={"packed": True}).status_code == 404
    assert item_rows() == before

    # Even a row that got into the table some other way is never read: the join asks for the trip owner's pieces.
    with db.connect() as conn:
        conn.run("INSERT INTO trip_items (trip_id, piece_id, source, position) VALUES (?, ?, 'user', 99)",
                 [seattle["id"], bens])
    response = signed_in.get(path)
    assert response.json()["trip"] == seattle
    assert "parka" not in response.text and bens not in response.text
    assert signed_in.patch(f"{path}/items/{bens}", json={"packed": True}).status_code == 404
    assert "parka" not in signed_in.post(path + "/refresh").text
    assert "parka" not in signed_in.post(path + "/items", json={"piece_ids": [shorts]}).text
    assert "parka" not in signed_in.get("/api/trips").text


def test_delete_trip_leaves_the_closet(signed_in, mine, seattle):
    other = plan(signed_in, CHICAGO, "2026-12-15", "2026-12-17")
    change(signed_in, seattle, mine["Dark jeans"], packed=True)
    closet_before = signed_in.get("/api/pieces").json()
    assert len(item_rows()) == 8

    response = signed_in.delete(f"/api/trips/{seattle['id']}")
    assert (response.status_code, response.json()) == (200, {"ok": True})
    assert signed_in.get(f"/api/trips/{seattle['id']}").status_code == 404
    assert signed_in.delete(f"/api/trips/{seattle['id']}").status_code == 404  # already gone
    assert [card["id"] for card in cards(signed_in)] == [other["id"]]
    assert [row["id"] for row in rows("SELECT id FROM trips")] == [other["id"]]
    assert item_rows() == []  # its list went with it

    # Every piece and photo is still there.
    assert signed_in.get("/api/pieces").json() == closet_before
    assert signed_in.get("/api/me").json()["closet"] == {"saved": 8, "drafts": 0, "needs_check": 0}
    assert len(rows("SELECT piece_id FROM piece_photos")) == 8
    for piece_id in mine.values():
        assert signed_in.get(f"/api/pieces/{piece_id}/photo").status_code == 200


# ---- step 4: the run-cold extra layer and the forecast-change banner ----

def runs(client, answer) -> None:
    """Answer "How do you usually run?" on the profile."""
    assert client.patch("/api/me", json={"runs": answer}).status_code == 200


def test_running_cold_adds_one_extra_layer_with_its_reason_and_just_right_removes_it(signed_in, mine, own, sky):
    own("Cream wool sweater", "sweater", "medium")  # unpicked too, so the warmest top wins, not the first
    hoodie = own("Navy hoodie", "hoodie", "heavy")
    tights = own("Black tights", "tights", "light")
    sky(SEATTLE_DAYS)
    trip = refresh(signed_in, plan(signed_in))
    assert names(trip) == SEATTLE_LIST  # three days, three tops: packing.py leaves the two newer ones out

    # "I run cold": the warmest top packing did not pick joins the list, last among the tops.
    runs(signed_in, "cold")
    trip = opened(signed_in, trip)
    assert names(trip) == SEATTLE_LIST[:4] + ["Navy hoodie"] + SEATTLE_LIST[4:]
    row = item(trip, "Navy hoodie")
    assert (row["reason"], row["reason_short"], row["why"], row["added_by_you"], row["remove_warning"], row["stale"]) == \
        ("Extra layer because you run cold", "Because you run cold",
         "An extra layer, because you told us you run cold.", False, None, False)
    assert stored(trip, hoodie)["source"] == "auto" and trip["counts"]["pieces"] == 9
    assert opened(signed_in, trip) == trip and trip["forecast_change"] is None

    # A thermal piece comes first, from any group, but only one packing did not already pick.
    edit(signed_in, {"id": mine["Grey merino sweater"]}, thermal=True)
    edit(signed_in, {"id": tights}, thermal=True)
    trip = opened(signed_in, trip)
    assert "Navy hoodie" not in names(trip) and hoodie not in [r["piece_id"] for r in item_rows(trip)]
    assert [r["name"] for r in trip["items"] if r["group"] == "bottom"] == ["Dark jeans", "Navy chinos", "Black tights"]
    assert item(trip, "Black tights")["reason"] == tripplan.COMFORT_REASON
    assert item(trip, "Grey merino sweater")["reason"] == "One per day"

    # "Warm" and "Just right" have no extra. The row goes on the next read.
    runs(signed_in, "warm")
    assert names(opened(signed_in, trip)) == SEATTLE_LIST and tights not in [r["piece_id"] for r in item_rows(trip)]
    runs(signed_in, "cold")
    assert "Black tights" in names(opened(signed_in, trip))
    runs(signed_in, "just_right")
    trip = opened(signed_in, trip)
    assert names(trip) == SEATTLE_LIST and len(item_rows(trip)) == 8

    # Like any packing row, a ticked extra is already in the suitcase and stays.
    runs(signed_in, "cold")
    change(signed_in, opened(signed_in, trip), tights, packed=True)
    runs(signed_in, None)
    row = item(opened(signed_in, trip), "Black tights")
    assert (row["packed"], row["reason"]) == (True, tripplan.COMFORT_REASON)

    # The rule on its own: nothing to add when every top is picked, and untagged pieces never count.
    closet_pieces = [{**a_piece(1, "shirt", "light"), "thermal": 0}, {**a_piece(2, "hoodie", ""), "thermal": 1}]
    assert tripplan.comfort_extra(closet_pieces, {closet_pieces[0]["id"]}, "cold") is None
    assert tripplan.comfort_extra(closet_pieces, set(), "cold") == \
        {"piece_id": closet_pieces[0]["id"], "reason": "Extra layer because you run cold"}
    for answer in ("", None, "warm", "just_right"):
        assert tripplan.comfort_extra(closet_pieces, set(), answer) is None


def test_forecast_change_flags_rain_pieces_then_keep_or_remove(signed_in, other_user, mine, own, sky, clock):
    own("Olive softshell", "softshell", "medium")  # a dry trip takes this as its light layer, not the shell
    coat = own("Wool coat", "wool coat", "heavy")
    edit(signed_in, {"id": coat}, name="")  # no name, so the banner calls it by its type
    shell, boots = mine["Black rain shell"], mine["Chelsea rain boots"]
    sky(SEATTLE_DAYS)
    trip = refresh(signed_in, plan(signed_in))
    twin = refresh(signed_in, plan(signed_in))  # the same trip planned twice, to show answers stay on their own trip
    assert names(trip) == SEATTLE_LIST and trip["forecast_change"] is None

    # A rain piece packing stops picking while rain is still forecast is simply dropped: there is nothing to ask.
    edit(signed_in, {"id": shell}, waterproof="no")
    wet = opened(signed_in, trip)
    assert "Black rain shell" not in names(wet) and wet["forecast_change"] is None
    assert [alert["type"] for alert in wet["alerts"]] == ["rain"]
    edit(signed_in, {"id": shell}, waterproof="yes")
    assert names(opened(signed_in, trip)) == SEATTLE_LIST

    # The rain goes (I19). The two rain pieces stay on the list, flagged, until the user answers.
    sky(SEATTLE_DRY)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    assert trip["summary"] == "Cool and dry. Rain is no longer expected."
    assert trip["forecast_change"] == {
        "kind": "rain_gone", "piece_ids": [shell, boots],
        "message": "New forecast: no rain expected now, so you may not need your Black rain shell and Chelsea rain boots."}
    for name, short in (("Black rain shell", "Rain on Thu and Fri"), ("Chelsea rain boots", "For the rainy days")):
        row = item(trip, name)
        # The row keeps the wording it was packed with, and nothing is lost by removing it now.
        assert (row["stale"], row["reason_short"], row["remove_warning"], row["added_by_you"]) == (True, short, None, False)
    assert item(trip, "Black rain shell")["reason"] == RAIN_REASON
    assert item(trip, "Olive softshell")["reason"] == "Light layer for cooler evenings"
    assert [r["stale"] for r in item_rows(trip) if r["piece_id"] in (shell, boots)] == [1, 1]
    assert opened(signed_in, trip) == trip and refresh(signed_in, trip) == trip  # reading again changes nothing
    twin = refresh(signed_in, twin)
    assert twin["forecast_change"]["piece_ids"] == [shell, boots]
    assert cards(signed_in)[0]["card_line"] == "Cool and dry"  # the home card is about the weather only

    # Wrong bodies, someone else, another site: refused, and nothing changes.
    path = f"/api/trips/{trip['id']}/forecast-change"
    before = item_rows(trip)
    for body in ({}, {"action": "maybe"}, {"action": True}, {"action": "keep", "piece_ids": [shell]}):
        response = signed_in.post(path, json=body)
        assert (response.status_code, response.json()) == (400, GENERIC), body
    response = other_user.post(path, json={"action": "remove"})
    assert (response.status_code, response.json()) == (404, NOT_FOUND)
    response = signed_in.post(path, json={"action": "remove"}, headers={"Origin": "https://evil.example"})
    assert (response.status_code, response.json()) == (403, OTHER_SITE)
    assert browser(signed_in).post(path, json={"action": "keep"}).status_code == 401
    assert item_rows(trip) == before

    # "Keep them": they become the user's own pieces and read "Added by you".
    trip = answer(signed_in, trip, "keep")
    assert (trip["forecast_change"], trip["summary"]) == (None, "Cool and dry all trip.")
    assert names(trip) == ["Black rain shell", "Olive softshell"] + SEATTLE_LIST[1:]
    for piece_id, name in ((shell, "Black rain shell"), (boots, "Chelsea rain boots")):
        assert (item(trip, name)["added_by_you"], item(trip, name)["stale"]) == (True, False)
        assert (stored(trip, piece_id)["source"], stored(trip, piece_id)["stale"]) == ("user", 0)
    assert answer(signed_in, trip, "keep") == trip  # nothing is waiting now, so a second click changes nothing
    twin_rows = item_rows(twin)
    assert [r["stale"] for r in twin_rows if r["piece_id"] in (shell, boots)] == [1, 1]
    assert opened(signed_in, twin) == twin

    # A second trip: rain and cold nights, then a dry forecast. "Remove them" takes the three pieces off.
    sky(forecast(date(2026, 12, 15), (45, 35, 0.3), (45, 36, 0.0), (45, 44, 0.2)))
    wet = refresh(signed_in, plan(signed_in, start="2026-12-15", end="2026-12-17"))
    assert {"Black rain shell", "", "Chelsea rain boots"} <= set(names(wet))
    sky(forecast(date(2026, 12, 15), (52, 44, 0.0), (51, 45, 0.0), (50, 43, 0.0)))
    clock.forward(minutes=31)
    dry = refresh(signed_in, wet)
    assert dry["summary"] == "Cool and dry. Rain and cold nights are no longer expected."
    assert dry["forecast_change"] == {
        "kind": "both", "piece_ids": [shell, coat, boots],
        "message": "New forecast: no rain or cold nights expected now, so you may not need your Black rain shell,"
                   " wool coat and Chelsea rain boots."}
    assert next(r for r in dry["items"] if r["piece_id"] == coat)["reason_short"] == "Cold nights Tue and Wed"
    first_trip = item_rows(trip)
    dry = answer(signed_in, dry, "remove")
    assert (dry["forecast_change"], dry["summary"]) == (None, "Cool and dry all trip.")
    assert not {shell, coat, boots} & {r["piece_id"] for r in dry["items"]}
    assert not {shell, coat, boots} & {r["piece_id"] for r in item_rows(dry)}  # deleted, not hidden
    assert item_rows(trip) == first_trip and opened(signed_in, trip) == trip  # the other trips are untouched
    assert item_rows(twin) == twin_rows

    # Removed rows are gone, not markers: when the weather turns back, packing adds them again.
    sky(forecast(date(2026, 12, 15), (45, 35, 0.3), (45, 36, 0.0), (45, 44, 0.2)))
    clock.forward(minutes=31)
    back = refresh(signed_in, dry)
    assert {shell, coat, boots} <= {r["piece_id"] for r in back["items"]}
    assert back["forecast_change"] is None and all(not r["added_by_you"] for r in back["items"])

    # The cold-only wording, which no artboard shows.
    assert wording.forecast_change({"cold"}, ["Wool coat"]) == {
        "kind": "cold_gone", "message": "New forecast: no nights below 40°F now, so you may not need your Wool coat."}
    assert wording.summary_with_change("Rain on Thursday.", "cold_gone") == \
        "Rain on Thursday. Cold nights are no longer expected."


def test_ticked_waiting_piece_leaves_the_banner_and_is_never_removed(signed_in, mine, own, sky, clock):
    own("Olive softshell", "softshell", "medium")
    shell, boots = mine["Black rain shell"], mine["Chelsea rain boots"]
    sky(SEATTLE_DAYS)
    trip = refresh(signed_in, plan(signed_in))
    sky(SEATTLE_DRY)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    assert trip["forecast_change"]["piece_ids"] == [shell, boots]

    # Ticking a waiting piece puts it in the suitcase: the banner stops naming it and the flag is cleared.
    trip = change(signed_in, trip, shell, packed=True)
    assert trip["forecast_change"]["piece_ids"] == [boots]
    assert (item(trip, "Black rain shell")["stale"], stored(trip, shell)["stale"]) == (False, 0)

    # "Remove them" takes only the unticked piece. The ticked one stays.
    trip = answer(signed_in, trip, "remove")
    assert trip["forecast_change"] is None
    assert item(trip, "Black rain shell")["packed"] and boots not in {r["piece_id"] for r in trip["items"]}

    # The rain comes back after packing has stopped picking the ticked shell: no banner, no false summary.
    edit(signed_in, {"id": shell}, waterproof="no")
    sky(SEATTLE_DAYS)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    assert trip["forecast_change"] is None and "no longer expected" not in trip["summary"]
    assert (item(trip, "Black rain shell")["packed"], stored(trip, shell)["stale"]) == (True, 0)


def test_merge_clears_the_flag_on_a_ticked_or_removed_row():
    rows = [{"piece_id": piece_id, "source": "auto", "reason": RAIN_REASON, "stale": 1, "packed": packed,
             "removed": removed} for piece_id, packed, removed in (("ticked", 1, 0), ("removed", 0, 1))]
    cleared = [{"piece_id": "ticked", "reason": RAIN_REASON, "stale": 0}]
    # Rain still gone: the ticked row loses the flag, the removed one keeps it for undo. Neither is deleted.
    assert tripplan.merge(rows, [], (), ()) == {"inserts": [], "updates": cleared, "deletes": []}
    # Rain back: both lose it.
    back = tripplan.merge(rows, [], (date(2026, 12, 10),), ())
    assert back == {"inserts": [], "deletes": [],
                    "updates": cleared + [{"piece_id": "removed", "reason": RAIN_REASON, "stale": 0}]}


def test_added_pieces_are_not_flagged_when_the_forecast_changes(signed_in, mine, own, seattle, sky, clock):
    own("Olive softshell", "softshell", "medium")
    shorts = own("Khaki shorts", "shorts", "light")
    shell, boots = mine["Black rain shell"], mine["Chelsea rain boots"]
    trip = add_to(signed_in, seattle, shorts)
    trip = add_to(signed_in, change(signed_in, trip, shell, removed=True), shell)  # the user's row, with a rain reason
    assert (item(trip, "Black rain shell")["reason"], stored(trip, shell)["source"]) == (RAIN_REASON, "user")

    sky(SEATTLE_DRY)
    clock.forward(minutes=31)
    trip = refresh(signed_in, trip)
    # Only packing's own rain piece waits on the banner. The user's pieces simply stay.
    assert trip["forecast_change"]["piece_ids"] == [boots]
    assert trip["forecast_change"]["message"] == \
        "New forecast: no rain expected now, so you may not need your Chelsea rain boots."
    for name in ("Black rain shell", "Khaki shorts"):
        row = item(trip, name)
        assert (row["stale"], row["added_by_you"], row["reason"]) == (False, True, ""), name
    assert [r["stale"] for r in item_rows(trip) if r["piece_id"] in (shell, shorts)] == [0, 0]

    # Removed from the list, a waiting piece leaves the banner. Undo brings both back.
    trip = change(signed_in, trip, boots, removed=True)
    assert (trip["forecast_change"], trip["summary"]) == (None, "Cool and dry all trip.")
    assert answer(signed_in, trip, "keep") == trip  # the banner's buttons only act on the pieces it names
    assert (stored(trip, boots)["source"], stored(trip, boots)["stale"]) == ("auto", 1)
    trip = change(signed_in, trip, boots, removed=False)
    assert trip["forecast_change"]["piece_ids"] == [boots]
    # Removed and added back, it is the user's piece and no longer waits.
    trip = add_to(signed_in, change(signed_in, trip, boots, removed=True), boots)
    assert trip["forecast_change"] is None and item(trip, "Chelsea rain boots")["added_by_you"] is True
    assert stored(trip, boots)["stale"] == 0
