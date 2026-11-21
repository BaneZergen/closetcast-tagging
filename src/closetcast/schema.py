"""Label schema shared by every tagger, the answer key, and the evaluation.

Change a value here and it changes everywhere. Keep the answer-key sheet in sync.
"""
from __future__ import annotations

import json

CATEGORIES = [
    "rain jacket", "softshell", "windbreaker", "puffer", "wool coat", "fleece", "blazer",
    "t-shirt", "shirt", "sweater", "hoodie", "dress",
    "jeans", "chinos", "dress trousers", "sweatpants", "tights", "shorts", "skirt",
    "sneakers", "leather shoes", "dress shoes", "boots", "rain boots", "sandals", "slippers",
    "beanie", "hat", "gloves", "scarf", "sunglasses", "belt",
    "other",
]

WARMTH = ["light", "medium", "heavy", "n/a"]
WATERPROOF = ["yes", "no", "unsure"]
FORMALITY = ["casual", "business", "formal"]
CONFIDENCE = ["low", "medium", "high"]

ALLOWED = {
    "category": CATEGORIES,
    "warmth": WARMTH,
    "waterproof": WATERPROOF,
    "formality": FORMALITY,
    "confidence": CONFIDENCE,
}
FREE_TEXT = ["description", "evidence"]
REQUIRED = list(ALLOWED) + FREE_TEXT

# Fields graded against the answer key.
GRADED = ["category", "warmth", "waterproof", "formality"]

# Category -> group, used for the subgroup (bias) breakdown.
GROUPS = {
    "outerwear": ["rain jacket", "softshell", "windbreaker", "puffer", "wool coat", "fleece", "blazer"],
    "tops": ["t-shirt", "shirt", "sweater", "hoodie", "dress"],
    "bottoms": ["jeans", "chinos", "dress trousers", "sweatpants", "tights", "shorts", "skirt"],
    "shoes": ["sneakers", "leather shoes", "dress shoes", "boots", "rain boots", "sandals", "slippers"],
    "accessories": ["beanie", "hat", "gloves", "scarf", "sunglasses", "belt"],
}
CATEGORY_TO_GROUP = {c: g for g, cats in GROUPS.items() for c in cats}

# Warmth does not apply to these, so they are tagged "n/a".
WARMTH_NA = {"sunglasses", "belt"}


def group_of(category: str) -> str:
    return CATEGORY_TO_GROUP.get(str(category).strip().lower(), "other")


def parse_json_answer(text: str) -> dict:
    """Pull the first JSON object out of a model answer. Raises ValueError if none."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in answer")
    try:
        obj = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError("answer is not a JSON object")
    return obj


def normalize(labels: dict) -> dict:
    """Lowercase and strip the fixed-value fields."""
    out = dict(labels)
    for field in ALLOWED:
        if isinstance(out.get(field), str):
            out[field] = out[field].strip().lower()
    return out


def validate(labels: dict) -> list[str]:
    """Return a list of problems. Empty list means the labels pass every check."""
    errors = []
    for field in REQUIRED:
        value = labels.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            errors.append(f"{field}: missing")
    for field, allowed in ALLOWED.items():
        value = labels.get(field)
        if value is not None and value not in allowed:
            errors.append(f"{field}: '{value}' is not an allowed value")
    return errors
