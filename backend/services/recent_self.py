"""What he did these last two days, for the channel he is in.

One Edward, who remembers what he just did. A call he had made an hour
ago, a text he had sent from a wake, what the two of them said by voice: each
stayed in its own thread, and the next channel knew none of it. These are a
few short lines, newest first, of what is already recorded: his acts and what
came of them (``services/outcomes.py``), the threads and chats where the owner
talked to him, the pursuits and coding sessions that ended, and what only the
thought journal says.

**The chat he is in decides which are shown**, by what belongs there: ``OWNER`` is
the owner alone with him (the app, his voice, the widget, his own chat in Messages)
and gets all of it. Any other reader is a chat, by its identifier: his texts in
that chat, the calls with that number or asked for there, and when a number he
rang for that chat rings back. It is a short start, not a limit: everything
else he did is his to look up, in any turn (``services/look_back.py``,
``services/call_history.py``), and how much of the owner's life to share there is his
judgement (design decision).
Until then a chat's calls came without their words.

They are per-turn text (the session briefing, a ping's trigger, a chime-in's
context), never the cached prefix.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, List, Optional, Sequence, Tuple

from services import outcomes
from services.owner import owner_name

logger = logging.getLogger(__name__)

OWNER: Any = object()     # the reader is the owner himself, alone with him

HOURS = 48
MAX_LINES = 12
MAX_CHARS = 1500
SOURCE_S = 0.8          # what one source may take; they run together

# And what a cut list calls the rest of each.
KINDS = {"call": "call{s}", "text": "text{s}", "talk": f"talk{{s}} with {owner_name()}", "done": "job{s}", "told": f"note{{s}} to {owner_name()}",
         "made": "thing{s} you made"}
KIND_OF = {"call": "call", "call_in": "call", "send": "text", "note": "told", "push": "told",
           "document": "made", "widget": "made"}
OWNERS_THREADS = ("chat", "voice", "widget")      # turns that are the owner in one of his threads; never the household's
SESSION_ENDED = ("done", "failed", "over_budget", "stopped", "gone")
# Journal titles (``thought_journal.headline``) of acts no other source here has.
ONLY_IN_THE_JOURNAL = ("Deployed ", "Rolled back ", "Emailed ", "Published ", "Added ")


@dataclass(frozen=True)
class Item:
    at: datetime        # aware UTC
    kind: str           # one of KINDS
    text: str
    said: str = ""      # its words, when they were written in the chat he is in

    def line(self) -> str:
        return f"- {outcomes._when(self.at)} · {self.text}"


# ------------------------------------------------------------------ pure --

def _not_listed(n: Counter) -> str:
    """"Not listed: 13 more calls, 22 more texts (memory history has them).", or ``""``. Cut in
    silence, 2 calls of 15 read as all he had made. Pure."""
    rest = ", ".join(f"{n[k]} more {words.format(s='s' if n[k] > 1 else '')}" for k, words in KINDS.items() if n[k])
    return f"Not listed: {rest} (memory history has them)." if rest else ""


def _pick(items: Sequence[Item]) -> Tuple[List[Item], str]:
    """At most ``MAX_LINES``, newest first, and the line that counts the rest:
    ``MAX_CHARS`` together. The newest of each kind in turn, so a day of notes
    cannot push out the one call. Pure."""
    newest = sorted(items, key=lambda i: i.at, reverse=True)
    n = Counter(i.kind for i in newest)
    for room in (MAX_CHARS, MAX_CHARS - len(_not_listed(n)) - 1):   # all of it, else with room for the count
        left = [[i for i in newest if i.kind == kind] for kind in KINDS]
        out: List[Item] = []
        while any(left):
            for queue in left:
                if not queue:
                    continue
                item = queue.pop(0)
                size = len(item.line()) + 1
                if len(out) < MAX_LINES and size <= room:
                    out.append(item)
                    room -= size
        if len(out) == len(newest):
            break
    return sorted(out, key=lambda i: i.at, reverse=True), _not_listed(n - Counter(i.kind for i in out))


def _not_read(missed: Sequence[str]) -> str:
    """"Could not be read just now: your calls and texts.", or ``""``. Left
    out in silence, a call of an hour ago read as "nothing new" on the first
    turn after a restart. Pure."""
    return f"Could not be read just now: {', '.join(missed)}." if missed else ""


def heading(reader: Any) -> str:
    return f"What you did lately{'' if reader is OWNER else ' in this chat or with them'}, newest first:"


_BLOCK = re.compile(r"\n*^What you did lately[^\n]*, newest first:\n.*?(?=\n\n|\Z)", re.M | re.S)


def without_block(text: str) -> str:
    """``text`` without these lines. A ping's trigger is read back as what its
    sender said (``streaming._extraction_view``), and he must not learn his own
    acts as something the owner told him. Pure."""
    return _BLOCK.sub("", text)


# ------------------------------------------------------------------- I/O --

async def _acts(reader: Any, now: datetime, hours: float) -> List[Item]:
    from services.pings.hooks import chat_key

    key = None if reader is OWNER else chat_key(reader)
    if key == "":
        return []
    pairs = await outcomes.collect(now, days=hours / 24, asked=True)
    if key is not None:
        pairs = _for_chat(pairs, key)
    return [Item(a.at, KIND_OF.get(a.kind, "made"), outcomes.act_line(a, s, now),
                 a.what if key else "") for a, s in pairs]


def _for_chat(pairs: Sequence[Tuple[Any, Any]], key: str) -> List[Tuple[Any, Any]]:
    """The acts that belong to the chat ``key``: with it, or asked for in it. Pure."""
    from services.pings.hooks import chat_key

    rung_for_it = {chat_key(a.chat) for a, _ in pairs if a.kind == "call" and a.chat and chat_key(a.asked_in) == key}
    return [(a, s) for a, s in pairs if a.kind in ("call", "call_in", "send")
            and (key in (chat_key(a.chat), chat_key(a.asked_in))
                 or (a.kind == "call_in" and chat_key(a.chat) in rung_for_it))]


async def call_lines(chat: str, *, now: Optional[datetime] = None, hours: float = HOURS) -> List[str]:
    """The calls with this chat or asked for in it, newest first, as its own
    list says them: evidence that a call was made."""
    from services.pings.hooks import chat_key

    now, key = outcomes._aware(now) or outcomes._clock(), chat_key(chat)
    if not key:
        return []
    pairs = await outcomes._calls(outcomes._naive(now - timedelta(hours=hours)))
    return [Item(a.at, "call", outcomes.act_line(a, s, now)).line() for a, s in _for_chat(pairs, key)][:MAX_LINES]


async def _talks(since: datetime, exclude: Optional[str], most: int = 20) -> List[Item]:
    """Where the owner talked to him: his own threads by their titles, and what he
    asked in Messages."""
    from sqlalchemy import func, select

    from services.database import ConversationModel, TurnLogModel, async_session
    from services.pings import store
    from services.pings.hooks import chat_key
    from services.pings.schema import pings

    async with async_session() as s:
        threads = (await s.execute(
            select(ConversationModel.title, func.max(TurnLogModel.started_at),
                   func.bool_or(TurnLogModel.source == "voice"))
            .join(TurnLogModel, TurnLogModel.conversation_id == ConversationModel.id)
            .where(TurnLogModel.source.in_(OWNERS_THREADS), TurnLogModel.started_at >= since,
                   ConversationModel.id != (exclude or ""))
            .group_by(ConversationModel.id, ConversationModel.title))).all()
        asks = [dict(r._mapping) for r in (await s.execute(
            select(pings).where(pings.c.from_owner, pings.c.asked_at >= since, pings.c.merged_into.is_(None))
            .order_by(pings.c.asked_at.desc()).limit(most))).all()]
    asks = [a for a in asks if f"ping-{a['id']}" != exclude]
    names = await outcomes._names([a["chat_identifier"] for a in asks if not a["is_group"]])
    groups = await outcomes._group_names([a["chat_identifier"] for a in asks if a["is_group"]], since)
    for a in asks:
        a["chat_name"] = (a["chat_name"] or groups.get(chat_key(a["chat_identifier"]))
                          or names.get(a["chat_identifier"]))
    return [Item(outcomes._aware(at), "talk", f"talked with {owner_name()} {'by voice' if spoken else 'in the app'}: "
                 f'"{store._quote(title, 70) or "untitled"}"') for title, at, spoken in threads] + [
        Item(outcomes._aware(a["asked_at"]), "talk",
             f'{owner_name()} asked you {store._where(a)}: "{store._quote(a["text"], 70)}"',
             a["text"] if a["kind"] == "owner_direct" else "") for a in asks]


async def _ended(since: datetime, most: int = 20) -> List[Item]:
    """The pursuits he closed and the coding sessions that ended."""
    from sqlalchemy import select

    from services.database import LedgerEventModel, PursuitModel, async_session
    from services.pings.store import _quote

    async with async_session() as s:
        pursuits = (await s.execute(select(PursuitModel).where(PursuitModel.closed_at >= since)
                                    .order_by(PursuitModel.closed_at.desc()).limit(max(10, most // 2)))).scalars().all()
        rows = (await s.execute(select(LedgerEventModel).where(
            LedgerEventModel.kind == "agent", LedgerEventModel.source.in_(("hook", "poll")),
            LedgerEventModel.outcome.in_(SESSION_ENDED), LedgerEventModel.created_at >= since)
            .order_by(LedgerEventModel.created_at.desc()).limit(most))).scalars().all()
    sessions = {r.ref_id: r for r in reversed(rows)}    # a session ends once per turn: its newest
    return [Item(outcomes._aware(p.closed_at), "done", f'pursuit {str(p.status).replace("_", " ")}: '
                 f'"{_quote(p.title, 70)}"' + (f" — {_quote(p.result, 70)}" if p.result else "")) for p in pursuits] + [
        Item(outcomes._aware(r.created_at), "done", f"coding session {_quote(r.reason, 110)}")
        for r in sessions.values()]


async def _journal(now: datetime, hours: float, most: int = 50) -> List[Item]:
    from services import thought_journal

    return [Item(outcomes._aware(e["at"]), "done", f'your journal: "{e["title"]}"')
            for e in await thought_journal.recent_action_entries(hours=hours, now=now, limit=most)
            if str(e["title"] or "").startswith(ONLY_IN_THE_JOURNAL)]


async def within(read: Awaitable[Any], default: Any) -> Any:
    """``read``, or ``default`` when it fails or takes longer than
    ``SOURCE_S``: what he did is never worth a turn."""
    try:
        return await asyncio.wait_for(read, SOURCE_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("recent_self: a source was left out: %s", type(exc).__name__)
        return default


async def recent_self_items(reader: Any, *, now: Optional[datetime] = None, hours: float = HOURS,
                            exclude: Optional[str] = None, shown: str = "") -> Tuple[List[Item], str, str]:
    """What ``reader`` may hear (``OWNER``, or the chat it will be read in),
    newest first, the line that counts what was cut, and the line that names
    what could not be read. ``exclude`` is the thread he is in now; ``shown``
    is what the chat already shows, so what was written there is not said
    twice. Never raises, and takes ``SOURCE_S`` at most."""
    now = outcomes._aware(now) or outcomes._clock()
    since = outcomes._naive(now - timedelta(hours=hours))
    if reader is OWNER:
        reads = {"your calls, texts and notes": _acts(reader, now, hours), f"your talks with {owner_name()}": _talks(since, exclude),
                 "the jobs that ended": _ended(since), "your journal": _journal(now, hours)}
    else:
        reads = {"your calls and texts": _acts(reader, now, hours)}
    got = await asyncio.gather(*(within(r, None) for r in reads.values()))
    missed = _not_read([name for name, part in zip(reads, got) if part is None])
    seen = " ".join(shown.split())

    def repeats(item: Item) -> bool:
        return bool(item.said) and " ".join(item.said.split())[:60] in seen

    return (*_pick([i for part in got for i in part or () if not repeats(i)]), missed)


async def recent_self_lines(reader: Any, **kw: Any) -> List[str]:
    """``recent_self_items`` as lines: "- Mon 4:00 pm · call to Mom: …"."""
    items, *closing = await recent_self_items(reader, **kw)
    return [*(i.line() for i in items), *filter(None, closing)]


async def recent_self_block(reader: Any, **kw: Any) -> str:
    """The lines under their one heading, or ``""``."""
    lines = await recent_self_lines(reader, **kw)
    return "\n".join([heading(reader), *lines]) if lines else ""
