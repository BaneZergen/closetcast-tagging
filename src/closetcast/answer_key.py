"""Read and check the answer-key CSV (exported from the team Google Sheet)."""
from __future__ import annotations

import pandas as pd

from .schema import ALLOWED, GRADED, group_of

COLUMNS = ["filename", "owner", "set", "category", "warmth", "waterproof", "formality", "clothing_type"]
SETS = {"dev", "test", ""}
CLOTHING_TYPES = {"menswear", "womenswear", "unisex"}


def load_answer_key(path) -> pd.DataFrame:
    """Load the key, lowercase the label columns, and add the derived 'group' column."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"answer key is missing columns: {missing}")
    for col in COLUMNS:
        df[col] = df[col].str.strip()
    for col in ["owner", "set", "clothing_type"] + GRADED:
        df[col] = df[col].str.lower()
    df["group"] = df["category"].map(group_of)
    return df


def check_answer_key(df: pd.DataFrame, require_set: bool = False) -> list[str]:
    """Return a list of problems with the key. Empty list means it is clean."""
    problems = []
    dupes = df["filename"][df["filename"].duplicated()].tolist()
    if dupes:
        problems.append(f"duplicate filenames: {dupes[:5]}")
    for field in GRADED:
        # The key holds ground truth, so "unsure" is not allowed for waterproof.
        allowed = [v for v in ALLOWED[field] if not (field == "waterproof" and v == "unsure")]
        bad = df.loc[~df[field].isin(allowed), ["filename", field]]
        for _, row in bad.iterrows():
            problems.append(f"{row['filename']}: {field}='{row[field]}' is not allowed")
    bad_type = df.loc[~df["clothing_type"].isin(CLOTHING_TYPES), "filename"].tolist()
    if bad_type:
        problems.append(f"clothing_type must be one of {sorted(CLOTHING_TYPES)}: {bad_type[:5]}")
    bad_set = df.loc[~df["set"].isin(SETS), "filename"].tolist()
    if bad_set:
        problems.append(f"set must be dev or test: {bad_set[:5]}")
    if require_set and (df["set"] == "").any():
        problems.append("some rows have no dev/test assignment yet. Run closetcast.split first.")
    return problems
