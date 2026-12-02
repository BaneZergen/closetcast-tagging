# ClosetCast tagging

Clothing classification for ClosetCast, a BUS AN 517 final project (UW Foster MSBA). A photo of one clothing item goes in. Labels come out as JSON. This repo also holds the evaluation that scores those labels. Zane owns this piece. Weather and packing live elsewhere.

Demo Day is Dec 5, 2026. Everything is submitted Dec 4.

Full project background (rubric, targets, data plan, timeline) is in `docs/closetcast-project-context.md`. Read it before deck, model card or planning work.

## Hard rules

1. **The test set is locked.** Never open, view, describe, or run anything on photos marked `test` in `data/answer_key.csv` unless Zane says the prompt is locked and asks for the final run. Do not print test rows of the answer key. `closetcast.run --set test` needs `--final` for this reason. Do not add that flag on your own.
2. **Tune on dev only.** Prompt changes, zero-shot prompt wording, and thresholds are judged on dev photos. The trained classifier fits on dev only.
3. **Never report accuracy as the headline.** Headline numbers are recall on `warmth=heavy`, recall on `waterproof=yes`, and precision on `waterproof=yes`, as counts ("11 of 13") with a bootstrap interval, next to the majority baseline.
4. **Never commit photos, the answer key, `.env`, or anything in `results/`.** They are gitignored. Keep it that way.
5. **Do not invent results.** If a run did not happen, say so. Every number in the deck has to trace to a file in `results/`.
6. **A failed check is a miss.** If the model answer is not valid JSON with allowed values, `valid` is False and the photo counts against recall. Do not drop it.

## Layout

- `src/closetcast/schema.py` is the label schema. One source of truth for allowed values.
- `src/closetcast/prompt.py` is the LLM tagging prompt. Bump `PROMPT_VERSION` on every change.
- `src/closetcast/wardrobe.py` is the handoff to the app: one flat record per photo. The format is in `docs/tagging_handoff.md`. Keep `examples/wardrobe_example.json` in sync.
- `src/weather.py` and `src/packing.py` are Vy's files (Nov 30, 2026). `packing.py` is her second version from that evening (cold and rainy trips prefer jeans and closed shoes, slippers are never packed), unchanged. The only edit is the request timeout in `weather.py`, 60 to 15 seconds, which her handover asks for. Do not change the thresholds in them: her packing results depend on `RAIN_DAY_IN = 0.1`, `COLD_NIGHT_F = 40` and `FORECAST_RAIN_CUTOFF = 0.05`. If a different format is needed, convert around them.
- `src/closetcast/trip.py` joins the pieces: `plan_trip(items, city, start, end)` returns the weather and the packing list.
- `src/closetcast/api.py` is the web API (FastAPI): `POST /api/tag`, `POST /api/pack`, `GET /api/health`. `app.py` at the root is the Vercel entry point. These three routes store nothing.
- Accounts, the saved closet and saved trips (added Dec 1, 2026) are in `accounts.py`, `pieces.py`, `places.py` and `trips.py`, with helpers in `auth.py`, `closet.py`, `tripplan.py`, `wording.py`, `web.py` and `db.py`. `db.py` uses Neon Postgres when `DATABASE_URL` is set and a local SQLite file otherwise. The reference for the front end is `docs/backend_api.md`.
- `public/` is the front end: plain HTML, CSS and JavaScript modules, no build step. `app.py` serves it. The pages load on Vercel (checked Dec 2, 2026); whether the CDN or the app answers them was not checked.
- The base dependencies in `pyproject.toml` are only what the API needs, because Vercel installs them. Evaluation libraries go in the `eval` extra.
## Commands

```bash
pip install -e ".[dev,eval]"       # core plus pandas and scikit-learn for the evaluation
pip install -e ".[siglip]"         # adds torch and open_clip for the open-source model
pytest -q                          # 129 tests, no key or photos needed
uvicorn app:app                    # the site and API on http://127.0.0.1:8000 (real tagger: uploads cost money)

python -m closetcast.run --backend claude --photo data/photos/zane/IMG_0001.jpg
python -m closetcast.run --backend claude --set dev
python -m closetcast.run --backend claude --model claude-sonnet-5-5 --set dev
python -m closetcast.run --backend siglip --set dev
python -m closetcast.run --backend embed --set dev
python -m closetcast.evaluate --set dev --holdout-owner <owner> \
    --pred claude-small=results/claude_small_dev.csv \
    --pred siglip=results/siglip_zeroshot_dev.csv
```

## Label schema

Allowed label values are in `schema.py`. The answer key never uses `unsure`.

## Targets (proposed, team to confirm)

- At least 85% recall on `warmth=heavy` and on `waterproof=yes`
- At least 90% precision on `waterproof=yes`
- Pick the cheapest system that clears all three

## Known state

As of Nov 21, 2026. Numbers trace to `results/report_dev_v0.6.csv`.

- The answer key is locked: 336 photos, 100 dev and 236 test, liuling held out in test. Backups of earlier keys are in `results/answer_key_before_*.csv`.
- All label corrections are settled (Nov 21). Liuling's 6 pending owner corrections are in the key, and the one review correction that would have undone Vy's owner correction was dropped. The log is `results/owner_corrections.csv`.
- The prompt is `v0.6`, tuned on dev only and locked on Nov 21, 2026. Do not change it.
- The final test run happened once, on Nov 21, 2026, for all four systems. Do not rerun it. Predictions are `results/*_test.csv`, the report is `results/report_test_v0.6.csv`, and the misses are in `results/test_failures_v0.6.csv`.
- Test results (236 photos): no system clears all three targets. Haiku gets 17 of 28 heavy recall, 16 of 21 waterproof recall, and 16 of 18 waterproof precision. Sonnet gets 18 of 28, 15 of 21, and 15 of 18. SigLIP zero-shot gets 22 of 28, 18 of 21, and 18 of 51. The embed classifier gets 22 of 28, 11 of 21, and 11 of 12.
- Dev results with v0.6: Haiku and Sonnet both get 6 of 8 heavy recall, 6 of 8 waterproof recall, and 6 of 6 waterproof precision. No system clears the 85% recall targets on dev. The 2 misses on each metric are items whose label cannot be seen in the photo.
- SigLIP zero-shot and the embed classifier both ran on dev. Every waterproof item in dev is one of Vy's, mostly product images, so the embed classifier's waterproof score may reflect photo style.
- Category labels in the key are noisy (knit sweaters labeled fleece, for example), so category match is low for every system. It is not a headline metric.
- Claude runs use the `ant auth login` profile, no API key. Prices in `tag_claude.py` were confirmed on the pricing page on Nov 26, 2026. Haiku's rates apply to prompts up to 100,000 tokens, and a tagging request is under 5,000.
- Cost per 20-item wardrobe from the test run: Haiku $0.011, Sonnet $0.18. The file is `results/cost_per_wardrobe.csv`.
- Zane picked Haiku as the app's tagger on Nov 26, 2026. The model card is `docs/model_card.md`. Draft tagging slides are at https://claude.ai/artifact/BuoffWKh2zdAmqFgz4dpuB.
- The web API is live at https://closetcast-tagging.vercel.app (Vercel project `closetcast-tagging`, team `run-buddy`). Every push to `main` deploys it. `ANTHROPIC_API_KEY` is set in Vercel, with a monthly spend limit on its Console workspace. Tested live on Nov 30, 2026: tag, pack, errors, and `/docs`. `CLOSETCAST_ALLOWED_ORIGINS` is not set yet, so any site can call it.
- Accounts, the saved closet, saved trips and the front end went live on Dec 2, 2026. The app stores each user's email, a password hash, confirmed labels, the tagger's original answer and one 600 px JPEG per piece. The database is Neon (`DATABASE_URL` in Vercel, Production and Preview, so previews share the production database). Checked live on Dec 2: every page loads, the app reached Neon and created its 8 tables, a request from another site gets 403, and a wrong sign-in gets 401. Not checked live yet: a full sign-up, the session cookie, a photo upload and a saved trip. The tests still run on SQLite only.
- Deck failure examples (Haiku, from `results/test_failures_v0.6.csv`): `vy/waterrepellent_UVprotection.HEIC` for the false waterproof and `zane/IMG_7207.jpeg` for the missed heavy. Zane approved opening these two test photos on Nov 27, 2026, and they are in the draft slides. That approval covers only these two files.

## Style

Plain Python, small functions, no new dependencies without a reason. Zane has to explain every design choice to judges, so prefer the simple version and leave a one-line comment on anything non-obvious.
