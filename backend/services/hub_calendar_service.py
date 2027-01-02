"""The household's calendar for the household screen (2026-11-09).

The hub shows the calendar the household shares (``EDWARD_SHARED_CALENDAR``)
beside the others, a week or a month at a time. It is read through
``calendar_service`` (Calendar's own database on this Mac, read-only), so
what Edward adds is on the screen at the next poll.

Rules:
* **Unreadable is never an empty week.** ``window`` answers
  ``available: False`` with the reason, and the hub says so.
* Plumbing calendars (reminders mirrored as events, "Found in Mail") are
  left out; holidays and birthdays stay, marked as not the shared one.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

MAX_DAYS = 45
DEFAULT_DAYS = 7
HIDDEN_CALENDARS = {"scheduled reminders", "found in mail", "found in natural language", "siri suggestions"}


def shared_calendar() -> str:
    """The name of the calendar the household shares; "" marks none."""
    return (os.getenv("EDWARD_SHARED_CALENDAR") or "").strip()


def clamp_days(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_DAYS
    return max(1, min(MAX_DAYS, n))


def household_events(events: Iterable[Any], shared: Optional[str] = None) -> List[Any]:
    return [e for e in events if (getattr(e, "calendar", "") or "").strip().lower() not in HIDDEN_CALENDARS]


def _view(e: Any, shared: str) -> Dict[str, Any]:
    name = getattr(e, "calendar", "") or ""
    return {
        "id": e.id, "title": e.title, "start": e.start.isoformat(), "end": e.end.isoformat(),
        "all_day": bool(e.all_day), "where": getattr(e, "location", "") or "", "calendar": name,
        "shared": bool(shared) and name.strip().lower() == shared.strip().lower(),
    }


def by_day(events: Iterable[Any], first: date, days: int, tz, shared: Optional[str] = None) -> List[Dict[str, Any]]:
    """``days`` consecutive local dates from ``first``, each with its events:
    all-day ones first (on every date they cover), then timed ones on the
    date they start (an 11:30 pm dinner is not also tomorrow's)."""
    shared = shared if shared is not None else shared_calendar()
    out: List[Dict[str, Any]] = []
    evs = list(events)
    for i in range(days):
        day = first + timedelta(days=i)
        all_day, timed = [], []
        for e in evs:
            start, end = e.start.astimezone(tz), e.end.astimezone(tz)
            if e.all_day:
                last = (end - timedelta(seconds=1)).date() if end > start else start.date()
                if start.date() <= day <= last:
                    all_day.append(e)
            elif start.date() == day:
                timed.append(e)
        all_day.sort(key=lambda e: (e.title or "").lower())
        timed.sort(key=lambda e: (e.start, (e.title or "").lower()))
        out.append({"date": day.isoformat(), "events": [_view(e, shared) for e in all_day + timed]})
    return out


# ---- I/O ------------------------------------------------------------------

async def window(start: Optional[str] = None, days: Any = DEFAULT_DAYS) -> Dict[str, Any]:
    from services import calendar_service
    from services.timezone_utils import get_user_tz

    tz = get_user_tz()
    n = clamp_days(days)
    today = datetime.now(tz).date()
    try:
        first = date.fromisoformat(start) if start else today
    except ValueError:
        first = today
    begin = datetime(first.year, first.month, first.day, tzinfo=tz)
    last = first + timedelta(days=n)
    finish = datetime(last.year, last.month, last.day, tzinfo=tz)
    shared = shared_calendar()
    base = {"start": first.isoformat(), "days_count": n, "today": today.isoformat(), "shared_calendar": shared}
    try:
        events, stale = await calendar_service.read_between(begin, finish)
    except Exception as exc:  # noqa: BLE001 — CalendarUnavailable, a schema change …
        return {**base, "available": False, "reason": str(exc)[:200], "days": [], "stale": False}
    kept = household_events(events, shared)
    return {**base, "available": True, "stale": bool(stale), "days": by_day(kept, first, n, tz, shared)}
