# ClosetCast tagging handoff

For Vy and her Claude, to design the UI and for the integration with `weather.py` and `packing.py`. As of Nov 30, 2026. Numbers come from the one final test run on 236 photos (Nov 21).

## What the tagging piece does

One photo of one clothing item goes in. Labels come out. The model is Claude Haiku 5.5 with a prompt that is locked and will not change. The code is in the private repo `BaneZergen/closetcast-tagging`.

Tagging does not read the forecast. It hands a list of labeled items to the confirm screen, and the confirmed labels go to packing.

## What the UI receives

A list with one record per photo. A full example with seven items is in `examples/wardrobe_example.json`.

```json
{
  "item_id": 2,
  "photo": "photos/softshell.jpg",
  "category": "softshell",
  "packing_category": "outerwear",
  "description": "Grey softshell jacket with a stand collar",
  "warmth": "medium",
  "waterproof": "unsure",
  "formality": "casual",
  "confidence": "medium",
  "evidence": "Smooth woven face fabric, but no taped seams or care tag are visible.",
  "valid": true,
  "errors": [],
  "needs_review": true
}
```

| Field | Values |
|---|---|
| `item_id` | 1, 2, 3, ... in the order the photos were given |
| `photo` | the path that was passed in |
| `category` | the tagger's name for the item: one of the 33 values listed below |
| `packing_category` | what packing reads: `outerwear`, `top`, `bottom`, `shoes`, or `other`. Prefilled from `category`. The user can change it |
| `description` | free text, one line |
| `warmth` | `light`, `medium`, `heavy`, or `n/a` (sunglasses and belts only) |
| `waterproof` | `yes`, `no`, or `unsure` |
| `formality` | `casual`, `business`, `formal` |
| `confidence` | `low`, `medium`, `high` |
| `evidence` | free text, one sentence on what the model saw |
| `valid` | `false` when the answer failed the format check or the photo could not be read |
| `errors` | list of reasons when `valid` is `false`, otherwise empty |
| `needs_review` | `true` when `valid` is `false`, `category` is `other`, `waterproof` is `unsure`, or `confidence` is `low` |

**The tagger's 33 categories, by group.** The group decides the prefilled `packing_category`.

- Outerwear (`outerwear`): rain jacket, softshell, windbreaker, puffer, wool coat, fleece, blazer
- Tops (`top`): t-shirt, shirt, sweater, hoodie. Also dress, which packing treats as `other`
- Bottoms (`bottom`): jeans, chinos, dress trousers, sweatpants, tights, shorts, skirt
- Shoes (`shoes`): sneakers, leather shoes, dress shoes, boots, rain boots, sandals, slippers
- Accessories (`other`): beanie, hat, gloves, scarf, sunglasses, belt
- other (`other`): anything the tagger could not place, such as a bomber jacket or cargo pants

## What the UI has to handle

**Upload**

- One item per photo. The tagger is not built for photos with several items.
- Accepted files: jpg, jpeg, png, heic, heif, webp. iPhone HEIC works.
- Tagging takes about 2 seconds per photo (longest seen: 4.4 seconds). A 20-item wardrobe takes about 40 seconds if photos are tagged one after another, so show progress and let tags appear as each one finishes.

**Confirm screen. This is the main guardrail, so it matters more than any other screen.**

- The user confirms or fixes every item before a packing list is built. Packing should only ever see confirmed labels.
- Packing reads three fields: `packing_category`, `warmth` and `waterproof`. These are the three dropdowns, and they should be the easiest things to see and change. `category` is a display name and `formality` is not used.
- **Items the tagger calls `other` are the biggest gap.** The tagger put 26 of 236 test photos in `other`, including jackets and trousers. Packing never packs `other`, so a heavy jacket left there does not count as a warm layer. For these items, ask the user what kind of item it is and set `packing_category`.
- Show `needs_review` items first. On the test photos this flagged 33 of 236, and 26 of those were `other` items.
- Do not let the user skim the rest. 7 of the model's 18 misses on heavy and waterproof items came with high confidence, so a "high confidence" badge would wrongly reassure.
- Ask the user to settle every `unsure` with a yes or a no. If one is left, packing packs the item with a "check its label" alert.
- When `valid` is `false`, every label is an empty string. Show an empty form for that item and have the user tag it by hand. This happened on 1 of 236 photos.
- Show the `evidence` sentence next to the tags. It tells the user what the model looked at.
- `warmth` is `n/a` for sunglasses and belts. Hide the warmth control for those.

**What the model gets wrong**

- It calls some water-repellent shells waterproof: 2 of its 18 "waterproof" calls were wrong. A wrong yes gets the user wet, so a waterproof = yes tag is worth a second look, for example a prompt such as "Fully waterproof, not just water-resistant?"
- It calls heavy items medium when the photo does not show insulation or fabric weight: 11 of 28 heavy items. A miss here makes the app say to buy a layer the user already owns.
- Category labels are noisy, for example a knit sweater called fleece. Packing should not depend on fine category differences.

**Other things the UI may want to say**

- Photos are sent to Anthropic's API to be labeled.
- Cost is about $0.011 for a 20-item wardrobe.

## Results, for the results slide

No system we tested clears all three targets. The targets are still marked as proposed.

| Metric | Haiku | 95% interval | Target | Baseline: most common label |
|---|---|---|---|---|
| Heavy items found | 17 of 28 | 42% to 79% | 85% | 0 of 28 |
| Waterproof items found | 16 of 21 | 56% to 94% | 85% | 0 of 21 |
| "Waterproof" calls that were right | 16 of 18 | 73% to 100% | 90% | 0 of 0 |

The full model card, with results by group, is `docs/model_card.md`.

## How to run the tagger

```bash
git clone https://github.com/BaneZergen/closetcast-tagging.git
cd closetcast-tagging
pip install -e .
python -m closetcast.wardrobe photos/*.jpg --out wardrobe.json
```

From Python:

```python
from closetcast.wardrobe import tag_wardrobe

items = tag_wardrobe(["photos/jacket.jpg", "photos/boots.jpg"])
```

It reads `ANTHROPIC_API_KEY` from the environment or a `.env` file. A photo that fails comes back as a record with `valid: false`, so one bad photo never stops the rest. To design without a key or photos, use `examples/wardrobe_example.json`.

## How this meets packing

Run against Vy's `weather.py` and `packing.py` on Nov 30. Both files are in `src/`. `packing.py` is the updated version she sent that evening, unchanged. The only edit to `weather.py` is the request timeout, lowered from 60 to 15 seconds as her checklist asks. No threshold was touched.

- Her worked example (New York, Dec 3 to 5) returns the same packing list as in her handover document.
- All 100 saved dev tags went through her label check with none in `skipped_items`.
- Every one of the tagger's 33 categories is covered by a test.
- The updated `packing.py` was compared with the first version on 400 random trips built from the dev tags. The rain and cold flags, the alerts, and the outerwear and rain gear picked were the same on all 400. Only bottoms and everyday shoes changed.

**Answer to "does the tagger return a category or a type?"** It returns a type. The tagger's `category` field holds one of the 33 fine values, such as `rain jacket`. The record also carries `packing_category`, which holds her five values.

`to_closet()` in `src/closetcast/wardrobe.py` converts confirmed records into the closet list that `build_packing_list(closet, weather)` takes. `plan_trip()` in `src/closetcast/trip.py` does the whole join: confirmed records, city and dates in, weather and packing list out.

```python
from closetcast.trip import plan_trip

result = plan_trip(confirmed_items, "New York", "2026-12-03", "2026-12-05")
# {"weather": {...}, "packing": {"packing_list": [...], "alerts": [...], "skipped_items": [...]}}
```

| In the record | What packing gets |
|---|---|
| `packing_category` | sent as `category`, with the tagger's fine value in `type` |
| `warmth` of `n/a` | `light`, because packing has no `n/a` and does not pack those items |
| `waterproof` of `unsure` | passed through. Packing packs the item with a "check its label" alert |
| An item with no labels (`valid` is `false`) | empty category, so packing names it in `skipped_items` as "item 7" |

Her updated `LABEL_ALIASES` knows all 33 of the tagger's categories, and it agrees with the converter on every one.

Three things in `packing.py` that affect the UI:

- On a cold trip it packs jeans or trousers before shorts and skirts, and other shoes before sandals. On a rainy trip it avoids sandals. Slippers are never packed. This reads the tagger's `category`, so it does not apply to an item the tagger called `other`, even after the user sets its `packing_category`.
- Accessories and dresses are `other`, so a beanie or gloves are never packed, even on a cold trip.
- The packing list names each item by its description and drops the item's position in the closet. To show a photo next to a packed item, the UI has to match on the description. Keeping `id` in the output is a one-line change in `packing.py` if Vy wants it.

## What the front end sends and receives

The API is live at `https://closetcast-tagging.vercel.app` (deployed Nov 30, 2026). The code is `src/closetcast/api.py`. `https://closetcast-tagging.vercel.app/docs` shows every call and lets you try them. In the examples below, `API` is that address.

**1. Tag one photo: `POST /api/tag?item_id=3&name=jacket.jpg`**

- Send the photo file itself as the request body. It is not a form upload. `item_id` and `name` are optional and come back in the record.
- Receive one record in the format at the top of this document.
- Send one request per photo, so the UI can show progress per item and tag several at once.
- The body has to be under 4 MB. Shrink the photo in the browser first.

```js
const res = await fetch(`${API}/api/tag?item_id=3&name=${file.name}`, { method: "POST", body: file });
const item = await res.json();
```

**2. Build the packing list: `POST /api/pack`**

- Send JSON:

```json
{"city": "Portland, Maine", "start": "2026-12-03", "end": "2026-12-05", "items": [ ...confirmed records... ]}
```

- Receive:

```json
{"weather": { ...output of get_trip_weather... }, "packing": { ...output of build_packing_list... }, "attribution": "Weather data by Open-Meteo"}
```

**Errors.** Every error has the same shape: `{"error": "City not found: Zzzxqv", "retry": false}`. Show `error` as text. `retry` is `true` when trying again may work (the weather service or the tagger could not be reached).

| Status | When |
|---|---|
| 400 | No photo, dates not written as `2026-12-05`, a missing field, city not found, dates in the past |
| 413 | Photo over 4 MB |
| 503 | Weather or tagger unavailable. `retry` is `true` |

A photo the tagger cannot read is not an error. It comes back as a normal record with `valid: false`, so the user tags it by hand.

**3. Check it is up: `GET /api/health`** returns the model and prompt version.

**Things the UI needs to plan for**

- **Photo size.** Phone photos are several megabytes. The tagger shrinks every photo to 1568 pixels on the long side anyway, so shrinking in the browser before upload makes tagging faster and loses nothing.
- **HEIC previews.** The backend accepts HEIC, but most browsers other than Safari cannot display it. Plan a fallback thumbnail for those files.
- **Formality.** Packing does not use it. The confirm screen can hide it.
- **The backend holds the closet.** Accounts, closet pieces (labels plus a small display JPEG; the original photo is not kept) and trips are stored in the database `src/closetcast/db.py` opens: Neon Postgres on Vercel, a local `closetcast.db` file otherwise. The endpoints for them are under `/api/auth`, `/api/me`, `/api/pieces`, `/api/places` and `/api/trips`. Every one of them, with real example answers and exact error messages, is in `docs/backend_api.md`. These include the profile photo (`PUT`, `GET` and `DELETE /api/me/avatar`) and the "New forecast" banner's answer (`POST /api/trips/{id}/forecast-change` with `{"action": "keep"}` or `{"action": "remove"}`). The three endpoints above still store nothing.
- **Points to know** (all also in `docs/backend_api.md`).
  - A trip item's `group` can be `""`: a piece the user added to the trip and later cleared the type on. Show it under Accessories, the same rule as closet pieces. It sorts last.
  - `GET /api/places` takes "City, state" as the form asks. Only the city goes to the geocoder; the text after the comma ("Maine", "ME", "US") keeps the matching towns.
  - `POST /api/trips/{id}/refresh` can take over a minute on a slow day, typical-weather trips most of all. Treat any non-JSON or aborted answer as H2 with "Try again", and set no client timeout under about 60 seconds. Before a demo, open the demo trip once so a weather snapshot is stored; `GET /api/trips/{id}` makes no weather call.
  - A burst of sign-ins at the same moment gets at most ten password checks per email, and every try counts toward the lock, refused ones included. Someone who keeps trying keeps the email locked; an open session is not affected.
- **Demo flow.** The demo loads a pre-tagged wardrobe, tags one item live, takes a city from the judges, shows the list, then shows a softshell being wrongly tagged and caught on the confirm screen. The UI needs a way to load a saved wardrobe.

## Not done yet

- `POST /api/tag` and `POST /api/pack` accept calls from any site for now (`CLOSETCAST_ALLOWED_ORIGINS` is not set). The account, closet and trip endpoints already refuse changes sent from another site, so the front end must be served from the API's own address.
- The account, closet and trip endpoints have run only on SQLite, in the tests and on a laptop. They have not yet been checked on the deployed site with Neon Postgres.
- There is no way in the app to delete an account or change a password or email.
- The team has not confirmed the targets (85% recall on heavy and on waterproof, 90% waterproof precision).
