"""ClosetCast weather: get_trip_weather(city, start, end). Weather data by Open-Meteo."""
import requests
from datetime import date, datetime, timedelta
from statistics import mean
from zoneinfo import ZoneInfo
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

DAILY_FIELDS = "temperature_2m_max,temperature_2m_min,precipitation_sum"
UNITS = {"temperature_unit": "fahrenheit", "precipitation_unit": "inch"}

FORECAST_DAYS = 16      # Open-Meteo's max forecast range
TYPICAL_YEARS = 5       # past years to average for far-off trips
RAIN_DAY_IN = 0.1       # a rainy day = 0.1 in or more
COLD_NIGHT_F = 40       # a cold night = low below 40°F

# Retry slow or failed requests automatically
session = requests.Session()
session.mount("https://", HTTPAdapter(max_retries=Retry(
    total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])))


class WeatherUnavailable(Exception):
    """Open-Meteo couldn't be reached; the website should show 'try again'."""


def fetch(url, params):
    try:
        r = session.get(url, params=params, timeout=15)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        raise WeatherUnavailable("Couldn't get weather right now. Please try again.") from e


def to_date(d):
    return d if isinstance(d, date) else datetime.strptime(d, "%Y-%m-%d").date()



def geocode(city):
    data = fetch(GEO_URL, {"name": city, "count": 1, "language": "en", "format": "json"})
    results = data.get("results")
    if not results:
        raise ValueError(f"City not found: {city}")
    top = results[0]
    # e.g. "Portland, Oregon, US" so the website shows which city it found
    label = ", ".join(p for p in [top.get("name"), top.get("admin1"), top.get("country_code")] if p)
    return {"city": label, "latitude": top["latitude"], "longitude": top["longitude"],
            "timezone": top.get("timezone", "UTC")}   # used so "today" is the city's local date



# Live forecast: used for trips that end within 16 days of today (today = day 1)
def get_forecast(lat, lon, start, end):
    params = {"latitude": lat, "longitude": lon, "daily": DAILY_FIELDS,
              "timezone": "auto", "forecast_days": FORECAST_DAYS, **UNITS}
    daily = fetch(FORECAST_URL, params)["daily"]

    # Keep only the trip dates
    rows = []
    for d, hi, lo, rain in zip(daily["time"], daily["temperature_2m_max"],
                               daily["temperature_2m_min"], daily["precipitation_sum"]):
        if start <= to_date(d) <= end:
            rows.append({
                "date": d,
                "high_f": round(hi) if hi is not None else None,
                "low_f": round(lo) if lo is not None else None,
                "rain_in": round(rain, 2) if rain is not None else None,
            })
    return rows



def same_day_years_ago(d, years):
    try:
        return d.replace(year=d.year - years)
    except ValueError:                       # Feb 29 -> Feb 28
        return d.replace(year=d.year - years, day=28)


# Typical weather: used for trips that end 16 or more days after today
def get_typical(lat, lon, start, end, today, years=TYPICAL_YEARS):
    n_days = (end - start).days + 1
    highs = [[] for _ in range(n_days)]
    lows = [[] for _ in range(n_days)]
    rains = [[] for _ in range(n_days)]

    # Skip years that haven't happened yet or are too recent for the archive (~5-day lag)
    first = 1
    while same_day_years_ago(end, first) > today - timedelta(days=7):
        first += 1

    # Collect the same trip dates from each past year
    for y in range(first, first + years):
        past_start = same_day_years_ago(start, y)
        past_end = past_start + timedelta(days=n_days - 1)
        params = {"latitude": lat, "longitude": lon, "daily": DAILY_FIELDS,
                  "start_date": past_start.isoformat(), "end_date": past_end.isoformat(),
                  "timezone": "auto", **UNITS}
        daily = fetch(ARCHIVE_URL, params)["daily"]
        for i in range(min(n_days, len(daily["time"]))):
            if daily["temperature_2m_max"][i] is not None:
                highs[i].append(daily["temperature_2m_max"][i])
            if daily["temperature_2m_min"][i] is not None:
                lows[i].append(daily["temperature_2m_min"][i])
            if daily["precipitation_sum"][i] is not None:
                rains[i].append(daily["precipitation_sum"][i])

    # Averages for display; counts of rainy / cold years for the packing decision
    rows = []
    for i in range(n_days):
        rows.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "high_f": round(mean(highs[i])) if highs[i] else None,
            "low_f": round(mean(lows[i])) if lows[i] else None,
            "rain_in": round(mean(rains[i]), 2) if rains[i] else None,
            "rainy_years": sum(1 for x in rains[i] if x >= RAIN_DAY_IN),
            "cold_years": sum(1 for x in lows[i] if x < COLD_NIGHT_F),
            "years_checked": len(rains[i]),
        })
    return rows



def get_trip_weather(city, start, end):
    start, end = to_date(start), to_date(end)
    if end < start:
        raise ValueError("End date is before start date")

    # "Today" means today in the trip's city, not Colab's UTC clock
    place = geocode(city)
    today = datetime.now(ZoneInfo(place["timezone"])).date()
    if start < today:
        raise ValueError("Trip dates are in the past")

    last_forecast_day = today + timedelta(days=FORECAST_DAYS - 1)
    n_days = (end - start).days + 1
    days = None

    # Use the forecast only if it covers every trip day with no missing values
    if end <= last_forecast_day:
        days = get_forecast(place["latitude"], place["longitude"], start, end)
        source = "forecast"
        if len(days) < n_days or any(d["rain_in"] is None or d["low_f"] is None for d in days):
            days = None

    # Otherwise use typical weather for the whole trip
    if days is None:
        days = get_typical(place["latitude"], place["longitude"], start, end, today)
        source = "typical"

    return {"city": place["city"], "latitude": place["latitude"],
            "longitude": place["longitude"], "source": source, "days": days}
