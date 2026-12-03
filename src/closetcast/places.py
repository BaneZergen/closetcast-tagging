"""City search for the trip form, and the weather for a place the user already picked.

weather.py is Vy's file and is not changed. Its functions are called through the module
(`weather.fetch`, `weather.get_forecast`), so the tests can replace them.
"""
from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo

import weather
from fastapi import APIRouter, Depends

from . import auth, db, web
from .web import ApiError

router = APIRouter(dependencies=[Depends(web.same_origin)])

LOOKUP_DOWN = "Couldn't look up cities right now. Please try again."
MAX_TEXT = 100  # the longest city or state name a trip stores


def known_zone(name) -> str:
    """The time zone name when Python knows it, otherwise UTC, so "today" can always be worked out."""
    try:
        ZoneInfo(name)
    except Exception:  # missing, empty, or a zone this Python has no data for
        return "UTC"
    return name


def forecast_until(today: date) -> date:
    """The last day the live forecast covers. Today counts as day 1."""
    return today + timedelta(days=weather.FORECAST_DAYS - 1)


# Real cities and towns. Leaves out parts of a city (PPLX, e.g. "Bach Mai, Hanoi"), localities, ruins and the like.
TOWN_CODES = {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5", "PPLC", "PPLG", "PPLS"}


def is_town(result: dict) -> bool:
    """A city or town, not a county, a neighborhood or an airport of that name."""
    return (str(result.get("feature_code") or "") in TOWN_CODES
            and bool(result.get("name")) and "latitude" in result and "longitude" in result)


def in_us(result: dict) -> bool:
    """ClosetCast plans US trips only: the packing results were tested on US cities (Dec 2, 2026)."""
    return str(result.get("country_code") or "").upper() == "US"


def place_json(result: dict) -> dict:
    """One geocoder result as a suggestion. The front end sends it back when the trip is created."""
    name = str(result["name"])[:MAX_TEXT]
    admin1 = str(result.get("admin1") or "")[:MAX_TEXT]
    zone = known_zone(result.get("timezone"))
    today = db.today_in(zone)
    return {
        # "Portland, Oregon", the way weather sites show US cities
        "label": ", ".join(part for part in [name, admin1] if part),
        "name": name, "admin1": admin1,
        "latitude": result["latitude"], "longitude": result["longitude"], "timezone": zone,
        "today": today.isoformat(),  # the calendar disables earlier days
        "forecast_until": forecast_until(today).isoformat(),
    }


# Two-letter codes people type after a US city ("Portland, ME"). The geocoder only gives the full name.
STATE_CODES = dict(reversed(pair.split(":")) for pair in (
    "al:alabama ak:alaska az:arizona ar:arkansas ca:california co:colorado ct:connecticut de:delaware "
    "dc:districtofcolumbia fl:florida ga:georgia hi:hawaii id:idaho il:illinois in:indiana ia:iowa "
    "ks:kansas ky:kentucky la:louisiana me:maine md:maryland ma:massachusetts mi:michigan mn:minnesota "
    "ms:mississippi mo:missouri mt:montana ne:nebraska nv:nevada nh:newhampshire nj:newjersey "
    "nm:newmexico ny:newyork nc:northcarolina nd:northdakota oh:ohio ok:oklahoma or:oregon "
    "pa:pennsylvania ri:rhodeisland sc:southcarolina sd:southdakota tn:tennessee tx:texas ut:utah "
    "vt:vermont va:virginia wa:washington wv:westvirginia wi:wisconsin wy:wyoming").split())


def squash(text) -> str:
    """Lower-case with spaces removed, so "new york" and "NewYork" compare equal."""
    return str(text or "").lower().replace(" ", "")


def matches(result: dict, wanted: list[str]) -> bool:
    """True when every part typed after the city ("Maine", "ME", "US") starts the state, country or code."""
    admin1 = squash(result.get("admin1"))
    names = [admin1, squash(result.get("country")), squash(result.get("country_code"))]
    if names[2] == "us":
        names.append(STATE_CODES.get(admin1, ""))  # "me" for Maine
    return all(any(name.startswith(part) for name in names if name) for part in wanted)


def search(q: str, count: int = 5) -> tuple[list[dict], bool]:
    """Up to `count` US towns matching what the user has typed, and whether only places abroad matched.
    One geocoder call."""
    # The geocoder matches the city name alone, so "Portland, Maine" is sent as "Portland" and
    # the text after the first comma narrows the answers here.
    name, _, rest = q.partition(",")
    name, wanted = name.strip(), [squash(part) for part in rest.split(",") if squash(part)]
    if len(name) < 2:
        return [], False  # ", Maine" names no city
    # Ask for 50: towns abroad, counties and neighborhoods are dropped, and a state typed narrows it further.
    data = weather.fetch(weather.GEO_URL, {"name": name, "count": 50, "language": "en", "format": "json"})
    if not isinstance(data, dict):  # JSON, but not the object the geocoder normally sends
        raise weather.WeatherUnavailable("unexpected geocoder answer")
    towns = [result for result in data.get("results") or [] if is_town(result)]
    us = [result for result in towns if in_us(result) and matches(result, wanted)]
    us.sort(key=lambda result: -(result.get("population") or 0))  # bigger cities first; ties keep the geocoder's order
    # The note is only for a place that exists abroad and nowhere in the US ("Hanoi"), not a typo in the state.
    abroad_only = not any(in_us(result) for result in towns) and any(not in_us(result) for result in towns)
    return [place_json(result) for result in us[:count]], abroad_only


def weather_for(place: dict, start: date, end: date, today: date) -> dict:
    """{"source", "days"} for stored coordinates. The same steps as weather.get_trip_weather.

    Her function looks the city up again from its name and takes the first match, so it cannot
    keep the suggestion the user picked. `place` needs "latitude" and "longitude"; a trip row has both.
    """
    lat, lon = place["latitude"], place["longitude"]
    n_days = (end - start).days + 1
    # Use the forecast only if it covers every trip day with no missing values.
    if end <= forecast_until(today):
        days = weather.get_forecast(lat, lon, start, end)
        if len(days) >= n_days and not any(d["rain_in"] is None or d["low_f"] is None for d in days):
            return {"source": "forecast", "days": days}
    # Otherwise use typical weather for the whole trip.
    return {"source": "typical", "days": weather.get_typical(lat, lon, start, end, today)}


@router.get("/api/places")
def get_places(q: str = "", user: dict = Depends(auth.require_user)):
    q = q.strip()
    if not 2 <= len(q) <= 80:
        return {"places": []}  # too short to search or too long to be a city: no geocoder call
    try:
        found, abroad_only = search(q)
        return {"places": found, "outside_us": True} if abroad_only else {"places": found}
    except weather.WeatherUnavailable:
        raise ApiError(503, LOOKUP_DOWN, retry=True) from None
