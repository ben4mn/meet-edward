"""The owner's quiet hours: one window, read by everything that asks "is it night?".

``EDWARD_QUIET_HOURS`` is ``START-END`` in whole local hours (``22-7``, the
default; ``off`` for none), read per call, so a change in Settings counts from
the next question on. Templated senders and friends' pings
wait; what Edward says himself is his judgement, and he is told it is night.
"""

from __future__ import annotations

import os
from typing import Optional, Tuple

ENV = "EDWARD_QUIET_HOURS"
DEFAULT: Tuple[int, int] = (22, 7)
NONE: Tuple[int, int] = (0, 0)  # start == end: no hour is inside
_OFF = ("off", "none", "no", "false")


def parse(raw: Optional[str]) -> Optional[Tuple[int, int]]:
    """``"22-7"`` as ``(22, 7)``, ``off`` as ``NONE``, anything else None. Pure."""
    word = (raw or "").strip().lower()
    if word in _OFF:
        return NONE
    start, dash, end = word.partition("-")
    try:
        window = int(start), int(end)
    except ValueError:
        return None
    if not dash or not all(0 <= h <= 23 for h in window):
        return None
    return window if window[0] != window[1] else NONE


def window() -> Tuple[int, int]:
    """``(start, end)`` local hours; the default when unset or unreadable."""
    return parse(os.getenv(ENV)) or DEFAULT


def inside(hour: int, hours: Optional[Tuple[int, int]] = None) -> bool:
    """Is this local hour in the window (it may cross midnight)?"""
    start, end = hours or window()
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end


def _hour(h: int) -> str:
    return f"{h % 12 or 12} {'am' if h < 12 else 'pm'}"


def words(hours: Optional[Tuple[int, int]] = None, joiner: str = "–") -> str:
    """"10 pm–7 am"; "none" when there are no quiet hours."""
    start, end = hours or window()
    return "none" if start == end else f"{_hour(start)}{joiner}{_hour(end)}"
