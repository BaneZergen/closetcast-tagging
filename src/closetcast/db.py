"""The database: Postgres on Neon in production, a SQLite file on a laptop and in the tests.

There is no ORM. Every query is plain SQL written so that both databases accept it.

SQL rules for every query in this project:
- no literal question mark or percent sign in SQL text; single quotes only
- no LIKE, no RETURNING, no INSERT OR REPLACE (ON CONFLICT ... DO UPDATE or DO NOTHING is fine)
- no GROUP BY with unaggregated columns; counts use COUNT(*)
- every list query has an ORDER BY ending in a unique column (created_at, id; position, piece_id)
- flags are INTEGER 0/1 and compared with = 1; bool parameters go through clean_params
- text is lower-cased in Python before it is stored or looked up
- read bytes as bytes(row["jpeg"])
- after Duplicate, leave the `with db.connect()` block. Postgres aborts the whole transaction on a
  unique-key error and SQLite does not, so code that carries on passes the tests and fails on Neon.
  Where a clash is expected and harmless, use ON CONFLICT ... DO NOTHING.
"""
from __future__ import annotations

import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager, suppress
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from .web import ApiError

# One statement per entry, because sqlite3 refuses several statements in one call.
# {blob} is the only type the two databases spell differently.
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        username TEXT NOT NULL,
        first_name TEXT NOT NULL,
        last_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        runs TEXT NOT NULL DEFAULT '',
        welcome_seen INTEGER NOT NULL DEFAULT 0,
        avatar_at TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS avatars (
        user_id TEXT PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
        jpeg {blob} NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id)",
    """CREATE TABLE IF NOT EXISTS signin_failures (
        email TEXT NOT NULL,
        at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS signin_failures_email ON signin_failures (email)",
    """CREATE TABLE IF NOT EXISTS pieces (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        status TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        type TEXT NOT NULL DEFAULT '',
        warmth TEXT NOT NULL DEFAULT '',
        waterproof TEXT NOT NULL DEFAULT '',
        thermal INTEGER NOT NULL DEFAULT 0,
        checked INTEGER NOT NULL,
        tagger_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        saved_at TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS pieces_user_status ON pieces (user_id, status)",
    """CREATE TABLE IF NOT EXISTS piece_photos (
        piece_id TEXT PRIMARY KEY REFERENCES pieces (id) ON DELETE CASCADE,
        jpeg {blob} NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS trips (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
        city_name TEXT NOT NULL,
        admin1 TEXT NOT NULL DEFAULT '',
        latitude DOUBLE PRECISION NOT NULL,
        longitude DOUBLE PRECISION NOT NULL,
        timezone TEXT NOT NULL,
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        weather_json TEXT,
        weather_fetched_at TEXT,
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS trips_user ON trips (user_id)",
    """CREATE TABLE IF NOT EXISTS trip_items (
        trip_id TEXT NOT NULL REFERENCES trips (id) ON DELETE CASCADE,
        piece_id TEXT NOT NULL REFERENCES pieces (id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        removed INTEGER NOT NULL DEFAULT 0,
        packed INTEGER NOT NULL DEFAULT 0,
        stale INTEGER NOT NULL DEFAULT 0,
        reason TEXT NOT NULL DEFAULT '',
        position INTEGER NOT NULL,
        PRIMARY KEY (trip_id, piece_id)
    )""",
]

NOT_SET_UP = "Accounts aren't set up yet."
UNREACHABLE = "Couldn't reach the database. Please try again."


class Duplicate(Exception):
    """A unique key clashed (for example, the email already has an account)."""


class DatabaseError(Exception):
    """A Postgres error with its text removed. Only the error's class name is kept."""


# ---- small helpers ----

def new_id() -> str:
    return secrets.token_hex(8)


def now() -> datetime:
    """The current UTC time in whole seconds. Tests replace this to move the clock."""
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime) -> str:
    """Text like 2026-12-02T03:10:44Z. One fixed format, so plain text comparison orders times."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_in(timezone_name: str) -> date:
    """Today's date in a city's time zone."""
    return now().astimezone(ZoneInfo(timezone_name)).date()


def clean_params(params) -> list:
    """Postgres refuses True/False for an INTEGER column, so send 1/0."""
    return [int(p) if isinstance(p, bool) else p for p in params]


def to_postgres(sql: str) -> str:
    """Our SQL marks parameters with ?. psycopg wants %s."""
    return sql.replace("?", "%s")


def statements(postgres: bool) -> list[str]:
    """SCHEMA with the byte column type filled in."""
    return [s.format(blob="BYTEA" if postgres else "BLOB") for s in SCHEMA]


# ---- the connection ----

def configured() -> bool:
    """False only on Vercel with no DATABASE_URL. A laptop falls back to a SQLite file."""
    return bool(os.environ.get("DATABASE_URL")) or not os.environ.get("VERCEL")


class Conn:
    """One open connection. all, one and run are the only ways the rest of the code talks to it."""

    def __init__(self, raw, postgres: bool, target: str):
        self.raw, self.postgres, self.target = raw, postgres, target

    def _execute(self, sql: str, params):
        params = clean_params(params)
        # Checked on SQLite too: a stray ? or % passes there and fails only on Postgres, where no test runs.
        if "%" in sql or sql.count("?") != len(params):
            raise ValueError("SQL breaks the rules at the top of db.py")
        if not self.postgres:
            try:
                return self.raw.execute(sql, params)
            except sqlite3.IntegrityError as exc:
                if str(exc).startswith("UNIQUE constraint failed"):
                    raise Duplicate() from None
                raise
        import psycopg

        try:
            return self.raw.execute(to_postgres(sql), params)
        except psycopg.errors.UniqueViolation:
            raise Duplicate() from None
        except psycopg.Error as exc:
            # A Postgres message can quote the row or the host, so it must not reach a traceback.
            raise DatabaseError(type(exc).__name__) from None

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(row) for row in self._execute(sql, params).fetchall()]

    def one(self, sql: str, params=()) -> dict | None:
        row = self._execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def run(self, sql: str, params=()) -> int:
        """For INSERT, UPDATE and DELETE. Returns how many rows changed."""
        return self._execute(sql, params).rowcount

    def commit(self) -> None:
        if not self.postgres:
            return self.raw.commit()
        import psycopg

        try:
            self.raw.commit()
        except psycopg.Error as exc:  # the same rule as _execute: the driver's text is dropped
            raise DatabaseError(type(exc).__name__) from None


def _open() -> Conn:
    url = os.environ.get("DATABASE_URL")
    if url:
        import psycopg  # imported here so a laptop without Postgres never needs it loaded
        from psycopg.rows import dict_row

        # No prepared statements: Neon's pooler hands each transaction to a different server.
        raw = psycopg.connect(url, prepare_threshold=None, connect_timeout=10, row_factory=dict_row)
        return Conn(raw, True, url)
    path = os.environ.get("CLOSETCAST_DB_PATH", "closetcast.db")
    raw = sqlite3.connect(path)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON")  # SQLite ignores ON DELETE CASCADE without this
    return Conn(raw, False, "sqlite:" + path)


_ready: set[str] = set()  # the databases whose tables this process has already created
_ready_lock = threading.Lock()


def tables_exist(conn: Conn) -> bool:
    """Postgres only: True when an earlier cold start already created the tables."""
    # CREATE INDEX IF NOT EXISTS locks its table against writes even when the index is already there,
    # so a new instance must not run the schema again while people are signing in.
    if not conn.postgres:
        return False  # on SQLite running the schema again is harmless
    # Postgres creates the schema in one transaction, so the last table existing means all of it does.
    row = conn.one("SELECT COUNT(*) AS n FROM information_schema.tables"
                   " WHERE table_schema = current_schema() AND table_name = 'trip_items'")
    return row["n"] > 0


def init(conn: Conn) -> None:
    """Create the tables the first time this process meets a database."""
    # Keyed by database, not one flag: each test has its own file and needs its own tables.
    with _ready_lock:
        if conn.target in _ready:
            return
        if not tables_exist(conn):
            try:
                for statement in statements(conn.postgres):
                    conn.run(statement)
            except Duplicate:
                # Two instances creating the tables at the same moment can clash on Postgres.
                # Ask for a retry, so sign-up never reads this as "that email is taken".
                raise ApiError(503, UNREACHABLE, retry=True) from None
            conn.commit()  # so a request that fails later cannot roll the tables back
        _ready.add(conn.target)


@contextmanager
def connect():
    """`with db.connect() as conn:` commits on success, rolls back on an error, always closes."""
    if not configured():
        raise ApiError(503, NOT_SET_UP)
    try:
        conn = _open()
    except Exception:
        # `from None` drops the driver's message, which names the database host.
        raise ApiError(503, UNREACHABLE, retry=True) from None
    try:
        init(conn)
        yield conn
        conn.commit()
    except BaseException:
        with suppress(Exception):  # a dead connection cannot roll back; keep the first error
            conn.raw.rollback()
        raise
    finally:
        conn.raw.close()
