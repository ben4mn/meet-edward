"""Edward's thinking on his screen (the stage, 2026-09-28).

While a mind wake or the pulse really runs, ``/screen`` shows what he is
thinking: the reasoning summaries the model gives, whole, as short lines
(``thought_lines``), and a receipt per tool — its name and whether it worked, never its args or its
result. When the turn ends it folds into one line ("Earlier · 2:10 pm —
…"; "I didn't get to finish that." when it failed or was cut off), and
the last three folds are kept; the newest carries its turn's lines, so the
page can let them linger and finish being read. ``GET /api/screen/live`` serves
``snapshot()``; the page polls it every 2 s.

The live stream is in-process and in memory only: nothing is written,
and a restart forgets it. ``turn_ledger``'s hooks feed it from both tool loops (begin, each
response's reasoning, tool start and end, end); only ``mind`` and
``pulse`` turns are followed — the owner's own chat is on their phone, not on the
wall — and a turn the owner typed or asked on the stage itself
(``ON_SCREEN``, about ``screen``). Every entry point is bounded and never raises, so a broken screen
can never break or slow a turn. A live turn older than
``STALE_AFTER`` drops out of the snapshot: a crashed turn must not look
like thinking (the animation is a claim, so it must be true).

Each line is scrubbed fail-closed the way the chat trace is
(``turn_trace._scrub``): a line that looks like it carries a secret — or
that cannot be scanned — shows as "[hidden: looked like a secret]".

Between turns the lane is never empty (round 2, 2026-09-28: it should
always show what he is thinking or dreaming): ``recent()`` reads
his own recent thoughts from durable rows, so they survive a restart —
the closing line of each wake (``ledger_events`` kind ``mind``, acted or
left alone; the nightly reflection is one). The surplus queue's free
time and research went with the queue (2026-10-11); its ``surplus`` rows
are no longer read. Never the pulse's decisions (surfaces, not thoughts),
never the owner's chat. Cleaned like a live line; a line that looks like a
secret is left out rather than shown hidden; boilerplate ("(no note)",
"nothing to do") is dropped. Cached ``RECENT_TTL_S`` in-process (the page
polls every 2 s); any failure reads as no recent thoughts.

A ``speak`` wake (2026-10-11) is about something he noticed in the
owner's messages, and the stage is a screen anyone in the room can read: its
reasoning is never shown while it runs (its tool receipts are), and its
closing — live or from the ledger — is the fixed ``SPEAK_LINE``.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, Iterable, List, Optional, Tuple

from services import wake_state
from services.turn_ledger import SCREEN_THOUGHT_SOURCES
from services.wake_state import SPEAK_LINE, speak_line

logger = logging.getLogger(__name__)

TRACKED_SOURCES = SCREEN_THOUGHT_SOURCES
# The owner's own turn asked on the stage itself (``screen_ask``): they are at
# the screen, so its thinking shows there like a wake's. Set in the context
# the turn's task is started from (``chat_detached.start_run`` copies it);
# only the ``chat`` turn itself is followed, never work it spawns.
ON_SCREEN: contextvars.ContextVar[bool] = contextvars.ContextVar("edward_screen_asked", default=False)
SCREEN_ABOUT = "screen"
MAX_LINES = 24
SUMMARY_MAX_LINES = 8  # one summary, said whole, up to this many lines
LINE_MAX_CHARS = 220
MAX_RECEIPTS = 12
# What one wake's own page may read back to (``running``, 2026-12-22): the owner
# opens it late and reads along from near the start. One thought can be several
# lines, so this is far past the stage's MAX_LINES.
MAX_READ_ALONG = 200
MAX_FOLDS = 3
MAX_LIVE = 8  # a turn whose end never came must not pile up
STALE_AFTER = timedelta(minutes=20)
FOLD_FALLBACK = "I looked things over."
# A turn that failed or was cut off (its model call errored, the wake's
# timeout cancelled it) folds to this, never to "I looked things over." or
# to its last half-finished thought (review 2026-09-28).
FOLD_UNFINISHED = "I didn't get to finish that."
UNFINISHED_OUTCOMES = ("error", "stopped")
PULSE_ABOUT = "surfaces"
# Wakes whose thinking is about the owner's private messages (2026-10-11):
# the lane shows their tools and this one line, never their words — the
# same line the wake state, Today and the frontend show (wake_state).
PRIVATE_ABOUTS = ("speak",)
_SEEN_MAX = 256  # summaries remembered per turn, so a repeat is said once


# ---------------------------------------------------------------- pure --

_BOLD_HEADING = re.compile(r"^\s*(\*\*|__)(?P<head>[^\n]+?)\1\s*(?:\n+|$)")
_HASH_HEADING = re.compile(r"^\s*#{1,6}\s+[^\n]*(?:\n+|$)")
_LINE_HASH = re.compile(r"(?m)^\s*#{1,6}\s*")
_LINE_BULLET = re.compile(r"(?m)^\s*(?:[-*+•]|\d{1,3}[.)])\s+")
_EMPHASIS = re.compile(r"\*\*|__|`+")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def _strip_markdown(text: str) -> str:
    text = _LINE_HASH.sub("", text)
    text = _LINE_BULLET.sub("", text)
    text = _EMPHASIS.sub("", text)
    return " ".join(text.split())


def _cap(text: str, limit: int = LINE_MAX_CHARS) -> str:
    """Whole sentences up to ``limit``; else words and an ellipsis."""
    if len(text) <= limit:
        return text
    kept = ""
    for sentence in _SENTENCE_END.split(text):
        joined = f"{kept} {sentence}".strip()
        if len(joined) > limit:
            break
        kept = joined
    if kept:
        return kept
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + "…"


def thought_line(text: Any) -> Optional[str]:
    """One reasoning summary as a line for the screen: markdown stripped,
    a bold (or ``#``) heading dropped when a body follows it, the first
    sentences within ``LINE_MAX_CHARS``. None when nothing is left.
    Pure; not scrubbed (``_line_for`` does that)."""
    if not isinstance(text, str) or not text.strip():
        return None
    flat = _strip_markdown(_body(text))
    return _cap(flat) if flat else None


def _body(text: str) -> str:
    """The summary without the bold (or ``#``) heading a body follows."""
    body = text.strip()
    for heading in (_BOLD_HEADING, _HASH_HEADING):
        m = heading.match(body)
        if m and body[m.end():].strip():
            return body[m.end():]
    return body


def thought_lines(text: Any) -> List[str]:
    """One reasoning summary, whole, as lines to read along: a paragraph
    starts a line, sentences share one up to ``LINE_MAX_CHARS``, a longer
    sentence runs on to the next. At most ``SUMMARY_MAX_LINES``; what is
    past them ends in an ellipsis. Pure; not scrubbed."""
    if not isinstance(text, str) or not text.strip():
        return []
    out: List[str] = []
    for paragraph in re.split(r"\n\s*\n", _body(text)):
        line = ""
        for sentence in _SENTENCE_END.split(_strip_markdown(paragraph)):
            if line and len(line) + 1 + len(sentence) > LINE_MAX_CHARS:
                out.append(line)
                line = ""
            line = f"{line} {sentence}".strip()
            while len(line) > LINE_MAX_CHARS:
                cut = line.rfind(" ", 1, LINE_MAX_CHARS + 1)
                cut = cut if cut > 0 else LINE_MAX_CHARS
                out.append(line[:cut])
                line = line[cut:].strip()
        if line:
            out.append(line)
    if len(out) > SUMMARY_MAX_LINES:
        out = out[:SUMMARY_MAX_LINES]
        out[-1] = out[-1][: LINE_MAX_CHARS - 1].rstrip(" ,;:-.") + "…"
    return out


def _new_lines(texts: Iterable[Any], seen: Iterable[str]) -> List[Tuple[str, str]]:
    """(the full summary, one of its lines) for each summary not said yet.
    A summary that looks like it carries a secret is one hidden line."""
    said = set(seen)
    out: List[Tuple[str, str]] = []
    for text in list(texts or [])[:MAX_LINES]:
        if not isinstance(text, str) or text in said:
            continue
        said.add(text)
        lines = thought_lines(text)
        if lines and any(_scrubbed(text, line) != line for line in lines):
            lines = lines[:1]
        out.extend((text, line) for line in lines)
    return out


def _scrubbed(full: str, line: str) -> str:
    """Fail closed: the whole line hides when either the full summary or
    the line shown looks like it carries a secret (a cut can hide the
    tail a pattern needs)."""
    from services.graph import turn_trace

    known = turn_trace.known_secrets_safely()
    for text in (full, line):
        if turn_trace._scrub(text, known) == turn_trace.REDACTED:
            return turn_trace.REDACTED
    return line


def _iso(when: datetime) -> str:
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).isoformat()


def _now(now: Optional[datetime]) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)


# ------------------------------------------------------------ the state --

class _Live:
    __slots__ = ("turn", "source", "about", "since", "lines", "receipts", "tool_count", "seen",
                 "glance", "read_messages", "said", "did")

    def __init__(self, turn: str, source: str, about: Optional[str], since: datetime):
        self.turn = turn
        self.source = source
        self.about = about
        self.since = since
        self.lines: Deque[Dict[str, str]] = deque(maxlen=MAX_LINES)
        self.receipts: Deque[Dict[str, str]] = deque(maxlen=MAX_RECEIPTS)
        self.tool_count = 0
        self.seen: Deque[str] = deque(maxlen=_SEEN_MAX)
        # For a phone's lock screen (``glance_thought``): his latest line that
        # may be read there, and whether he has opened the owner's messages.
        self.glance: Optional[str] = None
        self.read_messages = False
        self.said: Deque[Dict[str, str]] = deque(maxlen=MAX_READ_ALONG)
        self.did: Deque[Dict[str, str]] = deque(maxlen=MAX_READ_ALONG)

    def view(self, whole: bool = False) -> Dict[str, Any]:
        return {
            "turn": self.turn,
            "source": self.source,
            "about": self.about,
            "since": _iso(self.since),
            "lines": [dict(ln) for ln in (self.said if whole else self.lines)],
            "receipts": [dict(r) for r in (self.did if whole else self.receipts)],
        }


_lock = threading.Lock()
_live: Dict[str, _Live] = {}  # insertion order = the order turns began
_folds: Deque[Dict[str, Any]] = deque(maxlen=MAX_FOLDS)


def on_screen() -> bool:
    """This context is a turn the owner asked on the stage (``ON_SCREEN``)."""
    try:
        return bool(ON_SCREEN.get())
    except Exception:  # noqa: BLE001
        return False


def follows(rec: Any) -> bool:
    """The stage shows this turn's thinking: a wake, the pulse, or the owner's
    own turn asked on the stage."""
    source = getattr(rec, "source", None)
    return source in TRACKED_SOURCES or (source == "chat" and on_screen())


def _tracked(rec: Any) -> Optional[str]:
    """The turn id when the stage follows ``rec`` (``follows``), else None."""
    if rec is None or not follows(rec):
        return None
    turn = getattr(rec, "id", None)
    return str(turn) if turn else None


def _about(source: str) -> Optional[str]:
    if source == "chat":
        return SCREEN_ABOUT
    try:
        from services.provenance_service import current_source_context

        reason = current_source_context().get("wake_reason")
        if isinstance(reason, str) and reason.strip():
            return reason.strip()[:40]
    except Exception:  # noqa: BLE001
        pass
    return PULSE_ABOUT if source == "pulse" else None


# ------------------------------------------------------------ the hooks --

def begin(rec: Any, now: Optional[datetime] = None) -> None:
    """A mind or pulse turn started (``turn_ledger.begin_turn``)."""
    try:
        turn = _tracked(rec)
        if turn is None:
            return
        live = _Live(turn, rec.source, _about(rec.source), _now(now))
        with _lock:
            _live.pop(turn, None)
            _live[turn] = live
            while len(_live) > MAX_LIVE:
                _live.pop(next(iter(_live)))
    except Exception as exc:  # noqa: BLE001 — the screen never breaks a turn
        logger.debug("screen thoughts begin failed: %s", exc)


def note_reasoning(rec: Any, texts: Iterable[Any], now: Optional[datetime] = None) -> None:
    """The reasoning summaries one model response added, whole, as lines."""
    try:
        turn = _tracked(rec)
        if turn is None:
            return
        with _lock:
            live = _live.get(turn)
        if live is None or live.about in PRIVATE_ABOUTS:
            return
        at = _iso(_now(now))
        for text, line in _new_lines(texts, live.seen):
            line = _scrubbed(text, line)
            glance = _glance(live, text)
            with _lock:
                live.seen.append(text)
                live.lines.append({"text": line, "at": at})
                live.said.append(live.lines[-1])
                live.glance = None if live.read_messages else glance
    except Exception as exc:  # noqa: BLE001
        logger.debug("screen thoughts reasoning failed: %s", exc)


def tool_started(rec: Any, name: Any, now: Optional[datetime] = None) -> None:
    """A tool began: a ``running`` receipt, by name only."""
    try:
        turn = _tracked(rec)
        if turn is None:
            return
        with _lock:
            live = _live.get(turn)
            if live is None:
                return
            _latch_messages(live, name)
            live.receipts.append({"tool": str(name or "?")[:64], "state": "running", "at": _iso(_now(now))})
            live.did.append(live.receipts[-1])
            live.tool_count += 1
    except Exception as exc:  # noqa: BLE001
        logger.debug("screen thoughts tool start failed: %s", exc)


def tool_finished(rec: Any, name: Any, ok: bool, now: Optional[datetime] = None) -> None:
    """A tool ended: its latest ``running`` receipt settles to ok/error. A
    call answered without running (the loop's precheck) gets its own."""
    try:
        turn = _tracked(rec)
        if turn is None:
            return
        tool = str(name or "?")[:64]
        state = "ok" if ok else "error"
        with _lock:
            live = _live.get(turn)
            if live is None:
                return
            _latch_messages(live, name)
            for receipt in reversed(live.receipts):
                if receipt["tool"] == tool and receipt["state"] == "running":
                    receipt["state"] = state
                    return
            live.receipts.append({"tool": tool, "state": state, "at": _iso(_now(now))})
            live.did.append(live.receipts[-1])
            live.tool_count += 1
    except Exception as exc:  # noqa: BLE001
        logger.debug("screen thoughts tool end failed: %s", exc)


def end(rec: Any, now: Optional[datetime] = None) -> None:
    """The turn ended (``turn_ledger.end_turn``): it leaves ``thinking``
    and folds into one line — its last line, or "I looked things over.";
    a turn that ended ``error`` or ``stopped`` folds to "I didn't get to
    finish that." (the fold reads as a conclusion, so it must be one). Its
    lines go with it, and ``recent`` looks again soon for its closing note."""
    global _ended_at
    try:
        turn = _tracked(rec)
        if turn is None:
            return
        with _lock:
            live = _live.pop(turn, None)
            if live is None:
                return
            if getattr(rec, "outcome", None) in UNFINISHED_OUTCOMES:
                text = FOLD_UNFINISHED
            elif live.about in PRIVATE_ABOUTS:
                text = SPEAK_LINE
            else:
                text = live.lines[-1]["text"] if live.lines else FOLD_FALLBACK
            _folds.append({
                "text": text,
                "about": live.about,
                "at": _iso(_now(now)),
                "tools": live.tool_count,
                "turn": live.turn,
                "lines": [dict(ln) for ln in live.lines],
            })
            _ended_at = _monotonic()
    except Exception as exc:  # noqa: BLE001
        logger.debug("screen thoughts end failed: %s", exc)


def _glance(live: _Live, text: str) -> Optional[str]:
    """This thought as a phone's lock screen may show it, else None."""
    from services import glance_thought

    if live.source != "mind" or live.read_messages or live.about in glance_thought.PRIVATE_REASONS:
        return None
    return glance_thought.glance_line(text)


def _latch_messages(live: _Live, name: Any) -> None:
    """Under ``_lock``. Once a wake has opened the owner's messages, what it thinks
    may be about them: no lock screen line for the rest of it."""
    from services.glance_thought import MESSAGE_TOOLS

    if name in MESSAGE_TOOLS:
        live.read_messages, live.glance = True, None


# ------------------------------------------------------------- the view --

def glance_of(turn: Any) -> Optional[str]:
    """The live turn's latest line a lock screen may show, else None."""
    with _lock:
        live = _live.get(turn) if isinstance(turn, str) else None
        return live.glance if live is not None else None


def running(*, turn: Optional[str] = None, about: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """One live turn's view, by its id or (the newest) by its reason; with
    everything it said so far (``MAX_READ_ALONG``), not the stage's last few."""
    with _lock:
        for live in reversed(list(_live.values())):
            if (turn is not None and live.turn == turn) or (turn is None and about is not None and live.about == about):
                return live.view(whole=True)
    return None



def snapshot(now: Optional[datetime] = None) -> Dict[str, Any]:
    """``{"thinking": <the newest live turn> | None, "folded": [...], "now"}``.
    The pulse never takes the lane from a wake or from the owner's own turn, so what
    being read is not swapped for screen tidying halfway. Lines, receipts
    and folds are oldest first; only the newest fold carries its ``lines``. A live turn older than
    ``STALE_AFTER`` is dropped (and forgotten)."""
    at = _now(now)
    with _lock:
        for turn in [t for t, live in _live.items() if at - live.since > STALE_AFTER]:
            _live.pop(turn, None)
        turns = list(reversed(_live.values()))
        newest = next((t for t in turns if t.source != "pulse"), turns[0] if turns else None)
        folds = [dict(f) for f in _folds]
        for old in folds[:-1]:
            old.pop("lines", None)
        return {
            "thinking": newest.view() if newest is not None else None,
            "folded": folds,
            "now": _iso(at),
        }


def empty_snapshot(now: Optional[datetime] = None) -> Dict[str, Any]:
    """What the route answers when anything goes wrong."""
    return {"thinking": None, "folded": [], "now": _iso(_now(now))}


def reset() -> None:
    """Tests: forget everything."""
    global _recent_cache, _ended_at
    _ended_at = None
    with _lock:
        _live.clear()
        _folds.clear()
    _recent_cache = None


# ----------------------------------------------------- recent thoughts --

MAX_RECENT = 12
RECENT_HOURS = 12
RECENT_TTL_S = 30.0
# A wake's closing note is written just after its turn ends: for this long
# after an end the cache is short, so what he concluded follows his thoughts.
RECENT_AFTER_END_S = 12.0
RECENT_SOON_TTL_S = 1.5
RECENT_READ_TIMEOUT_S = 3.0
_RECENT_ROWS_CAP = 200
# The mind's wakes that thought (not a failure or a quota skip); the pulse
# records no mind row (``record=False``) and ``surfaces`` is left out anyway.
_MIND_OUTCOMES = ("acted", "left_alone")
_MIND_NOT_THOUGHTS = ("surfaces",)
_BOILERPLATE = re.compile(
    r"^\(?(no note|nothing( to do| new| to add)?|none|n/?a|ok(ay)?|done)\)?[.!]?$", re.I)
_JOB_DEFAULT = re.compile(r"^[a-z_]+ (done|skipped|failed)$")
# Failure reports that close a wake without being a thought: the tool loop's
# ``tool_policy.honest_ending`` (the model never answered, the rounds ran
# out — recorded ``left_alone`` or ``acted``, and retried as a failure by
# ``mind_service.should_retry_wake``), ``mind_service.RETRY_MARK`` echoed
# back, and a tool's ``Tool error:`` answer. Round 1 folds an unfinished
# turn to ``FOLD_UNFINISHED`` for the same reason.
_FAILURE_PREFIXES = ("i stopped before finishing", "(retry ", "tool error:")


def _row_get(row: Any, key: str) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    return getattr(row, key, None)


def _thought_of(row: Any) -> Optional[Tuple[str, str]]:
    """(about, kind) when the row is one of his thoughts, else None."""
    kind, source, outcome = _row_get(row, "kind"), _row_get(row, "source"), _row_get(row, "outcome")
    if kind == "mind" and outcome in _MIND_OUTCOMES and source and source not in _MIND_NOT_THOUGHTS:
        return str(source)[:40], "mind"
    return None


def _boilerplate(text: str) -> bool:
    flat = text.strip()
    return (not flat or bool(_BOILERPLATE.match(flat)) or bool(_JOB_DEFAULT.match(flat))
            or flat.lower().startswith(_FAILURE_PREFIXES))


def recent_lines(rows: Iterable[Any], now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """His own thought lines from ledger rows (dicts or models with kind,
    source, outcome, reason, created_at — naive UTC): the last
    ``RECENT_HOURS``, newest last, at most ``MAX_RECENT``; one line per
    note. A ``speak`` wake's note is a fixed line (``speak_line``), never its own words.
    ``{"text", "at", "about", "kind"}``. Pure but for the secret scan."""
    at_now = _now(now)
    since = at_now - timedelta(hours=RECENT_HOURS)
    found: List[Tuple[datetime, Dict[str, Any]]] = []
    for row in rows or []:
        try:
            what = _thought_of(row)
            created = _row_get(row, "created_at")
            if what is None or not isinstance(created, datetime):
                continue
            when = created if created.tzinfo is not None else created.replace(tzinfo=timezone.utc)
            if when < since or when > at_now + timedelta(minutes=5):
                continue
            reason = _row_get(row, "reason")
            if not isinstance(reason, str) or _boilerplate(reason):
                continue
            if what[0] in PRIVATE_ABOUTS:
                found.append((when, {"text": speak_line(reason), "at": _iso(when), "about": what[0], "kind": what[1]}))
                continue
            line = thought_line(reason)
            if line is None or _boilerplate(line):
                continue
            if _scrubbed(reason, line) != line:
                continue  # fail closed: a line that looks like a secret is left out
            found.append((when, {"text": line, "at": _iso(when), "about": what[0], "kind": what[1]}))
        except Exception as exc:  # noqa: BLE001 — one odd row never costs the rest
            logger.debug("screen thoughts: skipped a ledger row: %s", exc)
    found.sort(key=lambda item: item[0])
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for _, line in found:
        key = " ".join(line["text"].lower().split())
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
    return out[-MAX_RECENT:]


async def _read_recent_rows(since: datetime) -> List[Dict[str, Any]]:
    """The candidate ``ledger_events`` rows since ``since`` (newest first,
    bounded). ``created_at`` is naive UTC: the session's zone is UTC."""
    from sqlalchemy import select

    from services.database import LedgerEventModel, async_session

    naive = since.astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        rows = (await s.execute(
            select(LedgerEventModel.kind, LedgerEventModel.source, LedgerEventModel.outcome,
                   LedgerEventModel.reason, LedgerEventModel.created_at)
            .where(LedgerEventModel.kind == "mind", LedgerEventModel.created_at >= naive)
            .order_by(LedgerEventModel.created_at.desc())
            .limit(_RECENT_ROWS_CAP)
        )).all()
    return [{"kind": r.kind, "source": r.source, "outcome": r.outcome, "reason": r.reason,
             "created_at": r.created_at} for r in rows]


def _monotonic() -> float:
    return time.monotonic()


_ended_at: Optional[float] = None
_recent_cache: Optional[Tuple[float, List[Dict[str, Any]]]] = None


def _recent_ttl() -> float:
    ended = _ended_at
    just_ended = ended is not None and _monotonic() - ended < RECENT_AFTER_END_S
    return RECENT_SOON_TTL_S if just_ended else RECENT_TTL_S


async def recent(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """His recent thoughts for the lane (``recent_lines`` over the ledger),
    cached ``_recent_ttl()``. Never raises: a failure reads as ``[]`` (and
    is cached too, so a sick database is not asked every 2 s)."""
    global _recent_cache
    try:
        cached = _recent_cache
        if cached is not None and _monotonic() - cached[0] < _recent_ttl():
            return [dict(ln) for ln in cached[1]]
        at = _now(now)
        try:
            rows = await asyncio.wait_for(_read_recent_rows(at - timedelta(hours=RECENT_HOURS)),
                                          timeout=RECENT_READ_TIMEOUT_S)
            lines = recent_lines(rows, now=at)
        except Exception as exc:  # noqa: BLE001
            logger.debug("screen thoughts: recent unavailable: %s", exc)
            lines = []
        _recent_cache = (_monotonic(), lines)
        return [dict(ln) for ln in lines]
    except Exception as exc:  # noqa: BLE001
        logger.debug("screen thoughts: recent failed: %s", exc)
        return []
