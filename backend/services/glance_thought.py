"""What Edward is thinking, in one line a phone can show.

"Running a command…" on a lock screen says nothing; the thought itself is
already on the stage (``screen_thoughts``) and on Today's Now strip. This
module is the one place that decides which of those lines may also be read
on a phone's lock screen, and where a tap on it goes:

* ``glance_line`` — the gate. No model call: the stage's own scrubbed line,
  or ``None`` when it looks private. A phone lies face up on tables, so it is
  stricter than the stage: health, family, money, accounts, grief and
  conflict (the patterns the memory and push gates already use), a quotation,
  an address, a phone number or a sum all read as ``None``, and any check
  that cannot run does too. The caller then says the tool's fixed phrase.
* ``for_turn`` — the running wake's latest line that passed. A wake about
  somebody's message (``PRIVATE_REASONS``) never has one, and a wake that
  has opened the owner's messages has none from then on.
* ``now`` / ``last`` / ``mind`` — the widget's ``mind`` field: what he is on
  now, else his last thought.
* ``wake_page`` — ``GET /api/mind/wake/{turn_id}``: the screen a tap opens.
  The owner is inside the app there, so it shows what the stage shows.
* ``wake_url`` — ``/settings/thoughts?wake=<turn>``: a link the web and an
  older app still open as his thoughts list.

``EDWARD_LIVE_THOUGHTS=off`` puts every lock screen and widget line back to
the fixed phrases (read per call). Nothing here raises.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Optional, Tuple

logger = logging.getLogger(__name__)

SWITCH_ENV = "EDWARD_LIVE_THOUGHTS"
CARD_MAX_CHARS = 80       # the Live Activity's line (``live_activity.LIMITS``)
WIDGET_MAX_CHARS = 140
# Wakes that are about somebody's message: their words are never glanceable.
PRIVATE_REASONS = frozenset({"speak", "mention", "messages", "notice"})
# Tools whose results are the owner's private messages.
MESSAGE_TOOLS = frozenset({"messages"})
LAST_HOURS = 24
LAST_ROWS = 40
READ_TIMEOUT_S = 2.0
LAST_TTL_S = 30.0
# A wake's ledger row and journal entry land a few seconds after its turn.
SETTLING = timedelta(minutes=2)

_TURN_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")
# His own word for a turn of his mind, which the grief pattern reads as the
# gathering after a death (a third of his closing lines). It is
# dropped before the check unless it is that gathering: someone's, gone to,
# or on a day.
_WAKE = re.compile(r"\bwakes?\b", re.I)
_A_GATHERING = re.compile(
    r"\b(?:attend\w*|go(?:es|ing)? to|went to|at|before|after)\s+(?:the|a|his|her|their|\w+['’]s)\s+wake\b|"
    r"(?:\w['’]s|\bhis|\bher|\btheir)\s+wake\b|"
    r"\bwake\s+(?:is\s+|was\s+)?(?:on\s+|this\s+|next\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)
_PERSONAL = re.compile(r"[\"“”«»]|\S@\S|\d{3}[\s.\-]\d{4}|[$€£]\s?\d")


def enabled() -> bool:
    return (os.getenv(SWITCH_ENV) or "on").strip().lower() not in ("off", "0", "false", "no")


def valid_turn(raw: Any) -> bool:
    return isinstance(raw, str) and bool(_TURN_RE.fullmatch(raw))


def wake_url(turn: Any) -> str:
    """Where a tap on this wake goes; his thoughts list without a usable id."""
    return f"/settings/thoughts?wake={turn}" if valid_turn(turn) else "/settings/thoughts"


# ------------------------------------------------------------- the gate --

def _looks_private(text: str) -> bool:
    from services import about_owner, memory_decay_service, push_safety_gate

    if not _A_GATHERING.search(text):
        text = _WAKE.sub(" ", text)
    return bool(_PERSONAL.search(text) or memory_decay_service.is_sensitive(text) or about_owner.is_private(text)
                or push_safety_gate.classify_sensitive_thread_text(text))


def glance_line(text: Any) -> Optional[str]:
    """One of his thoughts as a line for a lock screen, or ``None``. The whole
    text is judged, not only the part that shows. Fails closed."""
    try:
        from services import screen_thoughts
        from services.graph import turn_trace

        line = screen_thoughts.thought_line(text)
        if line is None or screen_thoughts._boilerplate(line) or _looks_private(str(text)):
            return None
        return None if screen_thoughts._scrubbed(str(text), line) == turn_trace.REDACTED else line
    except Exception as exc:  # noqa: BLE001
        logger.debug("glance line withheld: %s", type(exc).__name__)
        return None


def cut(line: Optional[str], limit: int) -> Optional[str]:
    """Whole sentences inside ``limit``, else whole words and "…"."""
    from services import screen_thoughts

    return screen_thoughts._cap(line, limit) if line else None


# ------------------------------------------------------- what he is on now --

def for_turn(turn: Any, limit: int = CARD_MAX_CHARS) -> Optional[str]:
    """The running wake's latest glanceable thought, or ``None``."""
    try:
        from services import screen_thoughts

        return cut(screen_thoughts.glance_of(turn), limit) if enabled() else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("glance for a turn failed: %s", type(exc).__name__)
        return None


def now() -> Optional[Dict[str, Any]]:
    """The wake running now, for the widget: ``{line, title, started_at,
    url}``; ``None`` when none runs or it is one that never shows (the
    pulse, the noticer, the nightly)."""
    try:
        from services import live_activity, screen_thoughts, wake_state

        waking = wake_state.current()
        reason = (waking or {}).get("reason")
        if reason not in live_activity.TITLES:
            return None
        live = screen_thoughts.running(about=reason)
        turn = (live or {}).get("turn")
        doing = [r["tool"] for r in (live or {}).get("receipts", []) if r.get("state") == "running"]
        line = (for_turn(turn, WIDGET_MAX_CHARS)
                or (live_activity.line_for_tool(doing[-1]) if doing else live_activity.THINKING_LINE))
        return {"line": line, "title": live_activity.TITLES[reason], "started_at": waking.get("started_at"),
                "url": wake_url(turn)}
    except Exception as exc:  # noqa: BLE001
        logger.debug("glance now failed: %s", type(exc).__name__)
        return None


# --------------------------------------------------------- his last thought --

def _detail(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        parsed = json.loads(row.get("detail_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def last_of(rows: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The newest wake whose closing line may be glanced at (rows newest
    first): ``{line, at, url}``. A private one is passed over, never hinted
    at."""
    from services.wake_state import _z

    for row in rows or []:
        if row.get("outcome") not in ("acted", "left_alone") or row.get("source") in PRIVATE_REASONS | {"surfaces"}:
            continue
        line = cut(glance_line(row.get("reason")), WIDGET_MAX_CHARS)
        if line:
            return {"line": line, "at": _z(row.get("created_at")), "url": wake_url(row.get("ref_id"))}
    return None


async def _rows(where: Any, limit: int) -> list:
    from sqlalchemy import desc, select

    from services.database import LedgerEventModel as L, async_session

    async with async_session() as s:
        found = (await s.execute(
            select(L.source, L.outcome, L.reason, L.ref_id, L.detail_json, L.created_at)
            .where(L.kind == "mind", where).order_by(desc(L.created_at), desc(L.id)).limit(limit))).all()
    return [dict(r._mapping) for r in found]


_last_cache: Optional[Tuple[float, Optional[Dict[str, Any]]]] = None


async def last() -> Optional[Dict[str, Any]]:
    """His last glanceable thought from the past day; cached briefly, since
    every widget poll asks."""
    global _last_cache
    if not enabled():
        return None
    if _last_cache is not None and time.monotonic() - _last_cache[0] < LAST_TTL_S:
        return _last_cache[1]
    out = None
    try:
        from services.database import LedgerEventModel

        since = datetime.utcnow() - timedelta(hours=LAST_HOURS)
        out = last_of(await asyncio.wait_for(_rows(LedgerEventModel.created_at >= since, LAST_ROWS), READ_TIMEOUT_S))
    except Exception as exc:  # noqa: BLE001
        logger.debug("last thought unavailable: %s", type(exc).__name__)
    _last_cache = (time.monotonic(), out)
    return out


def reset() -> None:
    """Tests, and a wake that just ended: read his last thought again."""
    global _last_cache
    _last_cache = None


async def mind() -> Dict[str, Any]:
    """``GET /api/widget``'s ``mind``. Never raises."""
    return {"now": now(), "last": await last()}


# -------------------------------------------------- the screen a tap opens --

async def wake_page(turn: str) -> Dict[str, Any]:
    """One wake by its turn: ``state`` is ``running`` (with the stage's live
    view), ``settling`` (over; its row is on the way), ``done`` (its closing
    line, and its journal entry when it left one) or ``gone``. A database
    that cannot be read raises: "gone" would be a claim."""
    from services import screen_thoughts, turn_ledger, wake_state

    out: Dict[str, Any] = {"id": turn, "state": "gone", "reason": None, "started_at": None, "thinking": None,
                           "wake": None}
    live = screen_thoughts.running(turn=turn)
    running = next((r for r in turn_ledger.running_turns() if r.id == turn), None)
    if live is not None or running is not None:
        started = (live or {}).get("since") or getattr(running, "started_at", None)
        return {**out, "state": "running", "reason": (live or {}).get("about"),
                "started_at": wake_state._z(started), "thinking": live}
    from services.database import LedgerEventModel, TurnLogModel, async_session

    rows = await _rows(LedgerEventModel.ref_id == turn, 1)
    if rows:
        row = rows[0]
        return {**out, "state": "done", "reason": row["source"], "wake": wake_state._wake_row(
            {"at": row["created_at"], "source": row["source"], "outcome": row["outcome"], "note": row["reason"],
             "thought_id": _detail(row).get("thought_id")})}
    async with async_session() as s:
        logged = await s.get(TurnLogModel, turn)
    ended = getattr(logged, "ended_at", None)
    if ended is not None and wake_state._aware(ended) > datetime.now(timezone.utc) - SETTLING:
        return {**out, "state": "settling", "started_at": wake_state._z(logged.started_at)}
    return out
