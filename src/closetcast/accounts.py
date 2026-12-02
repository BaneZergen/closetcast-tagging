"""Account routes: sign up, sign in, sign out, the signed-in user's profile and profile picture."""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import auth, closet, db, pieces, web
from .web import ApiError

# Every write on this router is refused when it comes from another site's page.
router = APIRouter(dependencies=[Depends(web.same_origin)])

MAX_EMAIL = 254
CHECK_FIELDS = "Check the highlighted fields."
EMAIL_TAKEN = "That email already has an account."
WRONG = "Email or password is wrong. Try again."
LOCKED = "Too many tries. Wait 15 minutes and try again."

# The only columns PATCH /api/me can write. The SQL is built from this tuple, never from the body's keys.
PROFILE_COLUMNS = ("first_name", "last_name", "username", "runs", "welcome_seen")


class SignUp(web.Body):
    first_name: str
    last_name: str
    username: str = ""  # no longer asked for (Dec 2, 2026); still accepted from older clients
    email: str
    password: str


class SignIn(web.Body):
    email: str
    password: str


class ProfileEdit(web.Body):
    # The defaults are never read: model_dump(exclude_unset=True) keeps only the keys that were sent.
    first_name: str = ""
    last_name: str = ""
    username: str = ""
    runs: Literal["cold", "just_right", "warm"] | None = None  # null means "not answered"
    welcome_seen: bool = False


# ---- field rules ----

def clean_email(email: str) -> str:
    return email.strip().lower()


def valid_email(email: str) -> bool:
    """One @, a dot after it, no spaces. Enough to catch typos; only a real message proves an address."""
    if len(email) > MAX_EMAIL or email.count("@") != 1 or any(c.isspace() for c in email):
        return False
    name, domain = email.split("@")
    return bool(name) and "." in domain.strip(".")


def check_profile(values: dict) -> dict:
    """Field errors for whichever of the three profile text fields are present."""
    fields = {}
    if "first_name" in values and not 1 <= len(values["first_name"]) <= 40:
        fields["first_name"] = "Enter your first name."
    if "last_name" in values and not 1 <= len(values["last_name"]) <= 40:
        fields["last_name"] = "Enter your last name."
    if "username" in values and not re.fullmatch(r"[A-Za-z0-9_]{3,20}", values["username"]):
        fields["username"] = "Use 3 to 20 letters, numbers or underscores."
    return fields


def check_signup(conn, values: dict) -> dict:
    """Every field problem at once, so the form can mark them all (mock-up A2)."""
    fields = check_profile(values)
    if not valid_email(values["email"]):
        fields["email"] = "Enter a valid email address."
    elif conn.one("SELECT id FROM users WHERE email = ?", [values["email"]]):
        fields["email"] = EMAIL_TAKEN
    if len(values["password"]) < 8:
        fields["password"] = "Use at least 8 characters."
    elif len(values["password"]) > auth.MAX_PASSWORD:
        fields["password"] = "Use 200 characters or fewer."
    return fields


def trimmed(values: dict) -> dict:
    """Trim the text fields. The password is left exactly as typed."""
    out = dict(values)
    for key in ("first_name", "last_name", "username"):
        if key in out:
            out[key] = out[key].strip()
    if "email" in out:
        out["email"] = clean_email(out["email"])
    return out


# ---- JSON shapes ----

def user_json(user: dict) -> dict:
    return {
        "first_name": user["first_name"],
        "last_name": user["last_name"],
        "username": user["username"],
        "runs": user["runs"] or None,
        "welcome_seen": bool(user["welcome_seen"]),
        "avatar_url": avatar_url(user["avatar_at"]),
    }


def avatar_url(avatar_at: str) -> str | None:
    """None means "show initials". ?v= changes with every upload, so the browser's 5-minute copy is never stale."""
    return f"/api/me/avatar?v={avatar_at}" if avatar_at else None


def closet_counts(conn, user_id: str) -> dict:
    return closet.counts(conn, user_id)


def me_json(conn, user: dict) -> dict:
    return {"user": user_json(user), "closet": closet_counts(conn, user["id"])}


def load_user(conn, user_id: str) -> dict:
    return conn.one("SELECT " + auth.USER_COLUMNS + " FROM users WHERE id = ?", [user_id])


def start_session(conn, user_id: str, request: Request) -> str:
    """End the session the browser came in with, clear this user's expired ones, issue a new one."""
    old = request.cookies.get(auth.cookie_name())
    if old:
        auth.end_session(conn, old)
    conn.run("DELETE FROM sessions WHERE user_id = ? AND expires_at <= ?", [user_id, db.iso(db.now())])
    return auth.new_session(conn, user_id)


def with_cookie(content: dict, token: str, status: int) -> JSONResponse:
    response = JSONResponse(content, status_code=status)
    auth.set_cookie(response, token)
    return response


# ---- endpoints ----

@router.post("/api/auth/signup")
def signup(body: SignUp, request: Request):
    values = trimmed(body.model_dump())
    if not values["username"]:
        del values["username"]  # left blank: skip its check and store an empty username
    try:
        with db.connect() as conn:
            fields = check_signup(conn, values)
            if fields:
                raise ApiError(400, CHECK_FIELDS, fields=fields)
            if conn.one("SELECT COUNT(*) AS n FROM users")["n"] >= auth.MAX_ACCOUNTS:
                raise ApiError(400, "Sign-ups are closed right now.")
            user_id = db.new_id()
            conn.run(
                "INSERT INTO users (id, email, username, first_name, last_name, password_hash, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                [user_id, values["email"], values.get("username", ""), values["first_name"], values["last_name"],
                 auth.hash_password(values["password"]), db.iso(db.now())])
            token = start_session(conn, user_id, request)
            content = me_json(conn, load_user(conn, user_id))
    except db.Duplicate:
        # Two sign-ups with one email at the same moment: the second finds out here.
        raise ApiError(400, CHECK_FIELDS, fields={"email": EMAIL_TAKEN}) from None
    return with_cookie(content, token, 201)


@router.post("/api/auth/signin")
def signin(body: SignIn, request: Request):
    email = clean_email(body.email)
    # No account can have an email or password this long, so skip the work.
    if len(email) > MAX_EMAIL or len(body.password) > auth.MAX_PASSWORD:
        raise ApiError(401, WRONG)
    # The try is written down, and committed, before it is counted. Counting first let a burst of
    # requests at the same moment all see "under ten" and all get a password check.
    with db.connect() as conn:
        auth.note_failure(conn, email)
    token, is_locked = None, False
    with db.connect() as conn:
        if auth.locked(conn, email):
            is_locked = True  # before scrypt, and the same for emails with no account
        else:
            user = conn.one("SELECT " + auth.USER_COLUMNS + ", password_hash FROM users WHERE email = ?", [email])
            # The same scrypt work whether or not the account exists, so timing gives nothing away.
            stored = user.pop("password_hash") if user else auth.dummy_hash()
            if auth.check_password(body.password, stored) and user:
                auth.clear_failures(conn, email)  # this also removes the row written above
                token = start_session(conn, user["id"], request)
                content = me_json(conn, user)
    # Raised after the block, so nothing inside it is rolled back. A wrong password needs no new row.
    if is_locked:
        raise ApiError(429, LOCKED)
    if token is None:
        raise ApiError(401, WRONG)
    return with_cookie(content, token, 200)


@router.post("/api/auth/signout")
def signout(request: Request):
    token = request.cookies.get(auth.cookie_name())
    if token and db.configured():
        with db.connect() as conn:
            auth.end_session(conn, token)
    response = JSONResponse({"ok": True})
    auth.clear_cookie(response)
    return response


@router.get("/api/me")
def get_me(user: dict = Depends(auth.require_user)):
    with db.connect() as conn:
        return me_json(conn, user)


@router.patch("/api/me")
def edit_me(body: ProfileEdit, user: dict = Depends(auth.require_user)):
    changes = trimmed(body.model_dump(exclude_unset=True))
    fields = check_profile(changes)
    if fields:
        raise ApiError(400, CHECK_FIELDS, fields=fields)
    if "runs" in changes:
        changes["runs"] = changes["runs"] or ""  # null is stored as '', "not answered"
    columns = [c for c in PROFILE_COLUMNS if c in changes]
    with db.connect() as conn:
        if columns:
            conn.run("UPDATE users SET " + ", ".join(c + " = ?" for c in columns) + " WHERE id = ?",
                     [changes[c] for c in columns] + [user["id"]])
        return me_json(conn, load_user(conn, user["id"]))


# ---- profile picture ----

AVATAR_SIDE = 256  # the picture is stored as a 256 px square JPEG


def store_avatar(user_id: str, body: bytes) -> dict:
    """Check and shrink the picture, then store it. The same size, format and pixel checks as a piece photo."""
    closet.check_size(body)
    jpeg = closet.display_jpeg(body, AVATAR_SIDE, square=True)  # 415 or 413 here, before anything is written
    with db.connect() as conn:
        # One picture per user: a new upload replaces the old one.
        conn.run("INSERT INTO avatars (user_id, jpeg) VALUES (?, ?)"
                 " ON CONFLICT (user_id) DO UPDATE SET jpeg = excluded.jpeg", [user_id, jpeg])
        conn.run("UPDATE users SET avatar_at = ? WHERE id = ?", [db.iso(db.now()), user_id])
        return me_json(conn, load_user(conn, user_id))


@router.put("/api/me/avatar")
async def put_avatar(request: Request, user: dict = Depends(auth.require_user)):
    """The body is the image file itself, not a form, as for POST /api/pieces."""
    body = await request.body()
    return await run_in_threadpool(store_avatar, user["id"], body)  # decoding a photo is slow work


@router.get("/api/me/avatar")
def get_avatar(user: dict = Depends(auth.require_user)):
    with db.connect() as conn:
        row = conn.one("SELECT jpeg FROM avatars WHERE user_id = ?", [user["id"]])
    if row is None:
        raise ApiError(404, pieces.NOT_FOUND)
    # "private" keeps it out of shared caches. A new upload changes the ?v= in avatar_url.
    return Response(bytes(row["jpeg"]), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.delete("/api/me/avatar")
def delete_avatar(user: dict = Depends(auth.require_user)):
    """Back to initials. Deleting when there is no picture is fine."""
    with db.connect() as conn:
        conn.run("DELETE FROM avatars WHERE user_id = ?", [user["id"]])
        conn.run("UPDATE users SET avatar_at = '' WHERE id = ?", [user["id"]])
        return me_json(conn, load_user(conn, user["id"]))
