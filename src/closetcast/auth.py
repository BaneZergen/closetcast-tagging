"""Passwords, sessions, the session cookie and the sign-in limiter. Standard library only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import timedelta

from fastapi import Request

from . import db
from .web import ApiError

# scrypt cost. n=2**15 needs more memory than Python's OpenSSL allows by default.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 5

MAX_ACCOUNTS = 200
MAX_FAILURES = 10    # failed sign-ins per email before the lock. Ten, so a few typos on stage are fine.
LOCK_MINUTES = 15
SESSION_DAYS = 30
MAX_PASSWORD = 200

# What a signed-in request may know about its user. Never password_hash.
USER_COLUMNS = "id, username, first_name, last_name, runs, welcome_seen, avatar_at"


# ---- passwords ----

def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)


def hash_password(password: str) -> str:
    """scrypt$n$r$p$salt$hash. The cost is stored with the hash so it can be raised later."""
    salt = os.urandom(16)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def check_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    tried = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(tried, base64.b64decode(digest))  # constant-time compare


def dummy_hash() -> str:
    """Checked when the email has no account, so a miss costs the same scrypt run as a real one."""
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(bytes(16))}${_b64(bytes(32))}"


# ---- sessions ----

def token_hash(token: str) -> str:
    """Only this goes in the database. A fast hash is enough because the token is 256 random bits."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(conn, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = db.now()
    conn.run("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
             [token_hash(token), user_id, db.iso(now), db.iso(now + timedelta(days=SESSION_DAYS))])
    return token


def user_for_token(conn, token: str) -> dict | None:
    """The user a cookie token belongs to, or None when it is unknown or expired."""
    return conn.one(
        "SELECT " + USER_COLUMNS + " FROM users JOIN sessions ON sessions.user_id = users.id"
        " WHERE sessions.token_hash = ? AND sessions.expires_at > ?",
        [token_hash(token), db.iso(db.now())])


def end_session(conn, token: str) -> None:
    conn.run("DELETE FROM sessions WHERE token_hash = ?", [token_hash(token)])


# ---- the cookie ----

def on_vercel() -> bool:
    return bool(os.environ.get("VERCEL"))


def cookie_name() -> str:
    # A __Host- cookie needs https, which a laptop run does not have.
    return "__Host-session" if on_vercel() else "session"


def _write_cookie(response, value: str, max_age: int) -> None:
    # No domain is set, so the cookie belongs to this exact host.
    response.set_cookie(cookie_name(), value, max_age=max_age, path="/", httponly=True,
                        samesite="lax", secure=on_vercel())


def set_cookie(response, token: str) -> None:
    _write_cookie(response, token, SESSION_DAYS * 24 * 60 * 60)


def clear_cookie(response) -> None:
    # Same name and attributes with Max-Age=0. Browsers ignore a __Host- clear without Secure and Path=/.
    _write_cookie(response, "", 0)


def require_user(request: Request) -> dict:
    """Dependency for signed-in endpoints. Opens and closes its own connection."""
    if not db.configured():
        raise ApiError(503, db.NOT_SET_UP)
    token = request.cookies.get(cookie_name())
    user = None
    if token:
        with db.connect() as conn:
            user = user_for_token(conn, token)
    if user is None:
        raise ApiError(401, "Please sign in.")
    return user


# ---- the sign-in limiter ----
# Kept in the database because serverless instances share no memory.

def _lock_start() -> str:
    return db.iso(db.now() - timedelta(minutes=LOCK_MINUTES))


def locked(conn, email: str) -> bool:
    """True from the eleventh try on. Sign-in records each try before it asks, so the count includes this one."""
    row = conn.one("SELECT COUNT(*) AS n FROM signin_failures WHERE email = ? AND at > ?",
                   [email, _lock_start()])
    # A refused try is counted too, so someone who keeps trying keeps the lock on.
    return row["n"] > MAX_FAILURES


def note_failure(conn, email: str) -> None:
    # Old rows for every email go first, so the table cannot grow without limit.
    conn.run("DELETE FROM signin_failures WHERE at <= ?", [_lock_start()])
    conn.run("INSERT INTO signin_failures (email, at) VALUES (?, ?)", [email, db.iso(db.now())])


def clear_failures(conn, email: str) -> None:
    conn.run("DELETE FROM signin_failures WHERE email = ?", [email])
