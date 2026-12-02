"""The closet: uploading, checking, editing, saving and deleting pieces, the label lists and city search.

Runs on a temporary SQLite file. The tagger and the weather service are faked, and every photo
is made in memory. Nothing here reads data/ or calls Claude or Open-Meteo.
"""
import io
import json
import struct
import zlib
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from PIL import Image

import packing
import weather
from closetcast import closet, db, pieces, places, schema, tag_claude, wardrobe
from conftest import GOOD_LABELS
from test_accounts import GENERIC, OTHER_SITE, browser, rows

T0 = datetime(2026, 12, 2, 3, 10, 44, tzinfo=timezone.utc)
NOT_FOUND = {"error": "We couldn't find that.", "retry": False}
WRONG_TYPE = {"error": "That file type isn't supported. Use jpg, png, heic or webp.", "retry": False}
TOO_LARGE = {"error": "That photo is too large. Try a smaller one.", "retry": False}
EMPTY_CLOSET = {"saved": 0, "drafts": 0, "needs_check": 0}


def labels(**changes) -> str:
    """A valid tagger answer as text, with some of its labels changed."""
    return json.dumps({**GOOD_LABELS, **changes})


def picture(kind="JPEG", size=(800, 600), mode="RGB", **save_options) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, "navy").save(out, kind, **save_options)
    return out.getvalue()


def edit(client, piece, **changes):
    """PATCH one piece and return the piece that comes back."""
    response = client.patch(f"/api/pieces/{piece['id']}", json=changes)
    assert response.status_code == 200, response.text
    return response.json()["piece"]


def photo_rows():
    return rows("SELECT piece_id FROM piece_photos ORDER BY piece_id")


@pytest.fixture
def add(signed_in, jpeg_bytes, tagger, set_now):
    """add(category="jeans") uploads one photo as Maya and returns the new draft piece.

    add(text="...") sets the tagger's whole answer, add(client=other_user) uploads as someone else.
    """
    clock = [T0]

    def add_piece(client=signed_in, text=None, **changes):
        # Times are whole seconds, so each upload is a second later and pieces list in upload order.
        clock[0] += timedelta(seconds=1)
        set_now(clock[0])
        tagger.text = text if text is not None else labels(**changes)
        response = client.post("/api/pieces", content=jpeg_bytes)
        assert response.status_code == 201, response.text
        return response.json()["piece"]

    return add_piece


# ---- uploading ----

def test_upload_makes_a_draft_with_tagger_labels_and_a_small_jpeg(signed_in, jpeg_bytes, tagger, monkeypatch):
    sent, real = [], tag_claude.tag_photo
    monkeypatch.setattr(tag_claude, "tag_photo",
                        lambda path, **kwargs: sent.append(path.getvalue()) or real(path, **kwargs))
    tagger.text = labels(category="softshell", description="olive softshell jacket with a hood",
                         warmth="medium", waterproof="no", evidence="Smooth woven face fabric.")

    response = signed_in.post("/api/pieces", content=jpeg_bytes)
    assert response.status_code == 201
    assert response.headers["cache-control"] == "private, no-store"
    piece = response.json()["piece"]
    assert pieces.is_id(piece["id"])
    assert piece == {
        "id": piece["id"], "status": "draft", "name": "Olive softshell jacket",
        "type": "softshell", "group": "outerwear", "warmth": "medium", "waterproof": "no",
        "thermal": False, "checked": True, "needs_check": False, "readable": True, "packable": True,
        "evidence": "Smooth woven face fabric.", "photo_url": f"/api/pieces/{piece['id']}/photo"}
    assert sent == [jpeg_bytes] and tagger.calls == 1  # the tagger got the original bytes, once

    photo = signed_in.get(piece["photo_url"])
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/jpeg"
    assert photo.headers["cache-control"] == "private, max-age=86400, immutable"
    assert photo.headers["x-content-type-options"] == "nosniff"
    small = Image.open(io.BytesIO(photo.content))
    assert (small.format, small.size) == ("JPEG", (600, 450))  # 800 x 600, shrunk to 600 on the long side

    stored = rows("SELECT * FROM pieces")
    assert len(stored) == 1 and (stored[0]["status"], stored[0]["saved_at"]) == ("draft", "")
    answer = json.loads(stored[0]["tagger_json"])
    assert set(answer) == {"valid", "labels", "errors", "model", "prompt_version"}
    assert (answer["valid"], answer["labels"], answer["errors"]) == (True, json.loads(tagger.text), [])
    assert [bytes(r["jpeg"]) for r in rows("SELECT jpeg FROM piece_photos")] == [photo.content]
    assert signed_in.get("/api/me").json()["closet"] == {"saved": 0, "drafts": 1, "needs_check": 0}

    # The other promised formats are converted on the server. HEIF is what an iPhone HEIC photo reports.
    # MPO is what some phones save: a JPEG with a second frame behind the first.
    two_frames = {"save_all": True, "append_images": [Image.new("RGB", (1200, 900), "red")]}
    for kind, mode, options in (("PNG", "RGBA", {}), ("WEBP", "RGB", {}), ("HEIF", "RGB", {}),
                                ("MPO", "RGB", two_frames)):
        body = picture(kind, (1200, 900), mode, **options)
        assert Image.open(io.BytesIO(body)).format == kind
        made = signed_in.post("/api/pieces", content=body)
        assert made.status_code == 201, kind
        converted = Image.open(io.BytesIO(signed_in.get(made.json()["piece"]["photo_url"]).content))
        assert (converted.format, converted.mode, converted.size) == ("JPEG", "RGB", (600, 450)), kind
    assert tagger.calls == 5


def test_display_jpeg_is_upright_and_keeps_none_of_the_phones_metadata():
    # A sideways phone photo: 800 x 400 with the left half red, marked "rotate to show upright".
    img = Image.new("RGB", (800, 400), "white")
    img.paste("red", (0, 0, 400, 400))
    exif = Image.Exif()
    exif[0x0112] = 6                                  # orientation: turn 90 degrees clockwise
    exif[0x8825] = {1: "N", 2: (47.0, 36.0, 0.0)}     # a GPS position
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif, comment=b"shot at home")
    original = out.getvalue()
    assert b"shot at home" in original and Image.open(io.BytesIO(original)).getexif().get_ifd(0x8825)

    small_bytes = closet.display_jpeg(original)
    small = Image.open(io.BytesIO(small_bytes))
    assert small.size == (300, 600)  # shrunk, then turned upright
    assert small.getpixel((150, 20))[0] > 200 and small.getpixel((150, 20))[1] < 60  # the red half is on top
    assert min(small.getpixel((150, 580))) > 200                                       # white below
    assert dict(small.getexif()) == {} and "comment" not in small.info and b"shot at home" not in small_bytes

    # The profile picture (step 4) is a centre square, also upright and bare.
    square = Image.open(io.BytesIO(closet.display_jpeg(original, 256, square=True)))
    assert square.size == (256, 256) and dict(square.getexif()) == {}
    assert square.getpixel((128, 20))[1] < 60 and min(square.getpixel((128, 236))) > 200

    # A photo smaller than the display size is not blown up.
    assert Image.open(io.BytesIO(closet.display_jpeg(picture("PNG", (40, 30))))).size == (40, 30)


def test_unsure_piece_starts_unchecked(add):
    sure = add(category="rain jacket", waterproof="yes")
    assert (sure["checked"], sure["needs_check"]) == (True, False)
    # Each of these is what wardrobe.needs_review flags.
    for changes in ({"waterproof": "unsure"}, {"confidence": "low"}, {"category": "other"}):
        piece = add(**changes)
        assert (piece["checked"], piece["needs_check"]) == (False, True), changes
    unsure = add(category="softshell", waterproof="unsure")
    assert unsure["waterproof"] == "unsure" and unsure["packable"] is True  # packing can still use it


def test_unreadable_answer_still_saves_the_photo_and_reads_normally_once_a_type_is_set(signed_in, add, tagger):
    blank = {"status": "draft", "name": "", "type": "", "group": "", "warmth": "", "waterproof": "",
             "thermal": False, "checked": False, "needs_check": True, "readable": False,
             "packable": False, "evidence": ""}
    # Not JSON, a value outside the schema, a missing field: each fails the tagger's check.
    made = [add(text="Sorry, I can't tell what this is."), add(category="cape"), add(evidence="")]
    for piece in made:
        assert {key: piece[key] for key in blank} == blank
        assert signed_in.get(piece["photo_url"]).status_code == 200  # the photo is kept all the same
    # What the model said is stored as it was, but none of it reaches the piece.
    cape = json.loads(rows("SELECT tagger_json FROM pieces WHERE id = ?", [made[1]["id"]])[0]["tagger_json"])
    assert cape["valid"] is False and cape["labels"]["category"] == "cape" and cape["errors"]

    # A tagger failure that is not an outage also gives an unreadable piece. Only the error's class is kept.
    tagger.error = RuntimeError("a detail nobody should see")
    crashed = add()
    tagger.error = None
    assert {key: crashed[key] for key in blank} == blank
    stored = rows("SELECT tagger_json FROM pieces WHERE id = ?", [crashed["id"]])[0]["tagger_json"]
    assert json.loads(stored) == {"valid": False, "labels": {}, "errors": ["RuntimeError"],
                                  "model": None, "prompt_version": None}

    typed = edit(signed_in, made[0], type="jeans")
    assert (typed["readable"], typed["group"], typed["needs_check"], typed["packable"]) == (True, "bottom", True, False)
    done = edit(signed_in, made[0], name="Dark jeans", warmth="medium", waterproof="no", checked=True)
    assert (done["readable"], done["needs_check"], done["packable"]) == (True, False, True)
    assert done["evidence"] == ""  # there was no reason to show


def test_tagger_text_that_cannot_be_sent_never_breaks_the_closet(signed_in, add):
    # Half of an emoji: the model wrote a lone \ud83d in its JSON. Such text cannot be sent as UTF-8.
    piece = add(category="jeans", warmth="medium", waterproof="no",
                description="faded \ud83d jeans", evidence="faded \ud83d denim")
    assert (piece["name"], piece["evidence"]) == ("", "")
    assert (piece["type"], piece["needs_check"], piece["packable"]) == ("jeans", False, True)  # the tags are kept
    assert add(evidence="taped\x00seams")["evidence"] == ""  # the same for text Postgres cannot store
    # What the model said is stored as it was.
    stored = json.loads(rows("SELECT tagger_json FROM pieces WHERE id = ?", [piece["id"]])[0]["tagger_json"])
    assert stored["valid"] is True and stored["labels"]["evidence"] == "faded \ud83d denim"

    # One such piece must not take the whole list down, as a draft or once saved.
    drafts = signed_in.get("/api/pieces?status=draft")
    assert drafts.status_code == 200 and piece in drafts.json()["pieces"]
    assert signed_in.post("/api/pieces/save").json()["saved"] == 2
    saved = signed_in.get("/api/pieces")
    assert saved.status_code == 200 and [p["evidence"] for p in saved.json()["pieces"]] == ["", ""]


def test_file_that_is_not_an_image_is_refused_with_the_mockup_message(signed_in, jpeg_bytes, tagger):
    bodies = [b"just some text", b"%PDF-1.7\n1 0 obj", b"<svg xmlns='http://www.w3.org/2000/svg'/>",
              jpeg_bytes[:10],                      # too short to have a header
              jpeg_bytes[:len(jpeg_bytes) // 2]]    # the header reads fine, the picture data is cut off
    for body in bodies:
        response = signed_in.post("/api/pieces", content=body)
        assert (response.status_code, response.json()) == (415, WRONG_TYPE), body[:20]
    empty = signed_in.post("/api/pieces", content=b"")
    assert (empty.status_code, empty.json()) == (400, {"error": "No photo was sent.", "retry": False})
    assert tagger.calls == 0 and rows("SELECT id FROM pieces") == [] and photo_rows() == []


def test_tiff_or_bmp_is_refused(signed_in, tagger, monkeypatch):
    # Pillow can open these, so the format list is what refuses them.
    bodies = {kind: picture(kind) for kind in ("TIFF", "BMP", "GIF")}
    for kind, body in bodies.items():
        assert Image.open(io.BytesIO(body)).format == kind
    # From here on, note which readers each Image.open call allows.
    asked, real = [], Image.open
    monkeypatch.setattr(Image, "open",
                        lambda fp, mode="r", formats=None: asked.append(formats) or real(fp, mode, formats))
    for kind, body in bodies.items():
        response = signed_in.post("/api/pieces", content=body)
        assert (response.status_code, response.json()) == (415, WRONG_TYPE), kind
    assert closet.FORMATS == {"JPEG", "MPO", "PNG", "WEBP", "HEIF"}
    assert tagger.calls == 0 and rows("SELECT id FROM pieces") == []
    # The upload lets Pillow try the four promised readers only, so its TIFF or GIF code never sees the file.
    assert closet.OPEN_AS == ["JPEG", "PNG", "WEBP", "HEIF"] and asked == [closet.OPEN_AS] * 3
    asked.clear()
    closet.display_jpeg(picture())  # the header check, then the decode
    assert asked == [closet.OPEN_AS] * 2


def test_image_with_too_many_pixels_is_refused_from_its_header(signed_in, tagger):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    def png_claiming(width, height):
        """A 57-byte PNG whose header claims this size and which has no picture data at all."""
        header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", b"") + chunk(b"IEND", b"")

    body = png_claiming(9000, 9000)  # 81 million pixels: over our limit, under Pillow's own
    assert Image.open(io.BytesIO(body)).size == (9000, 9000)
    response = signed_in.post("/api/pieces", content=body)
    # 413, not 415: decoding this file would fail as a broken image, so the header alone refused it.
    assert (response.status_code, response.json()) == (413, TOO_LARGE)

    # 200 million pixels: Pillow itself refuses to open this one, and that is "too large" as well.
    huge = png_claiming(20000, 10000)
    with pytest.raises(Image.DecompressionBombError):
        Image.open(io.BytesIO(huge))
    response = signed_in.post("/api/pieces", content=huge)
    assert (response.status_code, response.json()) == (413, TOO_LARGE)
    assert tagger.calls == 0 and rows("SELECT id FROM pieces") == []
    assert closet.MAX_PIXELS == 50_000_000


def test_tagger_outage_saves_nothing_and_says_retry(signed_in, jpeg_bytes, tagger, monkeypatch):
    request = httpx.Request("POST", "https://api.anthropic.com")
    # Unreachable, and reachable but busy (429). Every error the Claude library raises counts as an outage.
    outages = [anthropic.APIConnectionError(request=request),
               anthropic.RateLimitError("busy", response=httpx.Response(429, request=request), body=None)]
    for calls, tagger.error in enumerate(outages, start=1):
        response = signed_in.post("/api/pieces", content=jpeg_bytes)
        assert response.status_code == 503
        assert response.json() == {"error": "Couldn't tag the photo right now. Please try again.", "retry": True}
        assert tagger.calls == calls and rows("SELECT id FROM pieces") == [] and photo_rows() == []
    assert signed_in.get("/api/me").json()["closet"] == EMPTY_CLOSET

    tagger.error = None  # the front end kept the file and sends it again
    assert signed_in.post("/api/pieces", content=jpeg_bytes).status_code == 201
    assert len(rows("SELECT id FROM pieces")) == 1

    # On Vercel with no key set, the upload says so, as POST /api/tag does, and no call is made.
    # Only pieces.py is given this environment, so the database stays the test file.
    monkeypatch.setattr(pieces, "os", SimpleNamespace(environ={"VERCEL": "1"}))
    no_key = signed_in.post("/api/pieces", content=jpeg_bytes)
    assert no_key.status_code == 503
    assert no_key.json() == {"error": "The tagger has no API key yet.", "retry": False}
    assert tagger.calls == 3 and len(rows("SELECT id FROM pieces")) == 1


def test_photo_over_the_size_limit_is_refused(signed_in, jpeg_bytes, tagger):
    from closetcast import api

    assert closet.MAX_PHOTO_BYTES == api.MAX_PHOTO_BYTES == 4_000_000
    padding = bytes(closet.MAX_PHOTO_BYTES - len(jpeg_bytes))  # a JPEG still opens with zeros after it
    response = signed_in.post("/api/pieces", content=jpeg_bytes + padding + b"\x00")
    assert (response.status_code, response.json()) == (413, TOO_LARGE)
    assert tagger.calls == 0 and rows("SELECT id FROM pieces") == []
    # Exactly at the limit is accepted.
    assert signed_in.post("/api/pieces", content=jpeg_bytes + padding).status_code == 201


def test_piece_limits(signed_in, other_user, maya, jpeg_bytes, tagger, monkeypatch):
    assert (closet.PIECE_LIMIT, closet.SITE_PIECE_LIMIT) == (100, 4000)
    full = {"error": "Your closet is full (100 pieces). Remove one to add another.", "retry": False}
    maya_id = rows("SELECT id FROM users WHERE email = ?", [maya["email"]])[0]["id"]
    answer = closet.from_tagger({"valid": False})["tagger_json"]
    with db.connect() as conn:  # 99 pieces put straight into the database: 50 saved, 49 drafts
        for n in range(99):
            conn.run("INSERT INTO pieces (id, user_id, status, checked, tagger_json, created_at)"
                     " VALUES (?, ?, ?, 0, ?, ?)",
                     [f"{n:016x}", maya_id, "draft" if n % 2 else "saved", answer, db.iso(T0)])

    assert signed_in.post("/api/pieces", content=jpeg_bytes).status_code == 201  # the hundredth
    refused = signed_in.post("/api/pieces", content=jpeg_bytes)
    assert (refused.status_code, refused.json()) == (400, full)  # drafts count too
    # The order of the checks: empty, then too many bytes, then the limits, and only then is the file opened.
    assert signed_in.post("/api/pieces", content=b"").json() == {"error": "No photo was sent.", "retry": False}
    assert signed_in.post("/api/pieces", content=bytes(closet.MAX_PHOTO_BYTES + 1)).status_code == 413
    assert signed_in.post("/api/pieces", content=b"just some text").json() == full
    assert tagger.calls == 1 and len(rows("SELECT id FROM pieces")) == 100
    # Removing one makes room for one.
    assert signed_in.delete("/api/pieces/" + f"{0:016x}").status_code == 200
    assert signed_in.post("/api/pieces", content=jpeg_bytes).status_code == 201
    assert signed_in.post("/api/pieces", content=jpeg_bytes).json() == full

    # Maya's full closet does not stop Ben, but the ceiling for the whole site does.
    monkeypatch.setattr(closet, "SITE_PIECE_LIMIT", 101)
    assert other_user.post("/api/pieces", content=jpeg_bytes).status_code == 201
    calls = tagger.calls
    site_full = other_user.post("/api/pieces", content=jpeg_bytes)
    assert site_full.status_code == 503
    assert site_full.json() == {"error": "The site is full right now. Please try again later.", "retry": False}
    assert tagger.calls == calls and len(rows("SELECT id FROM pieces")) == 101


# ---- saving, editing, deleting ----

def test_save_all_moves_drafts_into_the_closet_and_keeps_flags(signed_in, other_user, add, set_now):
    good = add(category="jeans", warmth="medium", waterproof="no")
    unsure = add(category="softshell", waterproof="unsure")
    unreadable = add(text="no idea")
    his = add(client=other_user, category="hoodie", waterproof="no")

    set_now(T0 + timedelta(hours=1))
    response = signed_in.post("/api/pieces/save")
    assert response.status_code == 200
    assert response.json() == {"saved": 3, "closet": {"saved": 3, "drafts": 0, "needs_check": 2}}

    saved = signed_in.get("/api/pieces").json()["pieces"]
    # Outerwear, then bottoms, then the piece with no type. Flagged and unreadable pieces are saved too (D9).
    assert saved == [{**unsure, "status": "saved"}, {**good, "status": "saved"}, {**unreadable, "status": "saved"}]
    assert [(p["needs_check"], p["readable"]) for p in saved] == [(True, True), (False, True), (True, False)]
    assert signed_in.get(saved[0]["photo_url"]).status_code == 200  # a saved piece still has its photo
    assert signed_in.get("/api/pieces?status=draft").json()["pieces"] == []
    assert rows("SELECT status, saved_at FROM pieces WHERE id = ?", [good["id"]]) == [
        {"status": "saved", "saved_at": "2026-12-02T04:10:44Z"}]
    # Ben's draft is not Maya's to save.
    assert rows("SELECT status, saved_at FROM pieces WHERE id = ?", [his["id"]]) == [{"status": "draft", "saved_at": ""}]

    again = signed_in.post("/api/pieces/save")  # nothing left to save
    assert again.json() == {"saved": 0, "closet": {"saved": 3, "drafts": 0, "needs_check": 2}}


def test_edit_saves_labels_and_never_changes_the_tagger_answer(signed_in, add):
    piece = add(category="softshell", description="olive softshell jacket", warmth="medium",
                waterproof="unsure", evidence="No care tag is visible.")
    url = f"/api/pieces/{piece['id']}"
    before = rows("SELECT tagger_json, created_at, status FROM pieces")

    # "Done" on the edit panel sends every field.
    done = signed_in.patch(url, json={"name": "  Olive softshell ", "type": "softshell", "warmth": "medium",
                                      "waterproof": "no", "thermal": False, "checked": True})
    assert done.status_code == 200
    assert done.json()["piece"] == {**piece, "name": "Olive softshell", "waterproof": "no",
                                    "checked": True, "needs_check": False}

    # One field at a time works too, and the others stay.
    assert edit(signed_in, piece, thermal=True)["thermal"] is True
    changed = edit(signed_in, piece, type="rain jacket", warmth="light", waterproof="yes")
    assert (changed["type"], changed["group"], changed["warmth"], changed["waterproof"]) == \
        ("rain jacket", "outerwear", "light", "yes")
    assert (changed["name"], changed["thermal"], changed["checked"]) == ("Olive softshell", True, True)
    assert edit(signed_in, piece, name="")["name"] == ""  # an empty name is allowed
    assert edit(signed_in, piece) == edit(signed_in, piece)  # nothing to change is fine

    # The model's answer is exactly what it was, and its reason still shows beside the user's own tags.
    assert rows("SELECT tagger_json, created_at, status FROM pieces") == before
    assert json.loads(before[0]["tagger_json"])["labels"]["waterproof"] == "unsure"
    listed = signed_in.get("/api/pieces?status=draft").json()["pieces"]
    assert listed == [{**changed, "name": ""}] and listed[0]["evidence"] == "No care tag is visible."


def test_edit_rejects_unknown_keys_values_outside_the_schema_and_long_names(signed_in, add):
    piece = add()
    url = f"/api/pieces/{piece['id']}"
    before = rows("SELECT * FROM pieces")

    wrong_shape = [
        {"status": "saved"}, {"user_id": "0" * 16}, {"id": "0" * 16}, {"tagger_json": "{}"},
        {"evidence": "x"}, {"created_at": "x"}, {"group": "top"}, {"needs_check": False},
        {"name": "Fine", "status": "saved"},  # one good key does not carry a bad one
        {"thermal": "yes"}, {"thermal": 1}, {"checked": 1}, {"checked": None}, {"checked": "true"},
        {"name": 5}, {"name": None}, {"type": ["jeans"]}, {"warmth": 2}, ["name"], "name",
    ]
    for body in wrong_shape:
        response = signed_in.patch(url, json=body)
        assert (response.status_code, response.json()) == (400, GENERIC), body
    plain = signed_in.patch(url, content=json.dumps({"name": "Fine"}), headers={"Content-Type": "text/plain"})
    nul = signed_in.patch(url, content=b'{"name": "Fi\\u0000ne"}', headers={"Content-Type": "application/json"})
    assert (plain.status_code, plain.json()) == (400, GENERIC) and (nul.status_code, nul.json()) == (400, GENERIC)

    wrong_value = [
        ({"name": "x" * 31}, "name", "Use 30 characters or fewer."),
        ({"type": "cape"}, "type", "Pick a type from the list."),
        ({"type": "Jeans"}, "type", "Pick a type from the list."),
        ({"warmth": "hot"}, "warmth", "Pick Light, Medium or Heavy."),
        ({"warmth": "n/a"}, "warmth", "Pick Light, Medium or Heavy."),  # only the tagger may say n/a
        ({"waterproof": "maybe"}, "waterproof", "Pick Yes, No or Not sure."),
    ]
    for body, field, message in wrong_value:
        response = signed_in.patch(url, json=body)
        assert response.status_code == 400, body
        assert response.json() == {"error": message, "retry": False, "fields": {field: message}}, body
    # Two problems at once: `error` is the first, `fields` has both, and the good key is not saved.
    both = signed_in.patch(url, json={"warmth": "heavy", "waterproof": "maybe", "name": "x" * 31})
    assert both.status_code == 400 and both.json() == {
        "error": "Use 30 characters or fewer.", "retry": False,
        "fields": {"name": "Use 30 characters or fewer.", "waterproof": "Pick Yes, No or Not sure."}}

    assert rows("SELECT * FROM pieces") == before
    # Thirty characters after trimming is fine.
    assert edit(signed_in, piece, name="  " + "x" * 30 + "  ")["name"] == "x" * 30


def test_not_sure_stays_flagged_after_done(signed_in, add):
    piece = add(category="softshell", warmth="medium", waterproof="unsure")
    assert (piece["checked"], piece["needs_check"]) == (False, True)
    # Done with "Not sure" still chosen: checked, and still flagged.
    done = edit(signed_in, piece, waterproof="unsure", checked=True)
    assert (done["checked"], done["needs_check"], done["packable"]) == (True, True, True)
    assert signed_in.post("/api/pieces/save").json()["closet"] == {"saved": 1, "drafts": 0, "needs_check": 1}

    answered = edit(signed_in, piece, waterproof="no")
    assert (answered["checked"], answered["needs_check"]) == (True, False)
    assert signed_in.get("/api/me").json()["closet"]["needs_check"] == 0
    # A packed piece with a tag missing is flagged too, and packing cannot use it.
    cleared = edit(signed_in, piece, warmth="")
    assert (cleared["needs_check"], cleared["packable"]) == (True, False)
    assert edit(signed_in, piece, warmth="medium", checked=False)["needs_check"] is True


def test_piece_with_tags_but_no_type_is_flagged_and_left_out_of_packing(signed_in, add):
    jeans = add(category="jeans", warmth="medium", waterproof="no")
    shirt = add(category="t-shirt", waterproof="no")
    assert (jeans["checked"], jeans["needs_check"], jeans["packable"]) == (True, False, True)

    # Clearing the type is allowed. The other tags stay, but nothing can be packed without a type.
    untyped = edit(signed_in, jeans, type="")
    assert (untyped["type"], untyped["group"], untyped["warmth"], untyped["waterproof"]) == ("", "", "medium", "no")
    assert (untyped["checked"], untyped["needs_check"], untyped["packable"]) == (True, True, False)
    assert untyped["readable"] is True  # the tagger did read the photo, so this is not the "couldn't read" card

    assert signed_in.post("/api/pieces/save").json()["closet"] == {"saved": 2, "drafts": 0, "needs_check": 1}
    # It lists after the typed pieces, though it was added first.
    assert [p["id"] for p in signed_in.get("/api/pieces").json()["pieces"]] == [shirt["id"], jeans["id"]]


def test_dress_and_accessories_are_group_other(signed_in, add):
    for category, warmth in (("dress", "light"), ("beanie", "medium"), ("sunglasses", "n/a"), ("belt", "n/a")):
        piece = add(category=category, warmth=warmth, waterproof="no")
        assert (piece["type"], piece["group"], piece["packable"]) == (category, "other", False)
        assert (piece["checked"], piece["needs_check"]) == (True, False)
    # An accessory's warmth and waterproof are not used, so "unsure" stops flagging it once it is checked.
    scarf = add(category="scarf", waterproof="unsure")
    assert scarf["needs_check"] is True
    assert edit(signed_in, scarf, checked=True)["needs_check"] is False
    assert edit(signed_in, scarf, warmth="", waterproof="")["needs_check"] is False

    assert [closet.group(c) for c in schema.GROUPS["accessories"] + ["dress", "other"]] == ["other"] * 8
    assert [closet.group(c) for c in ("rain jacket", "t-shirt", "jeans", "sneakers", "")] == \
        ["outerwear", "top", "bottom", "shoes", ""]


def test_changing_an_accessory_to_a_packed_type_clears_na_warmth(signed_in, add):
    belt = add(category="belt", warmth="n/a", waterproof="no")
    assert belt["warmth"] == "n/a"
    # Done sends every field back, the tagger's "n/a" included. That is accepted and changes nothing.
    done = edit(signed_in, belt, name="Brown belt", type="belt", warmth="n/a", waterproof="no",
                thermal=False, checked=True)
    assert (done["warmth"], done["needs_check"]) == ("n/a", False)
    assert edit(signed_in, belt, type="hat")["warmth"] == "n/a"  # still an accessory: kept, and ignored

    jeans = edit(signed_in, belt, type="jeans")
    assert (jeans["group"], jeans["warmth"], jeans["needs_check"], jeans["packable"]) == ("bottom", "", True, False)
    fixed = edit(signed_in, belt, warmth="medium")
    assert (fixed["needs_check"], fixed["packable"]) == (False, True)

    # A warmth sent with the type change wins. "n/a" sent with it is cleared like a stored one.
    shades = add(category="sunglasses", warmth="n/a", waterproof="no")
    assert edit(signed_in, shades, type="sneakers", warmth="light")["warmth"] == "light"
    other_belt = add(category="belt", warmth="n/a", waterproof="no")
    assert edit(signed_in, other_belt, type="boots", warmth="n/a")["warmth"] == ""
    # A real warmth is never touched by a type change.
    shirt = add(category="shirt", warmth="light", waterproof="no")
    assert edit(signed_in, shirt, type="sweater")["warmth"] == "light"


def test_list_is_grouped_and_me_counts_match(signed_in, add, jpeg_bytes):
    sneakers = add(category="sneakers", waterproof="no")
    belt = add(category="belt", warmth="n/a", waterproof="no")
    unreadable = add(text="no idea")
    jeans = add(category="jeans", warmth="medium", waterproof="no")
    shell = add(category="rain jacket")
    shirt = add(category="t-shirt", waterproof="no")
    dress = add(category="dress", waterproof="no")
    coat = add(category="wool coat", warmth="heavy", waterproof="unsure")
    # Outerwear, tops, bottoms, shoes, other, no type. Inside a group, the order they were added.
    order = [p["id"] for p in (shell, coat, shirt, jeans, sneakers, belt, dress, unreadable)]

    drafts = signed_in.get("/api/pieces?status=draft").json()
    assert [p["id"] for p in drafts["pieces"]] == order
    assert drafts["counts"] == {"saved": 0, "drafts": 8, "needs_check": 0}  # only saved pieces are counted as flagged
    assert signed_in.get("/api/me").json()["closet"] == drafts["counts"]
    assert signed_in.get("/api/pieces").json()["pieces"] == []  # the default is the saved closet

    assert signed_in.post("/api/pieces/save").json()["saved"] == 8
    saved = signed_in.get("/api/pieces").json()
    assert [p["id"] for p in saved["pieces"]] == order and {p["status"] for p in saved["pieces"]} == {"saved"}
    assert saved["counts"] == {"saved": 8, "drafts": 0, "needs_check": 2}  # the coat and the unreadable one
    assert sum(p["needs_check"] for p in saved["pieces"]) == 2
    assert signed_in.get("/api/me").json()["closet"] == saved["counts"]

    # Six uploads in the same second (the clock is not moved) keep one fixed order: by id.
    twins = [signed_in.post("/api/pieces", content=jpeg_bytes).json()["piece"]["id"] for _ in range(6)]
    drafts = signed_in.get("/api/pieces?status=draft").json()
    assert [p["id"] for p in drafts["pieces"]] == sorted(twins)
    assert drafts["counts"] == {"saved": 8, "drafts": 6, "needs_check": 2}
    assert signed_in.get("/api/me").json()["closet"] == drafts["counts"]

    for status in ("all", "", "SAVED"):
        response = signed_in.get("/api/pieces", params={"status": status})
        assert (response.status_code, response.json()) == (400, GENERIC), status


def test_delete_removes_the_piece_and_its_photo(signed_in, maya, add):
    keep, gone = add(category="jeans", waterproof="no"), add(category="shirt", waterproof="no")
    signed_in.post("/api/pieces/save")
    maya_id = rows("SELECT id FROM users WHERE email = ?", [maya["email"]])[0]["id"]
    with db.connect() as conn:  # a saved trip with both pieces on its list
        conn.run("INSERT INTO trips (id, user_id, city_name, latitude, longitude, timezone, start_date, end_date,"
                 " created_at) VALUES ('77c0e1a2b3d4f596', ?, 'Seattle', 47.6, -122.3, 'America/Los_Angeles',"
                 " '2026-12-09', '2026-12-11', ?)", [maya_id, db.iso(T0)])
        for position, piece in enumerate((keep, gone)):
            conn.run("INSERT INTO trip_items (trip_id, piece_id, source, position)"
                     " VALUES ('77c0e1a2b3d4f596', ?, 'auto', ?)", [piece["id"], position])

    response = signed_in.delete(f"/api/pieces/{gone['id']}")
    assert (response.status_code, response.json()) == (200, {"ok": True})
    assert rows("SELECT id FROM pieces") == [{"id": keep["id"]}]
    assert photo_rows() == [{"piece_id": keep["id"]}]
    # It leaves the saved trip too, and the trip itself stays.
    assert rows("SELECT piece_id FROM trip_items") == [{"piece_id": keep["id"]}]
    assert len(rows("SELECT id FROM trips")) == 1

    url = f"/api/pieces/{gone['id']}"
    for response in (signed_in.get(url + "/photo"), signed_in.delete(url), signed_in.patch(url, json={"name": "x"})):
        assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert signed_in.get("/api/pieces").json() == {
        "pieces": [{**keep, "status": "saved"}], "counts": {"saved": 1, "drafts": 0, "needs_check": 0}}

    draft = add()  # a draft can be removed from the review grid as well (D8)
    assert signed_in.delete(f"/api/pieces/{draft['id']}").json() == {"ok": True}
    assert signed_in.get("/api/me").json()["closet"] == {"saved": 1, "drafts": 0, "needs_check": 0}


def test_users_cannot_see_or_change_each_others_pieces_or_photos(signed_in, other_user, add, jpeg_bytes, tagger,
                                                                 monkeypatch):
    mine = add(category="jeans", waterproof="no")
    url, missing = f"/api/pieces/{mine['id']}", "/api/pieces/" + "0" * 16
    before = rows("SELECT * FROM pieces")

    # Someone else's piece is answered exactly like one that does not exist, so ids cannot be probed.
    for path in (url, missing):
        calls = [other_user.patch(path, json={"name": "Taken"}), other_user.delete(path),
                 other_user.get(path + "/photo")]
        for response in calls:
            assert (response.status_code, response.json()) == (404, NOT_FOUND), path
    assert other_user.get("/api/pieces?status=draft").json() == {"pieces": [], "counts": EMPTY_CLOSET}
    assert other_user.post("/api/pieces/save").json() == {"saved": 0, "closet": EMPTY_CLOSET}
    assert other_user.get("/api/me").json()["closet"] == EMPTY_CLOSET
    assert rows("SELECT * FROM pieces") == before and len(photo_rows()) == 1
    assert signed_in.get(url + "/photo").status_code == 200

    # Text that cannot be an id never reaches the database. %00 is a NUL, which Postgres refuses.
    reached, real = set(), db.Conn._execute
    with monkeypatch.context() as patch:
        patch.setattr(db.Conn, "_execute",
                      lambda conn, sql, params: reached.update(params) or real(conn, sql, params))
        for odd in ("nope", mine["id"].upper(), mine["id"] + "0", "%00", mine["id"][:15] + "%00"):
            path = "/api/pieces/" + odd
            for response in (signed_in.patch(path, json={"name": "x"}), signed_in.delete(path),
                             signed_in.get(path + "/photo")):
                assert (response.status_code, response.json()) == (404, NOT_FOUND), odd
    assert reached and reached.isdisjoint({"nope", mine["id"].upper(), mine["id"] + "0", "\x00", mine["id"][:15] + "\x00"})

    # Every read of the photo table names the signed-in user, so the query is safe wherever it is copied to.
    asked = []
    with monkeypatch.context() as patch:
        patch.setattr(db.Conn, "_execute",
                      lambda conn, sql, params: asked.append((sql, list(params))) or real(conn, sql, params))
        assert signed_in.get(url + "/photo").status_code == 200
    photo_reads = [params for sql, params in asked if "piece_photos" in sql]
    assert photo_reads and all(before[0]["user_id"] in params for params in photo_reads)

    his = add(client=other_user, category="hoodie", waterproof="no")
    assert [p["id"] for p in other_user.get("/api/pieces?status=draft").json()["pieces"]] == [his["id"]]
    assert [p["id"] for p in signed_in.get("/api/pieces?status=draft").json()["pieces"]] == [mine["id"]]
    assert other_user.get(his["photo_url"]).status_code == 200
    assert signed_in.get(his["photo_url"]).status_code == 404

    # Signed out, every closet and city endpoint asks for a sign-in before doing anything.
    nobody, calls = browser(signed_in), tagger.calls
    refused = [nobody.get("/api/pieces"), nobody.post("/api/pieces", content=jpeg_bytes),
               nobody.patch(url, json={"name": "x"}), nobody.delete(url), nobody.get(url + "/photo"),
               nobody.post("/api/pieces/save"), nobody.get("/api/places", params={"q": "Portland"})]
    for response in refused:
        assert (response.status_code, response.json()) == (401, {"error": "Please sign in.", "retry": False})

    # A page on another site cannot write with Maya's cookie, and its upload never reaches the tagger.
    foreign = {"Origin": "https://evil.example"}
    refused = [signed_in.post("/api/pieces", content=jpeg_bytes, headers=foreign),
               signed_in.patch(url, json={"name": "x"}, headers=foreign),
               signed_in.delete(url, headers=foreign), signed_in.post("/api/pieces/save", headers=foreign)]
    for response in refused:
        assert (response.status_code, response.json()) == (403, OTHER_SITE)
    assert tagger.calls == calls and len(rows("SELECT id FROM pieces")) == 2
    assert rows("SELECT * FROM pieces WHERE id = ?", [mine["id"]]) == before
    same_site = signed_in.patch(url, json={"name": "Mine"}, headers={"Origin": "http://testserver"})
    assert same_site.status_code == 200


# ---- names and label lists ----

def test_short_name_examples():
    examples = {
        "olive softshell jacket with a hood": "Olive softshell jacket",
        "black rain shell, zipped to the collar": "Black rain shell",
        "white sneakers (leather) on a wooden floor": "White sneakers",
        "grey merino sweater [folded]": "Grey merino sweater",
        "yellow rain shell": "Yellow rain shell",
        "Camel wool coat": "Camel wool coat",
        "  dark   jeans\n": "Dark jeans",
        "exactly thirty characters long": "Exactly thirty characters long",           # 30: kept whole
        "exactly thirty characters long and more": "Exactly thirty characters long",  # cut at the space
        "navy blue and white striped long sleeve shirt": "Navy blue and white striped",  # never mid-word
        "a" * 40: "A" + "a" * 29,                                                     # unless there is no space
        "écru linen shirt": "Écru linen shirt",
        "(unclear)": "",
        "": "",
    }
    for description, name in examples.items():
        assert closet.short_name(description) == name
        assert len(name) <= 30
    assert closet.short_name(None) == "" and closet.short_name(["a", "list"]) == ""
    # A name Postgres could not store is left empty instead of failing the upload.
    assert closet.from_tagger({"valid": True, "labels": {**GOOD_LABELS, "description": "red\x00shirt"}})["name"] == ""


def test_labels_endpoint_matches_the_schema(signed_in, add):
    response = browser(signed_in).get("/api/labels")  # no session needed
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"types", "warmth", "waterproof", "runs"}

    types = body["types"]
    assert [t["value"] for t in types] == schema.CATEGORIES and len(types) == 33
    assert types[0] == {"value": "rain jacket", "label": "Rain jacket", "menu_group": "Outerwear", "group": "outerwear"}
    by_value = {t["value"]: t for t in types}
    assert by_value["dress"] == {"value": "dress", "label": "Dress", "menu_group": "Tops", "group": "other"}
    assert by_value["t-shirt"]["label"] == "T-shirt" and by_value["dress trousers"]["label"] == "Dress trousers"
    assert by_value["other"] == {"value": "other", "label": "Other", "menu_group": "Other", "group": "other"}
    # The headings of the type menu (mock-up E6), in order.
    assert list(dict.fromkeys(t["menu_group"] for t in types)) == [
        "Outerwear", "Tops", "Bottoms", "Shoes", "Accessories", "Other"]
    for t in types:
        assert t["group"] == wardrobe.packing_category(t["value"]) and t["group"] in packing.VALID_LABELS["category"]
    assert body["warmth"] == ["light", "medium", "heavy"]
    assert body["waterproof"] == ["yes", "no", "unsure"] == schema.WATERPROOF
    assert body["runs"] == ["cold", "just_right", "warm"]

    # Everything the lists offer is accepted when it is sent back.
    piece = add()
    for t in types:
        assert edit(signed_in, piece, type=t["value"])["group"] == t["group"]
    for warmth in body["warmth"]:
        assert edit(signed_in, piece, warmth=warmth)["warmth"] == warmth
    for waterproof in body["waterproof"]:
        assert edit(signed_in, piece, waterproof=waterproof)["waterproof"] == waterproof
    for runs in body["runs"]:
        assert signed_in.patch("/api/me", json={"runs": runs}).json()["user"]["runs"] == runs


# ---- city search and weather for a known place ----

def town(name="Portland", admin1="Oregon", code="PPLA2", **more) -> dict:
    """One result in the shape Open-Meteo's geocoder returns (field names checked against the real service)."""
    return {"id": 5746545, "name": name, "admin1": admin1, "country_code": "US", "country": "United States",
            "feature_code": code, "latitude": 45.52345, "longitude": -122.67621, "elevation": 15.0,
            "population": 652503, "timezone": "America/Los_Angeles", **more}


def fake_geocoder(monkeypatch, results=None, error=None) -> list:
    """Replace weather.fetch. Returns the list its calls are recorded in."""
    calls = []

    def fetch(url, params):
        calls.append((url, params))
        if error is not None:
            raise error
        # The real service leaves "results" out altogether when nothing matches.
        return {"generationtime_ms": 0.5} if results is None else {"generationtime_ms": 0.5, "results": results}

    monkeypatch.setattr(weather, "fetch", fetch)
    return calls


def test_city_search_returns_labelled_towns_and_the_forecast_window(signed_in, monkeypatch, set_now):
    set_now(datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc))  # still Dec 5 in Oregon, already Dec 6 in England
    nowhere = {k: v for k, v in town("Springfield", code="PPL").items() if k not in ("admin1", "timezone")}
    results = [
        town(),
        town("Portland County", code="ADM2"),  # a county, not a town
        town(admin1="Maine", latitude=43.65737, longitude=-70.2589, timezone="America/New_York"),
        town("Portland International Airport", code="AIRP"),
        town(admin1="England", country_code="GB", code="PPL", timezone="Europe/London"),
        nowhere,
        town(admin1="Texas", code="PPL", timezone="Mars/Olympus_Mons"),  # a zone Python does not know
        town(admin1="Tennessee", code="PPL"),
        town(admin1="Michigan", code="PPL"),   # the sixth US town: over the limit of five
        {"name": "Portland"},                  # no feature code at all
    ]
    calls = fake_geocoder(monkeypatch, results)

    response = signed_in.get("/api/places", params={"q": "  Portl "})
    assert response.status_code == 200
    found = response.json()["places"]
    assert found[0] == {"label": "Portland, Oregon", "name": "Portland", "admin1": "Oregon",
                        "latitude": 45.52345, "longitude": -122.67621, "timezone": "America/Los_Angeles",
                        "today": "2026-12-05", "forecast_until": "2026-12-20"}
    # US towns only (England is dropped), at most five, in the geocoder's order when populations tie.
    assert [p["label"] for p in found] == ["Portland, Oregon", "Portland, Maine", "Springfield",
                                           "Portland, Texas", "Portland, Tennessee"]
    assert "outside_us" not in response.json()
    assert places.forecast_until(date(2026, 12, 5)) == date(2026, 12, 20) and weather.FORECAST_DAYS == 16
    assert (found[2]["admin1"], found[2]["timezone"]) == ("", "UTC")
    assert found[3]["timezone"] == "UTC"
    # One geocoder call, with the trimmed text.
    assert calls == [(weather.GEO_URL, {"name": "Portl", "count": 50, "language": "en", "format": "json"})]

    # "City, state" as the form asks: the geocoder gets the city alone, and the state narrows the answers.
    for typed in ("Portland, Maine", "portland,maine", "Portland, ME", "Portland, Maine, US", "Portland, mai"):
        calls = fake_geocoder(monkeypatch, results)
        labels = [p["label"] for p in signed_in.get("/api/places", params={"q": typed}).json()["places"]]
        assert labels == ["Portland, Maine"], typed
        assert calls == [(weather.GEO_URL, {"name": "Portland" if typed[0] == "P" else "portland",
                                            "count": 50, "language": "en", "format": "json"})], typed
    assert signed_in.get("/api/places", params={"q": "Portland, Nowhere"}).json() == {"places": []}
    calls = fake_geocoder(monkeypatch, results)
    assert signed_in.get("/api/places", params={"q": ", Maine"}).json() == {"places": []} and calls == []

    # Bigger cities first, and neighborhoods (PPLX) are not cities.
    fake_geocoder(monkeypatch, [town(admin1="Maine", population=68000), town(population=650000),
                                town("Pearl District", code="PPLX")])
    assert [p["label"] for p in signed_in.get("/api/places", params={"q": "Port"}).json()["places"]] == [
        "Portland, Oregon", "Portland, Maine"]
    # Only places abroad: no suggestions, and the form says ClosetCast covers US trips.
    fake_geocoder(monkeypatch, [town("Hanoi", admin1="Hanoi", country_code="VN", code="PPLC"),
                                town("Bach Mai", admin1="Hanoi", country_code="VN", code="PPLX")])
    assert signed_in.get("/api/places", params={"q": "Hanoi"}).json() == {"places": [], "outside_us": True}

    # A town with no coordinates cannot be a trip, and a name longer than a trip stores is cut to fit.
    no_coordinates = {k: v for k, v in town("Lostville", code="PPL").items() if k != "latitude"}
    fake_geocoder(monkeypatch, [no_coordinates, town("N" * 150, admin1="S" * 150, code="PPL")])
    long = signed_in.get("/api/places", params={"q": "Nn"}).json()["places"]
    assert [(p["name"], p["admin1"]) for p in long] == [("N" * 100, "S" * 100)]

    down_message = {"error": "Couldn't look up cities right now. Please try again.", "retry": True}
    fake_geocoder(monkeypatch, error=weather.WeatherUnavailable("down"))
    down = signed_in.get("/api/places", params={"q": "Portl"})
    assert (down.status_code, down.json()) == (503, down_message)
    # An answer that is JSON but not the usual object counts as the service being down too.
    for odd in ([], None, "busy"):
        monkeypatch.setattr(weather, "fetch", lambda url, params: odd)
        down = signed_in.get("/api/places", params={"q": "Portl"})
        assert (down.status_code, down.json()) == (503, down_message), odd


def test_city_search_is_empty_for_an_unknown_or_one_letter_query(signed_in, monkeypatch):
    # Until it is replaced below, weather.fetch fails the test if anything calls it (the site fixture).
    for q in ("", " ", "P", "  P  ", "x" * 81):
        response = signed_in.get("/api/places", params={"q": q})
        assert (response.status_code, response.json()) == (200, {"places": []}), q
    assert signed_in.get("/api/places").json() == {"places": []}

    calls = fake_geocoder(monkeypatch)  # nothing matches
    for q in ("Zzqxv", "Zz", "x" * 80):
        assert signed_in.get("/api/places", params={"q": q}).json() == {"places": []}
    assert [params["name"] for url, params in calls] == ["Zzqxv", "Zz", "x" * 80]
    fake_geocoder(monkeypatch, [town(code="ADM2"), town(code="AIRP")])  # matches, but none is a town
    assert signed_in.get("/api/places", params={"q": "Portland"}).json() == {"places": []}


class FixedClock(datetime):
    """Stands in for weather.datetime, so get_trip_weather's "today" is Dec 5, 2026 in any zone."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 5, 12, 0, tzinfo=tz)


def fake_open_meteo(monkeypatch, today, missing_rain_on=None, missing_low_on=None) -> list:
    """Replace weather.fetch with made-up geocoder, forecast and archive answers. Returns the urls asked for."""
    calls = []

    def fetch(url, params):
        calls.append(url)
        if url == weather.GEO_URL:
            return {"results": [town()]}
        if url == weather.FORECAST_URL:
            days = [today + timedelta(days=n) for n in range(params["forecast_days"])]
            return {"daily": {
                "time": [d.isoformat() for d in days],
                "temperature_2m_max": [50.4 + n for n in range(len(days))],
                "temperature_2m_min": [None if d == missing_low_on else 38.6 + n for n, d in enumerate(days)],
                "precipitation_sum": [None if d == missing_rain_on else round(0.03 * n, 2) for n, d in enumerate(days)]}}
        if url == weather.ARCHIVE_URL:
            first, last = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
            days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
            return {"daily": {
                "time": [d.isoformat() for d in days],
                "temperature_2m_max": [44.0 + first.year % 7 + n for n in range(len(days))],
                "temperature_2m_min": [37.0 + first.year % 5 + n for n in range(len(days))],
                "precipitation_sum": [0.25 if (first.year + n) % 2 else 0.0 for n in range(len(days))]}}
        raise AssertionError("unexpected request: " + url)

    monkeypatch.setattr(weather, "fetch", fetch)
    return calls


def test_weather_for_matches_get_trip_weather(monkeypatch):
    today = date(2026, 12, 5)
    monkeypatch.setattr(weather, "datetime", FixedClock)
    # A trip row has these two columns, and more. The extra key is ignored.
    place = {"latitude": 45.52345, "longitude": -122.67621, "city_name": "Portland"}

    def day(n):
        return today + timedelta(days=n)

    cases = [  # (source, start, end, the day with no rain value, the day with no low)
        ("forecast", day(4), day(6), None, None),
        ("forecast", day(0), day(15), None, None),    # the whole 16-day window
        ("typical", day(14), day(16), None, None),    # one day past the window
        ("typical", day(40), day(43), None, None),
        ("typical", day(1), day(3), day(2), None),    # a forecast value is missing, so typical weather is used
        ("typical", day(1), day(3), None, day(3)),
    ]
    for source, start, end, no_rain, no_low in cases:
        calls = fake_open_meteo(monkeypatch, today, no_rain, no_low)
        hers = weather.get_trip_weather("Portland", start, end)
        her_calls = list(calls)
        calls.clear()

        ours = places.weather_for(place, start, end, today)
        assert ours == {"source": hers["source"], "days": hers["days"]}, (source, start)
        assert ours["source"] == source and len(ours["days"]) == (end - start).days + 1
        # The same requests as hers, without the city look-up at the front.
        assert her_calls[0] == weather.GEO_URL and calls == her_calls[1:]

    # A typical day carries the counts packing.py reads.
    assert {"rainy_years", "cold_years", "years_checked"} <= set(ours["days"][0])

    # A trip that began yesterday: the forecast starts today, so it is a day short and typical weather is used.
    # Her function refuses past dates, so there is nothing to compare this one with.
    fake_open_meteo(monkeypatch, today)
    under_way = places.weather_for(place, day(-1), day(1), today)
    assert under_way["source"] == "typical"
    assert [d["date"] for d in under_way["days"]] == [day(n).isoformat() for n in (-1, 0, 1)]


# ---- step 4: the profile picture ----

def test_profile_picture_is_checked_stored_small_and_can_be_removed(signed_in, other_user, tagger, set_now, monkeypatch):
    assert signed_in.get("/api/me").json()["user"]["avatar_url"] is None  # initials until a picture is sent
    missing = signed_in.get("/api/me/avatar")
    assert (missing.status_code, missing.json()) == (404, NOT_FOUND)

    # A phone photo with its rotation and a location in EXIF: stored as a 256 px square JPEG with no EXIF left.
    exif = Image.Exif()
    exif[0x0112] = 6  # "rotate 90° to show": the stored pixels are 800 wide, the photo is 800 tall
    exif[0x8825] = {2: (47.0, 36.0, 0.0)}  # a GPS latitude
    set_now(T0)
    response = signed_in.put("/api/me/avatar", content=picture(size=(800, 600), exif=exif))
    assert response.status_code == 200, response.text
    me = response.json()
    assert me["user"]["avatar_url"] == "/api/me/avatar?v=2026-12-02T03:10:44Z" and me["closet"] == EMPTY_CLOSET
    assert signed_in.get("/api/me").json() == me
    shown = signed_in.get(me["user"]["avatar_url"])
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/jpeg"
    assert (shown.headers["cache-control"], shown.headers["x-content-type-options"]) == ("private, max-age=300", "nosniff")
    img = Image.open(io.BytesIO(shown.content))
    assert (img.format, img.size, dict(img.getexif())) == ("JPEG", (256, 256), {})
    assert len(rows("SELECT user_id FROM avatars")) == 1 and tagger.calls == 0  # no Claude call for a picture

    # A new picture replaces the old one, and its address changes so the browser's copy is not reused.
    set_now(T0 + timedelta(minutes=1))
    out = io.BytesIO()
    Image.new("RGB", (300, 900), "red").save(out, "PNG")
    me = signed_in.put("/api/me/avatar", content=out.getvalue()).json()
    assert me["user"]["avatar_url"] == "/api/me/avatar?v=2026-12-02T03:11:44Z"
    assert len(rows("SELECT user_id FROM avatars")) == 1
    kept = signed_in.get("/api/me/avatar").content
    assert kept != shown.content
    img = Image.open(io.BytesIO(kept))
    assert img.size == (256, 256) and img.getpixel((128, 128))[0] > 200  # the red one

    # The piece photo checks apply: empty, too many bytes, not a photo, a refused format, too many pixels.
    padding = bytes(closet.MAX_PHOTO_BYTES)
    for body, status, message in ((b"", 400, {"error": "No photo was sent.", "retry": False}),
                                  (picture() + padding, 413, TOO_LARGE),
                                  (b"not a picture", 415, WRONG_TYPE),
                                  (picture("TIFF"), 415, WRONG_TYPE),
                                  (picture("BMP"), 415, WRONG_TYPE)):
        response = signed_in.put("/api/me/avatar", content=body)
        assert (response.status_code, response.json()) == (status, message)
    monkeypatch.setattr(closet, "MAX_PIXELS", 100 * 100)
    response = signed_in.put("/api/me/avatar", content=picture())
    assert (response.status_code, response.json()) == (413, TOO_LARGE)
    # None of those touched the stored picture.
    assert signed_in.get("/api/me/avatar").content == kept
    assert signed_in.get("/api/me").json()["user"]["avatar_url"] == "/api/me/avatar?v=2026-12-02T03:11:44Z"

    # Nobody else sees it, and another site's page cannot change it.
    assert other_user.get("/api/me/avatar").status_code == 404
    assert other_user.get("/api/me").json()["user"]["avatar_url"] is None
    assert browser(signed_in).get("/api/me/avatar").status_code == 401
    for method in ("PUT", "DELETE"):
        response = signed_in.request(method, "/api/me/avatar", content=picture(),
                                     headers={"Origin": "https://evil.example"})
        assert (response.status_code, response.json()) == (403, OTHER_SITE), method
    assert signed_in.get("/api/me/avatar").content == kept

    # Remove: back to initials. Removing again is fine.
    response = signed_in.delete("/api/me/avatar")
    assert response.status_code == 200 and response.json()["user"]["avatar_url"] is None
    assert signed_in.get("/api/me/avatar").status_code == 404
    assert rows("SELECT user_id FROM avatars") == [] and rows("SELECT avatar_at FROM users WHERE first_name = 'Maya'") == \
        [{"avatar_at": ""}]
    assert signed_in.delete("/api/me/avatar").json() == signed_in.get("/api/me").json()
