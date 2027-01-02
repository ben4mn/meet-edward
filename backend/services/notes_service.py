"""Edward's notes — what the templated services have to say, as inputs.

Why: the morning briefing, meeting prep, the open-loop nudge
and weekly patterns each rang the phone on their own schedule, and the
wake-up whisper buzzed it too. They are inputs, not voices. A note lands
on Today (as a need when it is time-sensitive, in the digest otherwise)
and in the next wake-up tick's signal pack; one judgment decides whether
anything reaches the phone.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import select

from services import question_card
from services.owner import owner_name, owner_text

logger = logging.getLogger(__name__)

# Two voices leave notes now: the mind (``leave_note`` tool) and the
# heartbeat's whispers. The templated services that used to are gone.
# Ideas: ``suggest_idea`` leaves a note of kind
# ``idea`` whose ``url`` is ``/chat?prompt=<prompt>``. It lives a week on
# Today's Ideas list — never a need, never a buzz.
IDEA_KIND = "idea"
IDEA_TTL_HOURS = 24 * 7
_TTL_HOURS = {
    "mind": 24,
    "whisper": 24,
    IDEA_KIND: IDEA_TTL_HOURS,
}
_DEFAULT_TTL_HOURS = 24
_BODY_CLIP = 220
# How a pack line marks a note that waits on the owner (model-facing).
NEEDS_OWNER_FLAG = owner_text(" · needs {OWNER}")


def ttl_hours_for(kind: str) -> int:
    return _TTL_HOURS.get(kind, _DEFAULT_TTL_HOURS)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _age(created_at: datetime, now: datetime) -> str:
    seconds = max(0, int((now - _aware(created_at)).total_seconds()))
    if seconds < 3600:
        return f"{max(1, seconds // 60)}m ago"
    if seconds < 48 * 3600:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


SHORT_ID_LEN = 8
MIN_PREFIX_LEN = 6


def short_note_id(note_id: Any) -> str:
    """The id a pack prints and ``tell_owner(resolve=…)`` takes back: the
    uuid's first 8 characters (stable; the full id works too). Pure."""
    return str(note_id or "")[:SHORT_ID_LEN]


def card_of(n: Any) -> Optional[Dict[str, Any]]:
    """The question a note asks (``question_card``; ``{}`` when it has no choices), or None when it asks nothing.
    Pure."""
    return question_card.load(getattr(n, "ask_json", None))


def closed_how(n: Any, now: datetime) -> Optional[str]:
    """How a note left Today, or None while it is open. Pure."""
    if getattr(n, "resolved_at", None) is not None:
        if getattr(n, "resolved_reason", None) == ANSWERED:
            said = ((card_of(n) or {}).get("answer") or {}).get("text")
            return f"{owner_name()} answered: {said}" if said else f"{owner_name()} answered it"
        said = (getattr(n, "resolution", None) or "").strip()
        return f"resolved by you: {said}" if said else "resolved by you"
    if getattr(n, "dismissed_at", None) is not None:
        return f"{owner_name()} pressed Done"
    exp = getattr(n, "expires_at", None)
    if exp is not None and _aware(exp) <= _aware(now):
        return "expired"
    return None


def format_notes_for_pack(notes: Iterable[Any], *, now: Optional[datetime] = None,
                          limit: Optional[int] = None) -> str:
    """One line per note for a wake-up signal pack; empty when there are none.

    Open notes first, each with its short ``note_id`` (``tell_owner(resolve=…)``
    takes one off Today); closed ones after, as history — how each closed, no
    id, never "needs the owner" (a resolved note read as open)."""
    now = now or datetime.now(timezone.utc)
    open_lines, closed_lines = [], []
    for n in notes:
        body = (n.body or "").strip().replace("\n", " ")
        if len(body) > _BODY_CLIP:
            body = body[: _BODY_CLIP - 1] + "…"
        head = f"- [{n.kind}] {_age(n.created_at, now)} · {(n.title or '').strip()} — {body}"
        how = closed_how(n, now)
        if how:
            closed_lines.append(f"{head} · closed: {how}")
            continue
        choices = question_card.inline(card_of(n) or {})
        flag = (f" · choices: {choices}" if choices else "") + (
            f" · needs {owner_name()}" if getattr(n, "needs_you", False) else "")
        nid = f" (note_id: {short_note_id(n.id)})" if getattr(n, "id", None) else ""
        open_lines.append(f"{head}{flag}{nid}")
    lines = open_lines + closed_lines
    return "\n".join(lines[:limit] if limit else lines)


def iso_z(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return _aware(dt).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def note_dict(n: Any) -> dict:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "href": n.url or "/today",
        "needs_you": bool(getattr(n, "needs_you", False)),
        "created_at": iso_z(n.created_at),
        "expires_at": iso_z(getattr(n, "expires_at", None)),
        "resolved": getattr(n, "resolved_reason", None),
        "resolution": getattr(n, "resolution", None),
        # The task an update is about: Today folds a waiting
        # question's own note into the task's card.
        "pursuit_id": getattr(n, "pursuit_id", None),
        # What it asks, as every client draws it; None: nothing.
        "ask": (question_card.public(n.id, n.body, card, asked_at=iso_z(n.created_at))
                if (card := card_of(n)) is not None else None),
    }


async def leave_note(
    *,
    kind: str,
    title: str,
    body: str,
    url: Optional[str] = None,
    needs_you: bool = False,
    ttl_hours: Optional[float] = None,
    pursuit_id: Optional[str] = None,
    note_id: Optional[str] = None,
    ask: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Persist one note. Never raises — a note that cannot be written is logged.
    ``pursuit_id``: the task an update is about. ``ask``: it asks the owner
    something, with these choices (``question_card``; ``{}`` for none);
    ``note_id`` is the question's id when the caller already named it."""
    try:
        from services.database import EdwardNoteModel, async_session

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        ttl = ttl_hours if ttl_hours is not None else ttl_hours_for(kind)
        note_id = note_id or str(uuid.uuid4())
        async with async_session() as session:
            session.add(EdwardNoteModel(
                id=note_id,
                kind=kind[:40],
                title=(title or "")[:200],
                body=(body or "")[:4000],
                url=url,
                needs_you=bool(needs_you),
                created_at=now,
                expires_at=now + timedelta(hours=ttl),
                pursuit_id=(str(pursuit_id)[:64] if pursuit_id else None),
                ask_json=(json.dumps(ask, ensure_ascii=False) if ask is not None else None),
            ))
            await session.commit()
        print(f"[note] {kind} · {title!r}" + (" (needs the owner)" if needs_you else ""))
        return note_id
    except Exception as exc:  # noqa: BLE001
        logger.warning("note write failed (%s): %s", kind, exc)
        return None


async def recent_notes(*, hours: float = 24, limit: int = 30, unexpired_only: bool = False) -> list[Any]:
    """Newest first. Empty on any failure so a feed or a pack still builds."""
    try:
        from services.database import EdwardNoteModel, async_session

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        cutoff = now - timedelta(hours=hours)
        async with async_session() as session:
            stmt = select(EdwardNoteModel).where(EdwardNoteModel.created_at > cutoff)
            if unexpired_only:
                stmt = stmt.where(EdwardNoteModel.expires_at > now)
            stmt = stmt.order_by(EdwardNoteModel.created_at.desc()).limit(limit)
            return list((await session.execute(stmt)).scalars().all())
    except Exception as exc:  # noqa: BLE001
        logger.warning("note read failed: %s", exc)
        return []


async def recent_notes_text(*, hours: float = 24, limit: int = 12) -> str:
    # Read wider than we print: open notes lead, so an open one is never
    # pushed out of the pack by a day of closed ones.
    return format_notes_for_pack(await recent_notes(hours=hours, limit=limit * 4), limit=limit)


async def dismiss_notes(note_id: str, also: Iterable[str] = ()) -> Optional[int]:
    """The owner pressed "Done" on a note card: the note — and
    the rest of its card, ``also`` — leave Today now (expire). None when
    ``note_id`` is no note; otherwise how many were live and now are not.
    The rows stay: the next wake's pack still reads the last day of notes."""
    from services.database import EdwardNoteModel, async_session

    ids = [note_id] + [str(i) for i in also if i and str(i) != note_id][:50]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as session:
        rows = list((await session.execute(
            select(EdwardNoteModel).where(EdwardNoteModel.id.in_(ids))
        )).scalars().all())
        if not any(n.id == note_id for n in rows):
            return None
        dismissed = 0
        for n in rows:
            if n.expires_at is None or n.expires_at > now:
                n.expires_at = now
                dismissed += 1
            # A dismissal, not an expiry: the noticing ladder
            # demotes a category only on the owner's explicit "Done". The first
            # press is the one that counts.
            if getattr(n, "dismissed_at", None) is None:
                n.dismissed_at = now
        await session.commit()
    print(f"[note] dismissed {dismissed} from Today")
    return dismissed


# ------------------------------------------------------- resolving --
#
# Why: a note asking the owner something would stay "Wants you" after they had
# answered. Code does the plumbing — the owner's
# own turn in the thread the note opened, or their own message in the chat the
# noticing behind it was about, after the note was left. What needs judgement
# (they booked it, a calendar event covers it) is Edward's:
# ``tell_owner(resolve=<note id>)``. A resolution expires the note (off Today)
# and is never the owner's "Done": ``dismissed_at`` stays theirs alone.

RESOLVE_LOOKBACK_DAYS = 7
TAP_WINDOW = timedelta(minutes=2)  # a tapped answer's turn starts within seconds of it
ANSWERED = "answered"
BY_EDWARD = "edward"


def thread_of(url: Optional[str]) -> Optional[str]:
    """The chat a ``/chat?c=<id>`` link opens, or None. Pure."""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return None
    if parts.path.rstrip("/") != "/chat":
        return None
    return (parse_qs(parts.query).get("c") or [None])[0] or None


def _resolve(n: Any, now: datetime, reason: str) -> None:
    n.resolved_at = now
    n.resolved_reason = reason
    if n.expires_at is None or n.expires_at > now:
        n.expires_at = now


async def resolve_answered(now: Optional[datetime] = None) -> Dict[str, int]:
    """Resolve every live note the owner has answered since it was left. Code only,
    for the ``*/5`` sweep; idempotent. ``{"live": n, "resolved": m}``."""
    from sqlalchemy import and_, func, or_

    from services.database import (
        EdwardNoteModel,
        HeartbeatEventModel,
        NoticingModel,
        TurnLogModel,
        async_session,
    )
    from services.llm_spend import OWNER_TURN_SOURCES

    now_n = _aware(now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)
    since = now_n - timedelta(days=RESOLVE_LOOKBACK_DAYS)
    resolved = 0
    async with async_session() as session:
        notes = list((await session.execute(select(EdwardNoteModel).where(
            EdwardNoteModel.created_at > since,
            EdwardNoteModel.kind != IDEA_KIND,
            EdwardNoteModel.resolved_at.is_(None),
            EdwardNoteModel.dismissed_at.is_(None),
            or_(EdwardNoteModel.expires_at.is_(None), EdwardNoteModel.expires_at > now_n),
        ))).scalars().all())
        if not notes:
            return {"live": 0, "resolved": 0}

        # The owner's own turn in the thread a note opened. Not for a card with
        # choices: it waits for one of them, or for Edward, who reads what
        # The owner wrote there (``question_service``).
        threads = {n.id: t for n in notes if (t := thread_of(n.url)) and not (card_of(n) or {}).get("choices")}
        last_turn: Dict[str, datetime] = {}
        if threads:
            rows = (await session.execute(
                select(TurnLogModel.conversation_id, func.max(TurnLogModel.started_at))
                .where(TurnLogModel.conversation_id.in_(set(threads.values())),
                       TurnLogModel.source.in_(OWNER_TURN_SOURCES),
                       TurnLogModel.started_at > since)
                .group_by(TurnLogModel.conversation_id))).all()
            last_turn = {cid: at for cid, at in rows if at is not None}
        # A tap on one card is the owner's turn in its thread too: it answers that
        # card, not another question left beside it.
        tapped: Dict[str, List[datetime]] = {}
        if last_turn:
            for raw in (await session.execute(select(EdwardNoteModel.ask_json).where(
                    EdwardNoteModel.ask_json.is_not(None), EdwardNoteModel.resolved_at > since))).scalars():
                said = (question_card.load(raw) or {}).get("answer") or {}
                if said.get("thread") in last_turn and said.get("at"):
                    tapped.setdefault(said["thread"], []).append(
                        datetime.fromisoformat(said["at"].replace("Z", "")))

        # The owner's own message in the chat the noticing behind a note was about.
        chats: Dict[str, str] = {}
        for note_id, chat in (await session.execute(
                select(NoticingModel.note_id, NoticingModel.chat_identifier).where(
                    NoticingModel.note_id.in_([n.id for n in notes]),
                    NoticingModel.chat_identifier.is_not(None)))).all():
            if note_id and chat:
                chats[note_id] = chat
        last_mine: Dict[str, datetime] = {}
        if chats:
            rows = (await session.execute(
                select(HeartbeatEventModel.chat_identifier, func.max(HeartbeatEventModel.created_at))
                .where(and_(HeartbeatEventModel.chat_identifier.in_(set(chats.values())),
                            HeartbeatEventModel.is_from_user.is_(True),
                            HeartbeatEventModel.created_at > since))
                .group_by(HeartbeatEventModel.chat_identifier))).all()
            last_mine = {chat: at for chat, at in rows if at is not None}

        for n in notes:
            made = n.created_at or since
            turn = last_turn.get(threads.get(n.id, ""))
            if turn is not None and n.ask_json and any(abs(turn - at) < TAP_WINDOW for at in
                                                       tapped.get(threads[n.id], ())):
                turn = None
            mine = last_mine.get(chats.get(n.id, ""))
            if (turn is not None and turn > made) or (mine is not None and mine > made):
                _resolve(n, now_n, ANSWERED)
                resolved += 1
        if resolved:
            await session.commit()
    if resolved:
        print(f"[note] {resolved} answered — off Today")
    return {"live": len(notes), "resolved": resolved}


class AmbiguousNoteId(LookupError):
    """A short id that more than one note starts with; ``matches`` names them."""

    def __init__(self, prefix: str, matches: List[Any]):
        self.matches = matches
        named = "; ".join(f"{n.id} ({(n.title or '').strip() or 'untitled'})" for n in matches[:5])
        super().__init__(f"{len(matches)} notes start with {prefix!r}: {named}")


async def resolve_note(note_id: str, reason: str = BY_EDWARD, outcome: Optional[str] = None) -> Optional[bool]:
    """Edward took one of his notes off Today (``tell_owner(resolve=…)``), by
    its full id or the short one the pack prints, keeping ``outcome`` on the
    row. None when there is no such note; False when it was already off
    Today; True when it resolved now. Raises ``AmbiguousNoteId`` when a short
    id matches more than one note. Never a delete, never the owner's "Done"."""
    from services.database import EdwardNoteModel, async_session

    key = str(note_id or "").strip()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as session:
        n = await session.get(EdwardNoteModel, key) if key else None
        if n is None and len(key) >= MIN_PREFIX_LEN:
            matches = list((await session.execute(
                select(EdwardNoteModel).where(EdwardNoteModel.id.startswith(key, autoescape=True))
                .order_by(EdwardNoteModel.created_at.desc()).limit(6))).scalars().all())
            if len(matches) > 1:
                raise AmbiguousNoteId(key, matches)
            n = matches[0] if matches else None
        if n is None:
            return None
        if n.resolved_at is not None or n.dismissed_at is not None or (
                n.expires_at is not None and n.expires_at <= now):
            return False
        _resolve(n, now, reason)
        said = " ".join((outcome or "").split())
        if said:
            n.resolution = said[:300]
        await session.commit()
    print(f"[note] resolved by {reason}: {note_id}")
    return True


async def answered(note_id: str, card: Dict[str, Any]) -> None:
    """The owner answered the question this note asks (``question_service``): what
    he said is kept on it and it leaves Today, with the older questions Today
    folds into the same card (same title, no choices of their own, not about
    a task: those all bear its title and are cards of their own)."""
    from sqlalchemy import func

    from services.database import EdwardNoteModel, async_session

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as session:
        n = await session.get(EdwardNoteModel, note_id)
        if n is None:
            return
        n.ask_json = json.dumps(card, ensure_ascii=False)
        _resolve(n, now, ANSWERED)
        if not card.get("choices") and n.pursuit_id is None:
            for twin in (await session.execute(select(EdwardNoteModel).where(
                    EdwardNoteModel.needs_you.is_(True), EdwardNoteModel.id != n.id,
                    EdwardNoteModel.pursuit_id.is_(None),
                    func.lower(EdwardNoteModel.title) == (n.title or "").lower(),
                    EdwardNoteModel.created_at <= n.created_at, EdwardNoteModel.resolved_at.is_(None),
                    EdwardNoteModel.dismissed_at.is_(None)))).scalars():
                if not (card_of(twin) or {}).get("choices"):
                    _resolve(twin, now, ANSWERED)
        await session.commit()


async def resolve_for_pursuit(pursuit_id: str, reason: str = ANSWERED, *, question: Optional[str] = None) -> int:
    """A pursuit's live needs-you notes leave Today; with ``question``, only
    the one that asked it. Returns how many."""
    from services.database import EdwardNoteModel, async_session

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as session:
        notes = list((await session.execute(select(EdwardNoteModel).where(
            EdwardNoteModel.pursuit_id == str(pursuit_id),
            EdwardNoteModel.needs_you.is_(True),
            EdwardNoteModel.resolved_at.is_(None),
            EdwardNoteModel.dismissed_at.is_(None),
            *([EdwardNoteModel.body == question] if question else [])))).scalars().all())
        for n in notes:
            _resolve(n, now, reason)
        if notes:
            await session.commit()
    return len(notes)


# ---------------------------------------------------------------- ideas --
