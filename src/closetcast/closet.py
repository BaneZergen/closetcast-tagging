"""Piece logic for the closet: the photo check, the display JPEG, names, groups, flags, edit rules, JSON.

Nothing here opens a database connection or calls Claude. Only `counts` is handed a connection.
"""
from __future__ import annotations

import io
import json
import re

from PIL import Image, ImageOps

from . import images  # noqa: F401  (importing it teaches Pillow to open iPhone HEIC photos)
from . import schema, wardrobe, web
from .web import ApiError

DISPLAY_SIDE = 600             # long side of the photo we keep, in pixels
PIECE_LIMIT = 100              # pieces per account, drafts included
SITE_PIECE_LIMIT = 4000        # pieces on the whole site, so photos stay inside the free database
MAX_PHOTO_BYTES = 4_000_000    # Vercel rejects request bodies over 4.5 MB (the same number as in api.py)
MAX_PIXELS = 50_000_000        # just above a 48 MP phone photo
FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "HEIF"}  # MPO is a phone JPEG with extra frames, HEIF is HEIC
# The only Pillow readers an upload may reach. Pillow has about 40 more (TIFF, GIF, PSD and so on).
# MPO is not listed because the JPEG reader opens it, and Pillow has no reader under that name.
OPEN_AS = ["JPEG", "PNG", "WEBP", "HEIF"]
NAME_LIMIT = 30

NO_PHOTO = "No photo was sent."
TOO_LARGE = "That photo is too large. Try a smaller one."
WRONG_TYPE = "That file type isn't supported. Use jpg, png, heic or webp."

WARMTHS = ("light", "medium", "heavy")  # what a person can pick. The tagger's "n/a" is not offered.
RUNS = ["cold", "just_right", "warm"]   # the same three answers PATCH /api/me accepts
GROUP_ORDER = ("outerwear", "top", "bottom", "shoes", "other", "")  # "" is a piece with no type yet

# field -> (the values an edit may set, the message when it sets anything else)
EDIT_RULES = {
    "type": (schema.CATEGORIES + [""], "Pick a type from the list."),
    "warmth": (list(WARMTHS) + [""], "Pick Light, Medium or Heavy."),
    "waterproof": (schema.WATERPROOF + [""], "Pick Yes, No or Not sure."),
}


# ---- the uploaded photo ----

def check_size(body: bytes) -> None:
    if not body:
        raise ApiError(400, NO_PHOTO)
    if len(body) > MAX_PHOTO_BYTES:
        raise ApiError(413, TOO_LARGE)


def check_image(body: bytes) -> None:
    """Refuse a file that is not an accepted photo. Reads the header only: no pixel is decoded."""
    try:
        with Image.open(io.BytesIO(body), formats=OPEN_AS) as img:
            kind, (width, height) = img.format, img.size
    except Image.DecompressionBombError:  # Pillow's own ceiling, far above ours
        raise ApiError(413, TOO_LARGE) from None
    except Exception:
        raise ApiError(415, WRONG_TYPE) from None
    if kind not in FORMATS:
        raise ApiError(415, WRONG_TYPE)
    if width * height > MAX_PIXELS:
        raise ApiError(413, TOO_LARGE)


def display_jpeg(body: bytes, side: int = DISPLAY_SIDE, square: bool = False) -> bytes:
    """The small upright JPEG we store and show. The uploaded original is not kept."""
    check_image(body)
    try:
        img = Image.open(io.BytesIO(body), formats=OPEN_AS)
        # Shrink before rotating, so only one full-size decode is ever in memory.
        if square:
            img = ImageOps.fit(img, (side, side))  # centre crop, for the profile picture
        else:
            img.thumbnail((side, side))
        img = ImageOps.exif_transpose(img).convert("RGB")  # phones store the rotation in EXIF
        # Saving a new JPEG leaves out EXIF, so the phone's location is gone. This drops the rest
        # of the original's metadata too (Pillow would otherwise copy a JPEG comment across).
        img.info.clear()
        out = io.BytesIO()
        img.save(out, "JPEG", quality=80)
        return out.getvalue()
    except Exception:
        # A file whose header looked fine but whose data is broken. No decoder error reaches the 500 handler.
        raise ApiError(415, WRONG_TYPE) from None


# ---- starting values from the tagger ----

def short_name(description) -> str:
    """ "olive softshell jacket with a hood" -> "Olive softshell jacket". May be empty."""
    if not isinstance(description, str):
        return ""
    # Keep the text before the first " with ", comma or bracket.
    text = " ".join(re.split(r" with |[,(\[]", description, maxsplit=1)[0].split())
    if len(text) > NAME_LIMIT:
        # Cut at the last space that fits. A single very long word is cut mid-word.
        head = text[:NAME_LIMIT + 1]
        text = head.rsplit(" ", 1)[0] if " " in head else head[:NAME_LIMIT]
    return text[:1].upper() + text[1:]


def from_tagger(result: dict) -> dict:
    """Column values for a new piece, from one tag_photo result."""
    item = wardrobe.to_item(0, "", result)  # the same flattening as the hand-off records
    name = short_name(item["description"])
    answer = {"valid": item["valid"], "labels": result.get("labels") or {}, "errors": item["errors"],
              "model": result.get("model"), "prompt_version": result.get("prompt_version")}
    return {
        "name": name if web.storable(name) else "",  # Postgres cannot store every character a model can write
        "type": item["category"], "warmth": item["warmth"], "waterproof": item["waterproof"],
        "checked": not item["needs_review"],
        "tagger_json": json.dumps(answer),  # written once and never edited
    }


def tagger_answer(piece: dict) -> dict:
    return json.loads(piece["tagger_json"])


def evidence(piece: dict) -> str:
    """The tagger's "why we think so". Empty when its answer failed the check."""
    answer = tagger_answer(piece)
    text = answer["labels"].get("evidence") if answer["valid"] else ""
    # Half of an emoji (a lone surrogate) cannot be sent as UTF-8, and one such piece would break the whole list.
    return text if isinstance(text, str) and web.storable(text) else ""


# ---- values worked out on every read ----

def group(piece_type: str) -> str:
    """The broad group packing.py reads: outerwear, top, bottom, shoes or other. '' with no type."""
    return wardrobe.packing_category(piece_type) if piece_type else ""


def packable(piece: dict) -> bool:
    """True when packing.py can use the piece: a packed group, a warmth and a waterproof answer."""
    return (group(piece["type"]) not in ("", "other") and piece["warmth"] in WARMTHS
            and piece["waterproof"] in schema.WATERPROOF)


def needs_check(piece: dict) -> bool:
    if not piece["checked"] or not piece["type"]:
        return True
    if group(piece["type"]) == "other":
        return False  # accessories are not packed, so their warmth and waterproof do not matter
    # "unsure" keeps the flag, so a "Not sure" jacket stays flagged after Done.
    return piece["warmth"] not in WARMTHS or piece["waterproof"] not in ("yes", "no")


def readable(piece: dict) -> bool:
    """False while the tagger's answer failed its check and the user has not set a type."""
    return bool(piece["type"]) or bool(tagger_answer(piece)["valid"])


def in_closet_order(rows: list[dict]) -> list[dict]:
    """Outerwear first, pieces with no type last. sorted() keeps the order inside each group."""
    return sorted(rows, key=lambda row: GROUP_ORDER.index(group(row["type"])))


# ---- edits ----

def clean_edit(piece: dict, changes: dict) -> dict:
    """The changes that may be written, or ApiError(400). `changes` holds only the keys that were sent."""
    out = dict(changes)
    if out.get("warmth") == "n/a" == piece["warmth"]:
        del out["warmth"]  # the tagger's "n/a" sent back untouched is not an edit
    fields = {}
    if "name" in out:
        out["name"] = out["name"].strip()
        if len(out["name"]) > NAME_LIMIT:
            fields["name"] = "Use 30 characters or fewer."
    for field, (allowed, message) in EDIT_RULES.items():
        if field in out and out[field] not in allowed:
            fields[field] = message
    if fields:
        # `error` is the first problem, for a page that shows one message. `fields` has them all.
        raise ApiError(400, next(iter(fields.values())), fields=fields)
    # A belt's warmth is "n/a". Once it becomes jeans, that is no answer, so the user is asked again.
    type_changed = "type" in out and out["type"] != piece["type"]
    if type_changed and "warmth" not in out and piece["warmth"] == "n/a" \
            and group(out["type"]) not in ("", "other"):
        out["warmth"] = ""
    return out


# ---- JSON shapes ----

def photo_url(piece_id: str) -> str:
    return f"/api/pieces/{piece_id}/photo"


def piece_json(row: dict) -> dict:
    return {
        "id": row["id"], "status": row["status"], "name": row["name"],
        "type": row["type"], "group": group(row["type"]),
        "warmth": row["warmth"], "waterproof": row["waterproof"],
        "thermal": bool(row["thermal"]), "checked": bool(row["checked"]),
        "needs_check": needs_check(row), "readable": readable(row), "packable": packable(row),
        "evidence": evidence(row), "photo_url": photo_url(row["id"]),
    }


def labels_json() -> dict:
    """What the edit panel offers. `menu_group` is the heading in the type menu, `group` the packing group."""
    types = [{"value": c, "label": c[:1].upper() + c[1:],
              "menu_group": schema.group_of(c).capitalize(), "group": group(c)}
             for c in schema.CATEGORIES]
    return {"types": types, "warmth": list(WARMTHS), "waterproof": list(schema.WATERPROOF), "runs": list(RUNS)}


def counts(conn, user_id: str) -> dict:
    """How many pieces the user has. needs_check is worked out in Python, so the rows are counted here."""
    rows = conn.all("SELECT status, type, warmth, waterproof, checked FROM pieces WHERE user_id = ?"
                    " ORDER BY created_at, id", [user_id])
    saved = [row for row in rows if row["status"] == "saved"]
    return {"saved": len(saved), "drafts": len(rows) - len(saved),
            "needs_check": sum(needs_check(row) for row in saved)}
