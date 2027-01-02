"""The weather on the household screen (2026-12-31).

Open-Meteo: no key, no account. It is told a town and nothing else. The town
is the household's setting (``weather_place``), else where the owner lives
(``timezone_utils.home_city``), else the time zone's city.

One read serves everyone for ``KEEP_S``; when a read fails the last good one
stands for ``STALE_S`` and then there is none: the screen says it can't see
the weather rather than showing this morning's.

Pure: ``pick_town``, ``shape``.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_S = 8
KEEP_S = 12 * 60
STALE_S = 3 * 3600
HOURS = 12
DAYS = 7

_lock = asyncio.Lock()
_towns: Dict[str, Dict[str, Any]] = {}
_kept: Dict[str, Any] = {}  # {"town", "at", "weather"}


def pick_town(results: Any, asked: str) -> Optional[Dict[str, Any]]:
    """The place meant by "Springfield, Illinois" among everywhere called Springfield."""
    rows = [r for r in results or [] if isinstance(r, dict) and "latitude" in r and "longitude" in r]
    rest = [w.strip().lower() for w in asked.split(",")[1:] if w.strip()]
    for r in rows:
        where = " ".join(str(r.get(k) or "") for k in ("admin1", "admin2", "country", "country_code")).lower()
        if rest and all(w in where for w in rest):
            return r
    return rows[0] if rows else None


def _round(value: Any) -> int:
    return int(round(float(value or 0)))


def _iso(stamp: Any) -> str:
    return datetime.fromtimestamp(int(stamp), timezone.utc).isoformat().replace("+00:00", "Z")


def shape(data: Dict[str, Any], place: str, now: datetime) -> Dict[str, Any]:
    """Open-Meteo's columns as what the screen draws. Raises when a part is
    missing: half a forecast is not one."""
    here, hourly, daily = data["current"], data["hourly"], data["daily"]
    offset = int(data.get("utc_offset_seconds") or 0)
    start = now.timestamp() - 3600
    hours: List[Dict[str, Any]] = [
        {"at": _iso(at), "temp": _round(temp), "code": int(code or 0), "day": bool(day)}
        for at, temp, code, day in zip(hourly["time"], hourly["temperature_2m"], hourly["weather_code"], hourly["is_day"])
        if at > start
    ][:HOURS]
    days = [
        {"date": datetime.fromtimestamp(at + offset, timezone.utc).date().isoformat(), "high": _round(high),
         "low": _round(low), "code": int(code or 0), "wet": _round(wet)}
        for at, high, low, code, wet in zip(daily["time"], daily["temperature_2m_max"], daily["temperature_2m_min"],
                                            daily["weather_code"], daily["precipitation_probability_max"])
    ]
    return {
        "place": place,
        "now": {"temp": _round(here["temperature_2m"]), "feels": _round(here["apparent_temperature"]),
                "code": int(here["weather_code"]), "day": bool(here["is_day"])},
        "hours": hours,
        "days": days,
    }


# ---- I/O ------------------------------------------------------------------

async def _town_name() -> str:
    from services import hub_settings_service, timezone_utils

    chosen = (await hub_settings_service.get_settings()).get("weather_place")
    return chosen or timezone_utils.home_city() or timezone_utils.current_tz_name().rsplit("/", 1)[-1].replace("_", " ")


async def _get(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    import httpx

    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        r = await client.get(url, params=params)
        r.raise_for_status()
        return r.json()


async def _read(name: str) -> Dict[str, Any]:
    town = _towns.get(name.lower())
    if town is None:
        found = await _get(GEOCODE_URL, {"name": name.split(",")[0].strip(), "count": 10, "language": "en"})
        town = pick_town(found.get("results"), name)
        if town is None:
            raise LookupError("no such town")
        _towns[name.lower()] = town
    data = await _get(FORECAST_URL, {
        "latitude": town["latitude"], "longitude": town["longitude"],
        "current": "temperature_2m,apparent_temperature,weather_code,is_day",
        "hourly": "temperature_2m,weather_code,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "temperature_unit": "fahrenheit", "timeformat": "unixtime", "timezone": "auto", "forecast_days": DAYS,
    })
    return shape(data, str(town.get("name") or name), datetime.now(timezone.utc))


async def current() -> Optional[Dict[str, Any]]:
    """The weather, or None when there is no reading worth showing."""
    global _kept
    name = await _town_name()
    async with _lock:
        same = _kept if _kept.get("town") == name else {}
        age = time.monotonic() - same["at"] if same else None
        if age is not None and age < KEEP_S:
            return same["weather"]
        try:
            weather = await _read(name)
        except Exception as exc:  # noqa: BLE001
            # The town stays out of the log; the reason is enough.
            print(f"[hub-weather] not read: {type(exc).__name__}")
            return same["weather"] if age is not None and age < STALE_S else None
        _kept = {"town": name, "at": time.monotonic(), "weather": weather}
        return weather
