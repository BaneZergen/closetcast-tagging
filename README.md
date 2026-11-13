# ClosetCast tagging

Photo of one clothing item in, labels out. Plus the evaluation that scores the labels against our answer key.

Three systems run on the same photos so the numbers decide which one we ship.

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
pip install -e ".[dev]"        # core, about a minute
pip install -e ".[siglip]"     # open-source model, large download (torch)
cp .env.example .env           # then paste your Anthropic API key into .env
pytest -q                      # should say 16 passed
```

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

**2. Check that the two labelers agree, then settle the differences**

```bash
python -m closetcast.agreement data/labels_a.csv data/labels_b.csv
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

> Prompt locked on: ____  Version: ____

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

## Not yet verified

- The Claude tagger is tested with a fake client. It has not been run against the live API.
- The SigLIP code was written from the model card and has not been run. Budget time for small fixes on first run.
- Haiku pricing in `tag_claude.py` is the "from" rate on the docs page. Confirm before quoting a cost.
