"""The tagging prompt for the vision LLM.

Tune this on DEV photos only. Once it is locked, record the date in README.md
and do not change it before the final test run.
"""
from .schema import CATEGORIES, CONFIDENCE, FORMALITY, WARMTH, WATERPROOF

# v0.1 added "sweatpants", v0.2 "tights", v0.3 "slippers", v0.4 "dress shoes".
# v0.5 (tuned on dev, Nov 21): warmth and waterproof definitions rewritten to match the
# team's labeling rules, and "unsure" narrowed to jackets that could go either way.
# v0.6 (dev, Nov 21): missing seam tape is no longer a reason for "unsure" on a smooth
# hooded shell, any knit winter beanie is heavy, and slippers are never heavy.
PROMPT_VERSION = "v0.6"

SYSTEM = (
    "You are a wardrobe analyst. You label one clothing item per photo for a packing app. "
    "Use only what is visible in the photo. Do not guess from the brand alone. "
    "When the photo does not show enough to decide, lower the confidence."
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
- warmth "light": for warm days only (t-shirt, tank top, thin blouse, shorts, summer dress, sandals).
- warmth "medium": the everyday default for cool days. Long pants, closed shoes and sneakers,
  sweaters, hoodies, plain fleece, vests, and any jacket or shell without thick insulation.
- warmth "heavy": the warm layer you would rely on below 40F. Puffer jacket, wool or wool-blend
  coat of any length, jacket lined with sherpa or thick fleece, thick sherpa or teddy fleece,
  insulated parka, insulated boots, knit winter beanie. Vests and slippers are never heavy.
- warmth "n/a": warmth does not apply (sunglasses, belt).
- waterproof "yes": a shell made to keep rain out. A hooded shell jacket or anorak in smooth
  technical fabric (coated nylon, ripstop, hardshell), shell rain pants, rubber boots. Taped
  seams, a storm flap or a waterproof label confirm it, but you do not need to see them.
  A smooth hooded shell is "yes" even when none of those are visible.
- waterproof "no": everything else. Cotton, wool, knit, fleece, denim, suede, mesh, puffers,
  bombers, track jackets and jackets with no hood, track pants and cargo pants, and ordinary
  sneakers, shoes and trousers. Most items are "no". Do not answer "unsure" for these.
- waterproof "unsure": only for a hooded jacket in matte woven fabric that could be either a
  rain shell or a casual jacket.
- formality "casual": everyday or outdoor wear. "business": office wear. "formal": suits and events.

Examples:
{{"category": "rain jacket", "description": "yellow hooded rain shell", "warmth": "medium", "waterproof": "yes", "formality": "casual", "confidence": "high", "evidence": "Glossy coated fabric, storm flap over the zipper, and taped seams at the hood."}}
{{"category": "windbreaker", "description": "red hooded packable wind shell", "warmth": "medium", "waterproof": "yes", "formality": "casual", "confidence": "medium", "evidence": "Thin smooth ripstop nylon with a hood, full zip, and elastic cuffs."}}
{{"category": "softshell", "description": "grey hooded casual jacket", "warmth": "medium", "waterproof": "unsure", "formality": "casual", "confidence": "low", "evidence": "Hooded jacket in matte woven fabric; it could be a rain shell or a cotton jacket."}}
{{"category": "wool coat", "description": "charcoal wool overcoat", "warmth": "heavy", "waterproof": "no", "formality": "business", "confidence": "high", "evidence": "Thick felted wool, notch lapels, and a full lining."}}
{{"category": "sneakers", "description": "white mesh running shoes", "warmth": "medium", "waterproof": "no", "formality": "casual", "confidence": "high", "evidence": "Open mesh upper and foam running sole."}}
"""
