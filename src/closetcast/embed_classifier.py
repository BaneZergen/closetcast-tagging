"""A small trained classifier on FashionSigLIP embeddings.

Logistic regression per field, fit on DEV photos only.
- Predicting TEST: fit on all dev photos, predict test.
- Predicting DEV: cross-validated, so no photo is scored by a model that saw it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import KFold, cross_val_predict

FIELDS = ["warmth", "waterproof", "formality"]


def load_cache(cache_path) -> dict:
    cache_path = Path(cache_path)
    if not cache_path.exists():
        return {}
    data = np.load(cache_path, allow_pickle=False)
    return {name: data[name] for name in data.files}


def get_embeddings(filenames, photos_dir, embed_fn, cache_path="results/embeddings.npz") -> np.ndarray:
    """Embed each photo once and cache the vectors on disk."""
    cache = load_cache(cache_path)
    changed = False
    for name in filenames:
        if name not in cache:
            cache[name] = np.asarray(embed_fn(Path(photos_dir) / name), dtype=np.float32)
            changed = True
    if changed:
        Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
        np.savez(cache_path, **cache)
    return np.stack([cache[name] for name in filenames])


def _model() -> LogisticRegression:
    return LogisticRegression(max_iter=2000, class_weight="balanced", C=1.0)


def predict_fields(key: pd.DataFrame, X: np.ndarray, target_set: str, seed: int = 517) -> pd.DataFrame:
    """key and X are row-aligned and cover dev (and test when target_set is 'test')."""
    dev_mask = (key["set"] == "dev").to_numpy()
    out = pd.DataFrame({"filename": key.loc[key["set"] == target_set, "filename"].to_numpy()})
    for field in FIELDS:
        y_dev = key.loc[dev_mask, field].to_numpy()
        if len(set(y_dev)) < 2:
            out[field] = y_dev[0]
            continue
        if target_set == "dev":
            cv = KFold(n_splits=min(5, len(y_dev)), shuffle=True, random_state=seed)
            out[field] = cross_val_predict(_model(), X[dev_mask], y_dev, cv=cv)
        else:
            target_mask = (key["set"] == target_set).to_numpy()
            out[field] = _model().fit(X[dev_mask], y_dev).predict(X[target_mask])
    return out
