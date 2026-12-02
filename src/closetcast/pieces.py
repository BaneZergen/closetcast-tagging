"""Closet routes: upload a photo, list, edit, delete, the photo itself, save the drafts, the label lists."""
from __future__ import annotations

import io
import os
import re
from typing import Literal

import anthropic
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from . import auth, closet, db, tag_claude, web
from .web import ApiError

# Every write on this router is refused when it comes from another site's page.
router = APIRouter(dependencies=[Depends(web.same_origin)])

NOT_FOUND = "We couldn't find that."
TAG_DOWN = "Couldn't tag the photo right now. Please try again."
SITE_FULL = "The site is full right now. Please try again later."

PIECE_COLUMNS = "id, user_id, status, name, type, warmth, waterproof, thermal, checked, tagger_json, created_at"
# The only columns PATCH /api/pieces/{id} can write. The SQL is built from this tuple, never from the body's keys.
EDIT_COLUMNS = ("name", "type", "warmth", "waterproof", "thermal", "checked")
ID_SHAPE = re.compile("[0-9a-f]{16}")  # what db.new_id() makes


class PieceEdit(web.Body):
    # The defaults are never read: model_dump(exclude_unset=True) keeps only the keys that were sent.
    name: str = ""
    type: str = ""
    warmth: str = ""
    waterproof: str = ""
    thermal: bool = False
    checked: bool = False


# ---- reading ----

def is_id(text: str) -> bool:
    """False for anything that cannot be one of our ids, so odd path text never reaches the database."""
    return bool(ID_SHAPE.fullmatch(text))


def get_piece(conn, user_id: str, piece_id: str) -> dict:
    """One of the user's own pieces. Someone else's piece is answered exactly like a missing one."""
    row = None
    if is_id(piece_id):
        row = conn.one("SELECT " + PIECE_COLUMNS + " FROM pieces WHERE id = ? AND user_id = ?",
                       [piece_id, user_id])
    if row is None:
        raise ApiError(404, NOT_FOUND)
    return row


def list_pieces(conn, user_id: str, status: str) -> list[dict]:
    """The user's saved or draft pieces, oldest first. The id breaks ties between uploads in one second."""
    return conn.all("SELECT " + PIECE_COLUMNS + " FROM pieces WHERE user_id = ? AND status = ?"
                    " ORDER BY created_at, id", [user_id, status])


# ---- the upload ----

def check_limits(conn, user_id: str) -> None:
    """Both ceilings count drafts too. They bound how much photo storage the site can use."""
    mine = conn.one("SELECT COUNT(*) AS n FROM pieces WHERE user_id = ?", [user_id])["n"]
    if mine >= closet.PIECE_LIMIT:
        raise ApiError(400, f"Your closet is full ({closet.PIECE_LIMIT} pieces). Remove one to add another.")
    if conn.one("SELECT COUNT(*) AS n FROM pieces")["n"] >= closet.SITE_PIECE_LIMIT:
        raise ApiError(503, SITE_FULL)


def tag(body: bytes) -> dict:
    """Ask the tagger. An outage is a 503. Any other failure counts as an answer we could not read."""
    from . import api  # imported here because api.py imports this module

    if os.environ.get("VERCEL") and not os.environ.get("ANTHROPIC_API_KEY"):
        raise ApiError(503, "The tagger has no API key yet.")  # the same answer POST /api/tag gives
    try:
        # The tagger gets the original bytes, exactly as in the evaluation.
        return tag_claude.tag_photo(io.BytesIO(body), client=api.get_client())
    except anthropic.AnthropicError:
        raise ApiError(503, TAG_DOWN, retry=True) from None
    except Exception as exc:
        return {"valid": False, "errors": [type(exc).__name__]}  # the class name only, never the message


def add_piece(user_id: str, body: bytes) -> dict:
    """Check, shrink, tag, store. No database connection is open during the Claude call."""
    closet.check_size(body)
    with db.connect() as conn:
        check_limits(conn, user_id)
    jpeg = closet.display_jpeg(body)  # 415 or 413 here, before the Claude call is paid for
    values = closet.from_tagger(tag(body))
    piece_id = db.new_id()
    with db.connect() as conn:
        conn.run(
            "INSERT INTO pieces (id, user_id, status, name, type, warmth, waterproof, checked, tagger_json, created_at)"
            " VALUES (?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?)",
            [piece_id, user_id, values["name"], values["type"], values["warmth"], values["waterproof"],
             values["checked"], values["tagger_json"], db.iso(db.now())])
        conn.run("INSERT INTO piece_photos (piece_id, jpeg) VALUES (?, ?)", [piece_id, jpeg])
        return get_piece(conn, user_id, piece_id)


# ---- endpoints ----

@router.get("/api/labels")
def get_labels():
    return closet.labels_json()


@router.post("/api/pieces", status_code=201)
async def upload_piece(request: Request, user: dict = Depends(auth.require_user)):
    """Add one photo as a draft piece. The body is the photo file itself, not a form."""
    body = await request.body()
    # The Claude call takes about 2 seconds, so the work runs off the main loop.
    piece = await run_in_threadpool(add_piece, user["id"], body)
    return {"piece": closet.piece_json(piece)}


@router.get("/api/pieces")
def get_pieces(status: Literal["saved", "draft"] = "saved", user: dict = Depends(auth.require_user)):
    with db.connect() as conn:
        rows = closet.in_closet_order(list_pieces(conn, user["id"], status))
        return {"pieces": [closet.piece_json(row) for row in rows], "counts": closet.counts(conn, user["id"])}


@router.post("/api/pieces/save")
def save_drafts(user: dict = Depends(auth.require_user)):
    """Move every draft into the closet, flagged ones included. They keep "Needs a check"."""
    with db.connect() as conn:
        saved = conn.run("UPDATE pieces SET status = 'saved', saved_at = ? WHERE user_id = ? AND status = 'draft'",
                         [db.iso(db.now()), user["id"]])
        return {"saved": saved, "closet": closet.counts(conn, user["id"])}


@router.patch("/api/pieces/{piece_id}")
def edit_piece(piece_id: str, body: PieceEdit, user: dict = Depends(auth.require_user)):
    with db.connect() as conn:
        piece = get_piece(conn, user["id"], piece_id)
        changes = closet.clean_edit(piece, body.model_dump(exclude_unset=True))
        columns = [c for c in EDIT_COLUMNS if c in changes]
        if columns:
            conn.run("UPDATE pieces SET " + ", ".join(c + " = ?" for c in columns) + " WHERE id = ? AND user_id = ?",
                     [changes[c] for c in columns] + [piece_id, user["id"]])
        return {"piece": closet.piece_json(get_piece(conn, user["id"], piece_id))}


@router.delete("/api/pieces/{piece_id}")
def delete_piece(piece_id: str, user: dict = Depends(auth.require_user)):
    """A hard delete. The photo and the piece's rows on saved trips go with it (ON DELETE CASCADE)."""
    with db.connect() as conn:
        get_piece(conn, user["id"], piece_id)  # 404 when it is missing or not theirs
        conn.run("DELETE FROM pieces WHERE id = ? AND user_id = ?", [piece_id, user["id"]])
    return {"ok": True}


@router.get("/api/pieces/{piece_id}/photo")
def get_photo(piece_id: str, user: dict = Depends(auth.require_user)):
    row = None
    if is_id(piece_id):
        with db.connect() as conn:
            # The join is the ownership check: someone else's photo is answered like a missing one.
            row = conn.one("SELECT piece_photos.jpeg FROM piece_photos JOIN pieces ON pieces.id = piece_photos.piece_id"
                           " WHERE pieces.id = ? AND pieces.user_id = ?", [piece_id, user["id"]])
    if row is None:
        raise ApiError(404, NOT_FOUND)
    # A piece's photo never changes, so the browser may keep it for a day. "private" keeps it out of shared caches.
    return Response(bytes(row["jpeg"]), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400, immutable"})
