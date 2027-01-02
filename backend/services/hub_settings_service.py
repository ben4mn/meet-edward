"""Screensaver settings for the hub.

Persisted as one JSON row (DisplayConfigModel with id="hub") so shape
changes never need a migration.

Everything arriving here comes from a touchscreen slider or an HTTP body,
so it is all untrusted: coerce, clamp, fall back. A bad value must never
blank the screensaver or spin the album at event-loop speed.
"""

import logging
import math
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_SLIDE_SECONDS = 30
MIN_SLIDE_SECONDS = 5
MAX_SLIDE_SECONDS = 600

# "mix" is the kiosk picking one of the others per slide.
TRANSITIONS = ("crossfade", "kenburns", "slide", "mix")
DEFAULT_TRANSITION = "kenburns"

DEFAULT_EDWARD_PRESENTS = True

# The album's settings (2026-11-09; services/hub_album_service.py reads
# order / only / memories to build the kiosk's playlist).
ORDERS = ("shuffle", "album", "newest")
DEFAULT_ORDER = "shuffle"

# "all", "favorites", or one tag ("pets"); a tag is cleaned like any tag.
DEFAULT_ONLY = "all"
MAX_ONLY_LENGTH = 24
_ONLY_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789 -")

DEFAULT_SHOW_CLOCK = True
DEFAULT_SHOW_CAPTIONS = False
DEFAULT_MEMORIES = True

# Minutes nobody touched the screen before the photos come back; 0 = never.
# Two since 2026-12-31; it was 15
# while the counter home was the default view. The older ``idle_minutes`` is
# still dropped, not migrated: nobody chose it.
DEFAULT_SCREENSAVER_MINUTES = 2
MAX_SCREENSAVER_MINUTES = 120

MAX_PLACE_LENGTH = 60

NIGHT_MODES = ("off", "dim", "black")
DEFAULT_NIGHT_MODE = "off"
DEFAULT_NIGHT_START = 22
DEFAULT_NIGHT_END = 7

CONFIG_ID = "hub"


def _as_int(value: Any, fallback: int) -> int:
    """Ints, floats and numeric strings (forms send strings). NaN/inf are
    not numbers we can clamp, so they take the fallback."""
    if isinstance(value, bool):
        return fallback
    try:
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return fallback
        return int(float(value))
    except (TypeError, ValueError):
        return fallback


def _as_bool(value: Any, fallback: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(value, (int, float)):
        return bool(value)
    return fallback


def _as_only(value: Any) -> str:
    """"all", "favorites" or a tag reduced to ``[a-z0-9 -]``; else "all"."""
    if not isinstance(value, str):
        return DEFAULT_ONLY
    cleaned = "".join(c for c in value.strip().lower() if c in _ONLY_CHARS)
    cleaned = cleaned[:MAX_ONLY_LENGTH].strip()
    return cleaned or DEFAULT_ONLY


def _as_place(value: Any) -> str:
    """A town as someone typed it ("springfield, illinois"); "" = where the owner lives."""
    return " ".join(value.split())[:MAX_PLACE_LENGTH] if isinstance(value, str) else ""


def _as_choice(value: Any, choices, fallback: str) -> str:
    return value if isinstance(value, str) and value in choices else fallback


def _as_hour(value: Any, fallback: int) -> int:
    return max(0, min(23, _as_int(value, fallback)))


def normalize(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Coerce a stored/submitted blob into the exact settings shape."""
    data = raw if isinstance(raw, dict) else {}

    seconds = _as_int(data.get("slide_seconds"), DEFAULT_SLIDE_SECONDS)
    seconds = max(MIN_SLIDE_SECONDS, min(MAX_SLIDE_SECONDS, seconds))

    transition = _as_choice(data.get("transition"), TRANSITIONS, DEFAULT_TRANSITION)

    screensaver = _as_int(data.get("screensaver_minutes"), DEFAULT_SCREENSAVER_MINUTES)
    screensaver = max(0, min(MAX_SCREENSAVER_MINUTES, screensaver))

    # Only known keys are returned — an unknown key is never persisted.
    return {
        "slide_seconds": seconds,
        "transition": transition,
        "edward_presents": _as_bool(
            data.get("edward_presents"), DEFAULT_EDWARD_PRESENTS
        ),
        "order": _as_choice(data.get("order"), ORDERS, DEFAULT_ORDER),
        "only": _as_only(data.get("only")),
        "show_clock": _as_bool(data.get("show_clock"), DEFAULT_SHOW_CLOCK),
        "show_captions": _as_bool(data.get("show_captions"), DEFAULT_SHOW_CAPTIONS),
        "memories": _as_bool(data.get("memories"), DEFAULT_MEMORIES),
        "screensaver_minutes": screensaver,
        "night_mode": _as_choice(data.get("night_mode"), NIGHT_MODES, DEFAULT_NIGHT_MODE),
        "night_start": _as_hour(data.get("night_start"), DEFAULT_NIGHT_START),
        "night_end": _as_hour(data.get("night_end"), DEFAULT_NIGHT_END),
        # Pets are off the home screen unless someone turns them on. The page and the late-dose alert are untouched.
        "show_pets": _as_bool(data.get("show_pets"), False),
        "weather_place": _as_place(data.get("weather_place")),
    }


# ---------------------------------------------------------------------------
# Persistence (reuses display_config's free-form JSON row, id="hub")
# ---------------------------------------------------------------------------

import json  # noqa: E402

from services.database import DisplayConfigModel, async_session  # noqa: E402


async def get_settings() -> Dict[str, Any]:
    async with async_session() as session:
        row = await session.get(DisplayConfigModel, CONFIG_ID)
        raw = {}
        if row is not None:
            try:
                raw = json.loads(row.data or "{}")
            except json.JSONDecodeError:
                logger.warning("hub settings row was not valid JSON; using defaults")
    return normalize(raw)


async def update_settings(patch: Dict[str, Any], updated_by: str = "user") -> Dict[str, Any]:
    """Merge a partial update over what is stored, normalizing the result."""
    current = await get_settings()
    merged = normalize({**current, **(patch or {})})

    async with async_session() as session:
        row = await session.get(DisplayConfigModel, CONFIG_ID)
        if row is None:
            row = DisplayConfigModel(id=CONFIG_ID, data=json.dumps(merged))
            session.add(row)
        else:
            row.data = json.dumps(merged)
        row.updated_by = updated_by
        await session.commit()

    return merged
