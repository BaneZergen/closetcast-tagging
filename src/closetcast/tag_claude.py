"""Tag one photo with a Claude vision model.

Every answer is checked: valid JSON, every field filled, allowed values only.
If a check fails, valid is False and the app should ask the user to tag by hand.
"""
from __future__ import annotations

import os
import time

from . import prompt as prompt_mod
from .images import to_base64_jpeg
from .schema import normalize, parse_json_answer, validate

# Model IDs from https://platform.claude.com/docs/en/models/overview (checked Nov 12, 2026).
SMALL_MODEL = "claude-haiku-5-5"
LARGE_MODEL = "claude-sonnet-5-5"

# USD per million tokens (input, output). Confirmed Nov 26, 2026 at
# https://platform.claude.com/docs/en/about-claude/pricing. Haiku's rates are for prompts
# up to 100,000 tokens, and a tagging request is under 5,000.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    if model not in PRICES:
        return None
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def make_client():
    import anthropic

    # Uses ANTHROPIC_API_KEY if it is set, otherwise the `ant auth login` profile.
    return anthropic.Anthropic()


def tag_photo(path, model: str | None = None, client=None, max_tokens: int = 2000) -> dict:
    """Return {"labels", "valid", "errors", "seconds", "input_tokens", "output_tokens", ...}."""
    model = model or os.environ.get("CLOSETCAST_CLAUDE_MODEL", SMALL_MODEL)
    client = client or make_client()
    image_b64 = to_base64_jpeg(path)

    start = time.perf_counter()
    response = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=prompt_mod.SYSTEM,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64},
                    },
                    {"type": "text", "text": prompt_mod.TAGGING_PROMPT},
                ],
            }
        ],
    )
    seconds = time.perf_counter() - start

    # Keep text blocks only (a response can also carry thinking blocks).
    text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
    try:
        labels = normalize(parse_json_answer(text))
        errors = validate(labels)
    except ValueError as exc:
        labels, errors = {}, [str(exc)]

    input_tokens = response.usage.input_tokens
    output_tokens = response.usage.output_tokens
    return {
        "labels": labels,
        "valid": not errors,
        "errors": errors,
        "seconds": round(seconds, 2),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd(model, input_tokens, output_tokens),
        "model": model,
        "prompt_version": prompt_mod.PROMPT_VERSION,
    }
