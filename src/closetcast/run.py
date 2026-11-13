"""Run a tagger over the dev or test photos and save its predictions.

    python -m closetcast.run --backend claude --set dev
    python -m closetcast.run --backend claude --model claude-sonnet-5-5 --set dev
    python -m closetcast.run --backend siglip --set dev
    python -m closetcast.run --backend embed  --set dev
    python -m closetcast.run --backend claude --photo data/photos/zane/IMG_0001.jpg

The test set is locked. --set test needs --final and will not overwrite a finished run.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from .answer_key import check_answer_key, load_answer_key

LABEL_COLUMNS = ["category", "description", "warmth", "waterproof", "formality", "confidence", "evidence"]
META_COLUMNS = ["valid", "errors", "seconds", "input_tokens", "output_tokens", "cost_usd", "model", "prompt_version"]


def to_row(filename: str, result: dict) -> dict:
    row = {"filename": filename}
    labels = result.get("labels") or {}
    for col in LABEL_COLUMNS:
        row[col] = labels.get(col, "")
    for col in META_COLUMNS:
        value = result.get(col, "")
        row[col] = "; ".join(value) if isinstance(value, list) else value
    return row


def failed_row(filename: str, model: str, error: str) -> dict:
    row = {"filename": filename, **{c: "" for c in LABEL_COLUMNS}, **{c: "" for c in META_COLUMNS}}
    row.update(valid=False, errors=error, model=model)
    return row


def build_tagger(backend: str, model: str | None):
    """Return (tag_fn, model_name)."""
    if backend == "claude":
        from . import tag_claude

        client = tag_claude.make_client()
        name = model or tag_claude.SMALL_MODEL
        return (lambda path: tag_claude.tag_photo(path, model=name, client=client)), name
    if backend == "siglip":
        from .tag_siglip import SiglipTagger

        tagger = SiglipTagger()
        return tagger.tag_photo, "marqo-fashionSigLIP"
    raise ValueError(f"unknown backend '{backend}'")


def run_embed(key: pd.DataFrame, photos_dir: str, target_set: str, cache_path: str) -> pd.DataFrame:
    from .embed_classifier import get_embeddings, predict_fields
    from .tag_siglip import SiglipTagger

    needed = key[key["set"].isin({"dev", target_set})].reset_index(drop=True)
    tagger = SiglipTagger()
    X = get_embeddings(needed["filename"].tolist(), photos_dir, tagger.embed, cache_path)
    preds = predict_fields(needed, X, target_set)
    for col in LABEL_COLUMNS:
        if col not in preds.columns:
            preds[col] = ""
    preds["valid"] = True
    preds["model"] = "siglip-embeddings+logreg"
    preds["prompt_version"] = "trained-on-dev"
    return preds


def main(argv=None) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--backend", required=True, choices=["claude", "siglip", "embed"])
    parser.add_argument("--model", help="override the model ID for the claude backend")
    parser.add_argument("--set", dest="target_set", choices=["dev", "test"], default="dev")
    parser.add_argument("--answer-key", default="data/answer_key.csv")
    parser.add_argument("--photos", default="data/photos")
    parser.add_argument("--out", help="defaults to results/<backend>_<model>_<set>.csv")
    parser.add_argument("--limit", type=int, help="only tag the first N photos (dev only)")
    parser.add_argument("--photo", help="tag one photo and print the result. No answer key needed.")
    parser.add_argument("--final", action="store_true", help="required for --set test")
    parser.add_argument("--embed-cache", default="results/embeddings.npz")
    args = parser.parse_args(argv)

    if args.photo:
        if args.backend == "embed":
            print("--photo works with the claude and siglip backends.")
            return 1
        tag_fn, _ = build_tagger(args.backend, args.model)
        print(json.dumps(tag_fn(args.photo), indent=2))
        return 0

    if args.target_set == "test" and not args.final:
        print("The test set is locked. Lock the prompt first, then re-run with --final.")
        return 1
    if args.target_set == "test" and args.limit:
        print("--limit is for dev only. The test set is run once, in full.")
        return 1

    key = load_answer_key(args.answer_key)
    problems = check_answer_key(key, require_set=True)
    if problems:
        print("Fix the answer key first:\n- " + "\n- ".join(problems[:20]))
        return 1

    rows = key[key["set"] == args.target_set]
    if args.limit:
        rows = rows.head(args.limit)
    missing = [f for f in rows["filename"] if not (Path(args.photos) / f).exists()]
    if missing:
        print(f"{len(missing)} photos in the answer key are not under {args.photos}, e.g. {missing[:3]}")
        return 1

    model_tag = (args.model or {"claude": "small", "siglip": "zeroshot", "embed": "logreg"}[args.backend]).replace("/", "-")
    out_path = Path(args.out or f"results/{args.backend}_{model_tag}_{args.target_set}.csv")
    if args.target_set == "test" and out_path.exists():
        print(f"{out_path} already exists. The test set is run once per system. Not overwriting.")
        return 1
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.backend == "embed":
        preds = run_embed(key, args.photos, args.target_set, args.embed_cache)
    else:
        tag_fn, model_name = build_tagger(args.backend, args.model)
        results = []
        for i, filename in enumerate(rows["filename"], start=1):
            try:
                results.append(to_row(filename, tag_fn(Path(args.photos) / filename)))
            except Exception as exc:  # keep going so one bad photo does not waste the run
                results.append(failed_row(filename, model_name, f"{type(exc).__name__}: {exc}"))
            print(f"[{i}/{len(rows)}] {filename}", flush=True)
        preds = pd.DataFrame(results)

    preds = preds[["filename"] + LABEL_COLUMNS + [c for c in META_COLUMNS if c in preds.columns]]
    preds.to_csv(out_path, index=False)
    print(f"Wrote {len(preds)} predictions to {out_path}")
    if "seconds" in preds and pd.to_numeric(preds["seconds"], errors="coerce").notna().any():
        secs = pd.to_numeric(preds["seconds"], errors="coerce")
        cost = pd.to_numeric(preds.get("cost_usd"), errors="coerce")
        print(f"Mean time per photo: {secs.mean():.2f}s")
        if cost.notna().any():
            print(f"Mean cost per photo: ${cost.mean():.5f}  (20-item wardrobe: ${20 * cost.mean():.4f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
