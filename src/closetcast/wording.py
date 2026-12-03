"""Every sentence the trip screens show: day cards, the summary, home cards, reasons and alerts.

Each function is pure: values in, text out. No database, no network, no clock.

Which days are rainy or cold is never decided here. `rain_days` and `cold_days` are the two lists
of dates that packing.weather_needs(weather) returns, and `weather` is the stored {"source", "days"}.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

import packing

MILD_HIGH_F = 60  # ours, for display only: a dry day this warm reads "Mild", a cooler one "Cool"

# How each of packing.py's reasons starts.
# start of the reason, class, the text on the row ({days} becomes "Thu and Fri", {on_days} "on Thu and Fri"),
# the "Why it's packed" sentence (None means her reason itself, plus a full stop)
REASONS = (
    ("Rain expected", "rain", "Rain {on_days}", None),
    ("Rain is common", "rain", "Rain is common {on_days}", None),
    ("Waterproof shoes", "rain", "For the rainy days", None),
    ("Nights below", "cold", "Cold nights {days}", None),
    ("Cold nights are common", "cold", "Cold nights are common", None),
    ("Light layer", "mild", "For cooler evenings", None),
    # Ours, not packing.py's: tripplan.comfort_extra writes it for someone who runs cold.
    ("Extra layer", "comfort", "Because you run cold", "An extra layer, because you told us you run cold."),
    ("One per day", "basic", "", "One top for each day of the trip."),
    ("Bottoms for the trip", "basic", "", "Bottoms to rewear across the trip."),
    ("Everyday shoes", "basic", "", "Comfortable shoes for every day."),
)
DAY_LABEL = re.compile(r"[A-Z][a-z]{2} [A-Z][a-z]{2} \d{1,2}")  # "Thu Dec 10", as packing.day_label writes it


# ---- small helpers ----

def and_join(parts) -> str:
    """ "A", "A and B", "A, B and C"."""
    parts = list(parts)
    if len(parts) < 2:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def as_date(day) -> date:
    return day if isinstance(day, date) else date.fromisoformat(str(day))


def cold_f() -> int:
    """The 40 in "below 40°F". packing.py takes it from weather.py and writes its reasons with it."""
    return packing.COLD_NIGHT_F


def number(value):
    """A weather value, or None when it is missing (None or NaN), so the JSON carries null."""
    return None if packing.is_missing(value) else value


def is_typical(weather: dict) -> bool:
    return weather["source"] == "typical"


def labels(days) -> list[str]:
    return [packing.day_label(day) for day in days]


def weekdays(dates, long: bool = False) -> str:
    """ "Fri", "Thu and Fri", "Tue to Thu" for three or more days in a row, otherwise "Tue, Thu and Sat"."""
    dates = [as_date(day) for day in dates]
    if not dates:
        return ""
    names = [f"{day:%A}" if long else f"{day:%a}" for day in dates]
    if (dates[-1] - dates[0]).days >= 7:
        names = labels(dates)  # weekday names repeat after a week, so say "Wed Dec 9" instead
    if is_run(dates):
        return f"{names[0]} to {names[-1]}"
    return and_join(names)


def is_run(dates) -> bool:
    """Three or more days in a row, which read "Tue to Thu"."""
    dates = [as_date(day) for day in dates]
    return len(dates) >= 3 and all(b - a == timedelta(days=1) for a, b in zip(dates, dates[1:]))


def on_days(dates, long: bool = False, run: str = "") -> str:
    """ "on Thu and Fri", but a run reads "Tue to Thu" (or "from Tuesday to Thursday" with run="from ")."""
    if not dates:
        return ""
    return (run if is_run(dates) else "on ") + weekdays(dates, long)


def reason_dates(reason: str, trip_dates) -> list:
    """The trip days a stored reason names, read from its own text ("Thu Dec 10").

    Not taken from the current weather, so a ticked row keeps its wording after the forecast changes.
    """
    by_label = {packing.day_label(day): day for day in trip_dates}
    return [by_label[label] for label in DAY_LABEL.findall(reason) if label in by_label]


# ---- the weather: day cards, summary, home card ----

def is_mild(weather: dict) -> bool:
    """True when every day's high is known and at or above MILD_HIGH_F."""
    highs = [number(day.get("high_f")) for day in weather["days"]]
    return bool(highs) and all(high is not None and high >= MILD_HIGH_F for high in highs)


def day_status(day: dict, typical: bool, rain_days, cold_days) -> tuple[str, str]:
    """(status, kind) for one day card. Rain wins over cold."""
    if day["date"] in rain_days:
        return ("Rain common" if typical else "Rain"), "rain"
    if day["date"] in cold_days:
        return "Cold night", "cold"
    high = number(day.get("high_f"))
    if high is not None and high >= MILD_HIGH_F:
        return "Mild, dry", "mild"
    return "Cool, dry", "cool"  # a missing high lands here too


def day_cards(weather: dict, rain_days, cold_days) -> list[dict]:
    typical = is_typical(weather)
    cards = []
    for day in weather["days"]:
        status, kind = day_status(day, typical, rain_days, cold_days)
        rain_note = None
        if typical and day["date"] in rain_days and day.get("years_checked"):
            rain_note = f"Rain in {day['rainy_years']} of the last {day['years_checked']} years"
        cards.append({
            "date": day["date"], "label": packing.day_label(day["date"]), "status": status, "kind": kind,
            "high_f": number(day.get("high_f")), "low_f": number(day.get("low_f")),
            # A typical day's rain amount is an average over past years, so only a forecast shows inches.
            "rain_in": None if typical else number(day.get("rain_in")),
            "rain_note": rain_note,
        })
    return cards


def lowest_low(weather: dict):
    """The coldest night of the trip, or None when no low is known."""
    lows = [number(day.get("low_f")) for day in weather["days"]]
    return min((low for low in lows if low is not None), default=None)


def summary(weather: dict, rain_days, cold_days) -> str:
    """The sentence under the city name, such as "Rain on Thursday and Friday."."""
    typical = is_typical(weather)
    n_days = len(weather["days"])
    every_day = n_days > 1 and len(rain_days) == n_days  # a one-day trip names its day instead
    every_night = n_days > 1 and len(cold_days) == n_days
    rain_when = "every day" if every_day else on_days(rain_days, long=True, run="from ")
    if rain_days and cold_days:
        if typical:
            return f"Usually cold nights, rain common {rain_when}."
        return f"Rain {rain_when}, and nights below {cold_f()}°F."
    if rain_days:
        return f"Rain is common {rain_when}." if typical else f"Rain {rain_when}."
    if cold_days:
        if typical:
            return "Usually cold nights."
        if every_night:
            return f"Below {cold_f()}°F every night, and dry."
        return f"Cold nights {on_days(cold_days, long=True, run='from ')}, and dry."
    dry = "mild and dry" if is_mild(weather) else "cool and dry"
    return f"Usually {dry}." if typical else f"{dry.capitalize()} all trip."


def kind(weather: dict | None, rain_days, cold_days) -> str:
    """The home card's colour: rain, cold, mild, or unknown before the weather has loaded."""
    if weather is None:
        return "unknown"
    return "rain" if rain_days else "cold" if cold_days else "mild"


def card_line(weather: dict | None, rain_days, cold_days) -> str:
    """The short line on a home card, such as "Rain on Thursday". Only the first rain day is named."""
    if weather is None:
        return "Weather not loaded yet"
    if rain_days:
        first = rain_days[:1]
        if is_typical(weather):
            rain = "rain likely " + weekdays(first, long=True)
        else:
            rain = "rain on " + weekdays(first, long=True)
        return "Cold nights, " + rain if cold_days else rain[:1].upper() + rain[1:]
    if cold_days:
        return "Cold nights"
    return "Mild and dry" if is_mild(weather) else "Cool and dry"


def headline(city: str, days_away: int, kind: str) -> str:
    """The line under the greeting on the home page."""
    if days_away < 0:
        return f"Your {city} trip is under way."
    when = {0: "is today", 1: "is tomorrow"}.get(days_away, f"is {days_away} days away")
    tail = {"rain": ", and it might rain.", "cold": ", and the nights look cold.",
            "mild": ", and it looks dry."}.get(kind, ".")  # unknown weather gets no clause
    return f"{city} {when}{tail}"


# ---- reasons ----

def parts_of(reason: str) -> list[str]:
    """packing.py joins two reasons on one piece with "; "."""
    return [part for part in reason.split("; ") if part]


def rule_for(part: str):
    """The REASONS row for one reason, or None when packing.py wrote something we do not know."""
    return next((rule for rule in REASONS if part.startswith(rule[0])), None)


def classify(reason: str) -> list[str]:
    """One class per reason on the piece: rain, cold, mild, basic or none."""
    rules = [rule_for(part) for part in parts_of(reason)]
    return [rule[1] if rule else "none" for rule in rules]


def short_reason(reason: str, trip_dates) -> str:
    """The text on a list row, such as "Rain on Thu and Fri". Empty for basics and added pieces."""
    shorts = []
    for part in parts_of(reason):
        rule = rule_for(part)
        if rule and rule[2]:
            dates = reason_dates(part, trip_dates)
            # With no day to name (it cannot happen while a trip's dates never change) nothing is added.
            shorts.append(rule[2].format(days=weekdays(dates), on_days=on_days(dates)).strip())
    return "; ".join(shorts)


def why(reason: str) -> str:
    """The sentence under "Why it's packed"."""
    if not reason:
        return "You added this piece yourself."  # only a piece the user added has no reason
    sentences = []
    for part in parts_of(reason):
        rule = rule_for(part)
        sentences.append("Picked for this trip." if rule is None else rule[3] or part + ".")
    return " ".join(dict.fromkeys(sentences))  # dict.fromkeys drops a repeated sentence, keeping the order


# ---- alerts and warnings ----

def alert_message(type: str, weather: dict, rain_days, cold_days) -> str:
    """Our wording for packing.py's "rain" and "cold" alerts, to match the mock-ups."""
    typical = is_typical(weather)
    if type == "rain":
        days = labels(rain_days)
        start = (f"Rain is common on these dates ({', '.join(days)})" if typical
                 else f"Rain expected {and_join(days)}")
        return start + ", but there's no waterproof jacket in your closet."
    days = labels(cold_days)
    start = (f"Cold nights are common on these dates ({', '.join(days)})" if typical
             else f"Nights below {cold_f()}°F on {and_join(days)}")
    return start + ", but there's no heavy coat in your closet."


def check_label_message(message: str, token: str, name: str) -> str:
    """packing.py's own "check its label" message, with our piece token swapped for the piece's name."""
    return message.replace(token, name or "jacket")


def remove_warning(reason: str, trip_dates, rain_days=(), typical: bool = False) -> str | None:
    """What to ask before a piece packed for rain or cold is removed. None for any other piece.

    The days come from the reason's own text. The shoes reason names no days, so that one uses
    the trip's `rain_days` and `typical`.
    """
    if reason.startswith("Waterproof shoes") and rain_days:
        days = and_join(labels(rain_days))
        fact = f"Rain is common on {days}." if typical else f"Rain is expected {days}."
        return fact + " Without them, your shoes may get wet."
    facts, without = [], []
    for part in parts_of(reason):
        days = and_join(labels(reason_dates(part, trip_dates)))
        if not days:
            continue
        if part.startswith("Rain expected"):
            facts.append(f"Rain is expected {days}.")
            without.append("a waterproof jacket")
        elif part.startswith("Rain is common"):
            facts.append(f"Rain is common on {days}.")
            without.append("a waterproof jacket")
        elif part.startswith("Nights below"):
            facts.append(f"Nights will be below {cold_f()}°F on {days}.")
            without.append("a heavy coat")
        elif part.startswith("Cold nights are common"):
            facts.append(f"Cold nights are common on {days}.")
            without.append("a heavy coat")
    if not facts:
        return None
    # One coat can be there for both rain and cold, so both are named.
    return " ".join(facts) + f" Without it, you won't have {' or '.join(without)} on this trip."


# ---- the forecast-change banner (I19) ----

# kind -> (what the banner says is gone, the note added to the summary)
CHANGE_WORDS = {
    "rain_gone": ("no rain expected now", "Rain is no longer expected."),
    "cold_gone": (f"no nights below {packing.COLD_NIGHT_F}°F now", "Cold nights are no longer expected."),
    "both": ("no rain or cold nights expected now", "Rain and cold nights are no longer expected."),
}


def change_kind(kinds) -> str:
    """ "rain_gone", "cold_gone" or "both", from the weather the waiting rows were packed for."""
    kinds = set(kinds)
    if kinds == {"rain"}:
        return "rain_gone"
    return "cold_gone" if kinds == {"cold"} else "both"


def forecast_change(kinds, names) -> dict:
    """The I19 banner: {"kind", "message"}. `kinds` holds "rain" and/or "cold", `names` the pieces."""
    kind = change_kind(kinds)
    return {"kind": kind,
            "message": f"New forecast: {CHANGE_WORDS[kind][0]}, so you may not need your {and_join(names)}."}


def summary_with_change(text: str, kind: str) -> str:
    """The summary while the banner waits: "Cool and dry. Rain is no longer expected." (mock-up I19)."""
    return text.replace(" all trip.", ".") + " " + CHANGE_WORDS[kind][1]


def basics_message(groups_in_closet) -> str | None:
    """Names the basics the closet has nothing packable for. None when it has all three."""
    missing = [name for group, name in (("top", "tops"), ("bottom", "bottoms"), ("shoes", "shoes"))
               if group not in groups_in_closet]
    if not missing:
        return None
    return f"Add {and_join(missing)} to get a full packing list."
