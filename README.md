# ClosetCast tagging

Photo of one clothing item in, labels out. Plus the evaluation that scores the labels against our answer key.

Three systems run on the same photos so the numbers decide which one we ship.

Using the tagger from another piece of the project? Read `docs/tagging_handoff.md`.

| System | What it is | Cost | Photos leave your machine |
| --- | --- | --- | --- |
| `claude` | Claude vision model with our tagging prompt | per photo | yes |
| `siglip` | Marqo-FashionSigLIP, open source, zero-shot | free | no |
| `embed` | Logistic regression trained on SigLIP embeddings of the dev photos | free | no |

Every report also includes a blind-guess baseline that always answers the most common label.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,eval]"   # core, pytest and uvicorn, plus the evaluation tools, about a minute
pip install -e ".[siglip]"     # open-source model, large download (torch)
cp .env.example .env           # then paste your Anthropic API key into .env, or leave it blank and run `ant auth login`
pytest -q                      # should say 129 passed
```

Only working on the site? `pip install -e ".[dev]"` is enough.

## Run the site locally

```bash
uvicorn app:app --reload       # from the repo root, then open http://127.0.0.1:8000
```

- `http://127.0.0.1:8000/api/health` should answer, and `/docs` lists every endpoint.
- Files in a `public/` folder at the repo root are served at `/`, on the same address as the API. The front end must be opened from this address, or sign-in and every change get 403.
- Data goes in `closetcast.db` in the folder you started from. git ignores it. Delete it to start over.
- Uploading a photo calls the real Claude API. The server reads `ANTHROPIC_API_KEY` from the shell or the `ant auth login` profile, not from `.env`.

The front end's reference for every endpoint is `docs/backend_api.md`.

## Data

Photos are not in git. Download them from the team Drive into `data/photos/`, one folder per person.

```
data/photos/zane/IMG_0001.jpg
data/photos/vy/IMG_0101.jpg
```

Export the answer-key sheet as CSV to `data/answer_key.csv`. It needs these columns. See `data/answer_key_template.csv`.

```
filename,owner,set,category,warmth,waterproof,formality,clothing_type
```

`filename` is the path under `data/photos/`. `clothing_type` is menswear, womenswear, or unisex. Leave `set` blank until the split.

## Workflow

**1. Smoke test on one photo**

```bash
python -m closetcast.run --backend claude --photo data/photos/zane/IMG_0001.jpg
```

**2. Hand-label the photos (the answer key)**

```bash
python -m closetcast.label_pack                          # every photo
python -m closetcast.label_pack --skip-owners liuling    # leave the holdout person out
```

This writes `label_pack/` and `label_pack.zip`. Send the zip to two labelers. Each one unzips it, double-clicks `label.html`, types their name, and clicks through the photos. No install. Keys: `1 2 3 4` warmth, `y n` waterproof, `c b f` formality, `m w u` clothing type, `x` not clothing, `Enter` next. Progress is saved in the browser. At the end they download `labels_<name>.csv` and send it back.

To settle, open the same `label.html`, click **Settle two files**, and pick both CSVs. Photos where the labelers agree are accepted. You click through only the ones where they differ, then download `answer_key.csv` and save it as `data/answer_key.csv`.

Whoever tunes the prompt should not label or settle the holdout person's photos. For the agreement numbers with Cohen's kappa:

```bash
python -m closetcast.agreement labels_a.csv labels_b.csv
```

**3. Split once.** The holdout person's photos all go to test.

```bash
python -m closetcast.split --holdout-owner liuling
```

Copy the `set` column back to the team sheet. After this, nobody opens test photos.

**4. Run every system on dev**

```bash
python -m closetcast.run --backend claude --set dev
python -m closetcast.run --backend claude --model claude-sonnet-5-5 --set dev
python -m closetcast.run --backend siglip --set dev
python -m closetcast.run --backend embed --set dev
```

**5. Score dev**

```bash
python -m closetcast.evaluate --set dev --holdout-owner liuling \
    --pred claude-small=results/claude_small_dev.csv \
    --pred claude-large=results/claude_claude-sonnet-5-5_dev.csv \
    --pred siglip=results/siglip_zeroshot_dev.csv \
    --pred siglip-trained=results/embed_logreg_dev.csv
```

**6. Tune on dev, then lock.** Edit `src/closetcast/prompt.py`, bump `PROMPT_VERSION`, rerun steps 4 and 5. When it is good, write the lock date here and stop editing.

> Prompt locked on: Nov 21, 2026  Version: v0.6

**7. Final run, once**

```bash
python -m closetcast.run --backend claude --set test --final
python -m closetcast.evaluate --set test --holdout-owner liuling --pred claude-small=results/claude_small_test.csv
```

The test run refuses to start without `--final` and refuses to overwrite a finished run.

## What the report shows

- Recall on `warmth=heavy`, recall on `waterproof=yes`, precision on `waterproof=yes`
- Each as a count ("11 of 13") with a bootstrap 95% interval and whether it meets the target
- For all photos, for the unseen person alone, and by menswear, womenswear, outerwear, tops, bottoms, shoes, and accessories
- Mean seconds and cost per photo, plus the cost of a 20-item wardrobe
- A photo that fails the JSON checks counts as a miss

Exact-match rates are printed as secondary numbers only. "Always say no" scores well on those and helps no one.

## Status

- The prompt is locked at v0.6. The final test run happened once, on Nov 21, 2026, for all four systems. Do not rerun it.
- Claude Haiku 5.5 is the tagger the app uses. Results, known failures and cost are in `docs/model_card.md`.
- To use the tagger from the weather step, the packing step or the app, read `docs/tagging_handoff.md`.
- The web API for the site is `src/closetcast/api.py`. Run it with `uvicorn app:app --reload` (see "Run the site locally"). Vercel deploys it from `app.py` on every push to `main`.

The API now stores accounts, closet pieces and trips. Each piece keeps the confirmed tags, the tagger's original answer and one small display JPEG; the uploaded photo is not kept. The data lives in the database `src/closetcast/db.py` opens: Neon Postgres on Vercel, a local `closetcast.db` file otherwise. `POST /api/tag`, `POST /api/pack` and `GET /api/health` still store nothing. Every endpoint, and what is stored about a user, is in `docs/backend_api.md`.
