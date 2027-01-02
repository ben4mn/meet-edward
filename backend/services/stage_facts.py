"""What two pieces of /screen say about right now (2026-12-22).

``working``: what Edward has in hand — a phone call on the line, his coding
sessions that are really going, his open tasks. ``listening``: the newest
messages, and which of them still wait on the owner.

Both only read: rows, and the sessions registry (one small file the ``*/5``
watch keeps true). Never ``sessions_view.cached()``: the page polls all day,
and that listing starts Claude Code and an SSH to the owner's Air each time.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

MAX_ROWS = 12
LISTENING_ROWS = 30
TITLE_MAX = 90

# ``watch.LIVE_SEEN`` in the owner's words.
_SESSION_WORDS = {"working": "Coding", "blocked": "Stopped to ask", "silent": "Gone quiet"}
# A run of hex with a digit in it: a short sha, a session id, a uuid's part.
_ID_WORD = re.compile(r"^(?=[0-9a-f]*\d)[0-9a-f]{6,}$", re.I)


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    at = _utc(dt)
    return at.isoformat() if at else None


def plain_title(text: Any) -> str:
    """One line for a person: a slug's dashes become spaces, ids go. Pure."""
    s = " ".join(str(text or "").split())
    if s and " " not in s:
        s = " ".join(w for w in re.split(r"[-_]+", s) if w and not _ID_WORD.match(w))
    if len(s) > TITLE_MAX:
        s = s[:TITLE_MAX - 1].rsplit(" ", 1)[0].rstrip(" ,;:—-") + "…"
    return s[:1].upper() + s[1:]


# ------------------------------------------------------------- working --

def call_rows(calls: Iterable[Mapping[str, Any]], names: Mapping[str, str], now: datetime) -> List[Dict[str, Any]]:
    """The calls on the line. A row whose end never arrived is not one: past
    its longest length and the poll's grace it is left out. Pure."""
    from services import call_answer, call_service

    out = []
    for c in calls:
        began = _utc(c.get("created_at"))
        if c.get("status") not in call_answer.LIVE or began is None:
            continue
        longest = float(c.get("max_minutes") or call_service.DEFAULT_MAX_MINUTES) + call_service.POLL_GRACE_MINUTES
        if now - began > timedelta(minutes=longest):
            continue
        who = names.get(str(c.get("to_number") or ""))
        out.append({"kind": "call", "title": f"On the phone with {who}" if who else "On a phone call",
                    "detail": "", "since": _iso(began), "waits": False})
    return out


def session_rows(registry: Mapping[str, Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Edward's own coding sessions that have not ended, newest first. Pure."""
    live = [r for r in registry.values() if (r.get("seen_state") or "working") in _SESSION_WORDS]
    live.sort(key=lambda r: str(r.get("started_at") or ""), reverse=True)
    return [{"kind": "session",
             "title": plain_title(r.get("wish_title") or r.get("name")) or "A coding session",
             "detail": _SESSION_WORDS[r.get("seen_state") or "working"],
             "since": r.get("started_at"), "waits": False} for r in live]


def pursuit_rows(cards: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """His active tasks (``pursuit_logic.today_card``): what waits on the owner first. Pure."""
    rows = []
    for c in cards:
        if c.get("status") != "active":
            continue
        waits = bool(c.get("waiting_on_owner"))
        looks = c.get("next_check_in")
        rows.append({"kind": "pursuit", "title": plain_title(c.get("title")) or "A task",
                     "detail": "" if waits or not looks else f"Looks again {looks}",
                     "since": None, "waits": waits})
    rows.sort(key=lambda r: not r["waits"])
    return rows


async def _part(label: str, coro: Any, errors: List[str]) -> List[Dict[str, Any]]:
    try:
        return await coro
    except Exception as exc:  # noqa: BLE001 — one source must not empty the piece
        logger.warning("screen: %s unavailable: %s: %s", label, type(exc).__name__, exc)
        errors.append(label)
        return []


async def _calls(now: datetime) -> List[Dict[str, Any]]:
    from sqlalchemy import select

    from services import call_answer, call_service
    from services.database import CallModel, async_session

    async with async_session() as s:
        found = (await s.execute(select(CallModel).where(CallModel.status.in_(call_answer.LIVE))
                                 .order_by(CallModel.created_at.desc()).limit(10))).scalars().all()
        rows = [{"status": r.status, "created_at": r.created_at, "max_minutes": r.max_minutes,
                 "to_number": r.to_number} for r in found]
    if not call_rows(rows, {}, now):
        return []
    return call_rows(rows, await call_service.names_for([r["to_number"] for r in rows]), now)


async def _sessions() -> List[Dict[str, Any]]:
    from services.agents import common

    return session_rows(await asyncio.to_thread(common.read_registry))


async def _pursuits(now: datetime) -> List[Dict[str, Any]]:
    from services import pursuit_logic, pursuit_service

    found = await pursuit_service.list_pursuits(statuses=("active",))
    return pursuit_rows(pursuit_logic.today_card(p, now) for p in found)


async def working(now: Optional[datetime] = None) -> Dict[str, Any]:
    """``GET /api/display/working``: ``{items, more, errors}``. ``errors``
    names what could not be read, so the page never says "nothing" for it."""
    now = now or datetime.now(timezone.utc)
    errors: List[str] = []
    items = await _part("calls", _calls(now), errors)
    items += await _part("sessions", _sessions(), errors)
    items += await _part("pursuits", _pursuits(now), errors)
    return {"items": items[:MAX_ROWS], "more": max(0, len(items) - MAX_ROWS), "errors": errors}


# ----------------------------------------------------------- listening --

def merge_listening(newest: Sequence[Mapping[str, Any]], waiting: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The newest messages plus any older one that still waits, each saying
    whether it does. Newest first. Pure."""
    ids = {e["id"] for e in waiting}
    by_id = {e["id"]: e for e in [*waiting, *newest]}
    rows = sorted(by_id.values(), key=lambda e: _utc(e["created_at"]) or datetime.min.replace(tzinfo=timezone.utc),
                  reverse=True)
    return [{"id": e["id"], "source": e.get("source"), "sender": e.get("sender"),
             "contact_name": e.get("contact_name"), "summary": e.get("summary"),
             "created_at": _iso(e["created_at"]), "triage_status": e.get("triage_status") or "pending",
             "waits": e["id"] in ids} for e in rows]


async def listening(now: Optional[datetime] = None) -> Dict[str, Any]:
    """``GET /api/display/listening``. "Needs you" is Today's rule
    (``today_service.events_waiting``), less the chats the owner has since written in —
    but a text Edward says they missed stays: they may have passed it over there."""
    from sqlalchemy import desc, func, select

    from services import today_service
    from services.database import HeartbeatEventModel as E
    from services.database import async_session

    now = now or datetime.now(timezone.utc)
    waiting = await today_service.events_waiting(now)
    chats = {e["chat_identifier"] for e in waiting if e.get("chat_identifier")}
    async with async_session() as s:
        found = (await s.execute(select(E).where(E.is_from_user.isnot(True))
                                 .order_by(desc(E.created_at)).limit(LISTENING_ROWS))).scalars().all()
        newest = [{"id": r.id, "source": r.source, "sender": r.sender, "contact_name": r.contact_name,
                   "summary": r.summary, "created_at": r.created_at, "triage_status": r.triage_status} for r in found]
        wrote: Dict[str, datetime] = {}
        acted: set = set()
        if chats:
            wrote = dict((await s.execute(select(E.chat_identifier, func.max(E.created_at))
                                          .where(E.chat_identifier.in_(chats), E.is_from_user.is_(True))
                                          .group_by(E.chat_identifier))).all())
        if waiting:
            acted = set((await s.execute(select(E.id).where(
                E.id.in_([e["id"] for e in waiting]), E.user_acted_on_it.is_(True)))).scalars().all())
    return {"events": merge_listening(newest, [e for e in waiting
                                               if "missed" in e or (e["id"] not in acted and not answered(e, wrote))])}


def answered(e: Mapping[str, Any], wrote: Mapping[str, datetime]) -> bool:
    """The owner wrote in its chat after it came. Mail has no chat, so their reply
    there cannot be seen. Pure."""
    at, came = _utc(wrote.get(e.get("chat_identifier") or "")), _utc(e.get("created_at"))
    return at is not None and came is not None and at > came
