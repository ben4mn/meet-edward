"""The wake floor — a dead-man's switch, not a schedule.

Edward chooses his own next look at the end of every wake (``schedule`` →
``wake_me``); there is no fixed free-time tick. Code guarantees only that he
is never left with none: the ``*/5`` ``proactive_sweep`` calls ``check()``,
and when

* no wake is requested in ``mind_service`` and none is running, and
* his last own wake that did real work was more than
  ``EDWARD_WAKE_FLOOR_HOURS`` (default 3) ago,

it asks for one ``free`` wake — at most once per window, so a wake that
fails without a ledger row is not re-asked every five minutes.

Real work only (``is_real_work``): a free or manual wake, or a self wake that
used more than the check-in tools. Self wakes chain as "check whether the
owner answered X", and a clock they reset would never leave room for anything
else, so the nightly is sleep and a pending ``wake_me`` does not hold the
floor.

A free wake is a real turn on the ``mind`` route, so the floor is also what an
idle Edward costs: raise it for a cheaper one. The daily spend cap holds
whatever it is set to.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

FLOOR_ENV = "EDWARD_WAKE_FLOOR_HOURS"
DEFAULT_FLOOR_HOURS = 3.0
# Wakes that are his own time whatever they used; a ``self`` wake counts
# only when it used something beyond these.
WORK_REASONS = ("free", "manual")
CHECK_IN_TOOLS = frozenset({"schedule", "messages", "memory", "plan", "wake_me", "remember_search",
                            "read_imessage_thread", "get_recent_messages", "search_documents", "read_document"})
FLOOR_EXTRA = "(You had no next look chosen and nothing has woken you for a while.)"

_last_floor_at: Optional[datetime] = None


def _reset_for_tests() -> None:
    global _last_floor_at
    _last_floor_at = None


def floor_hours() -> float:
    """``EDWARD_WAKE_FLOOR_HOURS`` (> 0), else 3. Read per call."""
    try:
        value = float(os.getenv(FLOOR_ENV) or DEFAULT_FLOOR_HOURS)
    except ValueError:
        return DEFAULT_FLOOR_HOURS
    return value if value > 0 else DEFAULT_FLOOR_HOURS


def is_real_work(source: str, tools) -> bool:
    """Did this wake do real work, for the floor's clock? A free or manual
    wake, or a self wake whose tools go beyond a check-in's. Pure."""
    if source in WORK_REASONS:
        return True
    if source != "self":
        return False
    return any(str(t) not in CHECK_IN_TOOLS for t in (tools or ()))


# The nightly (03:00 in the owner's zone, its own thread) rewrites the state
# document; a free wake may run two hours (``EDWARD_FREE_TIMEOUT_S``). The
# floor asks for none that could still be running when the nightly starts.
# Once the nightly runs, ``waking`` holds the floor.
NIGHTLY_LOCAL_HOUR = 3
NIGHTLY_CLEAR_MINUTES = 120


def minutes_to_nightly(now: datetime, tz) -> float:
    """Minutes from ``now`` to the next 03:00 in ``tz``. Pure."""
    local = now.astimezone(tz)
    nxt = local.replace(hour=NIGHTLY_LOCAL_HOUR, minute=0, second=0, microsecond=0)
    if nxt <= local:
        nxt = (local + timedelta(days=1)).replace(hour=NIGHTLY_LOCAL_HOUR, minute=0, second=0, microsecond=0)
    return (nxt - local).total_seconds() / 60.0


def floor_decision(*, now: datetime, last_own_wake_at: Optional[datetime], pending: bool, waking: bool,
                   hours: float, last_floor_at: Optional[datetime],
                   minutes_to_nightly: Optional[float] = None) -> str:
    """``"wake"``, or why not: ``pending`` | ``waking`` | ``nightly_soon`` |
    ``recent`` | ``asked_recently``. Any hour. Pure."""
    if pending:
        return "pending"
    if waking:
        return "waking"
    if minutes_to_nightly is not None and 0 <= minutes_to_nightly < NIGHTLY_CLEAR_MINUTES:
        return "nightly_soon"
    window = timedelta(hours=hours)
    if last_own_wake_at is not None and now - last_own_wake_at <= window:
        return "recent"
    if last_floor_at is not None and now - last_floor_at <= window:
        return "asked_recently"
    return "wake"


async def last_own_wake_at() -> Optional[datetime]:
    """When his last own wake that did real work ended (the newest ``mind``
    ledger row ``is_real_work`` accepts), aware UTC; None when
    none in the last 200 own wakes."""
    from sqlalchemy import desc, select

    from services.database import LedgerEventModel, async_session

    async with async_session() as s:
        rows = (await s.execute(
            select(LedgerEventModel.created_at, LedgerEventModel.source, LedgerEventModel.detail_json)
            .where(LedgerEventModel.kind == "mind", LedgerEventModel.source.in_(WORK_REASONS + ("self",)))
            .order_by(desc(LedgerEventModel.created_at)).limit(200)
        )).all()
    for at, source, raw in rows:
        try:
            tools = (json.loads(raw or "{}") or {}).get("tools") or []
        except (TypeError, ValueError, AttributeError):
            tools = []
        if is_real_work(source, tools if isinstance(tools, list) else []):
            return at.replace(tzinfo=timezone.utc)
    return None


async def own_wake_scheduled(now: datetime) -> bool:
    """A ``wake_me`` he asked for fires inside the floor's window (a pending
    or processing ``mind_wake`` row due within ``floor_hours()``). One chosen
    days out is kept, but doesn't leave him asleep until then. The nightly
    tick is sleep, not his choice. Reported by ``check``,
    never a hold: a chain of check-ins would keep free time from ever coming."""
    from sqlalchemy import select

    from services.database import ScheduledEventModel, async_session

    horizon = (now.astimezone(timezone.utc) + timedelta(hours=floor_hours())).replace(tzinfo=None)
    async with async_session() as s:
        metas = (await s.execute(
            select(ScheduledEventModel.event_metadata).where(
                ScheduledEventModel.status.in_(("pending", "processing")),
                ScheduledEventModel.next_fire_at <= horizon,
                ScheduledEventModel.event_metadata.like('%mind_wake%'))
        )).scalars().all()
    for raw in metas:
        try:
            if (json.loads(raw or "{}") or {}).get("type") == "mind_wake":
                return True
        except (TypeError, ValueError):
            continue
    return False


async def check(now: Optional[datetime] = None) -> Dict[str, Any]:
    """One floor check (the sweep's). Asks for a ``free`` wake when the
    floor is reached; returns what it decided."""
    global _last_floor_at
    from services import mind_service, wake_state

    now = now or datetime.now(timezone.utc)
    hours = floor_hours()
    pending = mind_service.pending_wake_due() is not None
    waking = wake_state.current() is not None
    last = None
    scheduled = False
    if not pending and not waking:
        scheduled = await own_wake_scheduled(now)
        last = await last_own_wake_at()
    try:
        from services import timezone_utils

        to_nightly: Optional[float] = minutes_to_nightly(now, timezone_utils.get_user_tz())
    except Exception as exc:  # noqa: BLE001 — an unreadable zone never stops the floor
        print(f"[floor] could not place the nightly: {exc}")
        to_nightly = None
    decision = floor_decision(now=now, last_own_wake_at=last, pending=pending, waking=waking, hours=hours,
                              last_floor_at=_last_floor_at, minutes_to_nightly=to_nightly)
    out: Dict[str, Any] = {"decision": decision, "wake_me_pending": scheduled}
    if decision == "wake":
        _last_floor_at = now
        out["requested"] = bool(mind_service.request_wake("free", delay_s=5.0, extra=FLOOR_EXTRA))
        print(f"[floor] no real work for {hours:g}h" + (" (only check-ins pending)" if scheduled else "")
              + " — asked for a free wake")
    return out
