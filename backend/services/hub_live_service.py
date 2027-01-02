"""One poll for the household screen (2026-12-20).

The kiosk used to ask six routes on six clocks: the canvas every 4 s
(21,600 requests a day for a page almost never changed), the messages and
the calendar every minute, the board and the lists every 15 s on home. Now
each beat is one ``GET /api/hub/live``: the canvas and Edward's commands
always, plus what the page on screen shows —

* ``glance``: the slideshow's riders (the newest note, today's next event)
  and the panel's settings, so a changed screensaver setting lands too;
* ``home``: the counter (settings, messages, three days of the shared
  calendar, the lists, and the pet board only when pets are on the counter).

Each part is read on its own and fails on its own: a locked calendar is
``calendar: null`` with its reason in ``errors``, and the hub keeps the last
good copy of that part. The kiosk decides how often to ask
(``hub/lib/live.ts``).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Optional

logger = logging.getLogger(__name__)

PARTS = ("glance", "home")
DEFAULT_DAYS = 3
MAX_DAYS = 7


def parse_parts(raw: Optional[str]) -> set:
    """``"home"``, ``"glance"``, ``"home,glance"``; anything else is ignored."""
    return {p.strip() for p in (raw or "").split(",") if p.strip() in PARTS}


def bounded_days(days: Any) -> int:
    try:
        n = int(days)
    except (TypeError, ValueError):
        return DEFAULT_DAYS
    return max(1, min(MAX_DAYS, n))


async def _read(name: str, fn: Callable[[], Awaitable[Any]], errors: Dict[str, str]) -> Any:
    try:
        return await fn()
    except Exception as exc:  # one part never blanks the others
        logger.warning("hub live: %s failed: %s", name, exc)
        errors[name] = f"{type(exc).__name__}: {exc}"[:200]
        return None


async def _canvas(after: int) -> Dict[str, Any]:
    from services import hub_canvas_service, hub_command_service

    content = await hub_canvas_service.current()
    return {
        "content": content.as_dict() if content else None,
        "commands": await hub_command_service.pending(after),
    }


async def snapshot(
    *,
    after: int = 0,
    parts: Optional[str] = None,
    start: Optional[str] = None,
    days: Any = DEFAULT_DAYS,
) -> Dict[str, Any]:
    from services import (
        hub_calendar_service,
        hub_messages_service,
        hub_service,
        hub_settings_service,
    )

    wanted = parse_parts(parts)
    errors: Dict[str, str] = {}
    body: Dict[str, Any] = {"at": datetime.now(timezone.utc).isoformat()}
    body["canvas"] = await _read("canvas", lambda: _canvas(after), errors)
    if not wanted:
        body["errors"] = errors
        return body

    home = "home" in wanted
    settings = await _read("settings", hub_settings_service.get_settings, errors)
    body["settings"] = settings
    body["messages"] = await _read("messages", hub_messages_service.current, errors)
    span = bounded_days(days) if home else 1
    body["calendar"] = await _read(
        "calendar", lambda: hub_calendar_service.window(start, span), errors
    )
    if home:
        body["lists"] = await _read("lists", hub_service.get_lists, errors)
        # Pets are off the counter unless the household turns them on
        # (design decision, 2026-11-09); then the board is not even read.
        show_pets = bool((settings or {}).get("show_pets"))
        body["board"] = await _read("board", hub_service.get_board, errors) if show_pets else None
    body["errors"] = errors
    return body
