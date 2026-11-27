"""Build a labeling pack: a folder a teammate opens by double-clicking label.html.

    python -m closetcast.label_pack                       # every photo
    python -m closetcast.label_pack --skip-owners liuling # leave one person out
    python -m closetcast.label_pack --files results/recheck_dev.csv --out label_pack_recheck

The pack holds small JPEG copies of the photos (HEIC included) and one HTML page
with buttons and keyboard shortcuts for every label. No install is needed to use
it. The labeler downloads a CSV at the end. The same page has a "Settle two
files" mode that compares two labelers and writes data/answer_key.csv.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

from .answer_key import CLOTHING_TYPES
from .images import PHOTO_EXTENSIONS, load_image
from .label_page import PAGE
from .schema import FORMALITY, GROUPS, WARMTH, WARMTH_NA, WATERPROOF


def find_photos(photos_dir: Path) -> tuple[list[Path], list[str]]:
    """Return (photos, problems). Photos must sit at <owner>/<file>."""
    photos, problems = [], []
    for path in sorted(photos_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in PHOTO_EXTENSIONS:
            continue
        rel = path.relative_to(photos_dir)
        if len(rel.parts) != 2:
            problems.append(f"{rel} is not directly inside an owner folder")
        elif rel.parts[0] != rel.parts[0].strip() or " " in rel.parts[0]:
            problems.append(f"owner folder '{rel.parts[0]}' has a space in its name")
        else:
            photos.append(rel)
    return photos, problems


def build_pack(photos_dir, out_dir, skip_owners=(), only_owners=(), size: int = 1000, files=None) -> int:
    photos_dir, out_dir = Path(photos_dir), Path(out_dir)
    photos, problems = find_photos(photos_dir)
    if problems:
        raise ValueError("Fix the photo folders first:\n- " + "\n- ".join(sorted(set(problems))[:10]))
    skip = {o.lower() for o in skip_owners}
    only = {o.lower() for o in only_owners}
    photos = [p for p in photos if p.parts[0].lower() not in skip and (not only or p.parts[0].lower() in only)]
    if files is not None:
        # Keep the list's order, so a shuffled recheck list stays shuffled.
        by_name = {p.as_posix(): p for p in photos}
        missing = [f for f in files if f not in by_name]
        if missing:
            raise ValueError(f"{len(missing)} listed photos are not under {photos_dir}, e.g. {missing[:3]}")
        photos = [by_name[f] for f in files]
    if not photos:
        raise ValueError(f"No photos found under {photos_dir}")

    thumbs = out_dir / "thumbs"
    if thumbs.exists():
        shutil.rmtree(thumbs)
    thumbs.mkdir(parents=True)

    manifest = []
    for i, rel in enumerate(photos):
        img = load_image(photos_dir / rel)
        img.thumbnail((size, size))
        name = f"{i:04d}.jpg"
        img.save(thumbs / name, format="JPEG", quality=82)
        manifest.append({"f": rel.as_posix(), "t": f"thumbs/{name}", "owner": rel.parts[0].lower()})

    data = {
        # The id ties saved browser progress to this exact set of photos.
        "pack_id": hashlib.sha1("\n".join(m["f"] for m in manifest).encode()).hexdigest()[:10],
        "photos": manifest,
        "groups": [[group, cats] for group, cats in GROUPS.items()] + [["other", ["other"]]],
        "warmth": WARMTH,
        "waterproof": [v for v in WATERPROOF if v != "unsure"],  # the answer key never uses unsure
        "formality": FORMALITY,
        "clothing_types": sorted(CLOTHING_TYPES),
        "warmth_na": sorted(WARMTH_NA),
    }
    # "</" is escaped so a filename can never close the script tag.
    page = PAGE.replace("__DATA__", json.dumps(data).replace("</", "<\\/"))
    (out_dir / "label.html").write_text(page, encoding="utf-8")
    return len(manifest)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--photos", default="data/photos")
    parser.add_argument("--out", default="label_pack")
    parser.add_argument("--skip-owners", default="", help="comma-separated owners to leave out")
    parser.add_argument("--only-owners", default="", help="comma-separated owners to include")
    parser.add_argument("--files", help="CSV with a filename column. Only those photos go in the pack.")
    parser.add_argument("--size", type=int, default=1000, help="longest side of each copy, in pixels")
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args(argv)

    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
    files = None
    if args.files:
        import pandas as pd

        files = pd.read_csv(args.files, dtype=str, keep_default_na=False)["filename"].str.strip().tolist()
    try:
        n = build_pack(args.photos, args.out, split(args.skip_owners), split(args.only_owners), args.size, files)
    except ValueError as exc:
        print(exc)
        return 1
    print(f"Wrote {n} photos to {args.out}/. Open {args.out}/label.html to label.")
    if not args.no_zip:
        archive = shutil.make_archive(str(Path(args.out)), "zip", root_dir=Path(args.out).parent, base_dir=Path(args.out).name)
        print(f"Zipped to {archive}. Send that file to each labeler.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
