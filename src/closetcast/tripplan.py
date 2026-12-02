"""The bridge around packing.py: saved pieces in, piece ids out, and the rule that merges a fresh
packing result into a trip's stored list.

packing.py is Vy's file and is used unchanged. It knows items only by their `description`, so each
piece goes in with the description "piece:<id>" and is found again by that token in her output.
No text a user typed passes through her code. Nothing here opens a database connection.
"""
from __future__ import annotations

import re

import packing

from . import closet, wording

TOKEN = re.compile("piece:([0-9a-f]{16})")
COMFORT_REASON = "Extra layer because you run cold"  # ours; wording.REASONS reads it by its first words


def token(piece_id: str) -> str:
    return "piece:" + piece_id


def piece_id_in(text: str) -> str | None:
    """The piece id inside one of packing.py's strings, or None."""
    found = TOKEN.search(text)
    return found.group(1) if found else None


def closet_rows(pieces) -> list[dict]:
    """The closet list build_packing_list takes: packable pieces only, in the order given."""
    return [{"description": token(piece["id"]),
             "category": closet.group(piece["type"]),  # the broad group: outerwear, top, bottom, shoes
             "type": piece["type"],                    # the fine word, which packing reads for "shorts"
             "warmth": piece["warmth"], "waterproof": piece["waterproof"]}
            for piece in pieces if closet.packable(piece)]


def needs(weather: dict) -> tuple[list, list]:
    """(rain_days, cold_days): the dates packing.py says call for rain gear or a warm layer."""
    return packing.weather_needs(weather)  # her thresholds decide; none is copied here


def pack(pieces, weather: dict) -> dict:
    """Run packing.py on the saved pieces (oldest first) and the stored weather.

    Returns {"rain_days", "cold_days", "picked", "alerts", "skipped"}. `picked` is a list of
    {"piece_id", "reason"} in her order. Each alert is {"type", "piece_id", "message"}, where
    `message` is her text and `piece_id` is set only for "check_label".
    """
    rain_days, cold_days = needs(weather)
    result = packing.build_packing_list(closet_rows(pieces), weather)
    picked = [{"piece_id": piece_id_in(row["item"]), "reason": row["reason"]} for row in result["packing_list"]]
    alerts = [{"type": alert["type"], "piece_id": piece_id_in(alert["message"]), "message": alert["message"]}
              for alert in result["alerts"]]
    # Worked out from our own pieces: saved, in a packed group (or with no type yet), and missing a tag.
    skipped = [piece["id"] for piece in pieces
               if closet.group(piece["type"]) != "other" and not closet.packable(piece)]
    return {"rain_days": rain_days, "cold_days": cold_days,
            "picked": [row for row in picked if row["piece_id"]], "alerts": alerts, "skipped": skipped}


def comfort_extra(pieces, picked_ids, runs: str) -> dict | None:
    """One extra layer for someone who said they run cold (profile answer "cold"). None otherwise.

    Our rule, not packing.py's: the first packable thermal piece packing did not pick, else the
    warmest top it did not pick (the oldest one on a tie). "just_right" and "warm" change nothing.
    """
    if runs != "cold":
        return None
    unpicked = [piece for piece in pieces if closet.packable(piece) and piece["id"] not in picked_ids]
    thermal = [piece for piece in unpicked if piece["thermal"]]
    tops = [piece for piece in unpicked if closet.group(piece["type"]) == "top"]
    # max() keeps the first of equal pieces, and `pieces` comes oldest first.
    choice = thermal[0] if thermal else max(tops, key=lambda p: closet.WARMTHS.index(p["warmth"]), default=None)
    return {"piece_id": choice["id"], "reason": COMFORT_REASON} if choice else None


def gone(reason: str, rain_days, cold_days) -> list[str]:
    """The weather a row was packed for that the trip no longer has: "rain", "cold", both or neither.

    A row with a rain reason always dates from a merge when rain was expected, so nothing about
    the old forecast needs storing.
    """
    classes = wording.classify(reason)
    return [kind for kind, days in (("rain", rain_days), ("cold", cold_days)) if kind in classes and not days]


def merge(rows, picked, rain_days=(), cold_days=()) -> dict:
    """What to change so a trip's stored rows match a fresh packing result.

    rows: the trip's trip_items rows. picked: [{"piece_id", "reason"}] from pack(), plus any extra.
    rain_days, cold_days: what the trip's weather calls for now (empty means none).
    Returns {"inserts": [{"piece_id", "reason"}], "updates": [{"piece_id", "reason", "stale"}],
    "deletes": [piece_id]}. It is all empty when nothing needs to change, so merging twice is safe.
    """
    stored = {row["piece_id"]: row for row in rows}
    fresh = {row["piece_id"]: row["reason"] for row in picked}
    # A picked piece with no row yet joins the list as packing's own ("auto") row.
    inserts = [{"piece_id": piece_id, "reason": reason} for piece_id, reason in fresh.items()
               if piece_id not in stored]
    updates, deletes = [], []
    for piece_id, row in stored.items():
        if piece_id in fresh:
            # Picked: its reason is refreshed. `removed` and `source` are the user's and stay as they are.
            if row["reason"] != fresh[piece_id] or row["stale"]:
                updates.append({"piece_id": piece_id, "reason": fresh[piece_id], "stale": 0})
        elif row["source"] == "user":
            # The user's own piece always stays and never waits on the banner. With no reason it reads "Added by you".
            # (A user row can only be stale if it was a waiting packing row, so it still has a reason to clear.)
            if row["reason"]:
                updates.append({"piece_id": piece_id, "reason": "", "stale": 0})
        elif row["removed"] or row["packed"]:
            # A removed row stays as a marker, so the piece is not added back, and a ticked row
            # stays because it is already in the suitcase. A ticked row never waits on the banner.
            # A removed row keeps its flag, so undo brings the banner back, until the weather returns.
            if row["stale"] and (row["packed"] or not gone(row["reason"], rain_days, cold_days)):
                updates.append({"piece_id": piece_id, "reason": row["reason"], "stale": 0})
        elif gone(row["reason"], rain_days, cold_days):
            # Packed for rain or cold that is no longer forecast: it waits for the user's answer
            # on the "New forecast" banner instead of vanishing.
            if not row["stale"]:
                updates.append({"piece_id": piece_id, "reason": row["reason"], "stale": 1})
        else:
            # Any other packing row it no longer picks goes. That includes a waiting row whose
            # weather has come back while packing picked another piece for it.
            deletes.append(piece_id)
    return {"inserts": inserts, "updates": updates, "deletes": deletes}
