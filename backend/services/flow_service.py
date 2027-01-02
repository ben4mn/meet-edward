"""One flow of records: the owner's chats and Edward's own thinking, newest first.

A conversation with the owner, a journal entry, and a wake that looked and
chose to do nothing are all the same kind of thing to the reader, so this
module reads them all into one shape. Nothing is copied: a record is a view of the row that already exists.

``kind`` of a record, and where it comes from:

* ``mine``   — a chat with the owner, and what he asked by text (``conversations``)
* ``own``    — Edward on his own: a journal entry, a scheduled turn, a wake
  that acted (``conversations``; ``ledger_events`` when it left no entry)
* ``rest``   — a wake that looked and left it alone (``ledger_events``)
* ``errand`` — something he works at over days (``pursuits``)
* ``other``  — him and somebody else: a friend's ``@Edward``, a phone call

``page`` is ``GET /api/flow``; ``record`` is one opened record that is not a
conversation (those open in the chat, which already shows his thinking and
tools); ``ask`` turns a wake into a thread the owner can talk to him in.

A wake's thinking is kept by ``keep_wake`` in ``wake_records`` for as long as
its ledger row. The wake threads themselves are trimmed within a day or two,
so reading it back from there would lose exactly the quiet ones.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

SHOWS = ("all", "mine", "own", "errands", "others", "solo")
#: What kind of thing a record is, for the Timeline's icons and filters:
#: a chat, something the owner asked for, a thought, something Edward
#: did, Edward with somebody else, a look that left it alone.
TYPES = ("chat", "request", "thought", "did", "people", "quiet")
MAX_FILTER_PAGES = 8
MAX_LIMIT = 100
LINE_MAX = 160
TITLE_MAX = 90
MAX_THOUGHTS = 40
MAX_THOUGHT_CHARS = 4000
MAX_THINKING_CHARS = 24_000
MAX_CLOSING_CHARS = 6000
# Housekeeping, not thinking: the pulse redraws screens, ``messages`` only
# hands a batch to the noticer.
NOT_RECORDS = ("surfaces", "messages")
_STAMP = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\]\s*")
_BOLD_HEADING = re.compile(r"^\s*\*\*([^*\n]+)\*\*\s*(?:\n+|$)")
_WHY = re.compile(r"\*\*Why\*\*\s*—\s*(.+)", re.S)
_NOTICED = re.compile(r"\*\*What I noticed\*\*\s*—\s*(.+?)(?:\n\n|$)", re.S)

Item = Dict[str, Any]


# ---- words (pure) ---------------------------------------------------------------------

def _flat(text: Any) -> str:
    return " ".join(str(text or "").replace("**", "").replace("__", "").split())


def clip(text: Any, limit: int) -> str:
    t = _flat(text)
    if len(t) <= limit:
        return t
    cut = t[: limit - 1]
    return (cut[: cut.rfind(" ")] if " " in cut else cut).rstrip(" ,;:.") + "…"


def split_note(note: Any) -> Tuple[str, str]:
    """A wake's closing note as (title, line): its first sentence, then the
    rest. "" for the line when the first sentence is all there is."""
    t = _flat(note)
    if t in ("", "(no note)"):
        return "", ""
    first = re.split(r"(?<=[.!?])\s+", t, maxsplit=1)
    return clip(first[0].rstrip("."), TITLE_MAX), clip(first[1], LINE_MAX) if len(first) > 1 else ""


def entry_line(narrative: Optional[str], reason: str) -> str:
    """The second line of a journal entry: what he decided, else what he
    noticed, else why he looked."""
    for rx in (_WHY, _NOTICED):
        m = rx.search(narrative or "")
        if m and _flat(m[1]):
            return clip(m[1], LINE_MAX)
    return reason


def with_name(name: Optional[str]) -> str:
    """ "Alex and me" — whose conversation it was, from Edward's side."""
    return f"{name} and me" if name else "Someone else and me"


def thought_blocks(texts: Iterable[Any], known: Any = None) -> List[Dict[str, Any]]:
    """His reasoning summaries as ``{type: thought, heading, text}``, each
    once, in order. A summary that looks like it holds a secret is hidden
    whole, as in the chat's own trace."""
    from services.graph import turn_trace

    out: List[Dict[str, Any]] = []
    seen, used = set(), 0
    for raw in texts or []:
        text = turn_trace._scrub(str(raw or "").strip(), known) or ""
        m = _BOLD_HEADING.match(text)
        heading, body = (m[1].strip(), text[m.end():].strip()) if m else (None, text)
        body = body[:MAX_THOUGHT_CHARS]
        if not (heading or body) or text in seen:
            continue
        used += len(body)
        if len(out) >= MAX_THOUGHTS or used > MAX_THINKING_CHARS:
            break
        seen.add(text)
        out.append({"type": "thought", "heading": heading, "text": body})
    return out


def tool_tally(tools: Iterable[Any]) -> List[Dict[str, Any]]:
    """What he used, in first-use order: ``{name, times, failed}``."""
    out: Dict[str, Dict[str, Any]] = {}
    for t in tools or []:
        name = t.get("n") if isinstance(t, dict) else t
        if not name:
            continue
        row = out.setdefault(str(name), {"name": str(name), "times": 0, "failed": 0})
        row["times"] += 1
        row["failed"] += int(isinstance(t, dict) and t.get("ok") is False)
    return list(out.values())


def _loads(raw: Any, default: Any) -> Any:
    try:
        value = json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _utc(dt: Optional[datetime]) -> datetime:
    """Naive UTC, as every column here is."""
    if dt is None:
        return datetime(1970, 1, 1)
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def z(dt: Optional[datetime]) -> Optional[str]:
    from services.wake_state import _z

    return _z(dt)


# ---- the cursor (pure) ----------------------------------------------------------------

def encode_cursor(item: Item) -> str:
    return f"{_utc(item['at']).isoformat()}~{item['ref']}"


def decode_cursor(raw: Optional[str]) -> Optional[Tuple[datetime, str]]:
    """(when, ref) of the last record a page ended on; None for none or one
    that does not read."""
    if not raw or "~" not in raw:
        return None
    at, ref = raw.split("~", 1)
    try:
        return _utc(datetime.fromisoformat(at)), ref
    except ValueError:
        return None


def merge(sources: Sequence[Sequence[Item]], limit: int, before: Optional[Tuple[datetime, str]]) -> Tuple[List[Item], Optional[str]]:
    """One page, newest first, and the cursor of the next (None at the end).
    ``ref`` breaks a tie, so records of the same moment are neither lost nor
    repeated between pages."""
    rows = [i for rows in sources for i in rows]
    if before is not None:
        rows = [i for i in rows if (_utc(i["at"]), i["ref"]) < before]
    rows.sort(key=lambda i: (_utc(i["at"]), i["ref"]), reverse=True)
    page = rows[:limit]
    return page, encode_cursor(page[-1]) if len(rows) > limit and page else None


# ---- one record of each kind (pure) ---------------------------------------------------

def _item(ref: str, kind: str, who: str, title: str, at: Optional[datetime], line: str = "", **more: Any) -> Item:
    return {"ref": ref, "kind": kind, "who": who, "title": title, "line": line or None, "at": at,
            "conversation_id": None, "source": None, "channel": None, "is_new": False, "reached": None,
            "live": False, "journal": False, "asks": False, "story": None, "sorting": False, **more}


def type_of(item: Item) -> str:
    """One of ``TYPES``."""
    kind = item["kind"]
    if kind == "mine":
        return "request" if item["asks"] else "chat"
    if kind == "errand":
        return "request" if item["asks"] else "did"
    if kind in ("other", "rest"):
        return "people" if kind == "other" else "quiet"
    # An entry in his journal, or a turn he had scheduled, did something.
    return "did" if not item["live"] and (item["journal"] or item["reached"] or item["source"] == "scheduled_event") else "thought"


def asked_title(title: str, name: Optional[str]) -> str:
    """A texted ask without what its row already says: whose chat it was, and
    that it was put to Edward."""
    if name and title.lower().startswith(f"{name.lower()}:"):
        title = title[len(name) + 1:].strip()
    bare = re.sub(r"^@edward[\s,:]*", "", title, flags=re.I)
    return bare[:1].upper() + bare[1:] if bare else title


def conversation_item(c: Any, thought: Optional[Dict[str, Any]], asked: Optional[Dict[str, Any]],
                      by_friend: bool, at: Optional[datetime] = None) -> Item:
    from services.conversation_service import EDWARD_GROUP_SOURCES, row_preview
    from services.thought_journal import reason_label

    source = c.source or "user"
    own = source in EDWARD_GROUP_SOURCES
    title, line = _flat(c.title) or "Untitled", row_preview(c) or ""
    name = (asked or {}).get("name")
    # A thread Edward began and the owner answered is theirs: a reply
    # from the home's card lands in the wake that asked, and the owner looked for
    # it under "You and me".
    talked = bool(own and c.owner_said_at)
    if talked:
        kind, who = "mine", "You and me"
    elif own:
        kind, who = "own", "On my own"
        title = re.sub(r"^iMessage:\s*", "", title, flags=re.I)
        if thought:
            line = entry_line(c.initial_message, reason_label(thought.get("reason")))
    elif by_friend:
        kind, who, title = "other", with_name(name), asked_title(title, name)
    else:
        from services.pings.chats import OWNERS_CHAT

        kind = "mine"
        who = f"You and me, in {name}" if name and name != OWNERS_CHAT else "You and me"
        title = asked_title(title, name) if asked else title
    said = _flat(c.owner_said)
    if said and not by_friend and not title.startswith(said[:40]):
        line = clip(f"You: {said}", LINE_MAX)
    return _item(f"chat:{c.id}", kind, who, title, at or c.updated_at, line, conversation_id=c.id, source=source,
                 channel=c.channel or "text", is_new=bool(own and c.notified_user),
                 reached=(thought or {}).get("reached"), journal=bool(thought))


def woke_about(kept: Any) -> str:
    """What the wake was about, as its record keeps it. A speak wake's from
    an older version kept its pack's heading instead, which says nothing."""
    about = _flat(getattr(kept, "woke_for", None))
    return "" if about.startswith("#") else about


def speak_words(row: Any, kept: Any = None) -> Tuple[str, str]:
    """A speak wake as (title, line), in his words (two of a
    day's rows both said "Something came up for the owner"): what he had noticed,
    then how he closed. With no notice kept, his closing alone, which is the
    last line he wrote (working text can come before it); with neither, the
    fixed line the glanceable surfaces use. Pure."""
    from services.wake_state import closing_mark, speak_line

    lines = [ln for ln in str(getattr(kept, "closing", None) or row.reason or "").splitlines() if ln.strip()]
    mark = closing_mark(" ".join(lines))
    closing = _flat(mark[1] if mark else lines[-1] if lines else "")
    closing = "" if closing == "(no note)" else closing[:1].upper() + closing[1:]
    about = split_note(woke_about(kept))[0]
    if about:
        return about, clip(closing, LINE_MAX)
    return split_note(closing or speak_line(row.reason))


def wake_item(row: Any, kept: Any = None) -> Item:
    """A wake with no journal entry; ``kept`` is its ``wake_records`` row."""
    from services.thought_journal import reason_label

    label = reason_label(row.source)
    title, line = speak_words(row, kept) if row.source == "speak" else split_note(row.reason)
    rested = row.outcome == "left_alone"
    return _item(f"wake:{row.id}", "rest" if rested else "own", "On my own", title or label, row.created_at,
                 line or (label if title else ""))


def _note(raw: Any) -> Tuple[Optional[datetime], str]:
    m = _STAMP.match(str(raw or ""))
    if not m:
        return None, str(raw or "")
    return datetime.strptime(m[1], "%Y-%m-%d %H:%M"), str(raw)[m.end():]


def errand_at(p: Any) -> Optional[datetime]:
    return p.closed_at or p.last_check_at or p.created_at


def errand_item(p: Any) -> Item:
    notes = _loads(p.notes_json, [])
    line = p.result if p.closed_at and p.result else (_note(notes[-1])[1] if notes else p.goal)
    who = {"paused": "Errand, paused", "done": "Errand, done", "given_up": "Errand, given up"}.get(p.status, "Errand")
    return _item(f"errand:{p.id}", "errand", who, _flat(p.title), errand_at(p), clip(line, LINE_MAX),
                 asks=p.created_by != "edward")


def number_words(number: Any) -> str:
    """A number nobody has a name for, as the owner would read it; "" for none."""
    raw = str(number or "").strip()
    us = re.fullmatch(r"\+?1?(\d{3})(\d{3})(\d{4})", raw)
    return f"({us[1]}) {us[2]}-{us[3]}" if us else raw


def call_item(c: Any, name: Optional[str]) -> Item:
    whom = name or number_words(c.to_number)
    title = f"{whom or 'A withheld number'} rang me" if c.direction == "inbound" else f"I called {whom or 'someone'}"
    return _item(f"call:{c.id}", "other", with_name(name), title, c.created_at, clip(c.summary or c.goal, LINE_MAX),
                 channel="phone")


def live_item() -> Optional[Item]:
    """The wake running now, as the first record; None when none runs or it
    is only redrawing a screen."""
    from services import screen_thoughts, wake_state

    waking = wake_state.current()
    if not waking or waking["reason"] in NOT_RECORDS:
        return None
    seen = screen_thoughts.running(about=waking["reason"]) or {}
    said = [ln.get("text") for ln in seen.get("lines", []) if isinstance(ln, dict) and ln.get("text")]
    return _item(f"wake:{seen.get('turn') or 'now'}", "own", "Now", wake_state.reason_label(waking["reason"]),
                 datetime.fromisoformat(waking["started_at"].replace("Z", "+00:00")), clip(said[-1], LINE_MAX) if said else "",
                 live=True)


# ---- reading --------------------------------------------------------------------------

def _like(words: Sequence[str], *cols: Any) -> List[Any]:
    """Every word in one of ``cols`` (``%`` and ``_`` are only characters)."""
    from sqlalchemy import or_

    return [or_(*[c.icontains(w, autoescape=True) for c in cols]) for w in words]


def _answering() -> frozenset:
    """The chats with a turn running now, streamed, spoken or detached."""
    try:
        from services.heartbeat.heartbeat_service import _active_chats

        return frozenset(_active_chats)
    except Exception as exc:  # noqa: BLE001 — the list matters more than the mark
        logger.warning("flow: running chats are unavailable: %s", type(exc).__name__)
        return frozenset()


async def _conversations(s: Any, show: str, words: Sequence[str], before: Any, limit: int, ids: Any = None) -> List[Item]:
    from sqlalchemy import and_, case, desc, exists, func, or_, select

    from services import conversation_service as cs, thought_journal
    from services.database import ConversationModel as C
    from services.pings import chats
    from services.pings.schema import pings

    P = pings.c

    own = C.source.in_(list(cs.EDWARD_GROUP_SOURCES))
    friends = and_(C.source == "external_message",
                   exists().where(P.conversation_id == C.id),
                   ~exists().where(P.conversation_id == C.id, P.from_owner.is_(True)))
    mine = and_(or_(C.source.is_(None), C.source.in_(list(cs.OWNER_SOURCES))), ~friends)
    # His long-lived threads (edward-mind, edward-free-time …) are where wakes
    # run; each wake is its own record. A scheduled turn is one even when the owner
    # never answered it.
    his = and_(own, ~C.id.like("edward-%"), or_(C.source == "scheduled_event", cs._visible_filter()))
    # The owner's reply makes one of those his too; it stays among Edward's own, where it began.
    mine = or_(mine, and_(own, ~C.id.like("edward-%"), C.owner_said_at.is_not(None)))
    where = {"mine": mine, "own": his, "solo": his, "others": friends}.get(show, or_(mine, his, friends))
    # An entry stands where he had the thought, until the owner talks to him about it:
    # from his words, not from the end of the turn they started.
    at = case((and_(own, func.coalesce(C.message_count, 0) <= 1, C.owner_said_at.is_(None)), C.created_at), else_=C.updated_at)
    q = select(C, at, friends.label("by_friend")).where(where)
    if words:
        named = exists().where(P.conversation_id == C.id, *_like(words, P.chat_name, P.sender_label))
        q = q.where(or_(and_(*_like(words, C.title, C.search_tags, C.initial_message, C.owner_said)), named))
    if before:
        q = q.where(at <= before[0])
    if ids is not None:
        q = q.where(C.id.in_(ids))
    rows = (await s.execute(q.order_by(desc(at), desc(C.id)).limit(limit))).all()
    convs = [r[0] for r in rows]
    thoughts = await thought_journal.thought_fields(convs)
    asked = await chats.asked_in([c.id for c in convs if c.source == "external_message"])
    items = [conversation_item(c, thoughts.get(str(c.id)), asked.get(str(c.id)), bool(f), when) for c, when, f in rows]
    answering = _answering()
    for item in items:  # a chat he is answering now says so (an ask sent from /screen looked lost)
        item["live"] = item["kind"] == "mine" and item["conversation_id"] in answering
    for item, c in zip(items, convs):  # a hit its title does not explain says why, the word in « »
        item["line"] = cs.match_snippet(" ".join(words), c.title, c.search_tags) or item["line"] if words else item["line"]
    return items


async def _wakes(s: Any, words: Sequence[str], before: Any, limit: int, ids: Any = None) -> List[Item]:
    from sqlalchemy import desc, or_, select

    from services.database import LedgerEventModel as L, WakeRecordModel as K

    q = select(L, K).outerjoin(K, K.ledger_id == L.id).where(
        L.kind == "mind", L.outcome.in_(("acted", "left_alone")), L.source.notin_(NOT_RECORDS),
        or_(L.detail_json.is_(None), ~L.detail_json.contains('"thought_id"')), *_like(words, L.reason, K.woke_for))
    if before:
        q = q.where(L.created_at <= before[0])
    if ids is not None:
        q = q.where(L.id.in_(ids))
    return [wake_item(r, kept) for r, kept in (await s.execute(q.order_by(desc(L.created_at), desc(L.id)).limit(limit)))]


async def _errands(s: Any, words: Sequence[str], before: Any, limit: int, ids: Any = None) -> List[Item]:
    from sqlalchemy import desc, func, select

    from services.database import PursuitModel as P

    at = func.coalesce(P.closed_at, P.last_check_at, P.created_at)
    q = select(P).where(*_like(words, P.title, P.goal, P.result, P.notes_json))
    if before:
        q = q.where(at <= before[0])
    if ids is not None:
        q = q.where(P.id.in_(ids))
    return [errand_item(p) for p in (await s.execute(q.order_by(desc(at), desc(P.id)).limit(limit))).scalars()]


async def _calls(s: Any, words: Sequence[str], before: Any, limit: int, ids: Any = None) -> List[Item]:
    from sqlalchemy import desc, select

    from services import call_service
    from services.database import CallModel as C

    q = select(C).where(*_like(words, C.goal, C.summary, C.reason))
    if before:
        q = q.where(C.created_at <= before[0])
    if ids is not None:
        q = q.where(C.id.in_(ids))
    rows = (await s.execute(q.order_by(desc(C.created_at), desc(C.id)).limit(limit))).scalars().all()
    names = await call_service.names_for(r.to_number for r in rows) if rows else {}
    return [call_item(r, names.get(r.to_number)) for r in rows]


def public(item: Item) -> Dict[str, Any]:
    return {**item, "at": z(item["at"]), "type": type_of(item)}


async def _with_stories(s: Any, items: List[Item]) -> None:
    """Each record's story, whether the owner asked for something in it, and
    whether Edward has yet to file it (``sorting``). Without them the list
    still says everything, one record at a time."""
    from services import story_service

    since = datetime.utcnow() - timedelta(days=story_service.FILE_DAYS)

    try:
        found = await story_service.for_refs(s, [i["ref"] for i in items])
    except Exception as exc:  # noqa: BLE001
        logger.warning("flow: the stories are unavailable: %s", type(exc).__name__)
        return
    for i in items:
        if i["ref"] in found:
            i["story"], asks = found[i["ref"]]
            i["asks"] = i["asks"] or asks
        else:
            i["sorting"] = i["kind"] != "rest" and not i["live"] and _utc(i["at"]) >= since


async def _read(show: str, words: Sequence[str], cursor: Any, limit: int) -> Tuple[List[Item], Optional[str]]:
    """One page of the flow and the cursor after it."""
    from services.database import async_session

    more = limit + 5  # a few of the cursor's own moment are dropped again in ``merge``
    sources: List[List[Item]] = []
    async with async_session() as s:
        if show != "errands":
            sources.append(await _conversations(s, show, words, cursor, more))
        if show in ("all", "own", "solo"):
            sources.append(await _wakes(s, words, cursor, more))
        if show in ("all", "errands", "solo"):
            sources.append(await _errands(s, words, cursor, more))
        if show in ("all", "others"):
            sources.append(await _calls(s, words, cursor, more))
        items, after = merge(sources, limit, cursor)
        await _with_stories(s, items)
    return items, after


async def _of_types(show: str, words: Sequence[str], cursor: Any, limit: int, types: frozenset) -> Tuple[List[Item], Optional[str]]:
    """A page of only these ``types``: reads on until it is full, the flow
    ends, or it has read far enough for one request (then ``next`` goes on)."""
    kept: List[Item] = []
    after: Optional[str] = None
    for _ in range(MAX_FILTER_PAGES):
        items, after = await _read(show, words, cursor, MAX_LIMIT)
        for n, i in enumerate(items):
            if type_of(i) in types:
                kept.append(i)
                if len(kept) == limit:
                    return kept, encode_cursor(i) if after or n < len(items) - 1 else None
        if after is None:
            break
        cursor = decode_cursor(after)
    return kept, after


async def page(show: str = "all", q: str = "", before: Optional[str] = None, limit: int = 40, types: str = "") -> Dict[str, Any]:
    """``GET /api/flow``: ``{items, next}``. A source that cannot be read
    raises: a flow with a kind quietly missing would say it never happened."""
    show = show if show in SHOWS else "all"
    limit = max(1, min(int(limit), MAX_LIMIT))
    words = str(q or "").split()[:8]
    cursor = decode_cursor(before)
    only = frozenset(t for t in str(types or "").split(",") if t in TYPES)
    items, after = await (_of_types(show, words, cursor, limit, only) if only else _read(show, words, cursor, limit))
    if cursor is None and not words and show in ("all", "own", "solo"):
        live = None
        try:
            live = live_item()
        except Exception as exc:  # noqa: BLE001 — what is over still shows
            logger.warning("flow: the running wake is unavailable: %s", type(exc).__name__)
        if live and (not only or type_of(live) in only):
            items.insert(0, live)
    return {"items": [public(i) for i in items], "next": after}


async def recent(limit: int = 3 * MAX_LIMIT) -> List[Item]:
    """The newest records as they are, for ``story_service`` to file: about
    three days, as far back as it files."""
    return (await _read("all", (), None, limit))[0]


async def by_refs(refs: Sequence[str]) -> List[Dict[str, Any]]:
    """These records, newest first; one that is gone is left out."""
    from services.database import async_session

    ids: Dict[str, List[str]] = {}
    for ref in refs:
        kind, _, key = ref.partition(":")
        ids.setdefault(kind, []).append(key)
    async with async_session() as s:
        n = max(1, len(refs))
        found = [
            await _conversations(s, "all", (), None, n, ids["chat"]) if "chat" in ids else [],
            await _wakes(s, (), None, n, [int(i) for i in ids["wake"] if i.isdigit()]) if "wake" in ids else [],
            await _errands(s, (), None, n, ids["errand"]) if "errand" in ids else [],
            await _calls(s, (), None, n, ids["call"]) if "call" in ids else [],
        ]
        items, _ = merge(found, n, None)
        await _with_stories(s, items)
    return [public(i) for i in items]


# ---- one opened record ----------------------------------------------------------------

def _record(item: Item, blocks: List[Dict[str, Any]], *, started: str = "", meta: Optional[Dict[str, Any]] = None,
            connected: Sequence[Dict[str, Any]] = (), can_ask: bool = False) -> Dict[str, Any]:
    return {**public(item), "started": started or None, "blocks": blocks, "can_ask": can_ask,
            "connected": list(connected),
            "meta": {"model": None, "seconds": None, "cost_usd": None, "tools": [], **(meta or {})}}


def _conversation_link(cid: Optional[str], label: str) -> List[Dict[str, Any]]:
    # A wake's own thread is raw material, not something to read.
    return [{"ref": f"chat:{cid}", "title": label}] if cid and not str(cid).startswith("edward-") else []


async def _wake_cost(s: Any, turn_id: Optional[str], at: datetime) -> Optional[float]:
    from sqlalchemy import func, select

    from services.database import LLMCallModel as M

    if not turn_id:
        return None
    total = (await s.execute(select(func.sum(M.cost_usd)).where(
        M.turn_id == turn_id, M.created_at >= at - timedelta(hours=3), M.created_at <= at + timedelta(hours=1)))).scalar()
    return round(float(total), 4) if total is not None else None


def running_record(turn: str) -> Optional[Dict[str, Any]]:
    """A wake that is still running, from what the stage follows."""
    from services import screen_thoughts

    item = live_item()
    if item is None or (turn != "now" and item["ref"] != f"wake:{turn}"):
        return None
    seen = screen_thoughts.running(turn=item["ref"].split(":", 1)[1]) or {}
    blocks = [{"type": "thought", "heading": None, "text": ln["text"]} for ln in seen.get("lines", [])
              if isinstance(ln, dict) and ln.get("text")]
    tools = tool_tally([{"n": r.get("tool"), "ok": r.get("state") != "failed"} for r in seen.get("receipts", [])])
    return _record(item, blocks, meta={"tools": tools})


async def _wake_row(s: Any, ref: str) -> Any:
    """The ledger row by its id, or by the turn a live record was opened as."""
    from sqlalchemy import select

    from services.database import LedgerEventModel as L

    match = L.id == int(ref) if ref.isdigit() and len(ref) < 10 else L.ref_id == ref
    return (await s.execute(select(L).where(L.kind == "mind", match).order_by(L.id.desc()).limit(1))).scalars().first()


async def _wake(ref: str) -> Optional[Dict[str, Any]]:
    from services.database import WakeRecordModel, async_session

    async with async_session() as s:
        row = await _wake_row(s, ref)
        if row is None:
            return running_record(ref)
        kept = await s.get(WakeRecordModel, row.id)
        cost = await _wake_cost(s, row.ref_id, row.created_at)
    from services.thought_journal import reason_label

    detail = _loads(row.detail_json, {})
    blocks = list(_loads(kept.thinking_json, []) if kept else [])
    blocks += [{"type": "did", "text": t} for t in (_loads(kept.did_json, []) if kept else [])]
    closing = (kept.closing if kept else None) or row.reason
    if _flat(closing) not in ("", "(no note)"):
        blocks.append({"type": "decided", "text": closing})
    started = reason_label(row.source)
    if woke_about(kept):
        started += f": {woke_about(kept)}"
    out = _record(wake_item(row, kept), blocks, started=started, can_ask=True, meta={
        "model": kept.model if kept else None, "seconds": kept.seconds if kept else None, "cost_usd": cost,
        "tools": _loads(kept.tools_json, []) if kept else tool_tally(detail.get("tools") or [])})
    # It became a thread since (an entry, or the owner asked about it).
    out["conversation_id"] = detail.get("thought_id")
    return out


async def _errand(ref: str) -> Optional[Dict[str, Any]]:
    from sqlalchemy import select

    from services import call_service
    from services.database import CallModel, PursuitModel, async_session

    async with async_session() as s:
        p = await s.get(PursuitModel, ref)
        if p is None:
            return None
        calls = (await s.execute(select(CallModel).where(CallModel.pursuit_id == ref)
                                 .order_by(CallModel.created_at.desc()).limit(5))).scalars().all()
    blocks: List[Dict[str, Any]] = [{"type": "goal", "text": p.goal}]
    for raw in _loads(p.notes_json, []):
        at, text = _note(raw)
        blocks.append({"type": "did", "text": text, "at": z(at)})
    if p.result:
        blocks.append({"type": "decided", "text": p.result})
    names = await call_service.names_for(c.to_number for c in calls) if calls else {}
    linked = _conversation_link(p.conversation_id, "Where it was asked")
    linked += [{"ref": f"call:{c.id}", "title": call_item(c, names.get(c.to_number))["title"]} for c in calls]
    return _record(errand_item(p), blocks, started="My own idea" if p.created_by == "edward" else "You asked",
                   connected=linked, meta={"cost_usd": round(float(p.spent_usd or 0), 4)})


async def _call(ref: str) -> Optional[Dict[str, Any]]:
    from services import call_service
    from services.database import CallModel, async_session

    async with async_session() as s:
        c = await s.get(CallModel, ref)
    if c is None:
        return None
    name = (await call_service.names_for([c.to_number])).get(c.to_number)
    blocks: List[Dict[str, Any]] = [{"type": "goal", "text": c.goal}] if c.goal else []
    for t in call_service.transcript_view(c.transcript_json, c.asks_json, c.duration_s):
        if t.get("kind"):
            blocks.append({"type": "did", "text": t["text"]})
        else:
            blocks.append({"type": "said", "me": t["role"] == "edward", "who": "Me" if t["role"] == "edward" else name or "Them",
                           "text": t["text"]})
    if c.summary or c.error:
        blocks.append({"type": "decided", "text": c.summary or c.error})
    linked = _conversation_link(c.conversation_id, "Where it was asked")
    linked += [{"ref": f"chat:{t}", "title": label} for t, label in
               ((c.thought_id, "What I was thinking"), (c.followup_thought_id, "What I did after")) if t]
    if c.pursuit_id:
        linked.append({"ref": f"errand:{c.pursuit_id}", "title": "The errand it was for"})
    return _record(call_item(c, name), blocks, started=c.reason or "", connected=linked,
                   meta={"seconds": c.duration_s, "cost_usd": c.cost_usd})


async def record(ref: str) -> Optional[Dict[str, Any]]:
    """``GET /api/flow/{kind}/{id}`` by its ``kind:id``; None when there is none."""
    kind, _, key = ref.partition(":")
    read = {"wake": _wake, "errand": _errand, "call": _call}.get(kind)
    return await read(key) if read and key else None


# ---- keeping a wake, and asking about it ----------------------------------------------

async def keep_wake(*, ledger_id: Optional[int], turn: Any, woke_for: Optional[str], closing: str,
                    names: Optional[Dict[str, str]] = None) -> bool:
    """What the wake thought, for its record. Bookkeeping: never raises."""
    if ledger_id is None or turn is None:
        return False
    try:
        from services import thought_journal as tj
        from services.database import WakeRecordModel, async_session
        from services.graph import turn_trace

        known = turn_trace.known_secrets_safely()
        actions = [a for a in (getattr(turn, "actions", None) or []) if tj._tier(a)]
        did = [turn_trace._scrub(tj.describe_action(a, names), known) for a in actions]
        started, ended = getattr(turn, "started_at", None), getattr(turn, "ended_at", None)
        ms = getattr(turn, "total_ms", None)
        seconds = int(ms / 1000) if ms else int((ended - started).total_seconds()) if started and ended else None
        async with async_session() as s:
            await s.merge(WakeRecordModel(
                ledger_id=int(ledger_id), created_at=datetime.utcnow(), 
                woke_for=turn_trace._scrub(str(woke_for or "")[:1000], known) or None,
                thinking_json=json.dumps(thought_blocks(getattr(turn, "reasoning", None), known)),
                did_json=json.dumps(did), closing=turn_trace._scrub(str(closing or "")[:MAX_CLOSING_CHARS], known) or None,
                tools_json=json.dumps(tool_tally(getattr(turn, "tools", None))), model=getattr(turn, "model", None),
                seconds=seconds))
            await s.commit()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("flow: could not keep wake %s: %s", ledger_id, exc)
        return False


async def ask(ref: str) -> Optional[str]:
    """The thread to talk to him about a wake in: its entry, else one made
    from its record now, dated when he thought it. None for no such wake.
    Asking twice opens the same thread."""
    from sqlalchemy import update

    from services import conversation_service, thought_journal as tj
    from services.database import ConversationModel, WakeRecordModel, async_session
    from services.thought_conversation_service import create_thought_conversation

    async with async_session() as s:
        row = await _wake_row(s, ref)
        kept = await s.get(WakeRecordModel, row.id) if row is not None else None
    if row is None:
        return None
    linked = _loads(row.detail_json, {}).get("thought_id")
    if linked:
        return linked
    cid = f"wake-{row.id}"
    if await conversation_service.get_conversation(cid) is None:
        thinking = _loads(kept.thinking_json, []) if kept else []
        _, narrative = tj.compose_entry(
            reason=row.source, woke_for=woke_about(kept) or None, reasoning=[t.get("text") for t in thinking],
            closing_note=(kept.closing if kept else None) or row.reason, actions=[], when=row.created_at)
        pack = tj.entry_context_pack(ledger_id=row.id, reason=row.source, wake_thread=None, turn_id=row.ref_id, actions=[],
                                     acted_at=row.created_at.replace(tzinfo=timezone.utc),
                                     pack_excerpt="\n\n".join(t.get("text") or "" for t in thinking))
        pack["rested"] = row.outcome == "left_alone"
        title = wake_item(row, kept)["title"]
        await create_thought_conversation(title, narrative, context_pack=pack, conversation_id=cid)
        async with async_session() as s:
            await s.execute(update(ConversationModel).where(ConversationModel.id == cid)
                            .values(created_at=row.created_at, updated_at=row.created_at))
            await s.commit()
        if await conversation_service.get_conversation(cid) is None:
            raise RuntimeError("the thread could not be written")
    await tj.attach_to_ledger(row.id, cid)
    return cid
