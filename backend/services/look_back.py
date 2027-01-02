"""What he did, for him to look through when he thinks it matters:
``memory(action="history")``.

A tool, not a growing list of rules. Every pack and briefing has its own slice of his past,
picked by code: the last ten thoughts, five wakes, eight outcomes, two days of
acts. What falls outside a slice is found here. This is all of
it in one place, searched by any words: his wakes and what he concluded, his
texts, calls, notes and pushes and what came of each, his talks with the owner, the
pursuits and coding sessions that ended, what he made. The slices are a short
start now; this is the rest.

No model: it reads what is already recorded (``recent_self``'s sources and the
mind's ledger), so a look costs its tokens and well under a second. Any turn may
ask, whoever is reading it, and what he makes of the answer there is his
judgement. A line names whose idea it was and where.
A call's whole transcript is ``messages(action="calls")``.

``kind="said"`` is his own words whole, in a row: each text beside
the line it answered and what was said next, and his last answers in the owner's
chats. A habit (a joke at the end of every reply) shows only there: every other kind
quotes a line of each. It
counts and judges nothing; what he makes of his own habits is his.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, Dict, List, Optional, Sequence, Tuple

from services import outcomes, recent_self
from services.owner import owner_name

logger = logging.getLogger(__name__)

# What ``kind`` may be, and the kinds of ``recent_self.Item`` (or ``wake``) behind it.
KINDS = {"calls": ("call",), "texts": ("text",), "notes": ("told",), "talks": ("talk",), "jobs": ("done",),
         "made": ("made",), "wakes": ("wake",), "reactions": ("reaction",)}
DAYS_DEFAULT = 7
DAYS_MAX = 30               # the ledgers keep 30 days
LIST_DEFAULT = 20
LIST_MAX = 60
MOST_OF_A_KIND = 1_000
WHAT_CHARS = 240
SOURCE_S = 10.0             # what one source may take; they run together
SAID = "said"               # his own words whole (:func:`own_words`), not a kind of act
SAID_CHARS, BESIDE_CHARS = 900, 160
ANSWERS_WITHIN = timedelta(hours=12)    # the line before is what he was answering
NEXT_WITHIN = timedelta(minutes=30)     # what is said later is about something else
SAID_THREADS, SAID_IN_A_THREAD = 12, 3
# Wakes that did nothing: named only when he asks for his wakes.
QUIET_WAKES = ("left_alone",)
CHIME_IN = "proactive_reply"    # proactive_reply_service.LEDGER_KIND


@dataclass(frozen=True)
class Entry:
    at: datetime            # aware UTC
    kind: str
    text: str               # the line, without its time
    whole: str = ""         # more words of it, for a search to find

    def holds(self, words: Sequence[str]) -> bool:
        text = f"{self.text} {self.whole} {_when(self.at)}".lower()
        return all(w in text for w in words)


def _when(at: datetime) -> str:
    """"Thu Dec 10, 2:05 pm" on the owner's clock."""
    from services.timezone_utils import utc_to_local

    local = utc_to_local(at)
    return f"{local:%a %b} {local.day}, {local.strftime('%-I:%M %p').lower()}"


def _short(text: Any, n: int = WHAT_CHARS) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= n else flat[:n - 1].rstrip() + "…"


def wake_entry(row: Dict[str, Any]) -> Entry:
    """One row of the mind's ledger (``mind_service.recent``). Pure."""
    from services.event_ledger import tool_names

    tools = ", ".join(tool_names(row.get("tools")))
    at = datetime.fromisoformat(str(row["at"]).replace("Z", "+00:00"))
    ref = str(row.get("turn_id") or "")[:8]
    note = " ".join(str(row.get("note") or "").split())
    return Entry(at, "wake", f"{'chime-in' if row.get('chat') else 'wake'} ({row.get('source') or '?'}): {str(row.get('outcome') or '?').replace('_', ' ')}"
                 + (f" [{tools}]" if tools else "") + (f" — {_short(note)}" if note else "")
                 + (f" · id {ref}" if ref else ""), f"{note} {row.get('closing') or ''}")


async def _closings(since: datetime) -> Dict[int, str]:
    """What each run concluded, whole: its ledger row holds only the start."""
    from sqlalchemy import select

    from services.database import WakeRecordModel as K, async_session

    async with async_session() as s:
        return {i: c for i, c in (await s.execute(select(K.ledger_id, K.closing).where(
            K.created_at >= outcomes._naive(since), K.closing.is_not(None)))).all()}


async def _chime_ins(since: datetime) -> List[Dict[str, Any]]:
    """The turns he took over somebody's chat (``proactive_reply_service``),
    in the shape of the mind's ledger. A glance that ran no turn is not one."""
    from sqlalchemy import select

    from services.database import LedgerEventModel as L, async_session

    async with async_session() as s:
        rows = (await s.execute(select(L).where(L.kind == CHIME_IN, L.created_at >= outcomes._naive(since),
                                                L.detail_json.contains('"turn_id":')))).scalars().all()
    out = []
    for r in rows:
        d = outcomes._detail(r.detail_json)
        out.append({"id": r.id, "at": r.created_at.isoformat() + "Z", "source": ", ".join(d.get("who") or []) or "a chat",
                    "outcome": r.outcome, "chat": r.source, "turn_id": d.get("turn_id"),
                    "note": ("out of time; " if d.get("ran_out") else "") + str(r.reason or "")
                    + (f": {d['draft']}" if d.get("draft") else "")})
    return out


async def _wakes(since: datetime, quiet: bool) -> List[Entry]:
    from services import mind_service

    rows = await mind_service.recent(limit=None, since=since) + await _chime_ins(since)
    closings = await _closings(since)
    rows = [{**r, "closing": closings.get(r["id"])} for r in rows]
    return [wake_entry(r) for r in rows if r.get("at") and r.get("outcome") != "skipped"
            and (quiet or r.get("outcome") not in QUIET_WAKES)]


async def _acts(now: datetime, days: float) -> List[Entry]:
    pairs = await outcomes.collect(now, days=days, asked=True, most=MOST_OF_A_KIND)
    return [Entry(a.at, recent_self.KIND_OF.get(a.kind, "made"), outcomes.act_line(a, s, now, WHAT_CHARS),
                  str(a.what or "")) for a, s in pairs]


async def _reactions(since: datetime) -> List[Entry]:
    from services import reactions

    return [Entry(at, "reaction", text) for at, text in await reactions.owners(since)]


async def _items(read: Awaitable[List[Any]]) -> List[Entry]:
    return [Entry(i.at, i.kind, i.text, i.said) for i in await read]


async def _gather(wanted: Sequence[str], now: datetime, days: float, quiet: bool) -> Tuple[List[Entry], List[str]]:
    """Every entry of the ``wanted`` kinds, and the names of what could not be read."""
    since = now - timedelta(days=days)
    naive = outcomes._naive(since)
    reads: Dict[str, Awaitable[List[Entry]]] = {}
    if {"call", "text", "told", "made", "done"} & set(wanted):
        reads["your calls, texts and notes"] = _acts(now, days)
    if "talk" in wanted:
        reads[f"your talks with {owner_name()}"] = _items(recent_self._talks(naive, None, MOST_OF_A_KIND))
    if "done" in wanted:
        reads["the jobs that ended"] = _items(recent_self._ended(naive, MOST_OF_A_KIND))
        reads["your journal"] = _items(recent_self._journal(now, days * 24, MOST_OF_A_KIND))
    if SAID in wanted:
        reads["your texts"] = _texts_said(since, days)
        reads[f"your answers to {owner_name()} in the app"] = _answers_said(since)
    if "reaction" in wanted:
        reads[f"{owner_name()}'s reactions"] = _reactions(since)
    if "wake" in wanted:
        reads["your wakes"] = _wakes(since, quiet)

    async def one(read: Awaitable[List[Entry]]) -> Optional[List[Entry]]:
        try:
            return await asyncio.wait_for(read, SOURCE_S)
        except Exception as exc:  # noqa: BLE001 — a source that is down is named, never silent
            logger.warning("look_back: a source was left out: %s: %s", type(exc).__name__, exc)
            return None

    got = await asyncio.gather(*(one(r) for r in reads.values()))
    return ([e for part in got for e in part or () if e.kind in wanted],
            [name for name, part in zip(reads, got) if part is None])


async def look(*, query: Optional[str] = None, kind: Optional[str] = None, days: Any = None,
               until: Optional[datetime] = None, limit: Any = None, now: Optional[datetime] = None) -> str:
    """What he did, newest first: the entries that hold every word of
    ``query``, of one ``kind`` or all, in the ``days`` before ``until``."""
    now = outcomes._aware(now) or outcomes._clock()
    end = min(outcomes._aware(until) or now, now)
    span = max(0.04, float(days or DAYS_DEFAULT))
    back = min((now - end).total_seconds() / 86_400 + span, DAYS_MAX)
    n = max(1, min(int(limit or LIST_DEFAULT), LIST_MAX))
    wanted = (SAID,) if kind == SAID else KINDS[kind] if kind else tuple(k for ks in KINDS.values() for k in ks)
    found, missed = await _gather(wanted, now, back, quiet=kind == "wakes" or bool(query))
    start = max(end - timedelta(days=span), now - timedelta(days=DAYS_MAX))
    words = " ".join(str(query or "").split()).lower().split()
    kept = sorted((e for e in found if start <= e.at <= end and e.holds(words)), key=lambda e: e.at, reverse=True)
    span_words = f"from {_when(start)} to {_when(end)}"
    lines = [f"What you {'said' if kind == SAID else 'did'}, newest first ({min(n, len(kept))} of {len(kept)}, {span_words}):" if kept else
             f"Nothing recorded{' with those words' if words else ''} {span_words}."]
    lines += [f"- {_when(e.at)} · {e.text}" for e in kept[:n]]
    if len(kept) > n:
        lines.append(f"Older ones: until=\"{kept[n - 1].at:%Y-%m-%dT%H:%M:%SZ}\", or more words in query.")
    if back >= DAYS_MAX:
        lines.append(f"The record goes back {DAYS_MAX} days; memory search and your calls go further.")
    if missed:
        lines.append(f"Could not be read just now: {', '.join(missed)}.")
    return "\n".join(lines)


def texts_said(lines: Sequence[Any], names: Dict[str, str]) -> List[Entry]:
    """His texts among ``lines`` (stored messages, oldest first), each with the
    line before it and the next one from somebody else. Pure."""
    from services.mind_service import event_text, has_edward_signature
    from services.pings.hooks import chat_key
    from services.thought_journal import _unsigned

    chats: Dict[str, List[Tuple[datetime, bool, str, str]]] = {}
    where: Dict[str, str] = {}
    for ln in lines:
        raw, body = outcomes._detail(ln.raw_data), event_text(ln)
        his = bool(ln.is_from_user) and bool(raw.get("edward_echo") or raw.get("by_edward") or has_edward_signature(body))
        who = "you" if his else f"{owner_name()}" if ln.is_from_user else ln.contact_name or ln.display_label or ln.sender or "someone"
        key = chat_key(ln.chat_identifier or ln.sender)
        where[key] = ln.chat_name or names.get(key) or where.get(key) or ("" if ln.is_from_user else who)
        chats.setdefault(key, []).append((outcomes._aware(ln.created_at), his, who, _unsigned(body) if his else body))
    out: List[Entry] = []
    for key, said in chats.items():
        for i, (at, his, _, body) in enumerate(said):
            if not his or not body.strip():
                continue
            before = next(((w, b) for t, h, w, b in reversed(said[:i]) if not h and at - t <= ANSWERS_WITHIN), None)
            after = next(((w, b) for t, h, w, b in said[i + 1:] if not h and t - at <= NEXT_WITHIN), None)
            out.append(_said(at, f"in {where[key] or key}", body, before, after or ("nobody", "")))
    return out


def _said(at: datetime, where: str, body: str, before: Optional[Tuple[str, str]],
          after: Optional[Tuple[str, str]]) -> Entry:
    lines = [where]
    if before:
        lines.append(f"    {before[0]}: {_short(before[1], BESIDE_CHARS)}")
    lines.append(f"    you: {_short(body, SAID_CHARS)}")
    if after:
        lines.append(f"    then {after[0]}: {_short(after[1], BESIDE_CHARS)}" if after[1] else "    then nothing for half an hour")
    return Entry(at, SAID, "\n".join(lines), body)


async def _texts_said(since: datetime, days: float) -> List[Entry]:
    from sqlalchemy import select

    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        lines = (await s.execute(select(HeartbeatEventModel).where(
            HeartbeatEventModel.source == "imessage", HeartbeatEventModel.created_at >= outcomes._naive(since))
            .order_by(HeartbeatEventModel.created_at.desc())
            .limit(int(outcomes.MAX_LINES_A_DAY * max(1.0, days))))).scalars().all()[::-1]
    groups = await outcomes._group_names(sorted({ln.chat_identifier for ln in lines if ln.chat_identifier
                                                 and outcomes._detail(ln.raw_data).get("is_group")}), outcomes._naive(since))
    return texts_said(lines, groups)


async def _answers_said(since: datetime) -> List[Entry]:
    """The last answers of the owner's latest threads (a message there has no time of
    its own: the thread's last turn stands for it)."""
    from sqlalchemy import func, select

    from services.database import ConversationModel, TurnLogModel, async_session
    from services.graph import get_graph
    from services.message_text import content_text

    async with async_session() as s:
        threads = (await s.execute(
            select(ConversationModel.id, ConversationModel.title, func.max(TurnLogModel.started_at))
            .join(TurnLogModel, TurnLogModel.conversation_id == ConversationModel.id)
            .where(TurnLogModel.source.in_(recent_self.OWNERS_THREADS), TurnLogModel.started_at >= outcomes._naive(since))
            .group_by(ConversationModel.id, ConversationModel.title)
            .order_by(func.max(TurnLogModel.started_at).desc()).limit(SAID_THREADS))).all()
    graph, out = await get_graph(), []
    for cid, title, at in threads:
        state = await graph.aget_state({"configurable": {"thread_id": cid}})
        asked, pairs = None, []
        for m in (state.values or {}).get("messages") or []:
            body = content_text(m.content).strip()
            if m.type == "human":
                asked = (f"{owner_name()}", body)
            elif m.type == "ai" and body and not getattr(m, "tool_calls", None):
                pairs.append((asked, body))
        out += [_said(outcomes._aware(at), f'to {owner_name()} in the app, "{_short(title, 60) or "untitled"}"', body, asked, None)
                for asked, body in pairs[-SAID_IN_A_THREAD:][::-1]]
    return out


async def whole_wake(ref: str) -> Optional[str]:
    """One wake whole, by its id (its first 8 characters or more): its closing
    words, its tools and its journal entry. ``None`` when there is none."""
    from sqlalchemy import and_, or_, select

    from services.database import ConversationModel, LedgerEventModel, WakeRecordModel, async_session
    from services import flow_service
    from services.event_ledger import tool_names

    ref = str(ref or "").strip().lower()
    if len(ref) < 8 or not ref.replace("-", "").isalnum():
        return None
    async with async_session() as s:
        rows = (await s.execute(select(LedgerEventModel).where(
            or_(and_(LedgerEventModel.kind == "mind", LedgerEventModel.ref_id.startswith(ref, autoescape=True)),
                and_(LedgerEventModel.kind == CHIME_IN,
                     LedgerEventModel.detail_json.contains(f'"turn_id":"{ref}', autoescape=True))))
            .order_by(LedgerEventModel.created_at.desc()).limit(1))).scalars().all()
        if not rows:
            return None
        row = rows[0]
        detail = outcomes._detail(row.detail_json)
        entry = await s.get(ConversationModel, str(detail.get("thought_id") or ""))
        kept = await s.get(WakeRecordModel, row.id)
    tools = tool_names(detail.get("tools")) or [t["name"] for t in flow_service._loads(kept.tools_json if kept else None, [])]
    lines = [f"{'Chime-in' if row.kind == CHIME_IN else 'Wake'} ({row.source}), "
             f"{_when(outcomes._aware(row.created_at))}: {row.outcome}" + (", out of time" if detail.get("ran_out") else ""),
             *([f"For: {kept.woke_for}"] if kept and kept.woke_for else []),
             f"Tools: {', '.join(tools) or 'none'}",
             f"What you concluded: {(kept.closing if kept else None) or row.reason or '—'}"]
    if kept and row.kind == CHIME_IN:
        lines += [f"  - {a}" for a in flow_service._loads(kept.did_json, [])]
    if entry is not None:
        try:
            pack = json.loads(entry.context_pack or "{}")
        except (TypeError, ValueError):
            pack = {}
        lines.append(f"Your journal: \"{entry.title}\"")
        lines += [f"  - {a}" for a in (pack.get("actions") if isinstance(pack, dict) else None) or []]
    return "\n".join(lines)
