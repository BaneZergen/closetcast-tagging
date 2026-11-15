# ClosetCast tagging

Clothing classification for ClosetCast, a BUS AN 517 final project (UW Foster MSBA). A photo of one clothing item goes in. Labels come out as JSON. This repo also holds the evaluation that scores those labels. Zane owns this piece. Weather and packing live elsewhere.

Demo Day is Dec 5, 2026. Everything is submitted Dec 4.

Full project background (rubric, targets, data plan, timeline) is in @docs/closetcast-project-context.md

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
- `src/closetcast/tag_claude.py` tags a photo with a Claude vision model.
- `src/closetcast/tag_siglip.py` is the open-source baseline (Marqo-FashionSigLIP, zero-shot, local).
- `src/closetcast/embed_classifier.py` is logistic regression on SigLIP embeddings, fit on dev.
- `src/closetcast/answer_key.py`, `split.py`, `agreement.py` handle the answer key.
- `src/closetcast/label_pack.py` builds the hand-labeling pack. `label_page.py` is its HTML page (labeling plus a settle mode that writes the answer key).
- `src/closetcast/run.py` runs a tagger over a set. `evaluate.py` scores it.
- `data/photos/<owner>/<file>` holds photos. `data/answer_key.csv` is exported from the team sheet.

## Commands

```bash
pip install -e ".[dev]"            # core
pip install -e ".[siglip]"         # adds torch and open_clip for the open-source model
pytest -q                          # 18 tests, no key or photos needed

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

- `category` is one of the list in `schema.py`
- `warmth` is light, medium, heavy, or n/a
- `waterproof` is yes, no, or unsure (the answer key never uses unsure)
- `formality` is casual, business, or formal
- `confidence` is low, medium, or high
- `description` and `evidence` are short free text

## Targets (proposed, team to confirm)

- At least 85% recall on `warmth=heavy` and on `waterproof=yes`
- At least 90% precision on `waterproof=yes`
- Pick the cheapest system that clears all three

## Known state

- Both taggers ran end to end on Nov 12, 2026 with `--photo` on one synthetic image (a plain blue rectangle, not clothing). Neither needed a code change. No real photo has been tagged yet, so nothing is known about label quality.
- The Claude run used `claude-haiku-5-5` against the live API, signed in with `ant auth login` and no API key. The blank `ANTHROPIC_API_KEY=` line in `.env` did not block the login profile.
- The SigLIP run was on CPU. The first run downloads the weights.
- Still not run: the `embed` backend, `--set dev`, and `evaluate` on real data. They need photos and the answer key. The evaluation is unit tested only.
- Claude model IDs and prices in `tag_claude.py` were checked against the docs on Nov 12, 2026. Haiku pricing is listed as "from" those rates. Confirm before quoting cost in the deck.

## Style

Plain Python, small functions, no new dependencies without a reason. Zane has to explain every design choice to judges, so prefer the simple version and leave a one-line comment on anything non-obvious.
