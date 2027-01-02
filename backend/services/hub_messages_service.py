"""Messages on the household screen (2026-11-09).

Edward leaves a card on the hub's home for one person in the household
(``EDWARD_HOUSEHOLD``) or for everyone — a box arriving, a repair visit at
three — and they can leave one for each other. A card is not an alert: it never takes the screen over (that is
the canvas, ``hub_canvas_service``), it sits on the home page until whoever
it is for taps "Got it", and it ends on its own so the counter never fills
with last week.

One JSON row (``display_config`` id ``hub_messages``), so no migration.
Pure: ``make_message`` / ``visible`` / ``mark_seen`` / ``is_duplicate``.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

KINDS = ("note", "delivery", "reminder", "heads_up")
EVERYONE = "everyone"
DEFAULT_HOURS = 24
MAX_HOURS = 7 * 24
MAX_BODY = 280
MAX_TITLE = 60
MAX_STORED = 40
MAX_VISIBLE = 6
DEDUPE_MINUTES = 10
CONFIG_ID = "hub_messages"

_lock = asyncio.Lock()


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _person(value: Optional[str], allow_everyone: bool = True) -> str:
    from services.hub_who_service import hub_people, normalize_person

    v = (value or EVERYONE).strip().lower()
    if allow_everyone and v in (EVERYONE, "both", "all", "us", "household", "house", ""):
        return EVERYONE
    person = normalize_person(v)
    if person:
        return person.lower()
    raise ValueError(f"a message is for {', '.join(hub_people())} or {EVERYONE}, not {value!r}")


def make_message(*, body: str, title: Optional[str] = None, kind: str = "note", to: Optional[str] = None,
                 sender: str = "edward", seconds: int = 0, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = _utc(now or datetime.now(timezone.utc))
    text = " ".join((body or "").split())
    if not text:
        raise ValueError("a message needs a body")
    if len(text) > MAX_BODY:
        raise ValueError(f"a message is one or two sentences ({len(text)} > {MAX_BODY} characters)")
    try:
        secs = int(seconds or 0)
    except (TypeError, ValueError):
        raise ValueError("seconds must be an integer")
    life = timedelta(hours=DEFAULT_HOURS) if secs <= 0 else min(timedelta(seconds=secs), timedelta(hours=MAX_HOURS))
    from services.story_service import ICONS

    return {
        "id": uuid.uuid4().hex[:12],
        "title": " ".join((title or "").split())[:MAX_TITLE] or None,
        "body": text,
        "kind": kind if kind in KINDS else "note",
        # What it is about, in the icons his stories wear (2026-12-29).
        "icon": kind if kind in ICONS and kind not in KINDS else None,
        "to": _person(to),
        "sender": (sender or "edward").strip().lower()[:20] or "edward",
        "created_at": now.isoformat(),
        "expires_at": (now + life).isoformat(),
        "seen_by": [],
    }


def _audience(message: Dict[str, Any]) -> List[str]:
    from services.hub_who_service import hub_people

    return [p.lower() for p in hub_people()] if message.get("to") == EVERYONE else [message.get("to")]


def is_done(message: Dict[str, Any], now: datetime) -> bool:
    """Expired, or everyone it is for has tapped it."""
    try:
        if _utc(now) >= _utc(datetime.fromisoformat(message["expires_at"])):
            return True
    except (KeyError, ValueError, TypeError):
        return True
    seen = set(message.get("seen_by") or [])
    return all(p in seen for p in _audience(message))


def visible(messages: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    live = [m for m in messages if not is_done(m, now)]
    live.sort(key=lambda m: m.get("created_at") or "", reverse=True)
    return live[:MAX_VISIBLE]


def mark_seen(message: Dict[str, Any], person: Optional[str], now: datetime) -> Dict[str, Any]:
    """``person`` tapped "Got it". Someone outside the household (a
    sitter at the hub) clears it for the house."""
    try:
        who = [_person(person, allow_everyone=False)]
    except ValueError:
        who = _audience(message)
    seen = list(message.get("seen_by") or [])
    for p in who:
        if p not in seen:
            seen.append(p)
    return {**message, "seen_by": seen, "seen_at": _utc(now).isoformat()}


def is_duplicate(message: Dict[str, Any], existing: List[Dict[str, Any]]) -> bool:
    body = message["body"].lower()
    at = datetime.fromisoformat(message["created_at"])
    for other in existing:
        try:
            gap = abs((at - datetime.fromisoformat(other["created_at"])).total_seconds())
        except (KeyError, ValueError, TypeError):
            continue
        if other.get("body", "").lower() == body and other.get("to") == message["to"] and gap < DEDUPE_MINUTES * 60:
            return True
    return False


# ---- I/O ------------------------------------------------------------------

async def _load(session) -> List[Dict[str, Any]]:
    from services.database import DisplayConfigModel

    row = await session.get(DisplayConfigModel, CONFIG_ID)
    if row is None:
        return []
    try:
        data = json.loads(row.data or "[]")
    except json.JSONDecodeError:
        return []
    return [m for m in data if isinstance(m, dict)] if isinstance(data, list) else []


async def _save(session, messages: List[Dict[str, Any]], by: str) -> None:
    from services.database import DisplayConfigModel

    row = await session.get(DisplayConfigModel, CONFIG_ID)
    blob = json.dumps(messages[-MAX_STORED:])
    if row is None:
        session.add(DisplayConfigModel(id=CONFIG_ID, data=blob, updated_by=by))
    else:
        row.data = blob
        row.updated_by = by
    await session.commit()


async def current(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    from services.database import async_session

    async with async_session() as session:
        return visible(await _load(session), now or datetime.now(timezone.utc))


async def post(**kwargs) -> Dict[str, Any]:
    """Leave a card. The same words to the same person inside ten minutes
    answer the card already there (``duplicate: True``)."""
    from services.database import async_session

    message = make_message(**kwargs)
    async with _lock:
        async with async_session() as session:
            now = datetime.fromisoformat(message["created_at"])
            kept = [m for m in await _load(session) if not is_done(m, now)]
            if is_duplicate(message, kept):
                same = next(m for m in kept if m.get("body", "").lower() == message["body"].lower())
                return {**same, "duplicate": True}
            kept.append(message)
            await _save(session, kept, message["sender"])
    print(f"[hub-message] {message['sender']} → {message['to']} ({message['kind']})")
    return message


async def seen(message_id: str, person: Optional[str]) -> bool:
    from services.database import async_session

    now = datetime.now(timezone.utc)
    async with _lock:
        async with async_session() as session:
            messages = await _load(session)
            hit = False
            for i, m in enumerate(messages):
                if m.get("id") == message_id:
                    messages[i] = mark_seen(m, person, now)
                    hit = True
            if hit:
                await _save(session, messages, (person or "hub").lower())
    return hit
