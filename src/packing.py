"""ClosetCast packing rules: build_packing_list(closet, weather)."""
from datetime import date
from weather import COLD_NIGHT_F, RAIN_DAY_IN

FORECAST_RAIN_CUTOFF = 0.05  # packing decision for forecast trips; chosen on dev trips (Nov 29)
TYPICAL_YEARS_NEEDED = 2     # typical trips: rain/cold in at least 2 of the past 5 years

VALID_LABELS = {"category": {"outerwear", "top", "bottom", "shoes", "other"},
                "warmth": {"light", "medium", "heavy"},
                "waterproof": {"yes", "no", "unsure"}}


# Other words the tagging might use, mapped to ours (extend if Zane's output differs)
LABEL_ALIASES = {
    "category": {"tops": "top", "bottoms": "bottom", "pants": "bottom", "jacket": "outerwear",
                 "coat": "outerwear", "outer": "outerwear", "shoe": "shoes", "footwear": "shoes",
                 "accessories": "other", "accessory": "other", "dress": "other",
                 # item types (e.g. "rain jacket") -> category
                 "blazer": "outerwear", "fleece": "outerwear", "puffer": "outerwear",
                 "rain jacket": "outerwear", "raincoat": "outerwear", "softshell": "outerwear",
                 "windbreaker": "outerwear", "parka": "outerwear", "vest": "outerwear",
                 "trench coat": "outerwear", "overcoat": "outerwear",
                 "sweater": "top", "hoodie": "top", "cardigan": "top", "shirt": "top", "t-shirt": "top",
                 "jeans": "bottom", "trousers": "bottom", "chinos": "bottom", "skirt": "bottom", "shorts": "bottom",
                 "boots": "shoes", "rain boots": "shoes", "sneakers": "shoes", "loafers": "shoes",
                 # rest of the tagger's 33 categories (Zane's to_closet() also maps these)
                 "wool coat": "outerwear", "dress trousers": "bottom", "sweatpants": "bottom", "tights": "bottom",
                 "leather shoes": "shoes", "dress shoes": "shoes", "sandals": "shoes", "slippers": "shoes",
                 "beanie": "other", "hat": "other", "gloves": "other", "scarf": "other",
                 "sunglasses": "other", "belt": "other"},
    "warmth": {"low": "light", "mid": "medium", "high": "heavy", "warm": "heavy", "insulated": "heavy",
               "n/a": "light"},
    "waterproof": {"true": "yes", "false": "no", "water-resistant": "no", "water resistant": "no",
                   "maybe": "unsure", "unknown": "unsure"},
}


def day_label(d):
    d = date.fromisoformat(str(d))
    return f"{d:%a %b} {d.day}"                                # e.g. "Tue Dec 1"


def is_missing(x):
    return x is None or x != x                                 # None or NaN


def clean_closet(closet):
    """Tidy labels ("Yes " -> "yes") and set aside items whose labels can't be used."""
    items, skipped = [], []
    for n, item in enumerate(closet):
        it = dict(item)
        if not it.get("category") and it.get("type"):            # tagger may give a type, not a category
            it["category"] = it["type"]
        if not it.get("type") and isinstance(it.get("category"), str):
            it["type"] = it["category"]                          # keep the fine word, e.g. "shorts"
        for k in VALID_LABELS:
            if isinstance(it.get(k), bool):                    # True/False -> "yes"/"no"
                it[k] = "yes" if it[k] else "no"
            if isinstance(it.get(k), str):
                v = it[k].strip().lower()
                it[k] = LABEL_ALIASES.get(k, {}).get(v, v)
        if all(it.get(k) in vals for k, vals in VALID_LABELS.items()):
            it["id"] = n
            it["description"] = it.get("description") or item.get("type") or it["category"]
            items.append(it)
        else:
            skipped.append(item.get("description") or item.get("type") or f"item {n + 1}")
    return items, skipped


def weather_needs(weather, rain_cutoff=FORECAST_RAIN_CUTOFF):
    """Which trip days call for rain gear or a warm layer. Missing values count as 'needed' (safer)."""
    days = weather["days"]
    if weather["source"] == "typical":
        rain = [d["date"] for d in days if d["rainy_years"] >= TYPICAL_YEARS_NEEDED]
        cold = [d["date"] for d in days if d["cold_years"] >= TYPICAL_YEARS_NEEDED]
    else:
        rain = [d["date"] for d in days if is_missing(d["rain_in"]) or d["rain_in"] >= rain_cutoff]
        cold = [d["date"] for d in days if is_missing(d["low_f"]) or d["low_f"] < COLD_NIGHT_F]
    return rain, cold


def build_packing_list(closet, weather, rain_cutoff=FORECAST_RAIN_CUTOFF):
    """closet: list of labeled items. weather: output of get_trip_weather (or a past-trip forecast)."""
    rain_days, cold_days = weather_needs(weather, rain_cutoff)
    typical = weather["source"] == "typical"
    n_days = len(weather["days"])
    items, skipped = clean_closet(closet)
    outer = [i for i in items if i["category"] == "outerwear"]
    packed, alerts = [], []

    def add(item, reason):
        for p in packed:
            if p["id"] == item["id"]:                          # already packed: add the extra reason
                p["reason"] += f"; {reason}"
                return
        packed.append({"id": item["id"], "item": item["description"],
                       "category": item["category"], "reason": reason})

    when = lambda ds: ", ".join(day_label(d) for d in ds)

    # 1. Rain gear (if it's also cold, prefer one coat that is both waterproof and heavy)
    boots = None
    if rain_days:
        reason = (f"Rain is common on these dates ({when(rain_days)})" if typical
                  else f"Rain expected {when(rain_days)}")
        coat = (next((i for i in outer if i["waterproof"] == "yes" and i["warmth"] == "heavy"), None)
                if cold_days else None) or next((i for i in outer if i["waterproof"] == "yes"), None)
        maybe = next((i for i in outer if i["waterproof"] == "unsure"), None)
        if coat:
            add(coat, reason)
        elif maybe:
            add(maybe, reason)
            alerts.append({"type": "check_label",
                           "message": f"{reason}. Your {maybe['description']} may not be waterproof; check its label."})
        else:
            alerts.append({"type": "rain", "message": f"{reason}, but no waterproof jacket in your closet."})
        boots = next((i for i in items if i["category"] == "shoes" and i["waterproof"] == "yes"), None)
        if boots:
            add(boots, "Waterproof shoes for rainy days")

    # 2. Warm layer (reuse the rain coat if it's already heavy)
    if cold_days:
        reason = (f"Cold nights are common on these dates ({when(cold_days)})" if typical
                  else f"Nights below {COLD_NIGHT_F}°F on {when(cold_days)}")
        packed_ids = [p["id"] for p in packed]
        warm = (next((i for i in outer if i["warmth"] == "heavy" and i["id"] in packed_ids), None)
                or next((i for i in outer if i["warmth"] == "heavy"), None))
        if warm:
            add(warm, reason)
        else:
            alerts.append({"type": "cold", "message": f"{reason}, but no heavy coat in your closet."})

    # 3. Mild trip: still bring a light outer layer if there is one
    if not rain_days and not cold_days:
        layer = (next((i for i in outer if i["warmth"] == "medium"), None)
                 or next((i for i in outer if i["warmth"] == "light"), None))
        if layer:
            add(layer, "Light layer for cooler evenings")

    # 4. Basics: a top per day, up to two bottoms, everyday shoes
    want = ["medium", "heavy", "light"] if cold_days else ["light", "medium", "heavy"]
    tops = sorted([i for i in items if i["category"] == "top"], key=lambda i: want.index(i["warmth"]))
    for t in tops[:n_days]:
        add(t, "One per day")
    # Warm-weather basics go last on cold or rainy trips (uses the tagger's type, e.g. "shorts")
    kind = lambda i: str(i.get("type") or "").strip().lower()
    avoid = ({"shorts", "skirt", "sandals"} if cold_days else set()) | ({"sandals"} if rain_days else set())
    bottoms = sorted([i for i in items if i["category"] == "bottom"], key=lambda i: kind(i) in avoid)
    for b in bottoms[:min(2, n_days)]:
        add(b, "Bottoms for the trip")
    shoes = sorted([i for i in items if i["category"] == "shoes" and i is not boots and kind(i) != "slippers"],
                   key=lambda i: kind(i) in avoid)                       # slippers are never everyday shoes
    everyday = next((i for i in shoes if i["waterproof"] != "yes"), None) or next(iter(shoes), None)
    if everyday:
        add(everyday, "Everyday shoes")

    return {"needs_rain_gear": bool(rain_days), "needs_warm_layer": bool(cold_days),
            "packing_list": [{k: v for k, v in p.items() if k != "id"} for p in packed],
            "alerts": alerts, "skipped_items": skipped}
