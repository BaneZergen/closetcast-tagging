"""Accounts: sign up, sign in, sign out, the profile, and the database layer under them.

Runs on a temporary SQLite file. No test here calls Claude, the weather service or Postgres.
"""
import hashlib
import json
import os
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from closetcast import accounts, auth, db
from closetcast.web import ApiError

ME = {"user": {"first_name": "Maya", "last_name": "Lee", "username": "mayapacks",
               "runs": None, "welcome_seen": False, "avatar_url": None},
      "closet": {"saved": 0, "drafts": 0, "needs_check": 0}}
GENERIC = {"error": "The request is missing a field or has the wrong shape.", "retry": False}
WRONG = {"error": "Email or password is wrong. Try again.", "retry": False}
OTHER_SITE = {"error": "This request came from another site.", "retry": False}
T0 = datetime(2026, 12, 2, 3, 10, 44, tzinfo=timezone.utc)


def browser(site):
    """A second browser on the same site, with no cookies."""
    return TestClient(site.app)


def rows(sql, params=()):
    with db.connect() as conn:
        return conn.all(sql, params)


def signin(client, email, password, **kwargs):
    return client.post("/api/auth/signin", json={"email": email, "password": password}, **kwargs)


def cookie_parts(response):
    return [part.strip() for part in response.headers["set-cookie"].split(";")]


# ---- passwords ----

def test_password_hash_round_trip_and_wrong_password():
    # Not lowered here, so this also proves the real scrypt cost runs on this machine.
    stored = auth.hash_password("correct horse 9")
    assert stored.startswith("scrypt$16384$8$5$") and len(stored.split("$")) == 6
    assert auth.check_password("correct horse 9", stored)
    assert not auth.check_password("correct horse 8", stored)
    assert auth.hash_password("correct horse 9") != stored  # a new salt every time
    assert not auth.check_password("correct horse 9", auth.dummy_hash())


# ---- sign up ----

def test_signup_signs_in_and_sets_the_cookie(site, maya):
    assert site.get("/api/me").status_code == 401
    assert site.get("/api/me").json() == {"error": "Please sign in.", "retry": False}

    response = site.post("/api/auth/signup", json=maya)
    assert response.status_code == 201 and response.json() == ME
    parts = cookie_parts(response)
    assert parts[0].startswith("session=") and len(parts[0]) > len("session=") + 40
    assert {"HttpOnly", "Max-Age=2592000", "Path=/", "SameSite=lax"} <= set(parts)
    assert "Secure" not in parts and not any(p.lower().startswith("domain") for p in parts)

    me = site.get("/api/me")
    assert me.status_code == 200 and me.json() == ME


def test_production_cookie_is_host_prefixed_and_secure_and_clears_the_same_way(monkeypatch):
    from starlette.responses import Response

    monkeypatch.setenv("VERCEL", "1")
    made, cleared = Response(), Response()
    auth.set_cookie(made, "tok123")
    auth.clear_cookie(cleared)
    made, cleared = cookie_parts(made), cookie_parts(cleared)

    assert made[0] == "__Host-session=tok123"
    assert set(made[1:]) == {"HttpOnly", "Max-Age=2592000", "Path=/", "SameSite=lax", "Secure"}
    # A __Host- cookie is only cleared by a header with the same name, Secure and Path=/.
    assert cleared[0] == '__Host-session=""'
    assert set(cleared[1:]) == {"HttpOnly", "Max-Age=0", "Path=/", "SameSite=lax", "Secure"}


def test_production_cookie_is_read_back_by_its_own_name(site, maya, monkeypatch):
    monkeypatch.setattr(auth, "on_vercel", lambda: True)
    client = TestClient(site.app, base_url="https://testserver")  # a Secure cookie is only sent back over https
    response = client.post("/api/auth/signup", json=maya)
    assert response.status_code == 201 and response.headers["set-cookie"].startswith("__Host-session=")
    assert client.get("/api/me").status_code == 200

    # Signing in again ends the session the __Host- cookie named, and signing out ends the new one.
    assert signin(client, maya["email"], maya["password"]).status_code == 200
    assert len(rows("SELECT user_id FROM sessions")) == 1
    assert client.post("/api/auth/signout").json() == {"ok": True}
    assert client.get("/api/me").status_code == 401
    assert rows("SELECT user_id FROM sessions") == []


def test_signup_works_without_a_username(site, maya):
    """The sign-up form no longer asks for a username (Dec 2, 2026)."""
    no_username = {k: v for k, v in maya.items() if k != "username"}
    response = site.post("/api/auth/signup", json=no_username)
    assert response.status_code == 201
    assert response.json()["user"]["first_name"] == "Maya" and response.json()["user"]["username"] == ""
    blank = site.post("/api/auth/signup", json={**no_username, "email": "other@example.com", "username": "  "})
    assert blank.status_code == 201


def test_signup_reports_every_bad_field_at_once(signed_in, maya):
    bad = {"first_name": "   ", "last_name": "", "username": "a b",
           "email": "  MAYA@Example.com ", "password": "short"}
    response = browser(signed_in).post("/api/auth/signup", json=bad)
    assert response.status_code == 400
    assert response.json() == {
        "error": "Check the highlighted fields.", "retry": False,
        "fields": {"first_name": "Enter your first name.", "last_name": "Enter your last name.",
                   "username": "Use 3 to 20 letters, numbers or underscores.",
                   "email": "That email already has an account.",
                   "password": "Use at least 8 characters."}}
    assert "set-cookie" not in response.headers

    other = {**maya, "first_name": "M" * 41, "username": "ab", "email": "maya@example", "password": "p" * 201}
    fields = browser(signed_in).post("/api/auth/signup", json=other).json()["fields"]
    assert fields == {"first_name": "Enter your first name.",
                      "username": "Use 3 to 20 letters, numbers or underscores.",
                      "email": "Enter a valid email address.",
                      "password": "Use 200 characters or fewer."}
    for email in ["no-at-sign.com", "two@@example.com", "spa ce@example.com", "@example.com", "a" * 250 + "@b.co"]:
        answer = browser(signed_in).post("/api/auth/signup", json={**maya, "email": email}).json()
        assert answer["fields"] == {"email": "Enter a valid email address."}
    assert len(rows("SELECT id FROM users")) == 1  # only Maya


def test_signups_close_at_the_account_limit(signed_in, maya, monkeypatch):
    monkeypatch.setattr(auth, "MAX_ACCOUNTS", 1)
    second = {**maya, "email": "second@example.com"}
    response = browser(signed_in).post("/api/auth/signup", json=second)
    assert response.status_code == 400
    assert response.json() == {"error": "Sign-ups are closed right now.", "retry": False}
    assert len(rows("SELECT id FROM users")) == 1

    monkeypatch.setattr(auth, "MAX_ACCOUNTS", 2)
    assert browser(signed_in).post("/api/auth/signup", json=second).status_code == 201


def test_signup_that_loses_a_race_for_the_email_gets_the_same_message(signed_in, maya, monkeypatch):
    # Two sign-ups with one email at the same moment both pass the first check. Skipping it stands in for that.
    # monkeypatch.context(), not undo(): undo would also reset the temporary database path.
    with monkeypatch.context() as patch:
        patch.setattr(accounts, "check_signup", lambda conn, values: {})
        response = browser(signed_in).post("/api/auth/signup", json=maya)
    assert response.status_code == 400
    assert response.json() == {"error": "Check the highlighted fields.", "retry": False,
                               "fields": {"email": "That email already has an account."}}
    assert "set-cookie" not in response.headers
    assert len(rows("SELECT id FROM users")) == 1 and len(rows("SELECT user_id FROM sessions")) == 1


def test_deleting_a_user_removes_what_they_own(signed_in, maya):
    # The owner deletes an account with this one SQL line, so the foreign keys must cascade on SQLite too.
    with db.connect() as conn:
        assert conn.run("DELETE FROM users WHERE email = ?", [maya["email"]]) == 1
    assert rows("SELECT user_id FROM sessions") == []
    assert signed_in.get("/api/me").status_code == 401


# ---- sign in ----

def test_signin_wrong_password_and_unknown_email_look_the_same(signed_in, maya, monkeypatch):
    checked, real = [], auth.check_password
    monkeypatch.setattr(auth, "check_password", lambda password, stored: checked.append(stored) or real(password, stored))

    client = browser(signed_in)
    wrong_password = signin(client, maya["email"], "not her password")
    unknown_email = signin(client, "nobody@example.com", maya["password"])
    too_long = signin(client, "a" * 300 + "@example.com", maya["password"])
    for response in (wrong_password, unknown_email, too_long):
        assert response.status_code == 401 and response.json() == WRONG
        assert "set-cookie" not in response.headers
    assert client.get("/api/me").status_code == 401
    # The unknown email cost one scrypt run too, against the dummy hash, so timing does not show which emails exist.
    assert len(checked) == 2 and checked[1] == auth.dummy_hash()

    # The email is trimmed and lower-cased before the lookup.
    response = signin(client, "  Maya@Example.COM ", maya["password"])
    assert response.status_code == 200 and response.json() == ME
    assert client.get("/api/me").json() == ME


def test_signin_locks_after_ten_failures_for_registered_and_unregistered_emails_alike(signed_in, maya, monkeypatch):
    client = browser(signed_in)
    locked = {"error": "Too many tries. Wait 15 minutes and try again.", "retry": False}

    # A good sign-in clears the count, so nine misses before it do not add to the ten after.
    for _ in range(9):
        assert signin(client, maya["email"], "wrong").status_code == 401
    assert signin(client, maya["email"], maya["password"]).status_code == 200
    for email in (maya["email"], "nobody@example.com"):
        for n in range(10):
            tried = email.upper() if n == 0 else email  # counted as the same email
            assert signin(client, tried, "wrong").json() == WRONG

    def no_scrypt(password, stored):
        raise AssertionError("a locked email must be refused before scrypt runs")

    monkeypatch.setattr(auth, "check_password", no_scrypt)
    for email in (maya["email"], "nobody@example.com"):
        response = signin(client, email, maya["password"])  # even the right password
        assert response.status_code == 429 and response.json() == locked
    assert signed_in.get("/api/me").status_code == 200  # a session that is already open is not affected


def test_a_burst_of_sign_ins_at_once_gets_only_ten_password_checks(signed_in, maya, monkeypatch):
    # Checking the count before recording the try let all forty of these through to scrypt.
    checks, real = [], auth.check_password
    barrier = threading.Barrier(20)

    def slow_check(password, stored):
        checks.append(1)
        return real(password, stored)

    monkeypatch.setattr(auth, "check_password", slow_check)

    def attempt(_):
        client = browser(signed_in)  # one browser per thread, like separate attackers
        barrier.wait()  # all twenty start together
        return signin(client, maya["email"], "wrong").status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(attempt, range(20)))
    # At most ten. Tries that land together may count each other, so fewer can get through, never more.
    assert set(statuses) <= {401, 429} and statuses.count(401) <= 10
    assert len(checks) == statuses.count(401)
    assert signin(browser(signed_in), maya["email"], maya["password"]).status_code == 429


def test_old_failures_are_pruned(signed_in, maya, set_now):
    client = browser(signed_in)
    set_now(T0)
    for _ in range(10):
        signin(client, maya["email"], "wrong")
    for _ in range(3):
        signin(client, "nobody@example.com", "wrong")
    assert signin(client, maya["email"], maya["password"]).status_code == 429
    # Every try is recorded before it is counted, so the refused one is the fourteenth row.
    assert len(rows("SELECT email FROM signin_failures")) == 14

    # The lock lifts on its own after 15 minutes, before anything has deleted the old rows.
    set_now(T0 + timedelta(minutes=15, seconds=-1))
    with db.connect() as conn:
        assert auth.locked(conn, maya["email"])
    set_now(T0 + timedelta(minutes=15))
    with db.connect() as conn:
        assert not auth.locked(conn, maya["email"])
    assert len(rows("SELECT email FROM signin_failures")) == 14

    set_now(T0 + timedelta(minutes=16))
    signin(client, "third@example.com", "wrong")  # recording a failure deletes every old row
    assert rows("SELECT email, at FROM signin_failures") == [{"email": "third@example.com", "at": "2026-12-02T03:26:44Z"}]
    assert signin(client, maya["email"], maya["password"]).status_code == 200


# ---- sessions ----

def test_signout_ends_the_session(signed_in):
    token = signed_in.cookies["session"]
    response = signed_in.post("/api/auth/signout")
    assert response.status_code == 200 and response.json() == {"ok": True}
    parts = cookie_parts(response)
    assert parts[0] == 'session=""' and {"Max-Age=0", "Path=/", "HttpOnly", "SameSite=lax"} <= set(parts)
    assert signed_in.get("/api/me").status_code == 401

    # The row is gone, so a copy of the old cookie no longer works either.
    thief = browser(signed_in)
    thief.cookies.set("session", token)
    assert thief.get("/api/me").status_code == 401
    assert rows("SELECT user_id FROM sessions") == []
    assert browser(signed_in).post("/api/auth/signout").json() == {"ok": True}  # with no cookie at all


def test_signing_in_again_ends_the_old_session(signed_in, maya):
    old = signed_in.cookies["session"]
    assert signin(signed_in, maya["email"], maya["password"]).status_code == 200
    new = signed_in.cookies["session"]
    assert new != old

    for token, status in ((old, 401), (new, 200)):
        client = browser(signed_in)
        client.cookies.set("session", token)
        assert client.get("/api/me").status_code == status

    # Signing up from a browser that holds a session ends that session too.
    response = signed_in.post("/api/auth/signup", json={**maya, "email": "second@example.com"})
    assert response.status_code == 201
    client = browser(signed_in)
    client.cookies.set("session", new)
    assert client.get("/api/me").status_code == 401
    assert len(rows("SELECT user_id FROM sessions")) == 1


def test_only_the_token_hash_is_stored(signed_in):
    token = signed_in.cookies["session"]
    [session] = rows("SELECT token_hash, user_id, created_at, expires_at FROM sessions")
    assert session["token_hash"] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in session.values()
    with open(os.environ["CLOSETCAST_DB_PATH"], "rb") as f:
        assert token.encode() not in f.read()  # nowhere in the whole database file
    created = datetime.strptime(session["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    expires = datetime.strptime(session["expires_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert expires - created == timedelta(days=30)


def test_expired_session_is_refused(site, maya, set_now):
    set_now(T0)
    assert site.post("/api/auth/signup", json=maya).status_code == 201
    set_now(T0 + timedelta(days=30, seconds=-1))
    assert site.get("/api/me").status_code == 200
    set_now(T0 + timedelta(days=30))  # using the session a second ago did not extend it
    assert site.get("/api/me").status_code == 401

    # The next sign-in removes the user's expired rows, even from a browser that does not hold the old cookie.
    fresh = browser(site)
    assert signin(fresh, maya["email"], maya["password"]).status_code == 200
    assert [s["created_at"] for s in rows("SELECT created_at FROM sessions")] == ["2027-01-01T03:10:44Z"]
    assert fresh.get("/api/me").status_code == 200


# ---- the profile ----

def test_profile_edits_save(signed_in):
    response = signed_in.patch("/api/me", json={"username": "maya_l"})
    assert response.status_code == 200 and response.json()["user"]["username"] == "maya_l"
    assert response.json()["closet"] == ME["closet"]
    signed_in.patch("/api/me", json={"first_name": "  May ", "last_name": "Li", "runs": "warm"})
    assert signed_in.get("/api/me").json()["user"] == {
        "first_name": "May", "last_name": "Li", "username": "maya_l",
        "runs": "warm", "welcome_seen": False, "avatar_url": None}
    assert signed_in.patch("/api/me", json={"runs": None}).json()["user"]["runs"] is None
    assert signed_in.patch("/api/me", json={}).status_code == 200  # nothing to change is fine

    bad = signed_in.patch("/api/me", json={"username": "no spaces!", "first_name": " ", "last_name": "Lee"})
    assert bad.status_code == 400 and bad.json() == {
        "error": "Check the highlighted fields.", "retry": False,
        "fields": {"first_name": "Enter your first name.",
                   "username": "Use 3 to 20 letters, numbers or underscores."}}
    assert signed_in.get("/api/me").json()["user"]["last_name"] == "Li"  # a refused edit saves no field
    assert browser(signed_in).patch("/api/me", json={"username": "maya_l"}).status_code == 401


def test_patch_me_refuses_email_password_hash_id_and_wrong_types_and_changes_nothing(signed_in):
    before = rows("SELECT * FROM users")
    bodies = [
        {"email": "new@example.com"}, {"password_hash": "scrypt$16$8$5$AAAA$AAAA"}, {"id": "0" * 16},
        {"password": "a new password"}, {"avatar_at": "2026-12-02T03:10:44Z"}, {"created_at": "x"},
        {"username": "maya_l", "email": "new@example.com"},  # one good key does not carry a bad one
        {"welcome_seen": "yes"}, {"welcome_seen": 1}, {"welcome_seen": None},
        {"first_name": 5}, {"first_name": None}, {"username": ["maya_l"]},
        {"runs": "hot"}, {"runs": True}, ["first_name"], "first_name",
    ]
    for body in bodies:
        response = signed_in.patch("/api/me", json=body)
        assert (response.status_code, response.json()) == (400, GENERIC), body
    assert rows("SELECT * FROM users") == before
    assert signed_in.get("/api/me").json() == ME


def test_no_response_contains_a_password_hash(site, maya):
    responses = [
        site.post("/api/auth/signup", json=maya),
        site.post("/api/auth/signup", json=maya),  # the email is taken
        site.get("/api/me"),
        site.patch("/api/me", json={"username": "maya_l"}),
        site.patch("/api/me", json={"password_hash": "x"}),
        signin(site, maya["email"], "wrong"),
        signin(site, maya["email"], maya["password"]),
        site.post("/api/auth/signout"),
        site.get("/api/me"),
        site.get("/api/health"),
    ]
    assert [r.status_code for r in responses] == [201, 400, 200, 200, 400, 401, 200, 200, 401, 200]
    for response in responses:
        everything = response.text + str(response.headers)
        assert "scrypt$" not in everything and "password_hash" not in everything
        assert maya["password"] not in everything
    assert rows("SELECT password_hash FROM users")[0]["password_hash"].startswith("scrypt$")  # it is stored


def test_welcome_answer_and_skip(signed_in, other_user):
    # "Next" on the welcome pop-up sends the answer and marks it seen.
    answered = signed_in.patch("/api/me", json={"runs": "cold", "welcome_seen": True}).json()["user"]
    assert (answered["runs"], answered["welcome_seen"]) == ("cold", True)
    # "Skip" only marks it seen.
    skipped = other_user.patch("/api/me", json={"welcome_seen": True}).json()["user"]
    assert (skipped["runs"], skipped["welcome_seen"]) == (None, True)
    assert signed_in.get("/api/me").json()["user"]["runs"] == "cold"
    assert other_user.get("/api/me").json()["user"]["first_name"] == "Ben"


# ---- requests from other sites and other shapes ----

def test_request_from_another_site_is_refused(signed_in, maya):
    creds = {"email": maya["email"], "password": maya["password"]}
    # "http://[" is a value urlsplit refuses to parse.
    for origin in ("https://evil.example", "null", "", "http://testserver.evil.example", "http://["):
        headers = {"Origin": origin}
        calls = [
            browser(signed_in).post("/api/auth/signin", json=creds, headers=headers),
            browser(signed_in).post("/api/auth/signup", json={**maya, "email": "x@example.com"}, headers=headers),
            signed_in.post("/api/auth/signout", headers=headers),
            signed_in.patch("/api/me", json={"username": "changed"}, headers=headers),
        ]
        for response in calls:
            assert (response.status_code, response.json()) == (403, OTHER_SITE), origin
            assert "set-cookie" not in response.headers
    assert signed_in.get("/api/me").json() == ME  # still signed in, nothing changed
    assert len(rows("SELECT id FROM users")) == 1
    assert signed_in.get("/api/me", headers={"Origin": "https://evil.example"}).status_code == 200  # reads are not checked

    # The test client's own host is "testserver".
    same = signed_in.patch("/api/me", json={"username": "one"}, headers={"Origin": "http://TestServer"})
    assert same.status_code == 200 and same.json()["user"]["username"] == "one"
    forwarded = signed_in.patch("/api/me", json={"username": "two"},
                                headers={"Origin": "https://closet.example", "X-Forwarded-Host": "closet.example"})
    assert forwarded.status_code == 200 and forwarded.json()["user"]["username"] == "two"
    assert signin(browser(signed_in), **creds, headers={"Origin": "http://testserver"}).status_code == 200
    assert signed_in.post("/api/auth/signout", headers={"Origin": "http://testserver"}).status_code == 200


def test_text_plain_body_is_refused(signed_in, maya):
    plain = {"Content-Type": "text/plain"}
    second = json.dumps({**maya, "email": "second@example.com"})
    creds = json.dumps({"email": maya["email"], "password": maya["password"]})
    responses = [
        browser(signed_in).post("/api/auth/signup", content=second, headers=plain),
        browser(signed_in).post("/api/auth/signin", content=creds, headers=plain),
        signed_in.patch("/api/me", content=json.dumps({"username": "changed"}), headers=plain),
    ]
    for response in responses:
        assert (response.status_code, response.json()) == (400, GENERIC)
        assert "set-cookie" not in response.headers
    assert len(rows("SELECT id FROM users")) == 1 and signed_in.get("/api/me").json() == ME


def test_body_that_is_not_utf8_gets_the_generic_400(signed_in):
    body, as_json = b'{"email": "\xff", "password": "x"}', {"Content-Type": "application/json"}
    for response in (browser(signed_in).post("/api/auth/signin", content=body, headers=as_json),
                     signed_in.patch("/api/me", content=b'{"username": "\xff"}', headers=as_json)):
        assert (response.status_code, response.json()) == (400, GENERIC)


def test_text_postgres_cannot_store_is_refused_and_nothing_is_saved(signed_in, maya):
    # SQLite would store a NUL character and Postgres refuses it. Half of a surrogate pair breaks both.
    second = {**maya, "email": "second@example.com"}
    for bad in ("\\u0000", "\\ud800"):  # JSON escapes, put in after json.dumps the way a hostile client would
        def send(client, method, path, body):
            return client.request(method, path, content=json.dumps(body).replace("BAD", bad),
                                  headers={"Content-Type": "application/json"})

        responses = [
            send(browser(signed_in), "POST", "/api/auth/signup", {**second, "first_name": "MaBADya"}),
            send(browser(signed_in), "POST", "/api/auth/signup", {**second, "email": "secBADond@example.com"}),
            send(browser(signed_in), "POST", "/api/auth/signup", {**second, "password": "correct BAD horse 9"}),
            send(browser(signed_in), "POST", "/api/auth/signin", {"email": "maBADya@example.com", "password": "wrong"}),
            send(browser(signed_in), "POST", "/api/auth/signin", {"email": maya["email"], "password": "wrBADong"}),
            send(signed_in, "PATCH", "/api/me", {"last_name": "LeBADe"}),
        ]
        for response in responses:
            assert (response.status_code, response.json()) == (400, GENERIC), bad
            assert "set-cookie" not in response.headers
    assert len(rows("SELECT id FROM users")) == 1 and rows("SELECT email FROM signin_failures") == []
    assert signed_in.get("/api/me").json() == ME
    # Ordinary text outside ASCII is fine, in a name and in a password.
    assert signed_in.patch("/api/me", json={"first_name": "Zoë", "last_name": "O'Brien 李 🙂"}).status_code == 200


def test_deeply_nested_body_gets_the_generic_400_not_a_500(signed_in, maya):
    # The text check walks the whole body. A recursive walk hit Python's recursion limit here and answered 500.
    for depth in (1000, 5000):
        deep = "[" * depth + '"x"' + "]" * depth
        body = '{"email": "a@b.co", "password": ' + deep + "}"
        response = browser(signed_in).post("/api/auth/signin", content=body,
                                           headers={"Content-Type": "application/json"})
        assert (response.status_code, response.json()) == (400, GENERIC), depth
    assert rows("SELECT email FROM signin_failures") == []
    zoe = {**maya, "email": "zoe@example.com", "password": "pässword 🙂 9"}
    assert browser(signed_in).post("/api/auth/signup", json=zoe).status_code == 201
    assert signin(browser(signed_in), zoe["email"], zoe["password"]).status_code == 200


def test_unexpected_error_gets_the_500_shape(signed_in, monkeypatch):
    def broken(conn, user_id):
        raise RuntimeError("not shown to anyone")

    monkeypatch.setattr(accounts, "closet_counts", broken)
    # raise_server_exceptions=False: answer as the real server does, not by raising inside the test.
    client = TestClient(signed_in.app, raise_server_exceptions=False, cookies=dict(signed_in.cookies))
    response = client.get("/api/me")
    assert response.status_code == 500
    assert response.json() == {"error": "Something went wrong. Please try again.", "retry": True}
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_accounts_return_503_when_production_has_no_database(site, maya, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")  # on Vercel, and the site fixture has removed DATABASE_URL
    not_set_up = {"error": "Accounts aren't set up yet.", "retry": False}
    responses = [
        site.post("/api/auth/signup", json=maya),
        signin(site, maya["email"], maya["password"]),
        site.get("/api/me"),
        site.patch("/api/me", json={"welcome_seen": True}),
    ]
    for response in responses:
        assert (response.status_code, response.json()) == (503, not_set_up)
    assert site.post("/api/auth/signout").json() == {"ok": True}
    assert site.get("/api/health").status_code == 200
    assert not os.path.exists(os.environ["CLOSETCAST_DB_PATH"])  # no SQLite file appears in production


# ---- the database layer ----

def test_placeholders_and_bool_params_are_converted(site):
    assert db.to_postgres("SELECT id FROM users WHERE email = ? AND welcome_seen = ?") == \
        "SELECT id FROM users WHERE email = %s AND welcome_seen = %s"
    assert db.clean_params([True, False, 1, "yes", None, b"\x00"]) == [1, 0, 1, "yes", None, b"\x00"]
    assert all(type(p) is not bool for p in db.clean_params([True, False]))

    postgres, sqlite = db.statements(postgres=True), db.statements(postgres=False)
    assert len(postgres) == len(sqlite) == len(db.SCHEMA)
    assert sum("BYTEA" in s for s in postgres) == 2 and not any("BLOB" in s or "{" in s for s in postgres)
    assert sum("BLOB" in s for s in sqlite) == 2 and not any("BYTEA" in s or "{" in s for s in sqlite)
    for statement in postgres:  # one statement each, safe to run twice, nothing either driver trips on
        assert "IF NOT EXISTS" in statement and not any(c in statement for c in ';?%"')
    tables = [s.split()[5] for s in sqlite if s.startswith("CREATE TABLE")]
    assert tables == ["users", "avatars", "sessions", "signin_failures", "pieces", "piece_photos", "trips", "trip_items"]

    # A Python bool goes into the INTEGER column as 1, and every table exists after the first connection.
    with db.connect() as conn:
        conn.run("INSERT INTO users (id, email, username, first_name, last_name, password_hash, welcome_seen, created_at)"
                 " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ["u1", "a@example.com", "abc", "A", "B", "x", True, "t"])
        assert conn.one("SELECT welcome_seen FROM users WHERE id = ?", ["u1"]) == {"welcome_seen": 1}
        assert conn.one("SELECT id FROM users WHERE welcome_seen = ?", [False]) is None
        for table in tables:
            assert conn.one("SELECT COUNT(*) AS n FROM " + table)["n"] == (1 if table == "users" else 0)
    with pytest.raises(db.Duplicate):
        with db.connect() as conn:
            conn.run("INSERT INTO users (id, email, username, first_name, last_name, password_hash, created_at)"
                     " VALUES (?, ?, ?, ?, ?, ?, ?)", ["u2", "a@example.com", "abc", "A", "B", "x", "t"])


def test_sql_with_a_literal_question_mark_or_percent_sign_is_refused(site):
    # SQLite would run all three. Postgres would not, so the rule is checked before either driver sees the SQL.
    for sql, params in (("SELECT '50%' AS x", []), ("SELECT 'why?' AS x", []),
                        ("SELECT id FROM users WHERE id = ? OR email = ?", ["abc"])):
        with pytest.raises(ValueError, match="rules at the top of db.py"):
            with db.connect() as conn:
                conn.all(sql, params)


POSTGRES_URL = "postgresql://owner:s3cret@db.example/closet"


class FakePostgres:
    """Stands in for a psycopg connection: records what is sent and fails on request."""

    def __init__(self):
        self.sent, self.ended = [], []
        self.has_tables = False  # what the "are the tables there" query answers
        self.fail, self.fail_on = None, ""  # raise `fail` for SQL that contains `fail_on`
        self.commit_fail = None

    def execute(self, sql, params):
        self.sent.append((sql, params))
        if self.fail and self.fail_on in sql:
            raise self.fail
        found = {"n": int(self.has_tables)} if "information_schema" in sql else None
        return SimpleNamespace(rowcount=1, fetchall=lambda: [], fetchone=lambda: found)

    def commit(self):
        if self.commit_fail:
            raise self.commit_fail
        self.ended.append("commit")

    def rollback(self):
        self.ended.append("rollback")

    def close(self):
        self.ended.append("close")


@pytest.fixture
def postgres(monkeypatch):
    """db.py pointed at a FakePostgres. No Postgres server is involved."""
    import psycopg

    fake = FakePostgres()
    fake.options = {}
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(db, "_ready", set())
    monkeypatch.setattr(psycopg, "connect", lambda target, **kwargs: fake.options.update(kwargs, target=target) or fake)
    return fake


def test_postgres_path_sends_converted_sql_and_hides_driver_messages(postgres, monkeypatch):
    import psycopg
    from psycopg.rows import dict_row

    fake = postgres
    with db.connect() as conn:
        conn.run("UPDATE users SET welcome_seen = ? WHERE id = ?", [True, "abc"])
    assert fake.options == {"target": POSTGRES_URL, "prepare_threshold": None, "connect_timeout": 10,
                            "row_factory": dict_row}
    assert "information_schema.tables" in fake.sent[0][0]  # first it asks whether the tables are there
    assert [sql for sql, _ in fake.sent[1:-1]] == db.statements(postgres=True)  # they are not: create them, with BYTEA
    assert fake.sent[-1] == ("UPDATE users SET welcome_seen = %s WHERE id = %s", [1, "abc"])
    assert [type(p) for p in fake.sent[-1][1]] == [int, str]  # True == 1 in Python, so compare the types too
    assert fake.ended == ["commit", "commit", "close"]  # once for the tables, once for the request

    def raised_by(error, commit_error=None):
        fake.fail, fake.commit_fail, fake.ended = error, commit_error, []
        with pytest.raises(Exception) as caught:
            with db.connect() as conn:  # the tables are not created a second time
                conn.run("INSERT INTO users (id) VALUES (?)", ["abc"])
        assert fake.ended == ["rollback", "close"]
        shown = "".join(traceback.format_exception(caught.value))
        assert "example" not in shown and "s3cret" not in shown
        return caught.value

    clash = raised_by(psycopg.errors.UniqueViolation("Key (email)=(maya@example.com) already exists."))
    assert type(clash) is db.Duplicate
    other = raised_by(psycopg.OperationalError("connection to db.example was lost"))
    assert type(other) is db.DatabaseError and str(other) == "OperationalError"
    at_commit = raised_by(None, commit_error=psycopg.OperationalError("connection to db.example was lost"))
    assert type(at_commit) is db.DatabaseError and str(at_commit) == "OperationalError"
    fake.commit_fail = None

    def refuse(target, **kwargs):
        raise psycopg.OperationalError('connection to "db.example" failed for owner with s3cret')

    monkeypatch.setattr(psycopg, "connect", refuse)
    with pytest.raises(ApiError) as caught:
        with db.connect():
            pass
    assert (caught.value.status, caught.value.retry) == (503, True)
    assert caught.value.message == "Couldn't reach the database. Please try again."
    shown = "".join(traceback.format_exception(caught.value))
    assert "example" not in shown and "s3cret" not in shown


def test_postgres_cold_start_leaves_existing_tables_alone(postgres):
    # Running the schema again would lock four tables against writes while people sign in.
    postgres.has_tables = True
    with db.connect() as conn:
        conn.run("UPDATE users SET welcome_seen = ? WHERE id = ?", [True, "abc"])
    assert len(postgres.sent) == 2 and not any("CREATE" in sql for sql, _ in postgres.sent)
    assert postgres.ended == ["commit", "close"]
    with db.connect() as conn:  # the same process does not even ask a second time
        conn.run("UPDATE users SET welcome_seen = ? WHERE id = ?", [True, "abc"])
    assert len(postgres.sent) == 3


def test_clash_while_creating_the_tables_asks_for_a_retry(site, postgres, maya):
    # `site` comes first: it clears DATABASE_URL, and `postgres` then sets it.
    import psycopg

    # Two instances creating the tables at once: Postgres reports a unique-key clash on its own catalog.
    postgres.fail, postgres.fail_on = psycopg.errors.UniqueViolation("Key (typname)=(users) already exists."), "CREATE"
    response = site.post("/api/auth/signup", json=maya)
    assert response.status_code == 503  # not "That email already has an account."
    assert response.json() == {"error": "Couldn't reach the database. Please try again.", "retry": True}
    assert postgres.ended == ["rollback", "close"]

    postgres.fail, postgres.ended = None, []  # the retry creates the tables
    with db.connect():
        pass
    assert postgres.ended == ["commit", "commit", "close"]


# ---- the endpoints that were already there ----

def test_existing_endpoints_need_no_session(site, jpeg_bytes, tagger, monkeypatch):
    import weather

    health = site.get("/api/health")
    assert health.status_code == 200 and health.json()["ok"] is True
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["cache-control"] == "private, no-store"

    # /api/tag and /api/pack are not behind the same-origin check: another site may still call them.
    cross_site = {"Origin": "https://another-front-end.example"}
    item = site.post("/api/tag?item_id=2&name=shell.jpg", content=jpeg_bytes, headers=cross_site)
    assert item.status_code == 200 and item.json()["valid"] and item.json()["category"] == "rain jacket"
    assert tagger.calls == 1

    day = {"date": "2026-12-05", "high_f": 55, "low_f": 50, "rain_in": 0.3}
    monkeypatch.setattr(weather, "get_trip_weather", lambda city, start, end: {
        "city": "Testville", "latitude": 0, "longitude": 0, "source": "forecast", "days": [day]})
    body = {"city": "Testville", "start": "2026-12-05", "end": "2026-12-05",
            "items": [{"item_id": 1, **item.json()}]}
    packed = site.post("/api/pack", json=body, headers=cross_site)
    assert packed.status_code == 200 and packed.json()["packing"]["packing_list"][0]["item"] == "yellow rain shell"

    # The API's landing answer moved from / to /api, and unknown paths use the shared error shape.
    assert site.get("/api").json() == {"name": "ClosetCast API", "docs": "/docs"}
    for response in (site.get("/"), site.get("/api/nope")):
        assert response.status_code == 404
        assert response.json() == {"error": "We couldn't find that.", "retry": False}
    wrong_method = site.get("/api/auth/signin")
    assert wrong_method.status_code == 405
    assert wrong_method.json() == {"error": "That request isn't supported.", "retry": False}
    assert not os.path.exists(os.environ["CLOSETCAST_DB_PATH"])  # none of this opened the database
