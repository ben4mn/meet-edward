"""The owner's timezone, cached from settings, and the steps between his clock and naive UTC."""

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from services.owner import owner_name

# The zone a fresh install starts in when ``TIMEZONE`` is unset or not a zone
# name. (The frontend replaces it with the browser's zone on first load:
# frontend/lib/useTimezone.tsx SERVER_DEFAULT_TZS.)
FALLBACK_TZ = "America/Chicago"


def default_timezone() -> str:
    """The zone a fresh install's settings row is seeded with: ``TIMEZONE``
    from the environment (``setup.sh`` writes it to ``.env``) when it is a
    real IANA name, else ``FALLBACK_TZ``. Read per call."""
    name = (os.environ.get("TIMEZONE") or "").strip()
    if name:
        try:
            ZoneInfo(name)
            return name
        except Exception:
            pass
    return FALLBACK_TZ


# In-process cache, primed at startup from the settings table (settings_service
# calls set_user_tz). Until then — e.g. during init_db — it is the same
# ``default_timezone()`` a fresh settings row is seeded with; the owner's own
# zone is set in Settings → Locale.
_tz_name: str = default_timezone()
_tz: ZoneInfo | None = None


def set_user_tz(name: str) -> None:
    """Update the in-process timezone. Called by settings_service on save and
    at startup. Invalid IANA names are ignored so a bad PATCH can't bork the
    process."""
    global _tz, _tz_name
    try:
        _tz = ZoneInfo(name)
        _tz_name = name
    except Exception:
        pass


def get_user_tz() -> ZoneInfo:
    global _tz
    if _tz is None:
        try:
            _tz = ZoneInfo(_tz_name)
        except Exception:
            _tz = ZoneInfo(FALLBACK_TZ)
    return _tz


def current_tz_name() -> str:
    return _tz_name


# What a zone is called out loud. A zone id is a city's name, and not the owner's:
# "(CST, America/Chicago)" in a turn has him look things up in Chicago for
# somebody who lives elsewhere in the zone.
_US_ZONES = {"C": "Central", "E": "Eastern", "M": "Mountain", "P": "Pacific"}


def tz_label(now: datetime | None = None) -> str:
    """The owner's zone in words: "Central time", "Zurich time"; never its id."""
    short = (now or now_local()).strftime("%Z")
    if len(short) == 3 and short[0] in _US_ZONES and short[1:] in ("ST", "DT"):
        return f"{_US_ZONES[short[0]]} time"
    city = _tz_name.rsplit("/", 1)[-1].replace("_", " ")
    return f"{city} time"


# Where the owner lives, as they would write it ("Springfield, Illinois"): settings.home_city,
# primed at startup like the zone. Empty until someone says.
_home_city: str = ""


def set_home_city(place: str | None) -> None:
    global _home_city
    _home_city = " ".join((place or "").split())[:80]


def home_city() -> str:
    return _home_city


def now_words(now: datetime | None = None) -> str:
    """The clock as a turn reads it: the time, the zone in words, his home."""
    now = now or now_local()
    home = f"; {owner_name()} lives in {_home_city}" if _home_city else ""
    return f"{now.strftime('%A, %B %d, %Y at %I:%M %p')} ({tz_label(now)}{home})"


def now_local() -> datetime:
    return datetime.now(get_user_tz())


def now_utc() -> datetime:
    """The one clock every turn reads (aware UTC). An eval moves it for a
    scenario (``judgement_eval.scenario_clock``); a reader that calls
    ``datetime.now`` itself stays on the host's day."""
    return datetime.now(timezone.utc)


def utcnow_naive() -> datetime:
    """``now_utc`` as naive UTC, the column convention."""
    return now_utc().replace(tzinfo=None)


def utc_to_local(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(get_user_tz())


def local_naive_to_utc(dt: datetime) -> datetime:
    """A datetime written in the *user's* zone, as aware UTC.

    A naive value is read in ``get_user_tz()``. Never use the bare
    ``dt.astimezone()`` for this: on a naive datetime it means the
    *process's* zone, and when the user zone differs from the host's every
    scheduled time lands off by the difference (Pacific user
    zone on a Central host put every cron advance two hours in the past, so
    recurring rows re-fired every poll).
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=get_user_tz())
    return dt.astimezone(timezone.utc)


def format_local(dt: datetime, fmt: str = '%A, %B %d, %Y at %I:%M %p') -> str:
    return utc_to_local(dt).strftime(fmt)


def clock_words(dt: datetime, now: datetime) -> str:
    """When something happened, for a pack read at ``now``: "1:26 am" if that
    is the owner's today, else with its date, "Mon Nov 23, 9:14 am" (and the year
    when it is not ``now``'s). A bare time made a six-week-old line read as
    today's."""
    then, today = utc_to_local(dt), utc_to_local(now)
    clock = then.strftime("%-I:%M %p").lower()
    if then.date() == today.date():
        return clock
    return then.strftime("%a %b %-d, " if then.year == today.year else "%a %b %-d, %Y, ") + clock


def format_iso_local(dt: datetime) -> str:
    return utc_to_local(dt).isoformat()


def format_iso_utc(dt: datetime) -> str:
    """ISO 8601 UTC string with a ``Z`` suffix for API responses.

    Naive datetimes are treated as UTC (matches the DB storage convention
    where DateTime columns are TIMESTAMP WITHOUT TIME ZONE holding UTC).
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
