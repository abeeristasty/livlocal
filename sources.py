"""Gather the four Livingston calendars into one plain fact sheet per day.

No model here: this is lookup work. The planner gets these facts and does the
judgment (how they interact, what to prep, how to staff).

Every source fails soft: if one is down the day still gets built, and the
gap is recorded in `meta["missing"]` so the page and the model can say so.
"""

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
DATA = ROOT / "data"
CACHE = Path(os.environ["STATE_DIR"]) / "cache" if os.environ.get("STATE_DIR") else ROOT / "cache"
TZ = ZoneInfo("America/New_York")

LIVINGSTON_LAT, LIVINGSTON_LON, LIVINGSTON_ZIP = 40.7959, -74.3149, "07039"
WEATHER_MAX_DAYS = 16  # Open-Meteo forecast limit

# Heuristic weekday shape for a café when there is no sales history.
# 1.0 = an average day. Replaced by the owner's numbers once sales_history has 7+ days.
HEURISTIC_WEEKDAY_INDEX = {
    "Mon": 0.85, "Tue": 0.9, "Wed": 0.95, "Thu": 1.0, "Fri": 1.15, "Sat": 1.2, "Sun": 0.95,
}

# WMO weather codes used by Open-Meteo, grouped into plain words.
WMO = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "heavy freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "rain showers", 81: "heavy rain showers", 82: "violent rain showers",
    85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}


def today() -> date:
    return datetime.now(TZ).date()


def _load(name: str) -> dict:
    return json.loads((DATA / name).read_text())


def _fetch_json(url: str, cache_name: str, max_age_s: int) -> dict:
    """GET a JSON URL with a small file cache, so a demo works if the network blips."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / cache_name
    if path.exists() and time.time() - path.stat().st_mtime < max_age_s:
        return json.loads(path.read_text())
    last_error: Exception | None = None
    for attempt in range(3):  # free APIs blip ("service is overloaded"); retry briefly
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "demand-calendar/0.1"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            path.write_text(json.dumps(data))
            return data
        except Exception as e:
            last_error = e
            time.sleep(1.5 * (attempt + 1))
    if path.exists():  # stale beats nothing
        return json.loads(path.read_text())
    raise last_error


# ---------- weather ----------

def weather_by_day(start: date, days: int) -> dict[str, dict]:
    params = {
        "latitude": LIVINGSTON_LAT,
        "longitude": LIVINGSTON_LON,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
                 "precipitation_probability_max,snowfall_sum",
        "temperature_unit": "fahrenheit",
        "precipitation_unit": "inch",
        "timezone": "America/New_York",
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=min(days, WEATHER_MAX_DAYS) - 1)).isoformat(),
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
    data = _fetch_json(url, f"weather-{start}-{days}.json", max_age_s=3 * 3600)["daily"]

    out = {}
    for i, d in enumerate(data["time"]):
        code = data["weather_code"][i]
        out[d] = {
            "summary": WMO.get(code, f"code {code}"),
            "high_f": data["temperature_2m_max"][i],
            "low_f": data["temperature_2m_min"][i],
            "precip_chance_pct": data["precipitation_probability_max"][i],
            "precip_in": data["precipitation_sum"][i],
            "snow_in": data["snowfall_sum"][i],
        }
    return out


# ---------- Jewish calendar ----------

def jewish_by_day(start: date, days: int) -> dict[str, list[str]]:
    """Holidays, Shabbat candle lighting and havdalah times for Livingston, from Hebcal."""
    end = start + timedelta(days=days - 1)
    params = {
        "v": 1, "cfg": "json", "maj": "on", "min": "on", "mod": "on", "nx": "on",
        "ss": "on", "mf": "on", "c": "on", "M": "on", "s": "off",
        "zip": LIVINGSTON_ZIP, "start": start.isoformat(), "end": end.isoformat(),
    }
    url = "https://www.hebcal.com/hebcal?" + urllib.parse.urlencode(params)
    data = _fetch_json(url, f"hebcal-{start}-{days}.json", max_age_s=24 * 3600)

    out: dict[str, list[str]] = {}
    for item in data.get("items", []):
        day = item["date"][:10]
        cat = item.get("category")
        title = item["title"]
        if cat == "candles":
            title = title.replace("Candle lighting", "Candle lighting (Shabbat/holiday begins)")
        elif cat == "havdalah":
            title = title.replace("Havdalah", "Havdalah (Shabbat/holiday ends)")
        elif cat == "roshchodesh":
            continue  # rarely moves food demand; keeps the fact sheet short
        out.setdefault(day, []).append(title)
    return out


# ---------- school ----------

def school_status(d: date, cal: dict) -> str:
    iso = d.isoformat()
    labels = [e["label"] for e in cal["events"] if e["start"] <= iso <= e["end"]]
    if labels:
        return "; ".join(labels)
    if d.weekday() >= 5:
        return "weekend, no school"
    if not (cal["first_day"] <= iso <= cal["last_day"]):
        return "summer, no school"
    return "normal school day"


# ---------- baseline ----------

def weekday_baseline(business: dict) -> dict:
    """Weekday index (1.0 = average day). Calibrated from owner totals when there are enough."""
    history = business.get("sales_history") or []
    if len(history) < 7:
        return {"source": "heuristic (no owner sales data yet)", "index": HEURISTIC_WEEKDAY_INDEX,
                "avg_daily_total": None, "days_of_history": len(history)}

    by_wd: dict[str, list[float]] = {}
    for row in history:
        wd = date.fromisoformat(row["date"]).strftime("%a")
        by_wd.setdefault(wd, []).append(float(row["total"]))
    overall = sum(float(r["total"]) for r in history) / len(history)
    index = {}
    for wd, h in HEURISTIC_WEEKDAY_INDEX.items():
        vals = by_wd.get(wd)
        index[wd] = round(sum(vals) / len(vals) / overall, 2) if vals else h
    return {"source": f"calibrated from {len(history)} days of owner totals", "index": index,
            "avg_daily_total": round(overall), "days_of_history": len(history)}


# ---------- all together ----------

def build_days(start: date | None = None, days: int = 14) -> dict:
    start = start or today()
    days = max(1, min(days, WEATHER_MAX_DAYS))
    business = _load("business.json")
    hospital = _load("hospital.json")
    school = _load("school_calendar_2026_27.json")
    baseline = weekday_baseline(business)
    missing = []

    try:
        weather = weather_by_day(start, days)
    except Exception as e:
        weather, _ = {}, missing.append(f"weather forecast ({e.__class__.__name__})")
    try:
        jewish = jewish_by_day(start, days)
    except Exception as e:
        jewish, _ = {}, missing.append(f"Jewish calendar ({e.__class__.__name__})")

    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        iso, wd = d.isoformat(), d.strftime("%a")
        out.append({
            "date": iso,
            "weekday": d.strftime("%A"),
            "open_hours": business["hours"].get(wd, "closed"),
            "baseline_index": baseline["index"][wd],
            "school": school_status(d, school),
            "jewish_calendar": jewish.get(iso, []),
            "weather": weather.get(iso),
        })

    return {
        "start": start.isoformat(),
        "days": out,
        "business": {k: v for k, v in business.items() if k not in ("sales_history", "_note", "sales_history_note")},
        "hospital": hospital,
        "baseline": baseline,
        "school_source": school["source"],
        "missing": missing,
    }


if __name__ == "__main__":
    print(json.dumps(build_days(), indent=2))
