"""What came of it — implicit learning.

Not asking for feedback: learning from what the owner does. Each of Edward's own outward acts in the last week is
joined to what the owner (or the person he wrote to) did next, from signals that
are already recorded. Nothing here asks anyone anything.

Acts (``collect``):

* ``tell_owner`` — ``ledger_events`` ``kind="reach"`` rows from his own turns
  (not the owner's asks, not code-templated notices), with the ``push_log`` and
  ``edward_notes`` rows they name;
* purposeful sends — ``kind="reach"``, ``source="purpose"``;
* his phone calls, placed and answered (``calls``): who, what for
  (a caller's: what was said), how it ended, whether it did its job;
* the texts he sent people from his own wakes, and his chime-ins
  (``imessage_outgoing_sends``);
* documents he saved in his own threads (``edward-*``; never the
  ``Edward: …`` spine documents);
* widgets under ``~/edward-home/widgets/`` (``made_service``).

Signals (``Signals``): the push opened (``push_log.opened_at``); the owner's own
turn in the thread the push or note opened (``turn_log``); "Try it" /
"Not now" / an action on the note (``user_signals`` by note id); "Done"
(``edward_notes.dismissed_at``); the recipient replying after a send
(``heartbeat_events``); the owner's own iMessage line naming a widget or
document (``mentions``). What is **not** recorded and so not used: the owner
opening a widget or document (``documents.access_count`` counts Edward's
reads too), a screen show being seen (``screen_state`` keeps only the
current show), the owner's words in the app's chat (only in checkpoints), and
the owner doing the thing himself.

``came_of`` and ``pack_lines`` are pure; ``collect`` is the I/O.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse
from services.owner import owner_name

OUTCOME_DAYS = 7
QUIET_DAYS = 2                      # nothing within this long reads as passed by
MAX_OUTCOME_LINES = 12
MAX_ACTS = 60
WHAT_CHARS = 90
# Messages read per day of the window, the newest first: read oldest first,
# a busy week left today's replies out.
MAX_LINES_A_DAY = 500
ONE_SEND = timedelta(minutes=2)     # a text and the ``purpose`` row saying why it went are one act
NAMES_WAIT_S = 0.5                  # Contacts; past it a line shows the number
GROUP_LOOKBACK = timedelta(days=14)  # who writes in a group with no name, a quiet one's people included
GROUP_NAMES = 3

# Reach origins that are not Edward's own initiative: the owner asked, or code
# templated it (pings, care, spend, fallback), or someone at the hub.
ASKED_OF_HIM = ("owner", "ping:owner", "ping:other")
NOT_HIS_OWN = (*ASKED_OF_HIM, "care", "spend", "credit", "fallback", "hub", "surfaces", "other")
DELIVERED = ("push", "note", "downgraded", "sent")
OWNER_TURN_SOURCES = ("chat", "voice", "widget", "alexa", "ping_owner")
SPINE_PREFIX = "Edward:"

_STOP = frozenset("about after again their there these those which while would could should where your yours "
                  "today tonight tomorrow things thing first ideas about with from that this what when".split())


@dataclass(frozen=True)
class Act:
    kind: str                         # note | push | send | call | call_in | widget | document
    at: datetime                      # aware UTC
    what: str
    source: str = ""                  # the wake (or origin) it came from
    chat: Optional[str] = None        # a send's recipient, a call's number
    who: Optional[str] = None
    asked_in: Optional[str] = None    # the chat a call was asked for in


@dataclass(frozen=True)
class Signals:
    push_opened_at: Optional[datetime] = None
    thread_reply_at: Optional[datetime] = None
    note_tried_at: Optional[datetime] = None
    note_passed_at: Optional[datetime] = None
    note_dismissed_at: Optional[datetime] = None
    # The owner answered the note, on its card or in the chat it is about.
    note_answered_at: Optional[datetime] = None
    replies: Tuple[Tuple[datetime, str], ...] = ()
    owner_mentioned_at: Optional[datetime] = None
    # A text: whether it reached them (``imessage_read_state.arrival``).
    arrival: Optional[Tuple[str, str]] = None
    # A call: answered | voicemail | no_answer | failed | running, its length, his own review.
    call_ended: Optional[str] = None
    call_s: Optional[int] = None
    goal_met: Optional[bool] = None


# ------------------------------------------------------------------ pure --

def _clock() -> datetime:
    from services import timezone_utils  # the one clock

    return timezone_utils.now_utc()


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _when(dt: datetime) -> str:
    """"Thu 2:05 pm" in the owner's zone."""
    try:
        from services.timezone_utils import utc_to_local

        local = utc_to_local(dt)
    except Exception:  # noqa: BLE001
        local = dt
    return f"{local:%a} {local.strftime('%-I:%M %p').lower()}"


def _call_came_of(act: Act, sig: Signals) -> Tuple[str, str]:
    """How a call ended and whether it did its job. A caller who didn't get
    what they rang for is not a call that went badly (a sales call). Pure."""
    short = {"no_answer": ("passed", "no answer"), "failed": ("passed", "it didn't go through"),
             "running": ("waiting", "no result yet")}.get(sig.call_ended or "")
    if short:
        return short
    from services.call_service import length_words

    status, words = "seen", str(sig.call_ended) + (f", {length_words(sig.call_s)}" if sig.call_s else "")
    if sig.goal_met is not None and act.kind == "call_in":
        status = "used" if sig.goal_met else "seen"
        words += f"; they {'got' if sig.goal_met else 'did not get'} what they rang for"
    elif sig.goal_met is not None:
        status = "used" if sig.goal_met else "passed"
        words += f"; goal {'' if sig.goal_met else 'not '}met"
    return status, words


def came_of(act: Act, sig: Signals, now: datetime, quiet_days: int = QUIET_DAYS) -> Tuple[str, str]:
    """``(status, words)``: status is ``used`` | ``seen`` | ``passed`` |
    ``waiting``. First match wins. Pure."""
    if sig.call_ended:
        return _call_came_of(act, sig)
    # Before the opening and the reply: an answer is both, and says more.
    if sig.note_answered_at:
        return "used", f"they answered it {_when(sig.note_answered_at)}"
    if sig.push_opened_at:
        return "used", f"they opened it {_when(sig.push_opened_at)}"
    if sig.thread_reply_at:
        return "used", f"they replied in the thread it opened {_when(sig.thread_reply_at)}"
    if sig.note_tried_at:
        return "used", f"they acted on it {_when(sig.note_tried_at)}"
    if sig.replies:
        at, who = sorted(sig.replies)[0]
        return "used", f"{who or 'they'} replied {_when(at)}"
    if sig.owner_mentioned_at:
        return "used", f"they brought it up {_when(sig.owner_mentioned_at)}"
    if sig.note_passed_at:
        return "passed", f"they tapped Not now {_when(sig.note_passed_at)}"
    if sig.note_dismissed_at:
        return "seen", f"they pressed Done on it {_when(sig.note_dismissed_at)}"
    state, arrived = sig.arrival or (None, "")
    if state in ("failed", "unsent", "no_receipt"):
        return "passed", arrived
    untracked = " (opening it is not tracked)" if act.kind in ("widget", "document") else ""
    if now - act.at >= timedelta(days=quiet_days):
        return "passed", f"nothing came of it in {quiet_days} days{untracked}{arrived and f' ({arrived})'}"
    return "waiting", f"nothing yet{untracked}{arrived and f' ({arrived})'}"


def _words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if len(w) >= 5 and w not in _STOP]


def mentions(title: str, text: str) -> bool:
    """Does ``text`` name the thing titled ``title``? Two of its distinctive
    words (5+ letters), or its one long word (7+). Pure."""
    keys = list(dict.fromkeys(_words(title)))
    if not keys:
        return False
    said = set(_words(text))
    if len(keys) == 1:
        return len(keys[0]) >= 7 and keys[0] in said
    return sum(1 for k in keys if k in said) >= 2


def _kind_label(act: Act) -> str:
    return {"note": f"note to {owner_name()}", "push": f"push to {owner_name()}", "send": f"message to {act.who or act.chat or '?'}",
            "call": f"call to {act.who or act.chat or '?'}",
            "call_in": f"call from {act.who or act.chat or 'a withheld number'}",
            "widget": "widget", "document": "document"}.get(act.kind, act.kind)


def act_line(act: Act, sig: Signals, now: datetime, chars: int = WHAT_CHARS) -> str:
    """One act and what came of it, without its time. Pure."""
    what = " ".join(str(act.what or "").split())[:chars]
    src = f" ({act.source})" if act.source and act.kind != "send" else ""
    said = f': "{what}"' if what else ""
    return f"{_kind_label(act)}{src}{said} — {came_of(act, sig, now)[1]}"


def pack_lines(pairs: Sequence[Tuple[Act, Signals]], now: datetime, limit: int = MAX_OUTCOME_LINES) -> List[str]:
    """The pack's outcome lines, newest act first, at most ``limit``. Pure."""
    lines: List[str] = []
    for act, sig in sorted(pairs or [], key=lambda p: p[0].at, reverse=True)[:limit]:
        lines.append(f"  - {_when(act.at)} · {act_line(act, sig, now)}")
    return lines


def failed_tap_line(created_at: datetime, detail: Dict[str, Any]) -> str:
    """A button of the owner's on Today that did not work (``user_signals``
    ``today_action_failed``), in words: he may still be waiting on it. Pure."""
    what = " ".join(str(detail.get("action") or "a button").replace("_", " ").split())
    card = " ".join(str(detail.get("need_kind") or "").replace("_", " ").split())
    why = " ".join(str(detail.get("error") or "").split())[:WHAT_CHARS]
    return (f"  - {_when(_aware(created_at))} · {owner_name()} tapped \"{what}\" on Today" + (f" ({card})" if card else "")
            + " and it failed" + (f": {why}" if why else ""))


def tally(pairs: Sequence[Tuple[Act, Signals]], now: datetime) -> Dict[str, int]:
    """How many acts, and how many of each status. Pure."""
    out = {"acts": 0, "used": 0, "passed": 0, "seen": 0, "waiting": 0}
    for act, sig in pairs or []:
        out["acts"] += 1
        out[came_of(act, sig, now)[0]] += 1
    return out


# ------------------------------------------------------------------- I/O --

def _naive(dt: datetime) -> datetime:
    return _aware(dt).replace(tzinfo=None)


def _thread_of(url: Optional[str]) -> Optional[str]:
    try:
        return (parse_qs(urlparse(url or "").query).get("c") or [None])[0]
    except ValueError:
        return None


def _detail(raw: Optional[str]) -> Dict[str, Any]:
    try:
        out = json.loads(raw or "{}")
        return out if isinstance(out, dict) else {}
    except (TypeError, ValueError):
        return {}


async def _names(handles: Sequence[Optional[str]]) -> Dict[str, str]:
    from services import call_service

    try:
        return await asyncio.wait_for(asyncio.shield(call_service.names_for(handles)), NAMES_WAIT_S)
    except Exception:  # noqa: BLE001 — a name is decoration
        return {}


async def _group_names(chats: Sequence[str], since: datetime) -> Dict[str, str]:
    """Each group chat, by its ``chat_key``, in words: its name, or else who
    writes in it. Most have no name, and
    without one his texts to them all read "message to a group"."""
    from sqlalchemy import select

    from services.contact_identity_service import sender_label
    from services.database import HeartbeatEventModel as Line
    from services.database import async_session
    from services.pings.hooks import chat_key

    names = {chat_key(c): "a group" for c in chats}
    if not names:
        return {}
    async with async_session() as s:
        rows = (await s.execute(
            select(Line.chat_identifier, Line.chat_name, Line.is_from_user, Line.contact_name, Line.display_label,
                   Line.sender).distinct()
            .where(Line.chat_identifier.in_({*chats, *names}), Line.created_at >= since - GROUP_LOOKBACK))).all()
    for key in names:
        here = [r for r in rows if chat_key(r.chat_identifier) == key]
        who = sorted({sender_label(r) for r in here if not r.is_from_user} - {""})
        if len(who) > GROUP_NAMES:
            who[GROUP_NAMES:] = [f"{len(who) - GROUP_NAMES} more"]
        if who:
            names[key] = "the group with " + " and ".join(p for p in (", ".join(who[:-1]), who[-1]) if p)
        names[key] = next((r.chat_name for r in here if r.chat_name), names[key])
    return names


async def _calls(since: datetime, most: int = MAX_ACTS) -> List[Tuple[Act, Signals]]:
    """His phone calls, placed and answered. Never a call's private
    ``context`` or ``reason``: what he knew and why is not what he did."""
    from sqlalchemy import select

    from services import call_answer, call_service
    from services.database import CallModel, async_session

    async with async_session() as s:
        rows = (await s.execute(select(CallModel).where(CallModel.created_at >= since)
                                .order_by(CallModel.created_at.desc()).limit(most))).scalars().all()
    names = await _names([r.to_number for r in rows])
    out: List[Tuple[Act, Signals]] = []
    for r in rows:
        row, rang = call_service._row_dict(r), r.direction == call_service.INBOUND
        asked = call_service._asked(row) or {}
        out.append((Act(kind="call_in" if rang else "call", at=_aware(r.created_at),
                        what=(r.summary or "(no summary)") if rang else (r.goal or "(no goal recorded)"),
                        source="" if rang else (r.wake_reason or r.source or ""), chat=r.to_number,
                        who=f"{owner_name()}" if r.source == call_answer.SOURCE_OWNER else names.get(r.to_number),
                        asked_in=asked.get("chat_identifier")),
                    Signals(call_ended=call_service._kind(row), call_s=r.duration_s,
                            goal_met=r.goal_met)))
    return out


async def _texts(since: datetime, lines: Sequence[Any], asked: bool, most: int = MAX_ACTS) -> List[Tuple[Act, Signals]]:
    """The texts he sent people. Never his side of the owner's own chat, nor a line
    code sent for him. The send ledger keeps a hash, not the words, so they are
    quoted from the message as it came back, and only when it hashes to the one
    he sent (a few were stored misread)."""
    from sqlalchemy import and_, or_, select

    from services import owner_channel, imessage_read_state, imessage_sent
    from services.database import ImessageOutgoingSendModel as Sent
    from services.database import async_session
    from services.imessage_service import AUTONOMOUS_SOURCES
    from services.pings.hooks import chat_key
    from services.thought_journal import _unsigned

    his = Sent.purpose.in_(("tool", "reply", "proactive_reply")) if asked else or_(
        Sent.purpose == "proactive_reply", and_(Sent.purpose == "tool", Sent.turn_source.in_(AUTONOMOUS_SOURCES)))
    async with async_session() as s:
        sent = (await s.execute(select(Sent).where(Sent.ok.is_(True), Sent.sent_at >= _aware(since), his)
                                .order_by(Sent.sent_at.desc()).limit(most))).scalars().all()
    if not sent:
        return []
    owners = {chat_key(h) for h in await owner_channel._owner_handles()}
    names = await _names([r.chat_identifier for r in sent])
    came_back = {ln.source_id: _detail(ln.raw_data) for ln in lines if ln.is_from_user}
    raws = {r.id: came_back.get(f"imessage:{r.message_rowid}", {}) for r in sent}
    groups = await _group_names([r.chat_identifier for r in sent if raws[r.id].get("is_group")
                                 or chat_key(r.chat_identifier).startswith("chat")], since)
    landed = await asyncio.to_thread(imessage_read_state.arrivals, [r.message_rowid for r in sent if r.message_rowid])
    said_in: Dict[str, List[Any]] = {}
    for ln in lines:
        if not ln.is_from_user:
            said_in.setdefault(chat_key(ln.chat_identifier or ln.sender), []).append(ln)
    out: List[Tuple[Act, Signals]] = []
    for r in sent:
        at, key, raw = _aware(r.sent_at), chat_key(r.chat_identifier), raws[r.id]
        if not key or key in owners or raw.get("owner_direct"):
            continue
        text = str(raw.get("full_text") or "")
        exact = bool(text) and imessage_sent.text_hash(text) == r.text_norm_hash
        out.append((Act(kind="send", at=at, what=_unsigned(text) if exact else "(text not recorded)",
                        source=r.turn_source or r.purpose or "", chat=r.chat_identifier,
                        who=groups.get(key) or names.get(r.chat_identifier)),
                    Signals(arrival=landed.get(r.message_rowid), replies=tuple(sorted(
                        (_aware(x.created_at), x.contact_name or x.display_label or x.sender or "")
                        for x in said_in.get(key, []) if _aware(x.created_at) > at))[:3])))
    return out


async def collect(now: Optional[datetime] = None, days: float = OUTCOME_DAYS, *,
                  asked: bool = False, most: int = MAX_ACTS) -> List[Tuple[Act, Signals]]:
    """Every own act in the last ``days`` with what came of it. ``asked`` adds
    the notes, texts and documents somebody asked him for (``recent_self``:
    what he just did, whoever's idea it was). ``most`` is how many of each
    kind are read (``look_back`` looks further than a pack does)."""
    from sqlalchemy import select

    from services.database import (DocumentModel, EdwardNoteModel, HeartbeatEventModel, LedgerEventModel,
                                   PushLogModel, TurnLogModel, UserSignalModel, async_session)

    now = _aware(now) or _clock()
    since = _naive(now - timedelta(days=days))
    async with async_session() as s:
        reach = (await s.execute(select(LedgerEventModel).where(
            LedgerEventModel.kind == "reach", LedgerEventModel.created_at >= since,
            LedgerEventModel.outcome.in_(DELIVERED),
            LedgerEventModel.source.notin_([o for o in NOT_HIS_OWN if not (asked and o in ASKED_OF_HIM)]))
            .order_by(LedgerEventModel.created_at.desc()).limit(most))).scalars().all()
        details = {r.id: _detail(r.detail_json) for r in reach}
        push_ids = {d.get("push_log_id") for d in details.values() if d.get("push_log_id")}
        note_ids = {d.get("note_id") for d in details.values() if d.get("note_id")}
        pushes = {p.id: p for p in (await s.execute(select(PushLogModel).where(
            PushLogModel.id.in_(push_ids or {""})))).scalars().all()}
        notes = {n.id: n for n in (await s.execute(select(EdwardNoteModel).where(
            EdwardNoteModel.id.in_(note_ids or {""})))).scalars().all()}
        note_signals = (await s.execute(select(UserSignalModel).where(
            UserSignalModel.ref_id.in_(note_ids or {""}),
            UserSignalModel.kind.in_(("idea_tried", "idea_dismissed", "today_action"))))).scalars().all()
        owner_turns = (await s.execute(select(TurnLogModel.conversation_id, TurnLogModel.started_at).where(
            TurnLogModel.source.in_(OWNER_TURN_SOURCES), TurnLogModel.started_at >= since))).all()
        docs = (await s.execute(select(DocumentModel.title, DocumentModel.created_at,
                                       DocumentModel.source_conversation_id).where(
            DocumentModel.created_at >= since,
            DocumentModel.source_conversation_id.like("%" if asked else "edward-%"))
            .order_by(DocumentModel.created_at.desc()).limit(max(20, most // 3)))).all()
        lines = (await s.execute(select(HeartbeatEventModel).where(
            HeartbeatEventModel.created_at >= since).order_by(HeartbeatEventModel.created_at.desc())
            .limit(int(MAX_LINES_A_DAY * days)))).scalars().all()[::-1]

    turns_by_thread: Dict[str, List[datetime]] = {}
    for cid, at in owner_turns:
        if cid and at:
            turns_by_thread.setdefault(cid, []).append(_aware(at))
    sig_by_note: Dict[str, List[Any]] = {}
    for sg in note_signals:
        sig_by_note.setdefault(str(sg.ref_id), []).append(sg)

    from services.mind_service import event_text, has_edward_signature

    owner_lines: List[Tuple[datetime, str]] = []
    others: List[Any] = []
    for ln in lines:
        if ln.is_from_user:
            text = event_text(ln)
            if text and not has_edward_signature(text):
                owner_lines.append((_aware(ln.created_at), text))
        else:
            others.append(ln)

    def first_after(times: Sequence[datetime], at: datetime) -> Optional[datetime]:
        later = [t for t in times if t and t > at]
        return min(later) if later else None

    def mentioned(title: str, at: datetime) -> Optional[datetime]:
        return next((t for t, text in owner_lines if t > at and mentions(title, text)), None)

    out: List[Tuple[Act, Signals]] = []
    for r in reach:
        at = _aware(r.created_at)
        d = details[r.id]
        if r.source == "purpose":
            chat = r.ref_id or ""
            act = Act(kind="send", at=at, what=r.reason or "(no purpose recorded)", source="purpose", chat=chat,
                      who=d.get("who"))
            replies = tuple(sorted((_aware(x.created_at), x.contact_name or x.display_label or x.sender or "")
                                   for x in others if _aware(x.created_at) > at
                                   and chat and chat in (x.chat_identifier, x.sender)))[:3]
            out.append((act, Signals(replies=replies)))
            continue
        push = pushes.get(d.get("push_log_id") or "")
        note = notes.get(d.get("note_id") or "")
        kind = "push" if push is not None and d.get("channel") == "push" else "note"
        what = (note.title if note is not None else None) or (push.title if push is not None else None) \
            or (push.body if push is not None else None) or r.reason or "(untitled)"
        threads = {t for t in (_thread_of(push.url) if push is not None else None,
                               push.conversation_id if push is not None else None,
                               _thread_of(note.url) if note is not None else None) if t}
        reply_at = None
        for t in threads:
            got = first_after(turns_by_thread.get(t, []), at)
            if got and (reply_at is None or got < reply_at):
                reply_at = got
        tried = passed = None
        for sg in sig_by_note.get(str(note.id) if note is not None else "", []):
            sat = _aware(sg.created_at)
            if sg.kind == "idea_dismissed":
                passed = passed or sat
            else:
                tried = tried or sat
        out.append((Act(kind=kind, at=at, what=what, source=r.source),
                    Signals(push_opened_at=_aware(push.opened_at) if push is not None and push.opened_at else None,
                            thread_reply_at=reply_at, note_tried_at=tried, note_passed_at=passed,
                            note_dismissed_at=_aware(note.dismissed_at) if note is not None and note.dismissed_at
                            else None,
                            note_answered_at=_aware(note.resolved_at) if note is not None and note.resolved_at
                            and getattr(note, "resolved_reason", None) == "answered" else None)))

    try:
        out += await _calls(since, most)
    except Exception as exc:  # noqa: BLE001 — one source down leaves the rest
        print(f"[outcomes] calls unavailable: {type(exc).__name__}: {exc}")
    try:
        texts = await _texts(since, lines, asked, most)
        from services.pings.hooks import chat_key

        def is_text(a: Act) -> bool:
            return a.source == "purpose" and any(chat_key(t.chat) == chat_key(a.chat) and abs(t.at - a.at) <= ONE_SEND
                                                 for t, _ in texts)

        out = [p for p in out if not is_text(p[0])] + texts
    except Exception as exc:  # noqa: BLE001
        print(f"[outcomes] texts unavailable: {type(exc).__name__}: {exc}")

    for title, created, _cid in docs:
        if not title or title.startswith(SPINE_PREFIX):
            continue
        at = _aware(created)
        out.append((Act(kind="document", at=at, what=title, source="saved"),
                    Signals(owner_mentioned_at=mentioned(title, at))))

    try:
        from services import made_service
        from services.computer.home import edward_home

        # Never create the folder from here (list_widgets would): read only.
        widgets = made_service.list_widgets() if (edward_home() / "widgets").is_dir() else []
        for w in widgets:
            at = _aware(datetime.fromisoformat(w.modified_at.replace("Z", "+00:00")))
            if at >= _aware(since):
                out.append((Act(kind="widget", at=at, what=w.title or w.name, source="made"),
                            Signals(owner_mentioned_at=mentioned(w.title or w.name, at))))
    except Exception as exc:  # noqa: BLE001 — a missing widgets dir is not an error
        print(f"[outcomes] widgets unavailable: {type(exc).__name__}: {exc}")
    return out


# ---------------------------------------------------------------- growth --
# ``/api/health/report`` → ``proactivity.growth``: the last 7
# days against the 7 before. Counts only — the expected shape is a curve
# that rises over weeks; a quiet day is not an alarm.

GROWTH_DAYS = 7
NOT_OWN_WAKES = ("speak", "surfaces", "mention")


def _z(dt: Optional[datetime]) -> Optional[str]:
    return _aware(dt).isoformat().replace("+00:00", "Z") if dt is not None else None


def compose_growth(*, wakes: Sequence[Dict[str, Any]], sends: Sequence[datetime],
                   pairs: Sequence[Tuple[Act, Signals]], skills_count: int, skills_new: int,
                   playbook_updated_at: Optional[datetime], now: datetime,
                   days: int = GROWTH_DAYS) -> Dict[str, Any]:
    """The growth block from his own wakes (``{at, outcome, tools}``),
    purposeful sends' times and the outcome pairs. Pure."""
    now = _aware(now)
    edges = {"this_week": (now - timedelta(days=days), now),
             "last_week": (now - timedelta(days=2 * days), now - timedelta(days=days))}
    out: Dict[str, Any] = {}
    for name, (start, end) in edges.items():
        def inside(dt: Optional[datetime]) -> bool:
            dt = _aware(dt)
            return dt is not None and start < dt <= end

        mine = [w for w in wakes if inside(w.get("at"))]
        tools = {t for w in mine for t in (w.get("tools") or []) if t}
        block = {"own_wakes": len(mine), "acted": sum(1 for w in mine if w.get("outcome") == "acted"),
                 "distinct_tools": len(tools), "purposeful_sends": sum(1 for t in sends if inside(t))}
        block.update(tally([p for p in pairs if inside(p[0].at)], now))
        out[name] = block
    out["skills"] = {"count": int(skills_count), "new_this_week": int(skills_new)}
    out["playbook_updated_at"] = _z(playbook_updated_at)
    return out


async def growth(now: Optional[datetime] = None, days: int = GROWTH_DAYS) -> Dict[str, Any]:
    """The growth block, read from the ledger, the outcome join, his skills
    folder and the playbook document."""
    from sqlalchemy import select

    from services.database import DocumentModel, LedgerEventModel, async_session

    now = _aware(now) or _clock()
    since = _naive(now - timedelta(days=2 * days))
    async with async_session() as s:
        rows = (await s.execute(select(LedgerEventModel).where(
            LedgerEventModel.kind == "mind", LedgerEventModel.created_at >= since,
            LedgerEventModel.source.notin_(NOT_OWN_WAKES)))).scalars().all()
        sends = (await s.execute(select(LedgerEventModel.created_at).where(
            LedgerEventModel.kind == "reach", LedgerEventModel.source == "purpose",
            LedgerEventModel.outcome == "sent", LedgerEventModel.created_at >= since))).scalars().all()
        from services.mind_service import PLAYBOOK_DOC_TITLE
        from sqlalchemy import func

        playbook_at = (await s.execute(select(DocumentModel.updated_at).where(
            func.lower(DocumentModel.title) == PLAYBOOK_DOC_TITLE.lower())
            .order_by(DocumentModel.updated_at.desc()).limit(1))).scalar_one_or_none()
    from services.event_ledger import tool_names

    wakes = [{"at": _aware(r.created_at), "outcome": r.outcome,
              "tools": tool_names(_detail(r.detail_json).get("tools"))} for r in rows]
    pairs = await collect(now, days=2 * days)
    count = new = 0
    try:
        from services.computer.home import edward_home
        from services.mind_service import skill_files

        cutoff = (now - timedelta(days=days)).timestamp()
        for f in skill_files(edward_home()):
            count += 1
            new += 1 if f.stat().st_mtime > cutoff else 0
    except OSError:
        pass
    return compose_growth(wakes=wakes, sends=[_aware(t) for t in sends], pairs=pairs, skills_count=count,
                          skills_new=new, playbook_updated_at=playbook_at, now=now, days=days)
