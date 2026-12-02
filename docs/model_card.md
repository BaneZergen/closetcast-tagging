# ClosetCast tagging model card

As of Nov 26, 2026. Numbers trace to `results/report_test_v0.6.csv`, `results/test_failures_v0.6.csv` and `results/cost_per_wardrobe.csv`.

**What it is.** One photo of one clothing item goes in. Labels come out as JSON: category, warmth, waterproof, formality, confidence and one sentence of evidence. The model is Claude Haiku 5.5 with prompt v0.6. We trained nothing and tuned only the prompt.

**Intended use.** Labeling a traveler's own clothes for the packing step. The user confirms or fixes every label. It is not meant to decide alone whether a jacket is safe in rain, to label photos with several items, or to know facts the photo does not show.

**Data and testing.** 336 photos of the team's own clothes, labeled by hand and checked by each owner. The prompt was tuned on 100 dev photos, locked on Nov 21, 2026, and run once on 236 test photos. 32 test photos come from a teammate the prompt never saw. A failed format check counts as a miss (1 of 236). We do not report accuracy, because most items are neither heavy nor waterproof.

## Results on 236 test photos

| Metric | Haiku | 95% interval | Target | Baseline: most common label |
|---|---|---|---|---|
| Heavy items found (recall) | 17 of 28 | 42% to 79% | 85% | 0 of 28 |
| Waterproof items found (recall) | 16 of 21 | 56% to 94% | 85% | 0 of 21 |
| "Waterproof" calls that were right (precision) | 16 of 18 | 73% to 100% | 90% | 0 of 0 |

Haiku misses all three targets, and so does every system we tested (Claude Sonnet, SigLIP zero-shot, an embedding classifier). We chose Haiku because a wrong "waterproof" hurts the user most. SigLIP found more items but was right on only 18 of 51 "waterproof" calls.

## Results by group

| Group (test photos) | Heavy recall | Waterproof recall | Waterproof precision |
|---|---|---|---|
| Unseen person (32) | 6 of 8 | 3 of 6 | 3 of 3 |
| Womenswear (181) | 14 of 20 | 4 of 5 | 4 of 5 |
| Unisex (44) | 3 of 7 | 10 of 14 | 10 of 11 |
| Menswear (11) | 0 of 1 | 2 of 2 | 2 of 2 |
| Outerwear (71) | 15 of 23 | 13 of 17 | 13 of 15 |
| Shoes (19) | 1 of 3 | 3 of 4 | 3 of 3 |

The weakest groups are heavy warmth on unisex items (3 of 7) and on shoes (1 of 3). Every group is small, so these counts are uncertain. Menswear has one heavy item, so we cannot say how the model does there.

## Known failures

- It calls some water-repellent shells waterproof: 2 of its 18 "yes" calls were wrong.
- It calls heavy items medium when the photo does not show insulation or fabric weight: 11 of 28.
- 7 of its 18 misses came with high confidence, so its confidence does not reliably flag errors.

**Guardrails.** By design, the user confirms or fixes every tag, tags marked `unsure` (5 of 236) or low confidence are shown first, and an answer that fails the format check is tagged by hand.

**Cost and speed.** About $0.011 for a 20-item wardrobe and 1.9 seconds per photo, at Anthropic list prices checked Nov 26, 2026.

**Privacy.** Photos are sent to Anthropic's API to be labeled. The app stores each user's email, a password hash, the labels the user confirmed, the tagger's original answer, and one small JPEG per piece (600 px, with the phone's location data removed). The original upload is not kept.

## Open items

- The targets are proposed and not yet confirmed by the team.
- Add Anthropic's data-retention terms from https://platform.claude.com/docs/en/manage-claude/api-and-data-retention.
- Confirm with the app owner how the confirm step orders tags.
