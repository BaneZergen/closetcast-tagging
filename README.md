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
cp .env.example .env           # then paste your Anthropic API key into .env, or leave it blank and run `ant auth login`
pytest -q                      # should say 18 passed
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

## Verified so far

- Both taggers ran end to end on Nov 12, 2026: `--backend claude` (live API, `claude-haiku-5-5`) and `--backend siglip` (local, CPU), each with `--photo` on one synthetic test image. Neither needed a code change.
- The test image was a plain blue rectangle, not clothing. This shows the code runs. It says nothing about label quality.

## Not yet verified

- No real photo has been tagged yet.
- The `embed` backend, the `--set dev` runs, and `evaluate` have not been run on real data. They need photos and the answer key.
- Haiku pricing in `tag_claude.py` is the "from" rate on the docs page. Confirm before quoting a cost.
