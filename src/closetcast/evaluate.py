"""Score tagging predictions against the answer key.

    python -m closetcast.evaluate --set dev \
        --pred claude-small=results/claude_small_dev.csv \
        --pred siglip=results/siglip_zeroshot_dev.csv \
        --holdout-owner liuling

Reports the three headline numbers for every system next to a majority-class
baseline, as counts ("11 of 13") with a bootstrap 95% interval, for all photos
and for each subgroup. Accuracy is never the headline.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .answer_key import check_answer_key, load_answer_key
from .schema import GRADED

# (field, positive label, metric, target). Proposed targets, confirm as a team.
HEADLINE = [
    ("warmth", "heavy", "recall", 0.85),
    ("waterproof", "yes", "recall", 0.85),
    ("waterproof", "yes", "precision", 0.90),
]


def counts(y_true, y_pred, positive: str) -> tuple[int, int, int]:
    t = np.asarray(y_true) == positive
    p = np.asarray(y_pred) == positive
    return int((t & p).sum()), int((~t & p).sum()), int((t & ~p).sum())


def score(y_true, y_pred, positive: str, metric: str) -> tuple[float, int, int]:
    """Return (value, numerator, denominator). Value is nan when the denominator is 0."""
    tp, fp, fn = counts(y_true, y_pred, positive)
    denom = tp + fn if metric == "recall" else tp + fp
    return (tp / denom if denom else float("nan")), tp, denom


def bootstrap_ci(y_true, y_pred, positive: str, metric: str, n_boot: int = 2000, seed: int = 517):
    """Percentile 95% interval from resampling photos with replacement."""
    t = np.asarray(y_true) == positive
    p = np.asarray(y_pred) == positive
    n = len(t)
    if n == 0:
        return float("nan"), float("nan")
    idx = np.random.default_rng(seed).integers(0, n, size=(n_boot, n))
    tb, pb = t[idx], p[idx]
    tp = (tb & pb).sum(axis=1)
    denom = tb.sum(axis=1) if metric == "recall" else pb.sum(axis=1)
    values = tp[denom > 0] / denom[denom > 0]
    if len(values) == 0:
        return float("nan"), float("nan")
    return float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))


def majority_predictions(key: pd.DataFrame, rows: pd.DataFrame) -> pd.DataFrame:
    """Blind-guess baseline: always answer the most common dev label."""
    source = key[key["set"] == "dev"]
    if source.empty:
        source = key
    out = pd.DataFrame({"filename": rows["filename"].to_numpy()})
    for field in GRADED:
        out[field] = source[field].mode().iloc[0]
    return out


def slices(rows: pd.DataFrame, holdout_owner: str | None) -> dict[str, pd.Series]:
    """Named boolean masks: all photos, the unseen person, and each clothing subgroup."""
    out = {"all": pd.Series(True, index=rows.index)}
    if holdout_owner:
        out[f"owner={holdout_owner} (unseen person)"] = rows["owner"] == holdout_owner.lower()
    for value in sorted(rows["clothing_type"].unique()):
        out[f"type={value}"] = rows["clothing_type"] == value
    for value in sorted(rows["group"].unique()):
        out[f"group={value}"] = rows["group"] == value
    return out


def evaluate_system(name: str, rows: pd.DataFrame, preds: pd.DataFrame, holdout_owner=None, n_boot=2000) -> pd.DataFrame:
    """rows is the answer key for one set. preds needs filename plus the graded fields."""
    merged = rows.merge(preds, on="filename", how="left", suffixes=("", "_pred"))
    for field in GRADED:
        col = f"{field}_pred"
        # A photo with no usable prediction counts as a miss, never as a skip.
        merged[col] = merged[col].fillna("").astype(str).str.strip().str.lower().replace("", "invalid")
    records = []
    for slice_name, mask in slices(merged, holdout_owner).items():
        part = merged[mask.to_numpy()]
        for field, positive, metric, target in HEADLINE:
            value, num, denom = score(part[field], part[f"{field}_pred"], positive, metric)
            low, high = bootstrap_ci(part[field], part[f"{field}_pred"], positive, metric, n_boot)
            records.append({
                "system": name, "slice": slice_name, "n_photos": len(part),
                "metric": f"{field}={positive} {metric}",
                "count": f"{num} of {denom}",
                "value": round(value, 3) if denom else None,
                "ci_low": round(low, 3) if denom else None,
                "ci_high": round(high, 3) if denom else None,
                "target": target,
                "meets_target": bool(value >= target) if denom else None,
            })
    return pd.DataFrame(records)


def extras(name: str, rows: pd.DataFrame, preds: pd.DataFrame) -> dict:
    """Secondary numbers: exact-match rate per field, unsure rate, and failed checks."""
    merged = rows.merge(preds, on="filename", how="left", suffixes=("", "_pred"))
    out = {"system": name, "n_photos": len(merged)}
    for field in GRADED:
        pred = merged[f"{field}_pred"].fillna("").astype(str).str.strip().str.lower()
        out[f"{field}_match"] = f"{int((pred == merged[field]).sum())} of {len(merged)}"
    wp = merged["waterproof_pred"].fillna("").astype(str).str.lower()
    out["waterproof_unsure"] = int((wp == "unsure").sum())
    if "valid" in merged.columns:
        valid = merged["valid"].astype(str).str.lower().isin({"true", "1"})
        out["failed_checks"] = int((~valid).sum())
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--answer-key", default="data/answer_key.csv")
    parser.add_argument("--set", dest="target_set", choices=["dev", "test"], default="dev")
    parser.add_argument("--pred", action="append", default=[], metavar="NAME=CSV",
                        help="a system name and its predictions file. Repeat for each system.")
    parser.add_argument("--holdout-owner", help="owner whose photos are reported on their own")
    parser.add_argument("--n-boot", type=int, default=2000)
    parser.add_argument("--out", help="defaults to results/report_<set>.csv")
    args = parser.parse_args(argv)

    key = load_answer_key(args.answer_key)
    problems = check_answer_key(key, require_set=True)
    if problems:
        print("Fix the answer key first:\n- " + "\n- ".join(problems[:20]))
        return 1
    rows = key[key["set"] == args.target_set].reset_index(drop=True)
    if rows.empty:
        print(f"No photos are marked '{args.target_set}' in the answer key.")
        return 1

    systems = {"baseline: most common label": majority_predictions(key, rows)}
    for item in args.pred:
        if "=" not in item:
            print(f"--pred needs NAME=CSV, got '{item}'")
            return 1
        name, path = item.split("=", 1)
        systems[name] = pd.read_csv(path, dtype=str, keep_default_na=False)

    report = pd.concat(
        [evaluate_system(n, rows, p, args.holdout_owner, args.n_boot) for n, p in systems.items()],
        ignore_index=True,
    )
    out_path = Path(args.out or f"results/report_{args.target_set}.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(out_path, index=False)

    pd.set_option("display.width", 200)
    print(f"\nHeadline metrics, {args.target_set} set, all {len(rows)} photos\n")
    print(report[report["slice"] == "all"].drop(columns=["slice", "n_photos"]).to_string(index=False))
    print("\nSecondary numbers (exact matches, not the headline)\n")
    print(pd.DataFrame([extras(n, rows, p) for n, p in systems.items()]).to_string(index=False))
    print(f"\nFull report with every subgroup: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
