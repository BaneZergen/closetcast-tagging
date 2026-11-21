"""Assign every photo to dev or test, once.

The holdout owner's photos all go to test. Everyone else's are shuffled:
--dev-n go to dev and the rest to test.

    python -m closetcast.split --answer-key data/answer_key.csv --holdout-owner liuling
"""
from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

from .answer_key import check_answer_key, load_answer_key


def assign_sets(df: pd.DataFrame, holdout_owner: str, dev_n: int = 50, seed: int = 517, stratify: bool = False) -> pd.DataFrame:
    out = df.copy()
    holdout_owner = holdout_owner.strip().lower()
    if holdout_owner not in set(out["owner"]):
        raise ValueError(f"holdout owner '{holdout_owner}' is not in the owner column")
    pool = out.index[out["owner"] != holdout_owner].to_numpy()
    if dev_n >= len(pool):
        raise ValueError(f"dev_n={dev_n} but only {len(pool)} photos are outside the holdout")
    rng = np.random.default_rng(seed)
    if stratify:
        # Waterproof and heavy items are rare, so a plain shuffle can leave dev with almost none.
        # Draw each group (waterproof or not, heavy or not) in proportion to its size.
        group = (out.loc[pool, "waterproof"] == "yes").astype(int) * 2 + (out.loc[pool, "warmth"] == "heavy").astype(int)
        sizes = group.value_counts().sort_index()
        quota = (sizes * dev_n / len(pool)).round().astype(int)
        quota[sizes.idxmax()] += dev_n - quota.sum()  # the largest group absorbs the rounding
        dev_idx = np.concatenate([rng.choice(group.index[group == g].to_numpy(), size=n, replace=False) for g, n in quota.items()])
    else:
        dev_idx = rng.choice(pool, size=dev_n, replace=False)
    out["set"] = "test"
    out.loc[dev_idx, "set"] = "dev"
    return out


def summarize(df: pd.DataFrame) -> str:
    lines = []
    for name in ["dev", "test"]:
        part = df[df["set"] == name]
        lines.append(
            f"{name}: {len(part)} photos, "
            f"{(part['waterproof'] == 'yes').sum()} waterproof, "
            f"{(part['warmth'] == 'heavy').sum()} heavy"
        )
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--answer-key", default="data/answer_key.csv")
    parser.add_argument("--holdout-owner", required=True, help="owner whose photos all go to test")
    parser.add_argument("--dev-n", type=int, default=50)
    parser.add_argument("--seed", type=int, default=517)
    parser.add_argument("--min-rare", type=int, default=5, help="minimum waterproof and heavy items per set")
    parser.add_argument("--force", action="store_true", help="overwrite an existing split")
    parser.add_argument("--stratify", action="store_true",
                        help="keep waterproof and heavy items in proportion in dev and test")
    args = parser.parse_args(argv)

    df = load_answer_key(args.answer_key)
    problems = check_answer_key(df)
    if problems:
        print("Fix the answer key first:\n- " + "\n- ".join(problems))
        return 1
    if (df["set"] != "").any() and not args.force:
        print("This answer key already has a split. The split is meant to be made once.")
        print("Re-run with --force only if the team agrees to redo it.")
        return 1

    out = assign_sets(df, args.holdout_owner, args.dev_n, args.seed, args.stratify)
    print(summarize(out))
    for name in ["dev", "test"]:
        part = out[out["set"] == name]
        if (part["waterproof"] == "yes").sum() < args.min_rare or (part["warmth"] == "heavy").sum() < args.min_rare:
            print(f"WARNING: {name} has fewer than {args.min_rare} waterproof or heavy items. "
                  "Add more photos or try another --seed before anyone looks at results.")
    out.drop(columns=["group"]).to_csv(args.answer_key, index=False)
    print(f"Wrote the split to {args.answer_key} (seed {args.seed}). Copy the set column back to the sheet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
