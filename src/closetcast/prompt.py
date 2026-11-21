"""The tagging prompt for the vision LLM.

Tune this on DEV photos only. Once it is locked, record the date in README.md
and do not change it before the final test run.
"""
from .schema import CATEGORIES, CONFIDENCE, FORMALITY, WARMTH, WATERPROOF

PROMPT_VERSION = "v0.4-draft"  # v0.1 added "sweatpants", v0.2 "tights", v0.3 "slippers", v0.4 "dress shoes"

SYSTEM = (
    "You are a wardrobe analyst. You label one clothing item per photo for a packing app. "
    "Use only what is visible in the photo. If you are unsure, say unsure. Never guess."
)

TAGGING_PROMPT = f"""Label the single clothing item in this photo.

Return JSON only, with exactly these keys:
- "category": one of {CATEGORIES}
- "description": a short phrase, for example "navy hooded rain shell"
- "warmth": one of {WARMTH}
- "waterproof": one of {WATERPROOF}
- "formality": one of {FORMALITY}
- "confidence": one of {CONFIDENCE}
- "evidence": one sentence naming the visible details you used

Definitions:
- warmth "light": thin, for warm days (t-shirt, shorts, thin shell with no lining).
- warmth "medium": a layer for cool days (sweater, hoodie, fleece, jeans, lined jacket).
- warmth "heavy": built for cold below 40F (puffer, wool coat, insulated parka, insulated boots).
- warmth "n/a": warmth does not apply (sunglasses, belt).
- waterproof "yes": made to keep rain out (taped seams, coated shell fabric, storm flap, rubber).
- waterproof "no": clearly not waterproof (cotton, wool, knit, fleece, mesh, suede).
- waterproof "unsure": it could be either from the photo. A softshell or windbreaker with no
  visible taped seams or waterproof label is "unsure" or "no", never "yes".
- formality "casual": everyday or outdoor wear. "business": office wear. "formal": suits and events.

Examples:
{{"category": "rain jacket", "description": "yellow hooded rain shell", "warmth": "light", "waterproof": "yes", "formality": "casual", "confidence": "high", "evidence": "Glossy coated fabric, storm flap over the zipper, and taped seams at the hood."}}
{{"category": "softshell", "description": "black stretch softshell jacket", "warmth": "medium", "waterproof": "unsure", "formality": "casual", "confidence": "medium", "evidence": "Matte stretch-woven fabric with no visible seam tape or waterproof label."}}
{{"category": "wool coat", "description": "charcoal wool overcoat", "warmth": "heavy", "waterproof": "no", "formality": "business", "confidence": "high", "evidence": "Thick felted wool, notch lapels, and a full lining."}}
{{"category": "sneakers", "description": "white mesh running shoes", "warmth": "light", "waterproof": "no", "formality": "casual", "confidence": "high", "evidence": "Open mesh upper and foam running sole."}}
"""
