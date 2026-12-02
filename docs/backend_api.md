# ClosetCast backend API

The reference for the front end. It describes the code as built on Dec 1, 2026. Where this file and the backend spec disagree, this file follows the code.

Every example response below is real. It was made by running the endpoints through FastAPI's test client, with the same fakes the tests use: a fake tagger instead of Claude, a fake weather service, and a temporary SQLite file. Ids are random, so yours will differ. Long answers are shortened, and each shortened one says so.

The code: `src/closetcast/accounts.py`, `pieces.py`, `places.py` and `trips.py` hold the routes. `api.py` puts them together. `web.py` has the error shape and the same-origin check.

## Contents

1. Basics: paths, errors, headers
2. Endpoints
3. Shared objects, field by field
4. Recipes that need no endpoint
5. Rules and limits
6. Sessions and the same-origin check, from the browser's side
7. Running it locally
8. What is stored about a user

---

## 1. Basics

**One origin.** The pages and the API are on the same host. Call the API with paths such as `/api/me`, never with a full address on another host.

**Session.** "Session: yes" in the tables means the request must carry the session cookie. Without it the answer is 401.

**JSON in, JSON out.** Every request body is JSON, sent with `Content-Type: application/json`. The two exceptions are photo uploads (`POST /api/pieces`, `PUT /api/me/avatar`), whose body is the image file itself. Every answer is JSON except the two image endpoints.

**Errors.** Every error has the same shape. `error` and `retry` are always there. `fields` appears only when a form has field problems.

```json
{"error": "Check the highlighted fields.", "retry": false,
 "fields": {"email": "That email already has an account.", "password": "Use at least 8 characters."}}
```

- Show `error` as text.
- `retry: true` means trying again may work (the database, the tagger or the city lookup could not be reached).
- `fields` maps a form field to its message, so each message can sit next to its field.

**Errors any endpoint can give.** These are not repeated in the endpoint tables.

| Status | `error` | `retry` | When |
|---|---|---|---|
| 400 | The request is missing a field or has the wrong shape. | false | The body is not JSON, has a key the endpoint does not take, has a wrong type (`"yes"` or `1` for `true`), has text the database cannot store (a NUL character), or a query value is not allowed (`?status=all`). |
| 401 | Please sign in. | false | Session endpoints only: no cookie, or the session ended or expired. |
| 403 | This request came from another site. | false | A POST, PUT, PATCH or DELETE on a new endpoint whose `Origin` header does not match the host. See section 6. |
| 404 | We couldn't find that. | false | An unknown path, or an id that does not exist, is not yours, or is not a 16-character id. Someone else's piece or trip gets exactly this answer. |
| 405 | That request isn't supported. | false | A known path with the wrong method. |
| 500 | Something went wrong. Please try again. | true | A bug. |
| 503 | Accounts aren't set up yet. | false | On Vercel with no `DATABASE_URL`. Every account, piece, place and trip endpoint. |
| 503 | Couldn't reach the database. Please try again. | true | The database did not answer. |

**Headers.** Every `/api/` answer has `X-Content-Type-Options: nosniff`. JSON answers have `Cache-Control: private, no-store`. A piece photo has `private, max-age=86400, immutable`. The profile picture has `private, max-age=300`.

## 2. Endpoints

| Method | Path | Session | Request | Success |
|---|---|---|---|---|
| POST | `/api/auth/signup` | no | JSON: `first_name`, `last_name`, `email`, `password` (`username` optional, no longer asked for) | 201 `{user, closet}` and the cookie |
| POST | `/api/auth/signin` | no | JSON: `email`, `password` | 200 `{user, closet}` and the cookie |
| POST | `/api/auth/signout` | no | none | 200 `{ok}`, cookie cleared |
| GET | `/api/me` | yes | none | 200 `{user, closet}` |
| PATCH | `/api/me` | yes | JSON: any of `first_name`, `last_name`, `username`, `runs`, `welcome_seen` | 200 `{user, closet}` |
| PUT | `/api/me/avatar` | yes | the image file | 200 `{user, closet}` |
| GET | `/api/me/avatar` | yes | none | 200 `image/jpeg` |
| DELETE | `/api/me/avatar` | yes | none | 200 `{user, closet}` |
| GET | `/api/labels` | no | none | 200 the allowed types and values |
| POST | `/api/pieces` | yes | the image file | 201 `{piece}`, a draft |
| GET | `/api/pieces` | yes | `?status=saved` (default) or `?status=draft` | 200 `{pieces, counts}` |
| PATCH | `/api/pieces/{id}` | yes | JSON: any of `name`, `type`, `warmth`, `waterproof`, `thermal`, `checked` | 200 `{piece}` |
| DELETE | `/api/pieces/{id}` | yes | none | 200 `{ok}` |
| GET | `/api/pieces/{id}/photo` | yes | none | 200 `image/jpeg` |
| POST | `/api/pieces/save` | yes | none | 200 `{saved, closet}` |
| GET | `/api/places` | yes | `?q=Portl` | 200 `{places}` |
| POST | `/api/trips` | yes | JSON: `place`, `start`, `end` | 201 `{trip}`, no weather yet |
| GET | `/api/trips` | yes | none | 200 `{trips}` |
| GET | `/api/trips/{id}` | yes | none | 200 `{trip}` |
| POST | `/api/trips/{id}/refresh` | yes | none | 200 `{trip}` |
| DELETE | `/api/trips/{id}` | yes | none | 200 `{ok}` |
| POST | `/api/trips/{id}/items` | yes | JSON: `piece_ids` | 200 `{trip}` |
| PATCH | `/api/trips/{id}/items/{piece_id}` | yes | JSON: `packed` and/or `removed` | 200 `{trip}` |
| POST | `/api/trips/{id}/forecast-change` | yes | JSON: `action` | 200 `{trip}` |
| GET | `/api` | no | none | 200 `{"name": "ClosetCast API", "docs": "/docs"}` |

The three older endpoints, `POST /api/tag`, `POST /api/pack` and `GET /api/health`, are unchanged, need no session and store nothing. They are documented in `docs/tagging_handoff.md`. `/docs` lists every endpoint, but it cannot send a raw photo body, so try uploads with `curl` or the site.

### Accounts

#### POST `/api/auth/signup`

Makes the account and signs the browser in.

```json
{"first_name": "Maya", "last_name": "Lee", "username": "mayapacks",
 "email": "maya@example.com", "password": "correct horse 9"}
```

201, with this header (on a laptop; see section 6 for Vercel):

```
set-cookie: session=FnI56d8d...; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax
```

```json
{"user": {"first_name": "Maya", "last_name": "Lee", "username": "mayapacks",
          "runs": null, "welcome_seen": false, "avatar_url": null},
 "closet": {"saved": 0, "drafts": 0, "needs_check": 0}}
```

Errors:

| Status | `error` | Notes |
|---|---|---|
| 400 | Check the highlighted fields. | With `fields`. Every bad field at once. Messages in section 5. |
| 400 | Sign-ups are closed right now. | The site has 200 accounts. Checked after the field rules. |

A real 400 with four bad fields (blank first name, `"a b"` as username, an email that has an account, a 5-character password):

```json
{"error": "Check the highlighted fields.", "retry": false,
 "fields": {"first_name": "Enter your first name.",
            "username": "Use 3 to 20 letters, numbers or underscores.",
            "email": "That email already has an account.",
            "password": "Use at least 8 characters."}}
```

#### POST `/api/auth/signin`

```json
{"email": "maya@example.com", "password": "correct horse 9"}
```

The email is trimmed and lower-cased, so `" Maya@Example.com "` works. 200 is the same `{user, closet}` shape as sign-up, with a new cookie.

| Status | `error` | When |
|---|---|---|
| 401 | Email or password is wrong. Try again. | Wrong password, unknown email, or an email or password too long to be real. The two cases look the same. |
| 429 | Too many tries. Wait 15 minutes and try again. | The email has had more than 10 tries in the last 15 minutes. |

#### POST `/api/auth/signout`

No body. Ends the session and clears the cookie. Always 200, even with no cookie.

```
set-cookie: session=""; HttpOnly; Max-Age=0; Path=/; SameSite=lax
```

```json
{"ok": true}
```

#### GET `/api/me`

Every page calls this first. 200 is `{user, closet}`. 401 means "go to the sign-in page".

#### PATCH `/api/me`

Send only the keys that changed. `email`, `password` and anything else get the generic 400.

- Welcome "Next" (B2): `{"runs": "cold", "welcome_seen": true}`
- Welcome "Skip": `{"welcome_seen": true}`
- Profile (J1), one field when it loses focus: `{"username": "maya_l"}`
- Clear the "runs" answer: `{"runs": null}`

200 after `{"runs": "cold", "welcome_seen": true}`:

```json
{"user": {"first_name": "Maya", "last_name": "Lee", "username": "mayapacks",
          "runs": "cold", "welcome_seen": true, "avatar_url": null},
 "closet": {"saved": 0, "drafts": 0, "needs_check": 0}}
```

| Status | `error` | When |
|---|---|---|
| 400 | Check the highlighted fields. | `first_name`, `last_name` or `username` breaks its rule. Real example: `{"fields": {"username": "Use 3 to 20 letters, numbers or underscores."}}` |
| 400 | The request is missing a field or has the wrong shape. | `runs` is not `cold`, `just_right`, `warm` or `null`; `welcome_seen` is not `true` or `false`; an unknown key. |

#### PUT `/api/me/avatar`

The body is the image file. The picture is cropped to the centre and stored as a 256 px square JPEG. A new upload replaces the old one. 200:

```json
{"user": {"first_name": "Maya", "last_name": "Lee", "username": "mayapacks", "runs": null,
          "welcome_seen": true, "avatar_url": "/api/me/avatar?v=2026-12-05T20:00:00Z"},
 "closet": {"saved": 0, "drafts": 0, "needs_check": 0}}
```

| Status | `error` |
|---|---|
| 400 | No photo was sent. |
| 413 | That photo is too large. Try a smaller one. |
| 415 | That file type isn't supported. Use jpg, png, heic or webp. |

#### GET `/api/me/avatar`

200 `image/jpeg`. 404 "We couldn't find that." when there is no picture. Use `user.avatar_url` as the `src`; its `?v=` changes with each upload.

#### DELETE `/api/me/avatar`

Back to initials. 200 `{user, closet}` with `"avatar_url": null`. Also 200 when there was no picture.

### Closet

#### GET `/api/labels`

No session needed. What the edit panel offers. Shortened: `types` has all 33 entries; three are shown.

```json
{"types": [{"value": "rain jacket", "label": "Rain jacket", "menu_group": "Outerwear", "group": "outerwear"},
           {"value": "dress", "label": "Dress", "menu_group": "Tops", "group": "other"},
           {"value": "belt", "label": "Belt", "menu_group": "Accessories", "group": "other"}],
 "warmth": ["light", "medium", "heavy"],
 "waterproof": ["yes", "no", "unsure"],
 "runs": ["cold", "just_right", "warm"]}
```

`menu_group` is the heading in the type menu (E6). `group` is the packing group. A dress sits under Tops in the menu but is `other` for packing.

#### POST `/api/pieces`

Upload one photo. The body is the file itself, not a form. The backend checks it, shrinks it to a 600 px JPEG, asks the tagger, and stores a draft. Takes about 2 seconds.

```js
const res = await fetch("/api/pieces", { method: "POST", body: file });
```

201:

```json
{"piece": {"id": "4f4096ffc98aeff5", "status": "draft", "name": "Olive softshell",
           "type": "softshell", "group": "outerwear", "warmth": "medium", "waterproof": "unsure",
           "thermal": false, "checked": false, "needs_check": true, "readable": true, "packable": true,
           "evidence": "Smooth woven face fabric, but no taped seams or care tag are visible.",
           "photo_url": "/api/pieces/4f4096ffc98aeff5/photo"}}
```

When the tagger's answer fails its check (D5), the piece is still made and the photo kept, with empty tags:

```json
{"piece": {"id": "405a598680242b57", "status": "draft", "name": "", "type": "", "group": "",
           "warmth": "", "waterproof": "", "thermal": false, "checked": false, "needs_check": true,
           "readable": false, "packable": false, "evidence": "",
           "photo_url": "/api/pieces/405a598680242b57/photo"}}
```

Errors, in the order they are checked:

| Status | `error` | `retry` | When |
|---|---|---|---|
| 400 | No photo was sent. | false | Empty body. |
| 413 | That photo is too large. Try a smaller one. | false | Over 4,000,000 bytes. |
| 400 | Your closet is full (100 pieces). Remove one to add another. | false | 100 pieces, drafts included. |
| 503 | The site is full right now. Please try again later. | false | 4,000 pieces on the whole site. |
| 415 | That file type isn't supported. Use jpg, png, heic or webp. | false | Not a JPEG, PNG, WebP or HEIC/HEIF, or a broken file. TIFF, BMP, GIF and PDF are refused. |
| 413 | That photo is too large. Try a smaller one. | false | Over 50,000,000 pixels. |
| 503 | The tagger has no API key yet. | false | On Vercel only, with no `ANTHROPIC_API_KEY`. |
| 503 | Couldn't tag the photo right now. Please try again. | true | Claude could not be reached. Nothing is saved: keep the file and offer a retry. |

#### GET `/api/pieces?status=saved`

`status` is `saved` (the default) or `draft`. Order: outerwear, top, bottom, shoes, other, no type; inside a group, oldest first. Filter chips and search run in the browser. Shortened: 1 of the 9 pieces is shown.

```json
{"pieces": [{"id": "06a9456fd582c205", "status": "saved", "name": "Black rain shell", "type": "rain jacket",
             "group": "outerwear", "warmth": "light", "waterproof": "yes", "thermal": false, "checked": true,
             "needs_check": false, "readable": true, "packable": true,
             "evidence": "Taped seams and a storm flap over the zip are visible.",
             "photo_url": "/api/pieces/06a9456fd582c205/photo"}],
 "counts": {"saved": 9, "drafts": 0, "needs_check": 0}}
```

`counts` is the same object as `closet` in `{user, closet}`.

#### PATCH `/api/pieces/{id}`

Send any of the six keys. "Done" on E2 after the user picks No:

```json
{"name": "Olive softshell", "type": "softshell", "warmth": "medium",
 "waterproof": "no", "thermal": false, "checked": true}
```

200:

```json
{"piece": {"id": "4f4096ffc98aeff5", "status": "draft", "name": "Olive softshell", "type": "softshell",
           "group": "outerwear", "warmth": "medium", "waterproof": "no", "thermal": false, "checked": true,
           "needs_check": false, "readable": true, "packable": true,
           "evidence": "Smooth woven face fabric, but no taped seams or care tag are visible.",
           "photo_url": "/api/pieces/4f4096ffc98aeff5/photo"}}
```

A 400 for bad values lists every bad field, and `error` is the first one's message. Real example for `{"warmth": "toasty", "name": "<31 characters>"}`:

```json
{"error": "Use 30 characters or fewer.", "retry": false,
 "fields": {"name": "Use 30 characters or fewer.", "warmth": "Pick Light, Medium or Heavy."}}
```

The field messages are in section 5. An unknown key (`{"colour": "olive"}`) gets the generic 400. A missing or someone else's piece gets 404.

#### DELETE `/api/pieces/{id}`

A hard delete. The photo goes too, and the piece leaves every trip. 200 `{"ok": true}`. 404 when it is missing or not yours.

#### GET `/api/pieces/{id}/photo`

200 `image/jpeg`, the stored 600 px photo (a few KB to about 90 KB). Use `photo_url` as an `<img src>`; the cookie goes with it. 404 when the piece is missing or not yours.

#### POST `/api/pieces/save`

No body. Every draft becomes a saved piece, flagged and unreadable ones included. They keep "Needs a check". 200:

```json
{"saved": 9, "closet": {"saved": 9, "drafts": 0, "needs_check": 0}}
```

`saved` is how many drafts were moved by this call. No errors of its own.

### Places

#### GET `/api/places?q=Seattle`

City suggestions for the trip form. The user may type "City, state": only the city goes to the geocoder, and the parts after the comma ("Maine", "ME", "US") keep the matching towns.

```json
{"places": [{"label": "Seattle, Washington, US", "name": "Seattle", "admin1": "Washington",
             "latitude": 47.60621, "longitude": -122.33207, "timezone": "America/Los_Angeles",
             "today": "2026-12-05", "forecast_until": "2026-12-20"}]}
```

`?q=Portland, ME` gave only the Maine town:

```json
{"places": [{"label": "Portland, Maine, US", "name": "Portland", "admin1": "Maine",
             "latitude": 43.65737, "longitude": -70.2589, "timezone": "America/New_York",
             "today": "2026-12-05", "forecast_until": "2026-12-20"}]}
```

- An unknown city, or `q` under 2 or over 80 characters after trimming, returns `{"places": []}`. Show G5's message.
- At most 5 suggestions, populated places only (no airports or counties).
- 503 "Couldn't look up cities right now. Please try again." with `retry: true` when the geocoder fails.

### Trips

#### POST `/api/trips`

Saves the trip. No weather call here: call refresh next.

```json
{"place": {"name": "Seattle", "admin1": "Washington", "latitude": 47.60621,
           "longitude": -122.33207, "timezone": "America/Los_Angeles"},
 "start": "2026-12-09", "end": "2026-12-11"}
```

`place` ignores extra keys, so a suggestion from `GET /api/places` can be sent back as it came (`label`, `today` and `forecast_until` included). 201:

```json
{"trip": {"id": "3b1525608d295c54", "place_label": "Seattle, Washington", "city_name": "Seattle",
          "start": "2026-12-09", "end": "2026-12-11", "days_away": 4,
          "weather_status": "unavailable", "source": null, "summary": "", "lowest_low_f": null,
          "days": [], "alerts": [], "skipped": [], "basics_message": null, "forecast_change": null,
          "items": [], "counts": {"pieces": 0, "packed": 0},
          "attribution": "Weather data by Open-Meteo"}}
```

Errors, in the order they are checked. All are 400 with `retry: false`.

| `error` | When |
|---|---|
| The request is missing a field or has the wrong shape. | `place` breaks a rule: `name` empty or over 100 characters, `admin1` over 100, latitude outside -90 to 90, longitude outside -180 to 180, or a time zone Python does not know. |
| Dates must look like 2026-12-05. | A date not written `YYYY-MM-DD`. |
| The end date is before the start date. | |
| Those dates are in the past. | Start before today in the city's time zone. |
| Trips can be up to 30 days long. | |
| Pick dates within the next year. | Start more than 365 days away. |
| Add a few pieces first so we can pack from your closet. | No saved pieces (drafts do not count). |
| You have 20 trips saved. Delete one to plan another. | 20 trips that have not ended yet. |

#### POST `/api/trips/{id}/refresh`

No body. Fetches the weather when it is due, merges the packing list, and returns the trip. This is the only endpoint that fetches weather.

- Weather is fetched when the trip has no weather yet, or when the last fetch is over 30 minutes old and the trip has not started. Otherwise the stored weather is used.
- When the weather service fails, the answer is still 200. With no earlier weather, `weather_status` is `unavailable` (H2: show "Try again", which calls refresh again). With earlier weather, the trip shows it as before.
- A real fetch can take over a minute on a slow day. Set no client timeout under about 60 seconds. If Vercel cuts the call off, the answer is not JSON: treat any non-JSON or aborted answer as H2.

200 (I1). Shortened: `items` shows 2 of the 8 rows.

```json
{"trip": {
  "id": "94f6ad03a76a471a", "place_label": "Seattle, Washington", "city_name": "Seattle",
  "start": "2026-12-09", "end": "2026-12-11", "days_away": 4,
  "weather_status": "ready", "source": "forecast",
  "summary": "Rain on Thursday and Friday.", "lowest_low_f": 41,
  "days": [
    {"date": "2026-12-09", "label": "Wed Dec 9", "status": "Cool, dry", "kind": "cool",
     "high_f": 49, "low_f": 42, "rain_in": 0.0, "rain_note": null},
    {"date": "2026-12-10", "label": "Thu Dec 10", "status": "Rain", "kind": "rain",
     "high_f": 47, "low_f": 43, "rain_in": 0.42, "rain_note": null},
    {"date": "2026-12-11", "label": "Fri Dec 11", "status": "Rain", "kind": "rain",
     "high_f": 48, "low_f": 41, "rain_in": 0.1, "rain_note": null}],
  "alerts": [], "skipped": [], "basics_message": null, "forecast_change": null,
  "items": [
    {"piece_id": "06a9456fd582c205", "name": "Black rain shell", "type": "rain jacket", "group": "outerwear",
     "photo_url": "/api/pieces/06a9456fd582c205/photo", "warmth": "light", "waterproof": "yes",
     "needs_check": false, "packed": false, "added_by_you": false, "stale": false,
     "reason": "Rain expected Thu Dec 10, Fri Dec 11", "reason_short": "Rain on Thu and Fri",
     "why": "Rain expected Thu Dec 10, Fri Dec 11.",
     "remove_warning": "Rain is expected Thu Dec 10 and Fri Dec 11. Without it, you won't have a waterproof jacket on this trip."},
    {"piece_id": "a67bb4b6b37c1760", "name": "Chelsea rain boots", "type": "rain boots", "group": "shoes",
     "photo_url": "/api/pieces/a67bb4b6b37c1760/photo", "warmth": "medium", "waterproof": "yes",
     "needs_check": false, "packed": false, "added_by_you": false, "stale": false,
     "reason": "Waterproof shoes for rainy days", "reason_short": "For the rainy days",
     "why": "Waterproof shoes for rainy days.",
     "remove_warning": "Rain is expected Thu Dec 10 and Fri Dec 11. Without them, your shoes may get wet."}],
  "counts": {"pieces": 8, "packed": 0},
  "attribution": "Weather data by Open-Meteo"}}
```

A basic row (top, bottom, everyday shoes) reads like this, with an empty `reason_short` and no warning:

```json
{"piece_id": "f6baec3c4323b601", "name": "Dark jeans", "type": "jeans", "group": "bottom",
 "photo_url": "/api/pieces/f6baec3c4323b601/photo", "warmth": "medium", "waterproof": "no",
 "needs_check": false, "packed": false, "added_by_you": false, "stale": false,
 "reason": "Bottoms for the trip", "reason_short": "", "why": "Bottoms to rewear across the trip.",
 "remove_warning": null}
```

**Alerts.** A closet with no waterproof jacket (I2):

```json
"alerts": [{"type": "rain", "piece_id": null,
            "message": "Rain expected Thu Dec 10 and Fri Dec 11, but there's no waterproof jacket in your closet."}]
```

A closet whose only jacket is "Not sure", plus one unreadable piece and no bottoms or shoes (I3, I10, I11):

```json
"alerts": [{"type": "check_label", "piece_id": "9ee2dbbaffa8f3ec",
            "message": "Rain expected Thu Dec 10, Fri Dec 11. Your Olive softshell may not be waterproof; check its label."}],
"skipped": [{"piece_id": "71c45f8ed16df23d", "name": ""}],
"basics_message": "Add bottoms and shoes to get a full packing list."
```

The "Not sure" jacket is still packed, with its rain reason.

#### GET `/api/trips`

The home page cards (C4). Soonest first. Trips that have ended are kept but not listed.

```json
{"trips": [{"id": "3b1525608d295c54", "place_label": "Seattle, Washington",
            "start": "2026-12-09", "end": "2026-12-11", "days_away": 4, "kind": "rain",
            "card_line": "Rain on Thursday", "headline": "Seattle is 4 days away, and it might rain."}]}
```

Before the first weather, `kind` is `unknown`, `card_line` is "Weather not loaded yet", and `headline` has no weather clause.

#### GET `/api/trips/{id}`

200 `{"trip": {...}}`, the same shape as refresh. No weather call. The list is merged again with the closet as it is now, so a tag edit shows up here. 404 when missing or not yours.

#### DELETE `/api/trips/{id}`

200 `{"ok": true}` (I13). The closet is untouched. 404 when missing or not yours.

#### POST `/api/trips/{id}/items`

Add pieces from the closet (I15):

```json
{"piece_ids": ["9bd3cc6ef3edbc0c"]}
```

200 `{"trip": {...}}`. The added row in that real answer:

```json
{"piece_id": "9bd3cc6ef3edbc0c", "name": "Olive softshell", "type": "softshell", "group": "outerwear",
 "photo_url": "/api/pieces/9bd3cc6ef3edbc0c/photo", "warmth": "medium", "waterproof": "no",
 "needs_check": false, "packed": false, "added_by_you": true, "stale": false,
 "reason": "", "reason_short": "", "why": "You added this piece yourself.", "remove_warning": null}
```

- Every id must be one of your own saved pieces, or the whole call is refused with 404 and nothing changes. Drafts do not count.
- A piece already on the visible list is left as it is. A piece removed earlier comes back.
- An empty list answers 200 with the trip unchanged.

#### PATCH `/api/trips/{id}/items/{piece_id}`

- Tick: `{"packed": true}`. Untick: `{"packed": false}`.
- Remove: `{"removed": true}`. Undo: `{"removed": false}`.

200 `{"trip": {...}}`. After ticking the jeans, their row has `"packed": true` and `counts` is `{"pieces": 8, "packed": 1}`. After removing the chinos, they leave `items` and `counts.pieces` drops to 7. Undo puts them back in the same place.

404 when the piece has no row on this trip (it was never on the list), or the trip is not yours. `{}` answers 200 with nothing changed. `{"packed": "yes"}` gets the generic 400.

#### POST `/api/trips/{id}/forecast-change`

The I19 banner's two buttons: `{"action": "keep"}` or `{"action": "remove"}`.

When a new forecast drops the rain (or the cold) that pieces were packed for, refresh does not take them off the list. They wait, and the trip carries a banner. A real refresh after the Seattle rain went (shortened to the changed fields):

```json
{"summary": "Cool and dry. Rain is no longer expected.",
 "forecast_change": {"kind": "rain_gone",
   "piece_ids": ["06a9456fd582c205", "a67bb4b6b37c1760"],
   "message": "New forecast: no rain expected now, so you may not need your Black rain shell and Chelsea rain boots."}}
```

The two waiting rows have `"stale": true`, keep `"reason_short": "Rain on Thu and Fri"` and `"For the rainy days"`, and have `"remove_warning": null`.

- **keep**: the waiting pieces become yours. They stay on the list and read "Added by you" (`added_by_you: true`, `reason: ""`). The summary goes back to "Cool and dry all trip.".
- **remove**: the waiting pieces leave the list. If the weather turns back, packing can add them again.

Either way the answer is 200 `{"trip": {...}}` with `"forecast_change": null`. A ticked piece is never removed by the banner. With nothing waiting (a second click), it answers 200 and changes nothing. Any other `action` gets the generic 400. 404 when the trip is missing or not yours.

## 3. Shared objects

### `user`

| Field | Type | Used by |
|---|---|---|
| `first_name` | text | greeting on C1 to C5; "Hi Maya" on B1; header initial; J1 |
| `last_name` | text | J1 field and the "ML" initials |
| `username` | text | A1, J1. Not unique. Sign-in is by email. |
| `runs` | `"cold"`, `"just_right"`, `"warm"` or `null` | B1, B2, J1. `null` means not answered. |
| `welcome_seen` | bool | false opens the B1 welcome |
| `avatar_url` | text or `null` | J1 picture and the header button. `null` means show initials. |

The `user` object has no id and no email.

### `closet` (next to `user`; also `counts` in `GET /api/pieces`)

| Field | Used by |
|---|---|
| `saved` | "14 pieces" on C2 to C4, D7, F2, H1. Zero switches home to C1 and disables the trip form. |
| `drafts` | above zero, Add pieces opens on the review grid (D3) |
| `needs_check` | the F2 chip badge "Needs a check 1". Counts saved pieces only. |

### `piece`

| Field | Type | Used by |
|---|---|---|
| `id` | 16 hex characters | every action on the piece |
| `status` | `"draft"` or `"saved"` | `draft` on D2 to D9; `saved` on F and the trip pickers |
| `name` | text, at most 30 characters, may be `""` | every card and row; E1 "Name". Show "a piece without a name" when empty. |
| `type` | one of the 33 types, or `""` | E1 "Type"; the type line on I14, M1 |
| `group` | `outerwear`, `top`, `bottom`, `shoes`, `other`, or `""` | F2 and I15 chips; I22 "Your bottoms". `other` shows "Not used for packing yet". `""` (no type yet) goes under Other / Accessories and sorts last. |
| `warmth` | `light`, `medium`, `heavy`, `""`, or `"n/a"` | card lines on D3, F2; toggles on E1 to E8, I14. `n/a` comes only from the tagger, for belts and sunglasses. |
| `waterproof` | `yes`, `no`, `unsure`, or `""` | card lines; toggles. `unsure` is "Not sure". |
| `thermal` | bool | the E8 chip; the run-cold layer reads it |
| `checked` | bool | sent by Done; not shown directly |
| `needs_check` | bool | "Needs a check" or "Checked" badge; "Check these first (2)"; the save bar count |
| `readable` | bool | false shows "We couldn't read this photo. Add its tags yourself." (D5) and E5's title |
| `packable` | bool | false with `group` not `other` means the piece needs tags before packing (I10) |
| `evidence` | text, may be `""` | "Why we think so:" on E1, E2, E6, M2 |
| `photo_url` | path | every thumbnail |

`needs_check` is true when the piece is not `checked`, has no type, or is in a packed group with warmth not light/medium/heavy or waterproof not yes/no. So a "Not sure" jacket stays flagged after Done. Accessories (`group` `other`) are never flagged for warmth or waterproof.

### `place` (items of `GET /api/places`)

| Field | Used by |
|---|---|
| `label` | G6 suggestion rows and the filled field ("Portland, Maine, US") |
| `name`, `admin1`, `latitude`, `longitude`, `timezone` | sent back as `place` when the trip is created |
| `today` | G2 calendar: earlier days are disabled. Today in the city's time zone. |
| `forecast_until` | G3, G4: an end date on or before this shows "Live forecast", later shows "Typical weather" |

### Trip card (items of `GET /api/trips`)

| Field | Used by |
|---|---|
| `id` | card link |
| `place_label` | "Seattle, Washington" |
| `start`, `end` | "Dec 9 to 11", formatted by the front end |
| `days_away` | "In 4 days". 0 is today; negative means under way. |
| `kind` | card colour: `rain`, `cold`, `mild`, `unknown` |
| `card_line` | "Rain on Thursday" |
| `headline` | the home sub-line (use the first card's) |

### `trip`

| Field | Used by |
|---|---|
| `id`, `place_label`, `city_name`, `start`, `end`, `days_away` | header on I1 to I23; "Delete your Seattle trip?"; toasts |
| `weather_status` | `ready` (weather is shown) or `unavailable` (none yet: H1 while loading, H2 after a failed refresh) |
| `source` | `forecast` or `typical`: the badge and the note under the dates. `null` when unavailable. |
| `summary` | "Rain on Thursday and Friday." `""` when unavailable. |
| `days[]` | day cards |
| `lowest_low_f` | "Might be cold: lows near 41°F" in I15 and I22. `null` when no low is known. |
| `alerts[]` | alert cards on I2, I3, I5, I6 |
| `skipped[]` | I10 "These pieces need tags before we can pack them: ...". Each is `{piece_id, name}`. |
| `basics_message` | the I11 prompt, or `null` |
| `forecast_change` | the I19 banner, or `null`: `{kind, piece_ids, message}`. `kind` is `rain_gone`, `cold_gone` or `both`. |
| `items[]` | the list |
| `counts.pieces`, `counts.packed` | "8 pieces", "5 of 8 packed" |
| `attribution` | "Weather data by Open-Meteo". Show it whenever weather is shown. |

Before the first weather, `days`, `alerts`, `skipped` and `items` are empty, `basics_message` and `forecast_change` are `null`.

### `trip.days[]`

| Field | Used by |
|---|---|
| `date` | key; paging "Days 1 to 7 of 10" |
| `label` | "Wed Dec 9" |
| `status`, `kind` | "Rain", "Rain common" (typical), "Cold night", "Mild, dry", "Cool, dry"; `kind` is `rain`, `cold`, `mild`, `cool` |
| `high_f`, `low_f` | "49°", "42°". `null` shows a dash. Add "~" for typical weather. |
| `rain_in` | "0.42 in rain". Forecast only; `null` for typical. Format two decimals. |
| `rain_note` | "Rain in 3 of the last 5 years". Typical rainy days only, else `null`. |

### `trip.items[]`

Visible rows only, sorted by group (outerwear, top, bottom, shoes, other, no type), then by when they joined the list.

| Field | Used by |
|---|---|
| `piece_id`, `name`, `type`, `group`, `photo_url` | the row; headings Outerwear, Tops, Bottoms, Shoes, Accessories (`other` and `""`) |
| `warmth`, `waterproof`, `needs_check` | I14 toggles |
| `packed` | the tick box |
| `added_by_you` | true shows "Added by you": the user added or kept it, and packing does not pick it |
| `reason` | packing's exact text; `""` for an added row |
| `reason_short` | the row text, such as "Rain on Thu and Fri". `""` for basics and added rows. |
| `why` | I14 "Why it's packed" |
| `remove_warning` | when not `null`, I17 shows it before removing |
| `stale` | true for rows named in the I19 banner |

### `trip.alerts[]`

`{type, piece_id, message}`. `type` is `rain`, `cold` or `check_label`. `piece_id` is set only for `check_label`, so "I have one" knows which piece to open.

## 4. Recipes that need no endpoint

**Edit tags from a trip (I14, "Fix its tag", "Fix tags").** I14 has no Done button. For each toggle, send `PATCH /api/pieces/{id}` with the changed tag **and `"checked": true`**, then `GET /api/trips/{id}` to redraw. Pieces named in `skipped` are opened from the `GET /api/pieces` list.

**"I have one" (I20, I21).**
1. `PATCH /api/pieces/{id}` with `{"waterproof": "yes", "checked": true}`, or `{"warmth": "heavy", "checked": true}` for the cold alert.
2. `GET /api/trips/{id}`.
3. If the piece is still not in `trip.items` (it was removed from this trip earlier, or still lacks a tag), also `POST /api/trips/{id}/items` with its id.

Cold alert wording (ours): title "Which coat is your warmest?", button "Mark heavy and add", toast "{name} marked heavy and added".

**Swap (I22 "Use this instead").**
1. `PATCH /api/trips/{id}/items/{out}` with `{"removed": true}`.
2. `POST /api/trips/{id}/items` with `{"piece_ids": [in]}`.

Undo: `{"removed": true}` on `in`, then `{"removed": false}` on `out`. The picker lists saved pieces with the same `group`.

**"Upload a new piece" from a trip.** Go to Add pieces with a return address. The new piece is not added to the trip on its own.

**Batch progress "Tagging 7 of 12".** One photo per `POST /api/pieces`, at most three at a time. Count finished requests in the page. A 503 with `retry: true` keeps that file for a retry; the others carry on.

**H1's two status lines.** "Checking the weather..." covers `POST /api/trips` plus the refresh. The second line is timed in the page.

**Product card ("Or get one").** No backend. Show it as a static example with "See it" off, or hide it.

**Before a demo.** Open the demo trip once so its weather is stored. `GET /api/trips/{id}` makes no weather call.

## 5. Rules and limits

### Sign-up and profile fields

| Field | Rule | Message |
|---|---|---|
| `first_name`, `last_name` | 1 to 40 characters after trimming | "Enter your first name." / "Enter your last name." |
| `username` | 3 to 20 letters, digits or underscores | "Use 3 to 20 letters, numbers or underscores." |
| `email` | one `@`, a dot after it, no spaces, at most 254 characters; not already used | "Enter a valid email address." / "That email already has an account." |
| `password` | 8 to 200 characters, kept exactly as typed | "Use at least 8 characters." / "Use 200 characters or fewer." |

All field problems come back together under "Check the highlighted fields." The email is stored trimmed and lower-case.

### Sign-in limit

- Every sign-in try is recorded for its email, whether or not the email has an account.
- From the 11th try in 15 minutes, the answer is 429 and no password is checked. A refused try is recorded too, so someone who keeps trying keeps the email locked.
- A correct password clears that email's tries.
- A browser that is already signed in is not affected.

### Piece edits

| Field | Allowed | Message |
|---|---|---|
| `name` | at most 30 characters after trimming | "Use 30 characters or fewer." |
| `type` | one of the 33 types in `GET /api/labels`, or `""` | "Pick a type from the list." |
| `warmth` | `light`, `medium`, `heavy` or `""` | "Pick Light, Medium or Heavy." |
| `waterproof` | `yes`, `no`, `unsure` or `""` | "Pick Yes, No or Not sure." |
| `thermal`, `checked` | `true` or `false` | the generic 400 |

- Sending back an unchanged `"n/a"` warmth is fine, so Done on a belt works.
- When the type changes to a packed group and warmth is `n/a`, warmth becomes `""` and the piece asks again.
- Missing tags are not an error. Such a piece can be saved. It stays flagged, is left out of packing, and appears in a trip's `skipped`.
- A piece's name starts as the tagger's description before the first " with ", comma or bracket, cut at a word to 30 characters.

### Photos

- Accepted: JPEG (including phone MPO), PNG, WebP, HEIC/HEIF. iPhone HEIC works.
- At most 4,000,000 bytes and 50,000,000 pixels.
- Before upload, shrink JPEG, PNG and WebP to 1568 px on the long side. Send HEIC as it is. Check the file extension first (`.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.heif`).
- Most browsers other than Safari cannot show a HEIC preview. After upload, show `photo_url`, which is always a JPEG.

### Trips

- Dates are `YYYY-MM-DD`. A trip is 1 to 30 days, starts today or later in the city's time zone, and starts within 365 days.
- "Today" for a trip is today in the trip's city.
- Weather is re-checked by refresh at most every 30 minutes, and not at all once the trip has started.
- Remove warnings appear only while packing picks the piece for rain or cold.

### Limits

| Limit | Value | Answer |
|---|---|---|
| Photo or picture upload | 4,000,000 bytes; 50,000,000 pixels | 413 "That photo is too large. Try a smaller one." |
| Pieces per account, drafts included | 100 | 400 "Your closet is full (100 pieces). Remove one to add another." |
| Pieces on the whole site | 4,000 | 503 "The site is full right now. Please try again later." |
| Accounts | 200 | 400 "Sign-ups are closed right now." |
| Upcoming trips per account | 20 (trips that have ended do not count) | 400 "You have 20 trips saved. Delete one to plan another." |
| Sign-in tries | 10 per email per 15 minutes | 429 "Too many tries. Wait 15 minutes and try again." |
| Trip length | 30 days | 400 "Trips can be up to 30 days long." |
| City suggestions | 5 | none |
| Session | 30 days from sign-in, not extended by use | 401 "Please sign in." |

Several uploads at the same moment can pass the piece limits by a few, because the limits are checked before the Claude call.

### Ownership

Every query on pieces, photos, trips and trip rows filters by the signed-in user. Someone else's id gets the same 404 as a missing one, so ids cannot be probed. A trip can only hold its owner's pieces.

## 6. Sessions and the same-origin check, from the browser

**The cookie.**

| Where | Set-Cookie |
|---|---|
| Vercel | `__Host-session=<token>; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=2592000` |
| A laptop (no `VERCEL` variable) | `session=<token>; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000` |

- Sign-up and sign-in set it. Sign-out clears it with `Max-Age=0`.
- `HttpOnly` means page JavaScript cannot read it. To learn whether the user is signed in, call `GET /api/me`: 200 or 401.
- The database keeps only a SHA-256 hash of the token.

**What the front end must do with `fetch`.**

- Serve the pages from the same host as the API, and call relative paths (`/api/...`). On Vercel the pages go in `public/`. Locally, `uvicorn` serves `public/` too (section 7).
- Leave `credentials` at its default (`"same-origin"`). The browser then sends the cookie on every same-origin call, images included. Do not use `credentials: "include"` from another origin: the API's CORS setting allows no credentials.
- Send JSON with a header:

```js
const res = await fetch("/api/me", {
  method: "PATCH",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ welcome_seen: true }),
});
```

- Send a photo as the raw body: `fetch("/api/pieces", { method: "POST", body: file })`. Do not wrap it in `FormData`: a form upload is not an image and gets 415.
- Read every answer the same way: if `res.ok` is false, `await res.json()` gives `{error, retry, fields?}`. If the answer is not JSON (a Vercel timeout), show a generic retry message, or H2 for refresh.
- On a 401 from any page, go to `/signin.html`.
- Insert every string from the API with `textContent`, never `innerHTML`. Names, evidence, place labels and alerts can contain any text.

**The same-origin check.** Every POST, PUT, PATCH and DELETE on the account, piece, place and trip endpoints (sign-up, sign-in and sign-out included) compares the request's `Origin` header with the host it was sent to (`Host`, or `x-forwarded-host` behind Vercel). If they differ, the answer is 403 "This request came from another site." `Origin: null` fails.

- Browsers add `Origin` to these methods on their own. Page code cannot set or change it.
- A request with no `Origin` (curl, the tests) is allowed.
- So the page must be loaded from exactly the host and port the API runs on. A page on `http://localhost:5173` calling an API on `http://localhost:8000` gets 403. `localhost` and `127.0.0.1` count as different hosts: pick one and use it for both.
- GET requests are not checked.
- `POST /api/tag` and `POST /api/pack` do not run this check.

## 7. Running it locally

From the repo root, with the project's virtual environment active:

```bash
pip install -e ".[dev]"        # core plus pytest, httpx and uvicorn
uvicorn app:app --reload       # http://127.0.0.1:8000
pytest -q                      # 129 passed, no key, photos or network needed
```

- `http://127.0.0.1:8000/api/health` should answer. `http://127.0.0.1:8000/docs` lists the endpoints.
- If a `public/` folder exists at the repo root, its files are served at `/` (`public/index.html` at `/`, `public/closet.html` at `/closet.html`). The API routes still win. Use full file names in links; they work the same on Vercel.
- With no `DATABASE_URL`, the data goes in a SQLite file, `closetcast.db`, in the folder you started from. git ignores it. Delete it to start over, or set `CLOSETCAST_DB_PATH` to put it elsewhere. With `DATABASE_URL` set, the server uses that Postgres database instead.
- Uploads call the real Claude API and cost money. The server reads `ANTHROPIC_API_KEY` from the shell, or the `ant auth login` profile. It does not read `.env`.
- Trips and city search call Open-Meteo for real.
- Any browser works locally. The cookie is plain `session` without `Secure`, because a laptop has no https.

## 8. What is stored about a user

In Neon Postgres on Vercel, or the local SQLite file. Nothing else is kept.

| What | Where | Notes |
|---|---|---|
| Email (lower-case), first name, last name, username | `users` | |
| Password hash | `users` | scrypt with a random salt. The password itself is never stored, and no answer contains the hash. |
| "Runs cold" answer, welcome seen, time of the last picture upload | `users` | |
| Profile picture | `avatars` | one 256 px square JPEG, only if the user uploads one |
| Sessions | `sessions` | a SHA-256 hash of each token, with its start and end time. Sign-out deletes it. |
| Sign-in tries | `signin_failures` | the email tried and the time, for any email, with or without an account. Kept 15 minutes. |
| Each piece's tags | `pieces` | name, type, warmth, waterproof, thermal, checked, draft or saved, and when it was added and saved |
| The tagger's original answer | `pieces.tagger_json` | written once and never edited: valid or not, the labels (including description, formality, confidence and evidence), any errors, the model and the prompt version. Comparing it with the user's tags gives the correction rate. |
| One small JPEG per piece | `piece_photos` | 600 px on the long side, quality 80. Re-encoding drops the phone's location data and other metadata. |
| Trips | `trips` | the chosen city (name, state, coordinates, time zone), dates, and the last weather result |
| Each trip's list | `trip_items` | which pieces are on it, ticked, removed or waiting on the banner, and packing's reason |

- **The uploaded original is not kept.** It is shrunk, sent to Anthropic's API to be tagged, and dropped.
- No IP address and no log lines of our own are stored. Vercel records each request's path and status.
- Deleting a piece removes its photo and its rows on every trip. Deleting a trip removes its list. Trips that have ended are kept but not shown.
- There is no endpoint to delete an account, change a password or change an email. The owner deletes an account with `DELETE FROM users WHERE email = '...'` in the Neon SQL editor. Everything the user owns goes with it.
- Tell anyone testing the site that it stores their email and clothing photos.
