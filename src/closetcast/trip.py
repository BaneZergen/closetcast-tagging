"""Join the three pieces: confirmed wardrobe records plus a city and dates -> weather and packing list.

weather.py and packing.py are Vy's files and are used unchanged. Thresholds live there.
"""
from __future__ import annotations

from .wardrobe import to_closet


def plan_trip(items, city: str, start, end) -> dict:
    """items: wardrobe records the user has confirmed. Dates are "YYYY-MM-DD" strings or dates.

    Raises ValueError for a bad city or dates, and weather.WeatherUnavailable when the forecast
    service cannot be reached.
    """
    from packing import build_packing_list
    from weather import get_trip_weather

    weather = get_trip_weather(city, start, end)
    return {"weather": weather, "packing": build_packing_list(to_closet(items), weather)}
