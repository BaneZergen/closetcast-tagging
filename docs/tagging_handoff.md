# ClosetCast tagging handoff

For Vy and her Claude, to design the UI and for the integration with `weather.py` and `packing.py`. As of Nov 30, 2026. Numbers come from the one final test run on 236 photos (Nov 21).

## What the tagging piece does

One photo of one clothing item goes in. Labels come out. The model is Claude Haiku 5.5 with a prompt that is locked and will not change. The code is in the private repo `BaneZergen/closetcast-tagging`.

Tagging does not read the forecast. It hands a list of labeled items to the confirm screen, and the confirmed labels go to packing.

## What the UI receives

A list with one record per photo. A full example with six items is in `examples/wardrobe_example.json`.

```json
{
  "item_id": 2,
  "photo": "photos/softshell.jpg",
  "category": "softshell",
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
| `category` | one of the 33 values listed below |
| `description` | free text, one line |
| `warmth` | `light`, `medium`, `heavy`, or `n/a` (sunglasses and belts only) |
| `waterproof` | `yes`, `no`, or `unsure` |
| `formality` | `casual`, `business`, `formal` |
| `confidence` | `low`, `medium`, `high` |
| `evidence` | free text, one sentence on what the model saw |
| `valid` | `false` when the answer failed the format check or the photo could not be read |
| `errors` | list of reasons when `valid` is `false`, otherwise empty |
| `needs_review` | `true` when `valid` is `false`, `waterproof` is `unsure`, or `confidence` is `low` |

**Categories, by group.** These are the dropdown options.

- Outerwear: rain jacket, softshell, windbreaker, puffer, wool coat, fleece, blazer
- Tops: t-shirt, shirt, sweater, hoodie, dress
- Bottoms: jeans, chinos, dress trousers, sweatpants, tights, shorts, skirt
- Shoes: sneakers, leather shoes, dress shoes, boots, rain boots, sandals, slippers
- Accessories: beanie, hat, gloves, scarf, sunglasses, belt
- other

## What the UI has to handle

**Upload**

- One item per photo. The tagger is not built for photos with several items.
- Accepted files: jpg, jpeg, png, heic, heif, webp. iPhone HEIC works.
- Tagging takes about 2 seconds per photo (longest seen: 4.4 seconds). A 20-item wardrobe takes about 40 seconds if photos are tagged one after another, so show progress and let tags appear as each one finishes.

**Confirm screen. This is the main guardrail, so it matters more than any other screen.**

- The user confirms or fixes every item before a packing list is built. Packing should only ever see confirmed labels.
- `waterproof` and `warmth` are the two fields packing depends on, and they are where the model is wrong. Make them the easiest to see and change. `category` and `formality` matter less.
- Show `needs_review` items first. On the test photos this flagged 10 of 236.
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

Checked against Vy's handover document of Nov 29. Not yet run against `packing.py` itself.

**Answer to "does the tagger return a category or a type?"** It returns a type. The tagger's `category` field holds one of the 33 fine values above, such as `rain jacket`. It does not return `outerwear` / `top` / `bottom` / `shoes` / `other`.

`to_closet()` in `src/closetcast/wardrobe.py` converts confirmed records into the closet list that `build_packing_list(closet, weather)` takes. It does not change `packing.py` or any threshold.

```python
from closetcast.wardrobe import to_closet

closet = to_closet(confirmed_items)
# {"category": "outerwear", "type": "rain jacket", "description": "...", "warmth": "light", "waterproof": "yes"}
```

| Tagger value | What packing gets |
|---|---|
| Outerwear, tops, bottoms, shoes | `outerwear`, `top`, `bottom`, `shoes`, with the fine value kept in `type` |
| `dress` | `other`, the same as packing's own rule |
| Accessories (beanie, hat, gloves, scarf, sunglasses, belt) | `other`, so they are not packed |
| `warmth` of `n/a` | `light`, because packing has no `n/a` and does not pack those items |
| `waterproof` of `unsure` | passed through. Packing packs the item with a "check its label" alert |
| An item with no labels (`valid` is `false`) | empty category, so packing names it in `skipped_items` |

Without the converter, 15 of the tagger's 33 categories are not in the translation table in the handover document, including `wool coat` and `t-shirt`, and would land in `skipped_items`.

So the confirm screen can show the tagger's own words. The dropdowns are the 33 categories, warmth, and waterproof. The backend converts before it calls packing.

## What the front end sends and receives

**Planned, not built.** The shapes below are what the backend will expose, so the UI can be designed against mock data now. Field names may change slightly once the code runs against `packing.py`.

**1. Tag one photo.** One request per photo, so the UI can show progress per item and send several at once.

- Send: one photo file.
- Receive: one record in the format at the top of this document.

**2. Build the packing list.**

- Send:

```json
{"city": "Portland, Maine", "start": "2026-12-03", "end": "2026-12-05", "items": [ ...confirmed records... ]}
```

- Receive:

```json
{"weather": { ...output of get_trip_weather... }, "packing": { ...output of build_packing_list... }}
```

- On an error, receive `{"error": "City not found: ...", "retry": false}`. `retry` is `true` only when the weather service could not be reached.

**Things the UI needs to plan for**

- **Photo size.** Phone photos are several megabytes. The tagger shrinks every photo to 1568 pixels on the long side anyway, so shrinking in the browser before upload makes tagging faster and loses nothing.
- **HEIC previews.** The backend accepts HEIC, but most browsers other than Safari cannot display it. Plan a fallback thumbnail for those files.
- **Formality.** Packing does not use it. The confirm screen can hide it.
- **Linking the list back to photos.** Packing returns item names, not `item_id`. To show a photo next to each packed item, match on the name for now. To be checked once `packing.py` is in.
- **The front end holds the closet.** The backend keeps nothing between requests: no accounts, no saved photos, no saved labels. Whether the closet survives a page reload is a front-end decision.
- **Demo flow.** The demo loads a pre-tagged wardrobe, tags one item live, takes a city from the judges, shows the list, then shows a softshell being wrongly tagged and caught on the confirm screen. The UI needs a way to load a saved wardrobe.

## Not done yet

- Running real tagged items through `packing.py`. Zane needs the two `.py` files first.
- The backend choice (for example a Vercel Python function) and what the front end sends and receives.
- There is no web endpoint yet. The tagger is a Python function and a command line tool.
- The team has not confirmed the targets (85% recall on heavy and on waterproof, 90% waterproof precision).
- Whether the app stores photos or only labels is not decided in code.
