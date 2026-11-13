"""Open-source baseline: Marqo-FashionSigLIP, run locally.

Two uses:
1. Zero-shot tagging. Each photo is scored against text prompts for every label.
2. Embeddings. embed() returns a vector per photo for the small trained classifier
   in embed_classifier.py.

Photos never leave the machine. First run downloads about 800 MB of weights.
Model card: https://huggingface.co/Marqo/marqo-fashionSigLIP
"""
from __future__ import annotations

import time

from .images import load_image
from .schema import CATEGORIES, WARMTH_NA, validate

MODEL_ID = "hf-hub:Marqo/marqo-fashionSigLIP"

# Starting prompts. Tune these on DEV photos only, like the LLM prompt.
FIELD_PROMPTS = {
    "warmth": {
        "light": "a thin lightweight clothing item for hot summer weather",
        "medium": "a mid-weight clothing layer for cool mild weather",
        "heavy": "a thick heavy insulated clothing item for freezing winter weather",
    },
    "waterproof": {
        "yes": "a waterproof item with coated rain shell fabric or rubber",
        "no": "a non-waterproof item made of cotton, wool, knit, fleece, or mesh",
    },
    "formality": {
        "casual": "casual everyday clothing",
        "business": "business clothing for the office",
        "formal": "formal clothing for a wedding or black tie event",
    },
}

# Below this probability the waterproof call becomes "unsure".
WATERPROOF_UNSURE_BELOW = 0.65


class SiglipTagger:
    def __init__(self, model_id: str = MODEL_ID, device: str | None = None):
        import open_clip
        import torch

        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(model_id)
        self.model = self.model.to(self.device).eval()
        tokenizer = open_clip.get_tokenizer(model_id)

        self.text = {}  # field -> (labels, text feature matrix)
        prompts = {"category": {c: f"a photo of a {c}" for c in CATEGORIES if c != "other"}}
        prompts.update(FIELD_PROMPTS)
        with torch.no_grad():
            for field, mapping in prompts.items():
                tokens = tokenizer(list(mapping.values())).to(self.device)
                feats = self.model.encode_text(tokens, normalize=True)
                self.text[field] = (list(mapping.keys()), feats)

    def embed(self, path):
        """Return a normalized image embedding as a 1-D numpy array."""
        image = self.preprocess(load_image(path)).unsqueeze(0).to(self.device)
        with self.torch.no_grad():
            feats = self.model.encode_image(image, normalize=True)
        return feats[0].cpu().numpy()

    def _classify(self, image_feats, field):
        labels, text_feats = self.text[field]
        probs = (100.0 * image_feats @ text_feats.T).softmax(dim=-1)[0]
        best = int(probs.argmax())
        return labels[best], float(probs[best])

    def tag_photo(self, path) -> dict:
        start = time.perf_counter()
        image = self.preprocess(load_image(path)).unsqueeze(0).to(self.device)
        with self.torch.no_grad():
            feats = self.model.encode_image(image, normalize=True)

        category, p_cat = self._classify(feats, "category")
        warmth, p_warm = self._classify(feats, "warmth")
        waterproof, p_wp = self._classify(feats, "waterproof")
        formality, _ = self._classify(feats, "formality")

        if category in WARMTH_NA:
            warmth = "n/a"
        if p_wp < WATERPROOF_UNSURE_BELOW:
            waterproof = "unsure"

        weakest = min(p_cat, p_warm, p_wp)
        confidence = "high" if weakest >= 0.8 else "medium" if weakest >= 0.55 else "low"
        labels = {
            "category": category,
            "description": category,
            "warmth": warmth,
            "waterproof": waterproof,
            "formality": formality,
            "confidence": confidence,
            "evidence": f"zero-shot scores: category {p_cat:.2f}, warmth {p_warm:.2f}, waterproof {p_wp:.2f}",
        }
        errors = validate(labels)
        return {
            "labels": labels,
            "valid": not errors,
            "errors": errors,
            "seconds": round(time.perf_counter() - start, 2),
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "model": "marqo-fashionSigLIP",
            "prompt_version": "zero-shot",
        }
