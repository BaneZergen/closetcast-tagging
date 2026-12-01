"""Tag a whole wardrobe and return one flat record per photo.

This is the handoff from tagging to the rest of the app. The confirm step and the packing
step read these records. The format is described in docs/tagging_handoff.md.

    python -m closetcast.wardrobe photos/*.jpg --out wardrobe.json
"""
from __future__ import annotations

import argparse
import json
import sys

LABEL_FIELDS = ["category", "description", "warmth", "waterproof", "formality", "confidence", "evidence"]

# packing.py reads five broad categories. Our groups in schema.py map onto them.
PACKING_CATEGORY = {
    "outerwear": "outerwear", "tops": "top", "bottoms": "bottom",
    "shoes": "shoes", "accessories": "other", "other": "other",
}
# packing.py treats a dress as "other" (not packed), so we send the same.
PACKING_OVERRIDES = {"dress": "other"}


def packing_category(category: str) -> str:
    """Our fine category ("rain jacket") -> the broad one packing.py reads ("outerwear")."""
    from .schema import group_of

    return PACKING_OVERRIDES.get(category) or PACKING_CATEGORY[group_of(category)]


def needs_review(item: dict) -> bool:
    """True when the confirm step should show this item first."""
    # "other" means the tagger could not place the item, so packing would leave it out.
    return ((not item["valid"]) or item["category"] == "other"
            or item["waterproof"] == "unsure" or item["confidence"] == "low")


def to_item(item_id: int, photo, result: dict) -> dict:
    """Flatten one tagger result into the record the app uses."""
    valid = bool(result.get("valid"))
    # A failed check hands over no labels, so packing cannot act on a half-checked answer.
    labels = (result.get("labels") or {}) if valid else {}
    item = {"item_id": item_id, "photo": str(photo)}
    for field in LABEL_FIELDS:
        item[field] = labels.get(field, "")
        if field == "category":
            # Prefilled from the tagger. The user can change it on the confirm screen.
            item["packing_category"] = packing_category(item["category"]) if item["category"] else ""
    item["valid"] = valid
    item["errors"] = list(result.get("errors") or [])
    item["needs_review"] = needs_review(item)
    return item


def to_closet(items) -> list[dict]:
    """Turn confirmed wardrobe records into the closet list build_packing_list(closet, weather) takes."""
    closet = []
    for item in items:
        fine = item.get("category") or ""
        closet.append({
            # An item with no labels keeps an empty category, so packing lists it in skipped_items.
            "category": item.get("packing_category") or (packing_category(fine) if fine else ""),
            "type": fine,
            "description": item.get("description") or fine or f"item {item.get('item_id', '?')}",
            # packing.py has no "n/a". Those items are accessories, which it does not pack.
            "warmth": "light" if item.get("warmth") == "n/a" else item.get("warmth", ""),
            "waterproof": item.get("waterproof", ""),
        })
    return closet


def tag_wardrobe(photos, tag_fn=None) -> list[dict]:
    """Tag every photo. A photo that fails comes back with valid=False, never an exception."""
    if tag_fn is None:
        from . import tag_claude

        client = tag_claude.make_client()  # one client for the whole wardrobe
        tag_fn = lambda path: tag_claude.tag_photo(path, client=client)

    items = []
    for item_id, photo in enumerate(photos, start=1):
        try:
            result = tag_fn(photo)
        except Exception as exc:  # one bad photo should not lose the rest
            result = {"valid": False, "errors": [f"{type(exc).__name__}: {exc}"]}
        items.append(to_item(item_id, photo, result))
    return items


def main(argv=None) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("photos", nargs="+", help="one photo per clothing item")
    parser.add_argument("--out", help="write the JSON here instead of printing it")
    args = parser.parse_args(argv)

    items = tag_wardrobe(args.photos)
    text = json.dumps(items, indent=2)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text + "\n")
    else:
        print(text)
    flagged = sum(item["needs_review"] for item in items)
    print(f"Tagged {len(items)} items. {flagged} need review first.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
