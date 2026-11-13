"""Compare two teammates' labels before locking the answer key.

    python -m closetcast.agreement data/labels_a.csv data/labels_b.csv

Both files need a filename column plus category, warmth, waterproof, formality.
Prints percent agreement and Cohen's kappa per field and writes the rows that
disagree to results/disagreements.csv so the two labelers can settle them.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
from sklearn.metrics import cohen_kappa_score

from .schema import GRADED


def compare(a: pd.DataFrame, b: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    merged = a.merge(b, on="filename", suffixes=("_a", "_b"))
    rows, disagreements = [], []
    for field in GRADED:
        left = merged[f"{field}_a"].str.strip().str.lower()
        right = merged[f"{field}_b"].str.strip().str.lower()
        agree = left == right
        kappa = cohen_kappa_score(left, right) if left.nunique() > 1 or right.nunique() > 1 else 1.0
        rows.append({
            "field": field,
            "agree": f"{int(agree.sum())} of {len(merged)}",
            "percent": round(100 * agree.mean(), 1),
            "kappa": round(float(kappa), 2),
        })
        for _, r in merged[~agree].iterrows():
            disagreements.append({
                "filename": r["filename"], "field": field,
                "labeler_a": r[f"{field}_a"], "labeler_b": r[f"{field}_b"],
            })
    return pd.DataFrame(rows), pd.DataFrame(disagreements, columns=["filename", "field", "labeler_a", "labeler_b"])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels_a")
    parser.add_argument("labels_b")
    parser.add_argument("--out", default="results/disagreements.csv")
    args = parser.parse_args(argv)

    a = pd.read_csv(args.labels_a, dtype=str, keep_default_na=False)
    b = pd.read_csv(args.labels_b, dtype=str, keep_default_na=False)
    only_a = set(a["filename"]) - set(b["filename"])
    only_b = set(b["filename"]) - set(a["filename"])
    if only_a or only_b:
        print(f"Not labeled by both: {len(only_a)} only in A, {len(only_b)} only in B")
    summary, disagreements = compare(a, b)
    print(summary.to_string(index=False))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    disagreements.to_csv(args.out, index=False)
    print(f"{len(disagreements)} disagreements written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
