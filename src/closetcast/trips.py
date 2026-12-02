"""Trip routes: plan a trip, list trips, open one, re-check its weather, edit its packing list.

A trip stores the place the user picked, the last weather result and one row per piece on its
list (trip_items). Every read of a trip that has weather merges packing.py's fresh picks into
those rows (tripplan.merge), so ticks, added pieces and removed pieces survive a new forecast.
Weather is fetched in one place only, POST /api/trips/{id}/refresh.
A piece packed for rain or cold that a new forecast drops waits on the "New forecast" banner
until POST /api/trips/{id}/forecast-change answers "keep" or "remove".
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import auth, closet, db, pieces, places, tripplan, web, wording
from .web import ApiError

# Every write on this router is refused when it comes from another site's page.
router = APIRouter(dependencies=[Depends(web.same_origin)])

TRIP_LIMIT = 20          # upcoming trips per account. It bounds weather calls and rows.
MAX_TRIP_DAYS = 30
MAX_DAYS_AHEAD = 365
RECHECK_MINUTES = 30     # a weather snapshot younger than this is not fetched again
ATTRIBUTION = "Weather data by Open-Meteo"
NO_CLOSET = "Add a few pieces first so we can pack from your closet."
BAD_DATE = "Dates must look like 2026-12-05."

TRIP_COLUMNS = ("id, user_id, city_name, admin1, latitude, longitude, timezone, start_date, end_date,"
                " weather_json, weather_fetched_at, created_at")
# The only columns PATCH .../items/{piece_id} can write. The SQL is built from this tuple, never from the body's keys.
ITEM_COLUMNS = ("packed", "removed")
DATE_SHAPE = re.compile("[0-9]{4}-[0-9]{2}-[0-9]{2}")


class Place(BaseModel):
    """The city the user picked. A broken rule here gets the generic 400, like any wrong shape."""

    # Extra keys are ignored, so a suggestion from GET /api/places can be sent back as it came.
    model_config = ConfigDict(extra="ignore", strict=True, str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=places.MAX_TEXT)
    admin1: str = Field("", max_length=places.MAX_TEXT)
    latitude: float = Field(ge=-90, le=90)      # NaN and Infinity fail these two checks as well
    longitude: float = Field(ge=-180, le=180)
    timezone: str = Field(max_length=64)

    @field_validator("timezone")
    @classmethod
    def zone_python_knows(cls, value: str) -> str:
        if places.known_zone(value) != value:  # "today" for the trip is worked out in this zone
            raise ValueError("unknown time zone")
        return value


class NewTrip(web.Body):
    place: Place
    start: str
    end: str


class AddItems(web.Body):
    piece_ids: list[str]


class ForecastAnswer(web.Body):
    action: Literal["keep", "remove"]


class ItemEdit(web.Body):
    # The defaults are never read: model_dump(exclude_unset=True) keeps only the keys that were sent.
    packed: bool = False
    removed: bool = False


# ---- dates ----

def read_date(text: str) -> date:
    try:
        if not DATE_SHAPE.fullmatch(text):  # fromisoformat alone also takes "20261205"
            raise ValueError(text)
        return date.fromisoformat(text)
    except ValueError:
        raise ApiError(400, BAD_DATE) from None


def check_dates(start: date, end: date, today: date) -> None:
    """`today` is today in the trip's city."""
    if end < start:
        raise ApiError(400, "The end date is before the start date.")
    if start < today:
        raise ApiError(400, "Those dates are in the past.")
    if (end - start).days + 1 > MAX_TRIP_DAYS:
        raise ApiError(400, f"Trips can be up to {MAX_TRIP_DAYS} days long.")
    if (start - today).days > MAX_DAYS_AHEAD:
        raise ApiError(400, "Pick dates within the next year.")


def trip_dates(trip: dict) -> list[date]:
    """Every day of the trip, first to last."""
    start, end = date.fromisoformat(trip["start_date"]), date.fromisoformat(trip["end_date"])
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def days_away(trip: dict, today: date) -> int:
    """0 is today. Negative means the trip is under way."""
    return (date.fromisoformat(trip["start_date"]) - today).days


# ---- reading ----

def get_trip(conn, user_id: str, trip_id: str) -> dict:
    """One of the user's own trips. Someone else's trip is answered exactly like a missing one."""
    row = None
    if pieces.is_id(trip_id):  # odd path text never reaches the database
        row = conn.one("SELECT " + TRIP_COLUMNS + " FROM trips WHERE id = ? AND user_id = ?", [trip_id, user_id])
    if row is None:
        raise ApiError(404, pieces.NOT_FOUND)
    return row


def upcoming_trips(conn, user_id: str) -> list[dict]:
    """The user's trips whose end date has not passed, soonest first. Finished trips are kept but not listed."""
    rows = conn.all("SELECT " + TRIP_COLUMNS + " FROM trips WHERE user_id = ?"
                    " ORDER BY start_date, created_at, id", [user_id])
    # "Passed" is judged in each trip's own time zone, so it is checked here and not in SQL.
    return [row for row in rows if row["end_date"] >= db.today_in(row["timezone"]).isoformat()]


def item_rows(conn, trip: dict) -> list[dict]:
    """The trip's stored list, removed rows included. The join is the ownership check:
    a row counts only when its piece belongs to the trip's owner."""
    return conn.all(
        "SELECT trip_items.piece_id, trip_items.source, trip_items.removed, trip_items.packed,"
        " trip_items.stale, trip_items.reason, trip_items.position"
        " FROM trip_items JOIN pieces ON pieces.id = trip_items.piece_id"
        " WHERE trip_items.trip_id = ? AND pieces.user_id = ?"
        " ORDER BY trip_items.position, trip_items.piece_id", [trip["id"], trip["user_id"]])


def stored_weather(trip: dict) -> dict | None:
    """The trip's last good weather result, {"source", "days"}, or None before the first one."""
    return json.loads(trip["weather_json"]) if trip["weather_json"] else None


# ---- the weather ----

def should_fetch(trip: dict, now: datetime, today: date) -> bool:
    """True when a refresh should ask for weather. `today` is today in the trip's city."""
    if not trip["weather_json"]:
        return True
    if date.fromisoformat(trip["start_date"]) < today:
        return False  # the trip has started, so the list is no longer changed under the traveller
    # Times are stored in one fixed text format, so comparing the text compares the times.
    return trip["weather_fetched_at"] < db.iso(now - timedelta(minutes=RECHECK_MINUTES))


def fetch_weather(trip: dict) -> dict | None:
    """Ask the weather service. None on any failure. Call this with no database connection open."""
    try:
        start, end = date.fromisoformat(trip["start_date"]), date.fromisoformat(trip["end_date"])
        found = places.weather_for(trip, start, end, db.today_in(trip["timezone"]))
        tripplan.needs(found)  # an answer packing.py cannot read is refused here, before it is stored
        return found
    except Exception:
        # Whatever went wrong (the service is down, or it sent something odd), the trip page
        # shows "Couldn't get the weather right now" and offers "Try again".
        return None


# ---- the stored list ----

def write_changes(conn, trip_id: str, rows: list[dict], changes: dict) -> None:
    """Apply what tripplan.merge worked out."""
    position = max([row["position"] for row in rows], default=0)
    for new in changes["inserts"]:
        position += 1  # a new row goes after everything already on the trip
        # DO NOTHING: two requests reading one trip at the same moment both try this insert.
        conn.run("INSERT INTO trip_items (trip_id, piece_id, source, reason, position) VALUES (?, ?, 'auto', ?, ?)"
                 " ON CONFLICT (trip_id, piece_id) DO NOTHING", [trip_id, new["piece_id"], new["reason"], position])
    for change in changes["updates"]:
        conn.run("UPDATE trip_items SET reason = ?, stale = ? WHERE trip_id = ? AND piece_id = ?",
                 [change["reason"], change["stale"], trip_id, change["piece_id"]])
    for piece_id in changes["deletes"]:
        # The conditions repeat the merge rule, in case the row was ticked or kept a moment ago.
        conn.run("DELETE FROM trip_items WHERE trip_id = ? AND piece_id = ?"
                 " AND source = 'auto' AND removed = 0 AND packed = 0", [trip_id, piece_id])


def sync(conn, user: dict, trip: dict) -> dict:
    """Merge packing's fresh picks into the trip's stored list, then return the trip JSON.

    Runs on every read of a trip. Without a weather snapshot there is nothing to pack from,
    so the list is returned as stored.
    """
    saved = pieces.list_pieces(conn, user["id"], "saved")  # oldest first, the order packing.py picks in
    weather = stored_weather(trip)
    plan = None
    if weather:
        plan = tripplan.pack(saved, weather)
        # The run-cold layer joins packing's picks before the merge, so a new profile answer
        # adds or drops it on the next read like any other pick.
        extra = tripplan.comfort_extra(saved, {pick["piece_id"] for pick in plan["picked"]}, user["runs"])
        if extra:
            plan["picked"].append(extra)
        rows = item_rows(conn, trip)
        changes = tripplan.merge(rows, plan["picked"], plan["rain_days"], plan["cold_days"])
        write_changes(conn, trip["id"], rows, changes)
    return trip_json(trip, db.today_in(trip["timezone"]), saved, item_rows(conn, trip), weather, plan)


# ---- JSON shapes ----

def place_label(trip: dict) -> str:
    """ "Seattle, Washington"."""
    return ", ".join(part for part in (trip["city_name"], trip["admin1"]) if part)


def item_json(row: dict, piece: dict, dates: list[date], warn: dict | None) -> dict:
    """One row of the list. `warn` is {"rain_days", "typical"} while packing.py picks this piece, else None."""
    reason = row["reason"]
    warning = None
    # Asked only while packing still picks the piece for the weather. A ticked row from an older
    # forecast keeps its reason, but removing it no longer leaves the traveller without anything.
    if warn and not row["stale"]:
        warning = wording.remove_warning(reason, dates, warn["rain_days"], warn["typical"])
    return {
        "piece_id": piece["id"], "name": piece["name"], "type": piece["type"],
        "group": closet.group(piece["type"]), "photo_url": closet.photo_url(piece["id"]),
        "warmth": piece["warmth"], "waterproof": piece["waterproof"], "needs_check": closet.needs_check(piece),
        "packed": bool(row["packed"]),
        # The user's own row reads "Added by you" only while packing does not pick the piece too.
        "added_by_you": row["source"] == "user" and not reason,
        "stale": bool(row["stale"]),
        "reason": reason,  # packing.py's exact text
        "reason_short": wording.short_reason(reason, dates),
        "why": wording.why(reason),
        "remove_warning": warning,
    }


def alert_json(alert: dict, by_id: dict, weather: dict, plan: dict) -> dict:
    """Whether an alert exists is packing.py's decision. Only the wording is ours."""
    if alert["type"] == "check_label":
        name = by_id[alert["piece_id"]]["name"]  # the user's own text joins the sentence here, after packing.py
        message = wording.check_label_message(alert["message"], tripplan.token(alert["piece_id"]), name)
        return {"type": "check_label", "piece_id": alert["piece_id"], "message": message}
    message = wording.alert_message(alert["type"], weather, plan["rain_days"], plan["cold_days"])
    return {"type": alert["type"], "piece_id": None, "message": message}


def weather_part(saved: list[dict], by_id: dict, weather: dict | None, plan: dict | None) -> dict:
    """The fields that need a weather snapshot. Before the first one they are empty."""
    if not weather:
        return {"weather_status": "unavailable", "source": None, "summary": "", "lowest_low_f": None,
                "days": [], "alerts": [], "skipped": [], "basics_message": None}
    rain_days, cold_days = plan["rain_days"], plan["cold_days"]
    # Built from the closet, not the list: removing shoes from one trip does not ask for more shoes.
    groups = {closet.group(piece["type"]) for piece in saved if closet.packable(piece)}
    return {
        "weather_status": "ready", "source": weather["source"],
        "summary": wording.summary(weather, rain_days, cold_days),
        "lowest_low_f": wording.lowest_low(weather),
        "days": wording.day_cards(weather, rain_days, cold_days),
        "alerts": [alert_json(alert, by_id, weather, plan) for alert in plan["alerts"]],
        "skipped": [{"piece_id": piece_id, "name": by_id[piece_id]["name"]} for piece_id in plan["skipped"]],
        "basics_message": wording.basics_message(groups),
    }


def forecast_change_json(visible: list[dict], by_id: dict, plan: dict | None) -> dict | None:
    """The I19 banner, or None when no row is waiting. Names follow the list's own order."""
    if not plan:
        return None
    # Guard: only unticked rows whose weather really is gone, so the banner never names a piece rain still needs.
    waiting = [row for row in visible if row["stale"] and not row["packed"]
               and tripplan.gone(row["reason"], plan["rain_days"], plan["cold_days"])]
    if not waiting:
        return None
    kinds = {kind for row in waiting for kind in tripplan.gone(row["reason"], plan["rain_days"], plan["cold_days"])}
    # A piece with no name is called by its type ("your rain jacket").
    names = [by_id[row["piece_id"]]["name"] or by_id[row["piece_id"]]["type"] for row in waiting]
    banner = wording.forecast_change(kinds, names)
    return {"kind": banner["kind"], "piece_ids": [row["piece_id"] for row in waiting], "message": banner["message"]}


def trip_json(trip: dict, today: date, saved: list[dict], rows: list[dict],
              weather: dict | None, plan: dict | None) -> dict:
    by_id = {piece["id"]: piece for piece in saved}
    visible = [row for row in rows if not row["removed"] and row["piece_id"] in by_id]
    # Outerwear first. The sort is stable, so inside a group the rows keep the position, piece_id order they came in.
    visible.sort(key=lambda row: closet.GROUP_ORDER.index(closet.group(by_id[row["piece_id"]]["type"])))
    dates = trip_dates(trip)
    picked = {pick["piece_id"] for pick in plan["picked"]} if plan else set()
    warn = {"rain_days": plan["rain_days"], "typical": wording.is_typical(weather)} if plan else None
    weather_fields = weather_part(saved, by_id, weather, plan)
    change = forecast_change_json(visible, by_id, plan)
    if change:
        weather_fields["summary"] = wording.summary_with_change(weather_fields["summary"], change["kind"])
    return {
        "id": trip["id"], "place_label": place_label(trip), "city_name": trip["city_name"],
        "start": trip["start_date"], "end": trip["end_date"], "days_away": days_away(trip, today),
        **weather_fields,
        "forecast_change": change,  # the I19 banner, or None
        "items": [item_json(row, by_id[row["piece_id"]], dates, warn if row["piece_id"] in picked else None)
                  for row in visible],
        "counts": {"pieces": len(visible), "packed": sum(1 for row in visible if row["packed"])},
        "attribution": ATTRIBUTION,
    }


def card_json(trip: dict, today: date) -> dict:
    """One trip on the home page. It needs the weather but not the packing list."""
    weather = stored_weather(trip)
    rain_days, cold_days = tripplan.needs(weather) if weather else ([], [])
    kind = wording.kind(weather, rain_days, cold_days)
    away = days_away(trip, today)
    return {
        "id": trip["id"], "place_label": place_label(trip),
        "start": trip["start_date"], "end": trip["end_date"], "days_away": away, "kind": kind,
        "card_line": wording.card_line(weather, rain_days, cold_days),
        "headline": wording.headline(trip["city_name"], away, kind),
    }


# ---- endpoints ----

@router.post("/api/trips", status_code=201)
def create_trip(body: NewTrip, user: dict = Depends(auth.require_user)):
    """Save the trip. No weather call here: the page calls refresh next, and can call it again if it fails."""
    place = body.place
    start, end = read_date(body.start), read_date(body.end)
    check_dates(start, end, db.today_in(place.timezone))
    with db.connect() as conn:
        saved = conn.one("SELECT COUNT(*) AS n FROM pieces WHERE user_id = ? AND status = 'saved'", [user["id"]])
        if saved["n"] == 0:
            raise ApiError(400, NO_CLOSET)
        if len(upcoming_trips(conn, user["id"])) >= TRIP_LIMIT:
            raise ApiError(400, f"You have {TRIP_LIMIT} trips saved. Delete one to plan another.")
        trip_id = db.new_id()
        conn.run(
            "INSERT INTO trips (id, user_id, city_name, admin1, latitude, longitude, timezone,"
            " start_date, end_date, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [trip_id, user["id"], place.name, place.admin1, place.latitude, place.longitude, place.timezone,
             start.isoformat(), end.isoformat(), db.iso(db.now())])
        return {"trip": sync(conn, user, get_trip(conn, user["id"], trip_id))}


@router.get("/api/trips")
def get_trips(user: dict = Depends(auth.require_user)):
    with db.connect() as conn:
        trips = upcoming_trips(conn, user["id"])
    return {"trips": [card_json(trip, db.today_in(trip["timezone"])) for trip in trips]}


@router.get("/api/trips/{trip_id}")
def open_trip(trip_id: str, user: dict = Depends(auth.require_user)):
    """No weather call. The list is merged again with the closet as it is now."""
    with db.connect() as conn:
        return {"trip": sync(conn, user, get_trip(conn, user["id"], trip_id))}


@router.post("/api/trips/{trip_id}/refresh")
def refresh_trip(trip_id: str, user: dict = Depends(auth.require_user)):
    """Fetch the weather when it is due, then return the trip. A failed fetch still answers 200."""
    with db.connect() as conn:
        trip = get_trip(conn, user["id"], trip_id)
    # The connection is closed here: the weather call can take many seconds.
    found = None
    if should_fetch(trip, db.now(), db.today_in(trip["timezone"])):
        found = fetch_weather(trip)
    with db.connect() as conn:
        if found:
            conn.run("UPDATE trips SET weather_json = ?, weather_fetched_at = ? WHERE id = ? AND user_id = ?",
                     [json.dumps(found), db.iso(db.now()), trip_id, user["id"]])
        return {"trip": sync(conn, user, get_trip(conn, user["id"], trip_id))}


@router.delete("/api/trips/{trip_id}")
def delete_trip(trip_id: str, user: dict = Depends(auth.require_user)):
    """The trip and its list go (ON DELETE CASCADE). The closet is untouched."""
    with db.connect() as conn:
        get_trip(conn, user["id"], trip_id)  # 404 when it is missing or not theirs
        conn.run("DELETE FROM trips WHERE id = ? AND user_id = ?", [trip_id, user["id"]])
    return {"ok": True}


@router.post("/api/trips/{trip_id}/items")
def add_items(trip_id: str, body: AddItems, user: dict = Depends(auth.require_user)):
    """Add pieces from the closet. They stay on the list whatever the forecast does."""
    wanted = list(dict.fromkeys(body.piece_ids))  # the same id twice counts once
    with db.connect() as conn:
        trip = get_trip(conn, user["id"], trip_id)
        mine = conn.all("SELECT id FROM pieces WHERE user_id = ? AND status = 'saved' ORDER BY created_at, id",
                        [user["id"]])
        # Checked before anything is written: one id that is not theirs refuses the whole call.
        if not set(wanted) <= {piece["id"] for piece in mine}:
            raise ApiError(404, pieces.NOT_FOUND)
        rows = item_rows(conn, trip)
        stored = {row["piece_id"]: row for row in rows}
        position = max([row["position"] for row in rows], default=0)
        for piece_id in wanted:
            if piece_id not in stored:
                position += 1
                conn.run("INSERT INTO trip_items (trip_id, piece_id, source, position) VALUES (?, ?, 'user', ?)"
                         " ON CONFLICT (trip_id, piece_id) DO NOTHING", [trip_id, piece_id, position])
            elif stored[piece_id]["removed"]:
                # Removed earlier, wanted back: from now on it is the user's row and always stays.
                conn.run("UPDATE trip_items SET removed = 0, source = 'user' WHERE trip_id = ? AND piece_id = ?",
                         [trip_id, piece_id])
            # A piece already on the visible list is left as it is.
        return {"trip": sync(conn, user, trip)}


@router.patch("/api/trips/{trip_id}/items/{piece_id}")
def edit_item(trip_id: str, piece_id: str, body: ItemEdit, user: dict = Depends(auth.require_user)):
    """Tick ({"packed": true}), remove ({"removed": true}) or undo ({"removed": false})."""
    changes = body.model_dump(exclude_unset=True)
    columns = [c for c in ITEM_COLUMNS if c in changes]
    with db.connect() as conn:
        trip = get_trip(conn, user["id"], trip_id)
        # The id is compared with the trip's own rows, so nobody else's piece can match.
        if not any(row["piece_id"] == piece_id for row in item_rows(conn, trip)):
            raise ApiError(404, pieces.NOT_FOUND)
        if columns:
            # A removed row stays as a marker: packing does not add the piece back, and undo restores it in place.
            conn.run("UPDATE trip_items SET " + ", ".join(c + " = ?" for c in columns)
                     + " WHERE trip_id = ? AND piece_id = ?", [changes[c] for c in columns] + [trip_id, piece_id])
        return {"trip": sync(conn, user, trip)}


@router.post("/api/trips/{trip_id}/forecast-change")
def answer_forecast_change(trip_id: str, body: ForecastAnswer, user: dict = Depends(auth.require_user)):
    """The I19 banner's two buttons. "keep": the waiting pieces become the user's own and stay.
    "remove": they leave the list, and packing can add them again if the weather turns back."""
    with db.connect() as conn:
        trip = get_trip(conn, user["id"], trip_id)
        # Only rows the banner names: visible, waiting, and (through the join) the trip owner's pieces.
        waiting = [row["piece_id"] for row in item_rows(conn, trip)
                   if row["stale"] and not row["removed"] and not row["packed"]]
        for piece_id in waiting:
            # The conditions repeat the read, in case the row was ticked in another tab a moment ago.
            if body.action == "keep":
                conn.run("UPDATE trip_items SET source = 'user', stale = 0 WHERE trip_id = ? AND piece_id = ?"
                         " AND stale = 1", [trip_id, piece_id])
            else:
                conn.run("DELETE FROM trip_items WHERE trip_id = ? AND piece_id = ?"
                         " AND stale = 1 AND packed = 0 AND removed = 0", [trip_id, piece_id])
        # With nothing waiting (a second click, say) nothing changes and the trip comes back as it is.
        return {"trip": sync(conn, user, trip)}
