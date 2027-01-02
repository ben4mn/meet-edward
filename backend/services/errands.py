"""An errand and everything that hangs off it: one link, one stop.

Closing a task is not enough: a later wake can read what the work left behind
(an intention, a promise) and start the same thing again, because nothing else
knew it belonged to the task.

**Link.** Whatever he starts is stamped with the errand it is for, who asked
and the chat, without him passing an id. A wake works on its ``Scope`` (a
contextvar, as ``call_service.asker_scope`` is); a turn also on the tasks it
touched and the calls it placed for none (``TurnRecord.errands``). An errand is
a pursuit's id or, for what never became one, ``call:<id>`` (a call, its
retries and what it left to do) or ``event:<id>`` (all that a wake started). No
column was added: ``event_metadata`` (``loop`` for a task, ``errand`` for a
chain, ``asked_by``, ``asked_in``), a call's ``pursuit_id`` or
``asked_json.errand``, a session's registry row, a long job's row
(``services/jobs.py``), a memory's or a promise's ``source_ref``.

**Stop.** ``stop`` ends an errand and what is linked to it and returns each
thing by name; apart from them, what only looks related, for him to judge —
code never guesses. What cannot be taken back (a call on the line), and what
the owner asked for themselves and so stays, is said.

**Remembered.** The owner's stop is a ``ledger_events`` row (``kind="stop"``); every
wake is shown the last ``STOPPED_DAYS`` of them, and one that is about to start
the same thing again, a new task for it too, is told first. A fact:
``loop="none"`` (``id="none"`` on a task) goes on.
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

from services.toolset.result import ToolFailure
from services.owner import owner_name

LEDGER_KIND = "stop"
STOPPED_DAYS = 14          # how long a wake is told what the owner stopped
MAX_STOPPED = 5
SETTLE_HOURS = 24          # how long after a stop the sweep still ends what arrives late
CALLS_DAYS = 14            # calls a stop by words looks through
MAX_RELATED = 8
MAX_FOUND = 25
SESSION_STOP_S = 20.0      # a coding session's stop, inside the owner's request (the tunnel gives up at 100 s)
WHAT_CHARS = 160
WORDS_CHARS = 200
LIVE_EVENTS = ("pending", "processing", "paused")   # paused: held while the Claude credit is out
LIVE_CALLS = ("starting", "ringing")
KEEP_OFF = ("none", "no", "off")                    # loop="none"
A_TAP = f"{owner_name()} stopped it."                # what Stop on the page writes: not the owner's own words
NOT_HEARD = f"{owner_name()} hasn't heard this yet: tell_owner with what you did and why you stopped."
TELL_HIM = "Tell them what ended, each by name."
_WAKES = ("mind", "pulse", "scheduled_event")       # turns whose "message" is no person's


# ------------------------------------------------------------ what he is on --

@dataclass(frozen=True)
class Scope:
    """What the running turn works on: its errand (several when a ``pursuit``
    wake is handed several due tasks), who asked for it and where."""
    refs: Tuple[str, ...] = ()
    asked_by: Optional[str] = None    # owner | friend | edward
    asked_in: Optional[str] = None    # the conversation they asked in
    event_id: Optional[str] = None    # the scheduled event this turn runs for
    owners_word: bool = False           # it carries out what the owner has just said on the phone


_SCOPE: "contextvars.ContextVar[Scope]" = contextvars.ContextVar("edward_errand", default=Scope())


def current() -> Scope:
    return _SCOPE.get()


@contextmanager
def scope(s: Scope) -> Iterator[Scope]:
    token = _SCOPE.set(s)
    try:
        yield s
    finally:
        _SCOPE.reset(token)


def task_scope(p: Any) -> Scope:
    return Scope(refs=(p.id,), asked_by=_owner(p), asked_in=getattr(p, "conversation_id", None))


@contextmanager
def wake_scope(reason: str, pack: Any) -> Iterator[Scope]:
    """What one wake of the mind works on. ``self``: what its event is for (the
    scheduler set it). ``pursuit``: the tasks that are due. Any other: nothing —
    ``request_wake`` copies the asking turn's context into the wake's task."""
    if reason == "self":
        yield current()
        return
    due = list(getattr(pack, "pursuits_due", None) or []) if reason == "pursuit" else []
    with scope(task_scope(due[0]) if len(due) == 1 else Scope(refs=tuple(p.id for p in due))) as s:
        yield s


def _turn() -> Any:
    try:
        from services.turn_ledger import current_turn

        return current_turn()
    except Exception:  # noqa: BLE001 — a link is never worth the turn
        return None


def touch(p: Any) -> None:
    """This turn works on ``p``: what it starts next is likely for it. Not once it is closed: what the owner
    asks for after a stop is not what he stopped."""
    rec = _turn()
    if rec is not None and getattr(p, "status", None) in ("active", "paused"):
        rec.errands[p.id] = p.title


def rang(call_id: Any, ref: Optional[str], what: str) -> None:
    """This turn placed a call for no task: an errand of its own, or one more of the chain it is on."""
    rec = _turn()
    if rec is not None and call_id:
        rec.errands[ref if str(ref or "").startswith("call:") else f"call:{call_id}"] = what


def made(event_id: Any) -> None:
    """This turn planned it, so a stop later in the same turn is not about it (``stop``)."""
    planned = getattr(_turn(), "made", None)
    if planned is not None:
        planned.add(str(event_id))


def untouch(pursuit_id: str) -> None:
    rec = _turn()
    if rec is not None:
        rec.errands.pop(str(pursuit_id), None)


def owners_turn() -> bool:
    """The owner is the one speaking: his own turn, or the wake after he rang, which
    does what he said on the phone. Not another wake that answers him or an
    event he asked for: what is closed there is Edward's doing."""
    if current().owners_word:
        return True
    try:
        from services.toolset import policy as policy_mod

        p = policy_mod.current_policy()
        return bool(p.owner_asked) and p.source not in _WAKES
    except Exception:  # noqa: BLE001
        return False


def _owner(p: Any) -> str:
    return "edward" if getattr(p, "owner", "owner") == "edward" else "owner"


def _ping() -> Optional[Dict[str, Any]]:
    """Who this turn answers, when that is somebody who wrote or rang: one who
    rings from a withheld number has no chat."""
    try:
        from services.pings import hooks

        ctx = hooks.current_scope()
    except Exception:  # noqa: BLE001
        return None
    return ctx if isinstance(ctx, dict) and (ctx.get("chat_identifier") or ctx.get("third_party")) else None


def who_asked(task: Any = None) -> Tuple[Optional[str], Optional[str]]:
    """(who, the conversation) for what is started now: whoever speaks in this
    turn, else whom its wake works for, else the task's own, else himself."""
    from services.scheduled_events_service import OWNER_TURN_SOURCES

    rec, ping, s = _turn(), _ping(), current()
    here = getattr(rec, "conversation_id", None)
    if ping is not None:
        return ("friend" if ping.get("third_party") else "owner"), ping.get("conversation_id") or s.asked_in or here
    if getattr(rec, "source", None) in OWNER_TURN_SOURCES:
        return "owner", here
    if s.asked_by:
        return s.asked_by, s.asked_in
    if task is not None:
        return _owner(task), getattr(task, "conversation_id", None)
    return ("edward", here) if rec is not None else (None, None)


# -------------------------------------------------------------------- words --

# Everyday words that say nothing about which errand is meant.
_COMMON = frozenset("""
    the and for with from that this these those them they him her his hers you your our its who what when where which
    why how not but are was were has have had will would can could should may might all any some one two three about
    into onto over under off out than then there here just only also very more most much many new old call calling ring
    ringing rang phone text message email mail send sent ask asking tell say said check checking look looking see find
    get getting give make take put keep watch track try trying wait waiting need want let know hear come coming back
    again once still next remind reminder reminding follow following wake stop stopping start starting cancel cancelling
    done plan set buy buying book booking order pay fix confirm thing stuff task errand job update answer reply result
    new owner edward today tomorrow tonight morning afternoon evening night day week weekend month year hour minute time
    later soon now until after before monday tuesday wednesday thursday friday saturday sunday january february march
    april june july august september october november december number people nobody anybody somebody someone
""".split())
_PHONE = re.compile(r"\+?\d[\d\s().-]{5,}\d")
# A date or a clock time is no part of a number: "2026-12-28", "12/28", "14:30", "2pm".
_WHEN = re.compile(r"(?<!\d)(?:(?:19|20)\d\d-\d\d?-\d\d?|\d\d?/\d\d?(?:/\d{2,4})?|\d\d?:\d\d|\d\d?\s?[ap]\.?m\b)(?!\d)",
                   re.I)


def _words(text: Any) -> Set[str]:
    """The telling words of a text, singular; contractions say nothing."""
    out = set()
    for w in re.findall(r"[^\W\d_]{3,}", re.sub(r"\w+[’']t\b|[’']s\b", " ", str(text or "").lower())):
        w = w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        if w not in _COMMON and w + "s" not in _COMMON:
            out.add(w)
    return out


def _numbers(*texts: Any) -> Set[str]:
    from services.pursuit_links import digits

    return {d for t in texts for m in _PHONE.findall(_WHEN.sub(";", str(t or ""))) if (d := digits(m))}


# Eight digits that are a day: "20261221".
_DAY = re.compile(r"(?<!\d)(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)")


def _long_numbers(*texts: Any) -> Set[str]:
    """The order, reference and phone numbers in a task's own words: seven
    digits in one run, or ten in all. Shorter groups are years, days or a price
    range ("2026-2027", "21-28 2026", "1000-1500"), which two errands share by
    chance. A run counts by itself too: "100000001 2 pairs"."""
    out: Set[str] = set()
    for t in texts:
        for m in _PHONE.findall(_DAY.sub(";", _WHEN.sub(";", str(t or "")))):
            runs = re.findall(r"\d{7,}", m)
            if runs or len(re.sub(r"\D", "", m)) >= 10:
                out |= _numbers(m, *runs)
    return out


def _task_words(p: Any) -> Set[str]:
    names = [c.get("name") for c in getattr(p, "counterparties", None) or ()]
    return _words(" ".join(str(x or "") for x in
                           [p.title, *names, *((getattr(p, "watch", None) or {}).get("who") or [])]))


def _task_numbers(p: Any) -> Set[str]:
    return _numbers(*(f"{c.get('name')} {c.get('channel')}" for c in getattr(p, "counterparties", None) or ()))


def shares_words(text: Any, p: Any) -> bool:
    """Do these words name this task: a word of its title or of whom it deals
    with, two of its goal's, or a number of theirs? Pure."""
    said = _words(text)
    return bool(said & _task_words(p) or _numbers(text) & _task_numbers(p)
                or len(said & _words(getattr(p, "goal", ""))) >= 2)


def _one_line(text: Any, n: int = WHAT_CHARS) -> str:
    out = " ".join(str(text or "").split())
    return out if len(out) <= n else out[: n - 1].rstrip() + "…"


def _aware(dt: Any) -> Optional[datetime]:
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(dt, datetime):
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _clock(dt: Any) -> str:
    from services.timezone_utils import utc_to_local

    at = _aware(dt)
    return utc_to_local(at).strftime("%a %-d %b, %-I:%M %p").replace("AM", "am").replace("PM", "pm") if at else ""


def _now() -> datetime:
    from services import timezone_utils  # the one clock

    return timezone_utils.now_utc()


# -------------------------------------------------------------------- links --

def _json(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def is_task(ref: Optional[str]) -> bool:
    return bool(ref) and ":" not in str(ref)


def _came_from(row: Dict[str, Any]) -> str:
    """What the turn that placed a call was on, when that was no task: a chain
    of calls (``call:<id>``) or a wake (``event:<id>``); else "". Pure."""
    return str(_json(row.get("asked_json")).get("errand") or "")


def call_ref(row: Dict[str, Any]) -> str:
    """The errand a call is for: its task, the chain of calls it is one of, or
    itself, the first of one. Not the wake that placed it: that starts several
    things, and a stop of one took them all. What somebody asks
    for when he is the one who is rung is the readout wake's. Pure."""
    own = f"call:{row.get('id')}"
    if row.get("direction") == "inbound":
        wake = str(row.get("followup_event_id") or "")
        return f"event:{wake}" if len(wake) == 36 else own
    came = _came_from(row)
    return str(row.get("pursuit_id") or (came if came.startswith("call:") else own))


def session_ref(row: Optional[Dict[str, Any]]) -> Optional[str]:
    return (row or {}).get("loop") or (row or {}).get("errand") or None


def session_live(row: Dict[str, Any]) -> bool:
    """A coding session that still runs, and was not stopped since it was last
    seen (the sweep's watch has not looked yet). Pure."""
    from services.agents.watch import LIVE_SEEN

    return ((row.get("seen_state") or "working") in LIVE_SEEN
            and not str(row.get("stopped_at") or "") >= str(row.get("seen_at") or "0"))


@dataclass(frozen=True)
class Link:
    """What something he starts is for. ``ref`` None: nothing (``loop="none"``,
    or several could be meant). ``note`` tells him, in the tool's result."""
    ref: Optional[str] = None
    task: Any = None
    asked_by: Optional[str] = None
    asked_in: Optional[str] = None
    note: str = ""

    @property
    def open(self) -> Any:
        """The task while it is open; a closed one keeps the link only."""
        return self.task if getattr(self.task, "status", None) in ("active", "paused") else None

    def stamp(self) -> Dict[str, Any]:
        """For ``event_metadata``. ``errand: None`` says it is on nothing, so
        ``create_event`` lets it inherit nothing either."""
        out: Dict[str, Any] = {"loop" if is_task(self.ref) else "errand": self.ref}
        return {**out, **{k: v for k, v in (("asked_by", self.asked_by), ("asked_in", self.asked_in)) if v}}


async def link(text: Any, loop: Any = None, *, own_step: bool = False, wake: bool = False) -> Link:
    """The errand of what he is about to start. ``loop``: his word (an id, or
    ``none``). Else what the wake is for; else the task this turn worked on —
    at once for a step of his own (a wake, a script), by its words for a call or
    a reminder; else an open task of this chat the words name; else, for a
    ``wake``, the call this turn placed for no task (its retry). Raises when the owner
    has stopped it: the fact comes before the start, ``loop="none"`` goes on.
    Nothing else here stops a start: unreadable tasks leave it on nothing."""
    raw = str(loop or "").strip()
    if raw.lower() in KEEP_OFF:
        return Link()
    try:
        return await _link(text, raw, own_step, wake)
    except ToolFailure:
        raise
    except Exception as exc:  # noqa: BLE001 — what he starts matters more than what it is on
        print(f"[errands] could not link what he starts: {exc}")
        return Link(raw or None)


async def _link(text: Any, raw: str, own_step: bool, wake: bool) -> Link:
    from services import pursuit_service as ps

    if raw:
        p = await ps.get(raw)
        # A task he names says nothing of the number it rings: one a wake made after the stop did.
        await _news_first([raw], loop=raw,
                          numbers=_numbers(text) if is_task(raw) and _ping() is None and not owners_turn() else set())
        if p is not None:
            touch(p)
        by, where = who_asked(p)
        return Link(raw, p, by, where)
    s, on = current(), getattr(_turn(), "errands", None) or {}
    # Numbers in his own time only: a friend who asks is not told what the owner stopped.
    await _news_first([f"event:{s.event_id}"] if s.event_id else [],
                      numbers=_numbers(text) if _ping() is None and not owners_turn() else set())
    pool: Dict[str, Any] = {}
    for ref in filter(is_task, [*s.refs, *on]):
        p = await ps.get(ref)
        if p is not None:
            pool[p.id] = p
    sure = [p for p in pool.values() if p.id in s.refs]
    worked_on = [p for p in pool.values() if p.id not in s.refs]
    calls = [SimpleNamespace(id=r, title=what) for r, what in on.items() if wake and not is_task(r)]
    if not s.refs and owners_turn():
        chats = await _this_chat()
        pool.update({p.id: p for p in await ps.list_pursuits() if p.conversation_id in chats})
    named = [p for p in (*pool.values(), *calls) if shares_words(text, p)]
    pick = next((group[0] for group in (named, sure, worked_on if own_step else [],
                                        [] if sure or worked_on else calls) if len(group) == 1), None)
    if pick is not None and is_task(pick.id):
        await _news_first([pick.id])
        touch(pick)
        by, where = who_asked(pick)
        return Link(pick.id, pick, by, where, f' On [{pick.id}] {pick.title} (loop="none" keeps it off).')
    by, where = who_asked()
    chains = [pick.id] if pick is not None else [r for r in s.refs if not is_task(r)]
    if len(chains) == 1:
        await _news_first(chains)
        return Link(chains[0], None, by, where, f' Kept with {_ref_name(chains[0])} (loop="none" keeps it apart).')
    could = named or sure or worked_on or calls
    note = "" if not could else (
        " On no task; " + " or ".join(f"[{p.id}] {p.title}" for p in could) + " takes it with loop=<id>.")
    return Link(None, None, by, where, note)


async def before_task(*words: Any, sure: bool = False) -> Optional[datetime]:
    """Before a new task is opened: one in his own time whose words carry a
    number of what the owner stopped is told first (raises), unless he is ``sure``.
    Returns when the owner asked for what this wake is for, if he did: the task is
    his ask too. Unreadable stops hold nothing up."""
    if _ping() is not None or owners_turn():
        return None
    try:
        await _news_first([], numbers=set() if sure else _long_numbers(*words), task=True)
        return await _asked_at()
    except ToolFailure:
        raise
    except Exception as exc:  # noqa: BLE001 — the task matters more
        print(f"[errands] could not check a new task against what {owner_name()} stopped: {exc}")
        return None


def own_chain(ref: str) -> bool:
    """A chain that is no task, and the one this wake or turn is on: his ``loop`` may name it."""
    return not is_task(ref) and (ref in current().refs or ref in (getattr(_turn(), "errands", None) or {}))


def _ref_name(ref: str) -> str:
    kind, _, rid = str(ref).partition(":")
    return f"call {rid[:8]}" if kind == "call" else f"{kind.replace('_', ' ')} {rid}"


async def _this_chat() -> Set[str]:
    """The conversations that are this chat: its own, and for a ping every
    earlier ping's of the same chat (each has its own thread)."""
    rec, ping = _turn(), _ping()
    out = {str(c) for c in (getattr(rec, "conversation_id", None), (ping or {}).get("conversation_id")) if c}
    if ping is not None and ping.get("chat_identifier"):
        from sqlalchemy import text as sql

        from services.database import async_session

        try:
            async with async_session() as s:
                out |= set((await s.execute(sql("SELECT DISTINCT conversation_id FROM pings WHERE chat_identifier = :c "
                                                "AND conversation_id IS NOT NULL"),
                                            {"c": ping["chat_identifier"]})).scalars().all())
        except Exception as exc:  # noqa: BLE001 — a link is never worth the turn
            print(f"[errands] could not read this chat's pings: {exc}")
    return out


async def stamp(meta: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """``event_metadata`` with the errand it inherits, who asked and the chat
    (``scheduled_events_service.create_event``, for every caller). A wake also
    carries the chat its answer belongs in (``thread``, ``ping``), so a call it
    places answers whoever asked. ``requested_by_owner`` is never inherited: whose
    money and reach a turn has is its own."""
    out, s = dict(meta or {}), current()
    result = any(k in out for k in ("call_id", "agents", "jobs"))   # its call's, session's or job's errand, and chat, are its own
    if len(s.refs) == 1 and not result and "loop" not in out and "errand" not in out:
        out["loop" if is_task(s.refs[0]) else "errand"] = s.refs[0]
    if not out.get("errand"):
        out.pop("errand", None)
    if not out.get("asked_by"):
        by, where = who_asked()
        out.update({k: v for k, v in (("asked_by", by), ("asked_in", where)) if v})
    if out.get("type") == "mind_wake" and not result and not out.get("thread") and not out.get("ping"):
        from services import call_service

        asker = call_service.current_asker() or {}
        ping = asker.get("ping") or {}
        if ping.get("chat_identifier"):
            out["ping"] = ping
        elif asker.get("thread"):
            out["thread"] = asker["thread"]
        elif out.get("asked_by") == "owner" and (await _source(out.get("asked_in"))) == "user":
            out["thread"] = out["asked_in"]
    return out or None


async def _source(conversation_id: Optional[str]) -> Optional[str]:
    if not conversation_id:
        return None
    from services.conversation_service import get_conversation

    conv = await get_conversation(conversation_id)
    return getattr(conv, "source", None)


async def event_scope(event: Any) -> Scope:
    """What a fired event's turn works on: its errand, or — the first of one —
    the event itself. Never raises."""
    try:
        return await _event_scope(event)
    except Exception as exc:  # noqa: BLE001 — a link is never worth the event
        print(f"[errands] could not read what event {getattr(event, 'id', '?')} is for: {exc}")
        return Scope((f"event:{getattr(event, 'id', '?')}",), event_id=str(getattr(event, "id", "?")))


async def _event_scope(event: Any) -> Scope:
    from services import call_service, pursuit_logic as pl, pursuit_service as ps, scheduled_events_service as ses

    meta = _json(getattr(event, "event_metadata", None))
    refs: Tuple[str, ...] = tuple(filter(None, (meta.get("loop") or meta.get("errand"),)))
    by, where, owners_word = meta.get("asked_by"), meta.get("asked_in"), False
    if meta.get("call_id") and not refs:
        row = await call_service.get_row(str(meta["call_id"])) or {"id": meta["call_id"], "direction": "inbound"}
        refs = (call_ref(row),)
        # The owner rang: this wake does what he said. An errand he gave by phone owes him a readout too, and is not that.
        owners_word = bool(meta.get("readout") and meta.get("requested_by_owner") and row.get("direction") == "inbound")
    if meta.get("agents") and not refs:
        reg = await _registry()
        refs = tuple(dict.fromkeys(r for a in meta["agents"] if (r := session_ref(reg.get(a)))))
    if meta.get("jobs") and not refs:
        _going, on = await _long_jobs()
        refs = tuple(dict.fromkeys(r for name in meta["jobs"] if (r := on.get(name))))
    if refs and is_task(refs[0]) and meta.get("from") in ("script", "script_job"):
        p = await ps.get(refs[0])
        if p is not None and p.status in pl.CLOSED_STATUSES:
            # The task is over; a job that was not stopped with it was kept, and is on its own. By the job's own row:
            # one that runs once has completed by now.
            job = await ses.get_event(str(meta["job"])) if meta.get("job") else None
            kept = job.status != "cancelled" if job is not None else await ps.live_jobs(p)
            if kept:
                refs = (f"event:{meta.get('job') or event.id}",)
    ping = meta.get("ping") if isinstance(meta.get("ping"), dict) else {}
    if not by and (ping.get("chat_identifier") or meta.get("requested_by_owner") or meta.get("thread")):
        by = "friend" if ping.get("third_party") else "owner"
        where = where or ping.get("conversation_id") or meta.get("thread")
    if not by and len(refs) == 1 and is_task(refs[0]) and (p := await ps.get(refs[0])) is not None:
        by, where = _owner(p), p.conversation_id
    if not by:
        by = "owner" if ses.event_is_owners(event) else "edward"
    return Scope(refs or (f"event:{event.id}",), by, where or getattr(event, "conversation_id", None), str(event.id),
                 owners_word)


def source_fields(rec: Any = None) -> Dict[str, Any]:
    """For ``provenance_service.turn_source_ref``: the errand of a memory or a
    promise written now. ``pursuit_id`` / ``errand``: the wake was for it.
    ``pursuit_ids``: the turn worked on them (a task, a call it placed), which
    the promise need not have. ``rec``: a turn that has ended, for what is read
    after it (``memory_service.remember_owners_words``)."""
    s, rec = current(), rec or _turn()
    out: Dict[str, Any] = {}
    if len(s.refs) == 1:
        out["pursuit_id" if is_task(s.refs[0]) else "errand"] = s.refs[0]
    also = [*filter(is_task, s.refs), *(getattr(rec, "errands", None) or {})]
    out["pursuit_ids"] = [r for r in dict.fromkeys(also) if r not in (out.get("pursuit_id"), out.get("errand"))]
    if s.refs:
        out["asked_by"], out["asked_in"] = who_asked()
    return {k: v for k, v in out.items() if v}


async def _registry() -> Dict[str, Any]:
    from services.agents import common

    try:
        return await asyncio.to_thread(common.read_registry)
    except Exception as exc:  # noqa: BLE001
        print(f"[errands] the coding sessions could not be read: {exc}")
        return {}


async def _long_jobs() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    """(his long jobs that run, by name; the errand of every one he had). """
    from services import jobs

    try:
        return {j["name"]: j for j in await asyncio.to_thread(jobs.running)}, await asyncio.to_thread(jobs.errands)
    except Exception as exc:  # noqa: BLE001
        print(f"[errands] his long jobs could not be read: {exc}")
        return {}, {}


async def stamp_started(conversation_id: Optional[str], since: str) -> None:
    """A coding session or a long job he just started in his shell (``agents
    start``, ``jobs run``) is on this turn's errand. ``errand``, not ``loop``:
    his own ``--loop`` and ``--for`` also move its news onto the task's log,
    which is his call. Never raises."""
    from services import jobs
    from services.agents import common

    async def errand(text: str) -> Optional[str]:
        try:
            return (await link(text, own_step=True)).ref
        except ToolFailure:  # The owner stopped it since: the sweep ends what he started with it (``settle``)
            return current().refs[0] if len(current().refs) == 1 else None

    try:
        fresh = {ref: row for ref, row in (await _registry()).items()
                 if row.get("conversation_id") == conversation_id and str(row.get("started_at") or "") >= since
                 and not session_ref(row)}
        marks = {ref: on for ref, row in fresh.items() if (on := await errand(f"{row.get('name')} {row.get('prompt')}"))}

        def write() -> None:
            with common.registry() as reg:
                for ref, on in marks.items():
                    if ref in reg:
                        reg[ref]["errand"] = on

        if marks:
            await asyncio.to_thread(write)
        for row in await asyncio.to_thread(jobs.unlinked, conversation_id, since):
            if on := await errand(f"{row['name']} {row['command']}"):
                await asyncio.to_thread(jobs.belongs, row["name"], on)
    except Exception as exc:  # noqa: BLE001 — what he started runs either way
        print(f"[errands] could not put what his shell started on its errand: {exc}")


# ----------------------------------------------------------- what the owner stopped --

@dataclass(frozen=True)
class Stop:
    ref: str
    title: str
    at: datetime
    words: str = ""
    done: bool = False           # The owner closed it as done: it is over, not called off
    numbers: Tuple[str, ...] = ()
    named: Tuple[str, ...] = ()  # the long numbers in its own words (an order's), which a new task is held against
    part: bool = False           # a call the stopped wake had placed: ended with it, not said apart

    def line(self) -> str:
        said = f": “{_one_line(self.words, WORDS_CHARS)}”" if self.words and self.words != A_TAP else ""
        name = f"[{self.ref}]" if is_task(self.ref) else f"({_ref_name(self.ref)})"
        return f"{self.title} — {owner_name()}, {_clock(self.at)}{said} {name}"


async def stops(now: Optional[datetime] = None, *, hours: float = STOPPED_DAYS * 24,
                refs: Optional[Sequence[str]] = None) -> List[Stop]:
    """What the owner ended in the window, newest first, one each; a task he started
    again is not in it. ``refs``: only these, however long ago."""
    from sqlalchemy import or_, select

    from services import pursuit_logic as pl
    from services.database import LedgerEventModel, PursuitModel, async_session
    from services.pursuit_service import to_pursuit

    since = (_aware(now) or _now()) - timedelta(hours=hours)
    bare = since.replace(tzinfo=None)
    q = select(LedgerEventModel).where(LedgerEventModel.kind == LEDGER_KIND, LedgerEventModel.source == "owner")
    q = q.where(LedgerEventModel.ref_id.in_(list(refs)) if refs is not None else LedgerEventModel.created_at >= bare)
    async with async_session() as s:
        rows = {}
        for r in (await s.execute(q.order_by(LedgerEventModel.id))).scalars().all():
            rows[r.ref_id] = (r, _json(r.detail_json))
        stopped = [r for r in rows if is_task(r)]
        mine = PursuitModel.id.in_(list(refs)) if refs is not None else or_(
            PursuitModel.id.in_(stopped), (PursuitModel.closed_by == "owner") & (PursuitModel.closed_at >= bare))
        tasks = {p.id: to_pursuit(p) for p in (await s.execute(select(PursuitModel).where(mine))).scalars().all()}

    def named(*words: Any) -> Tuple[str, ...]:
        return tuple(sorted(_long_numbers(*words)))

    out: Dict[str, Stop] = {}
    for ref, (r, d) in rows.items():
        p, at = tasks.get(ref), _aware(d.get("at")) or _aware(r.created_at)
        if p is None or (p.status in pl.CLOSED_STATUSES and p.closed_at and at >= p.closed_at):
            words = (p.title, p.goal) if p is not None else (d.get("title"),)
            out[ref] = Stop(ref, str(d.get("title") or ref), at, r.reason or "", False, tuple(d.get("numbers") or ()),
                            named(*words), bool(d.get("part")))
        # Else he took it up again after that stop; how it ended since is the row's own word, below.
    for p in tasks.values():
        if p.id not in out and p.closed_by == "owner" and p.status in pl.CLOSED_STATUSES:
            out[p.id] = Stop(p.id, p.title, p.closed_at, p.result or "", p.status == "done",
                             tuple(sorted(_task_numbers(p))), named(p.title, p.goal))
    return sorted((x for x in out.values() if refs is not None or x.at >= since), key=lambda x: x.at, reverse=True)


async def stopped_lines(now: Optional[datetime] = None) -> List[str]:
    """What the owner stopped lately, for a wake's pack and a fired event's trigger.
    Never raises."""
    try:
        return [x.line() for x in await stops(now) if not x.done and not x.part][:MAX_STOPPED]
    except Exception as exc:  # noqa: BLE001 — a pack line is never worth the wake
        print(f"[errands] could not read what {owner_name()} stopped: {exc}")
        return []


async def _asked_at(loop: Optional[str] = None) -> Optional[datetime]:
    """When the owner last asked for what this wake is for, or for the task ``loop``
    names; None: he did not, or it cannot be told."""
    s = current()
    refs = [*(s.refs if s.asked_by == "owner" and len(s.refs) == 1 else ()), *filter(is_task, [loop])]
    return max([at for r in dict.fromkeys(refs) if (at := await _ref_asked_at(r))], default=None)


async def _ref_asked_at(ref: str) -> Optional[datetime]:
    from services import call_service, scheduled_events_service as ses

    kind, _, rid = ref.rpartition(":")
    if kind == "call":
        return _aware((await call_service.get_row(rid) or {}).get("created_at"))
    if kind:
        return _aware(getattr(await ses.get_event(rid), "created_at", None))
    return await _task_asked_at(rid)


async def asked_by_owner(pid: str) -> bool:
    """Did the owner ask for this task, in a turn or a ping of their own?"""
    return await _task_asked_at(str(pid)) is not None


async def _task_asked_at(pid: str) -> Optional[datetime]:
    """When the owner last asked for this task: he started it (in a chat or a ping of
    his, on the page), a wake opened it for what he had asked (``before_task``),
    or he took it up again. A task for the owner is not always one he asked for."""
    from sqlalchemy import select

    from services import pursuit_service as ps
    from services.database import LedgerEventModel as L, async_session

    p = await ps.get(pid)
    if p is None:
        return None
    his = p.created_by == "owner" or (_owner(p) == "owner" and await ps.origin_of(p.conversation_id)
                                    and await _owner_wrote(p.conversation_id))
    times = [_aware(p.created_at) if his else None]
    async with async_session() as s:
        rows = (await s.execute(select(L.created_at, L.outcome, L.detail_json).where(
            L.kind == "pursuit", L.ref_id == p.id, L.outcome.in_(("started", "active"))))).all()
    for at, outcome, raw in rows:
        d = _json(raw)
        times.append(_aware(d.get("asked_at")) if outcome == "started" else _aware(at) if d.get("by") == "owner" else None)
    return max(filter(None, times), default=None)


async def _owner_wrote(conversation_id: Any) -> bool:
    """False for the thread of a ping somebody else wrote."""
    if not str(conversation_id or "").startswith("ping-"):
        return True
    from sqlalchemy import text as sql

    from services.database import async_session

    async with async_session() as s:
        return (await s.execute(sql("SELECT bool_or(from_owner) FROM pings WHERE conversation_id = :c"),
                                {"c": conversation_id})).scalar() is not False


async def _owners_numbers() -> Set[str]:
    """His own phones: in the words of many a task, and no sign of the same one."""
    from services import owner_channel

    return _numbers(*(h for h in await owner_channel._owner_handles() if "@" not in h))


async def _news_first(refs: Iterable[str], *, numbers: Set[str] = frozenset(), loop: Optional[str] = None,
                      task: bool = False) -> None:
    """He is about to start something for what the owner has stopped (a wake that
    began before the stop, or a number it was about): he is told first. Not by
    the number of a stop the owner gave before he asked for this, or for the task
    ``loop`` names. ``task``: what starts is a task, held against the numbers in
    the stopped one's words too."""
    refs = [r for r in refs if r]
    hit = next(iter(await stops(refs=refs)), None) if refs else None
    own = list(current().refs)
    if hit is None and numbers and (held := [
            x for x in await stops() if not x.done and numbers & {*x.numbers, *(x.named if task else ())}]):
        if task and (his := await _owners_numbers()):
            held = [x for x in held if numbers & {*x.numbers, *x.named} - his]
        asked = await _asked_at(loop)
        hit = next((x for x in held if asked is None or asked <= x.at), None)
        if hit is not None:  # a task's loop is no way on, unless the owner has asked for that one since
            own = [r for r in own if not is_task(r) or ((at := await _task_asked_at(r)) and at > hit.at)]
    if hit is not None:
        own = [r for r in own if r != hit.ref]
        go = 'id="none"' if task else (
            (f'loop="{own[0]}" or ' if len(own) == 1 else "its own loop, or " if own else "") + 'loop="none"')
        raise ToolFailure(f"{owner_name()} {'closed this' if hit.done else 'stopped this'}: {hit.line()}. Nothing was started. "
                          f"If this is something else, or they have asked again since, go ahead with {go}.")


async def called_off(event: Any) -> Optional[str]:
    """Why a fired event must not run after all: its row was cancelled, or the owner
    stopped what it is for, after the scheduler had claimed it. None: run it.
    Never raises."""
    from services import scheduled_events_service as ses

    try:
        row = await ses.get_event(event.id)
        if row is not None and row.status == "cancelled":
            return "it was cancelled"
        meta = _json(getattr(event, "event_metadata", None))
        if meta.get("type") == "script_job":
            return None  # stopped by its row; one that still runs was kept (job="keep")
        refs = (await _event_scope(event)).refs
        hits = await stops(refs=refs)
        if len(hits) < len(refs):
            return None
        await ses.cancel_event(event.id)
        return f"{owner_name()} stopped it: {hits[0].line()}"
    except Exception as exc:  # noqa: BLE001 — unreadable is no reason to lose a wake
        print(f"[errands] could not check event {getattr(event, 'id', '?')}: {exc}")
        return None


async def wake_called_off(reason: str, pack: Any) -> Optional[str]:
    """The same for a wake that waited for its thread: it, or all it is for, was
    stopped meanwhile. A ``pursuit`` wake with something left loses only the
    stopped tasks (from ``pack.pursuits_due``). Never raises."""
    due = list(getattr(pack, "pursuits_due", None) or []) if reason == "pursuit" else []
    s = current() if reason == "self" else Scope()
    refs, own = [p.id for p in due] or list(s.refs), f"event:{s.event_id}"
    if not refs:
        return None
    try:
        hits = {x.ref: x for x in await stops(refs=[*refs, own])}
    except Exception as exc:  # noqa: BLE001
        print(f"[errands] could not check the {reason} wake: {exc}")
        return None
    left = [r for r in refs if r not in hits and own not in hits]
    if hits and due and (left or getattr(pack, "pursuits_ended", None)):
        pack.pursuits_due = [p for p in due if p.id in left]
        return None
    return None if left else f"{owner_name()} stopped it: {next(iter(hits.values())).line()}"


async def stopped_call(row: Dict[str, Any]) -> Optional[str]:
    """The ref the owner stopped that this ended call was for, or None: then its
    result wakes nobody."""
    refs = list(dict.fromkeys((call_ref(row), f"call:{row.get('id')}")))
    hits = await stops(refs=refs)
    return hits[0].ref if hits else None


# ------------------------------------------------------ everything that is live --

def _item(kind: str, rid: Any, what: Any, when: Any = None, why: Optional[str] = None) -> Dict[str, Any]:
    at = _aware(when)
    return {"kind": kind, "id": str(rid), "what": _one_line(what), "when": at.strftime("%Y-%m-%dT%H:%M:%SZ") if at
            else None, "why": why}


KIND_WORDS = {"task": "task", "wake": "planned wake", "reminder": "reminder", "event": "scheduled task",
              "job": "script job", "call": "call", "session": "coding session", "long_job": "long job",
              "promise": "promise", "intention": "intention", "question": f"question to {owner_name()}"}


def item_line(i: Dict[str, Any]) -> str:
    when = _clock(i["when"])
    return (f"- {KIND_WORDS.get(i['kind'], i['kind'])} {i['id']}" + (f", {when}" if when else "") + f": {i['what']}"
            + (f" ({i['why']})" if i.get("why") else ""))


@dataclass
class Live:
    """What is running or planned now, each with its errand."""
    events: List[Tuple[Any, Dict[str, Any]]] = field(default_factory=list)
    calls: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    sessions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    jobs: Dict[str, Dict[str, Any]] = field(default_factory=dict)      # his long ones, that run
    job_refs: Dict[str, str] = field(default_factory=dict)
    promises: List[Dict[str, Any]] = field(default_factory=list)
    intentions: List[Dict[str, Any]] = field(default_factory=list)
    tasks: List[Any] = field(default_factory=list)

    def event_ref(self, row: Any, meta: Dict[str, Any]) -> str:
        ref = meta.get("loop") or meta.get("errand")
        if not ref and meta.get("call_id"):
            ref = call_ref(self.calls.get(str(meta["call_id"])) or {"id": meta["call_id"]})
        if not ref and meta.get("agents"):
            ref = next((r for a in meta["agents"] if (r := session_ref(self.sessions.get(a)))), None)
        if not ref and meta.get("jobs"):
            ref = next((r for name in meta["jobs"] if (r := self.job_refs.get(name))), None)
        return str(ref or f"event:{row.id}")

    def wake_of(self, ref: Any) -> Optional[str]:
        """The wake this errand came from: itself, or what placed its first call."""
        ref = str(ref or "")
        if ref.startswith("call:"):
            ref = _came_from(self.calls.get(ref.partition(":")[2]) or {})
        return ref if ref.startswith("event:") else None


_CALL_COLUMNS = ("id", "created_at", "status", "direction", "to_number", "goal", "call_result", "pursuit_id",
                 "asked_json", "reported_at", "followup_event_id")
_SEEDS = ("proactive_sweep", "expression_pulse", "wakeup_tick")   # the house's own rows, nobody's errand


async def live(now: Optional[datetime] = None) -> Live:
    from sqlalchemy import or_, select

    from services import commitment_service, pursuit_service as ps
    from services.database import CallModel, MemoryModel, ScheduledEventModel, async_session

    bare = (_aware(now) or _now()).replace(tzinfo=None)
    going, on = await _long_jobs()
    out = Live(sessions=await _registry(), jobs=going, job_refs=on)
    async with async_session() as s:
        rows = (await s.execute(select(ScheduledEventModel).where(ScheduledEventModel.status.in_(LIVE_EVENTS))
                                .order_by(ScheduledEventModel.next_fire_at))).scalars().all()
        out.events = [(r, m) for r in rows if (m := _json(r.event_metadata)).get("type") not in _SEEDS]
        named = [str(m["call_id"]) for _r, m in out.events if m.get("call_id")]
        columns = [getattr(CallModel, c) for c in _CALL_COLUMNS]
        for r in (await s.execute(select(*columns).where(
                or_(CallModel.created_at >= bare - timedelta(days=30), CallModel.id.in_(named)))
                .order_by(CallModel.created_at.desc()))).all():
            out.calls[r.id] = dict(r._mapping)
        out.intentions = [dict(r._mapping) for r in (await s.execute(
            select(MemoryModel.id, MemoryModel.content, MemoryModel.created_at, MemoryModel.source_ref)
            .where(MemoryModel.memory_type == "intention",
                   or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > bare)))).all()]
    out.promises = await commitment_service.list_commitments(status="open", limit=2000)
    out.tasks = await ps.list_pursuits(limit=200)
    return out


def _event_item(row: Any, meta: Dict[str, Any], why: Optional[str] = None) -> Dict[str, Any]:
    kind = ("job" if meta.get("type") == "script_job" else "wake" if meta.get("type") == "mind_wake"
            else "reminder" if meta.get("kind") == "remind" else "event")
    what = str(row.description or "").removeprefix("[mind wake] ")
    return _item(kind, row.id, what + (f" (repeats: {row.recurrence_pattern})" if row.recurrence_pattern else ""),
                 row.next_fire_at, why)


def _call_item(row: Dict[str, Any], name: Optional[str], why: Optional[str] = None) -> Dict[str, Any]:
    who = f"{name} ({row.get('to_number')})" if name else row.get("to_number") or "a withheld number"
    way = "from" if row.get("direction") == "inbound" else "to"
    how = row.get("call_result") or row.get("status")
    return _item("call", row["id"], f"{way} {who}, {how}: {row.get('goal') or ''}", row.get("created_at"), why)


def _session_item(ref: str, row: Dict[str, Any], why: Optional[str] = None) -> Dict[str, Any]:
    return _item("session", ref, row.get("name") or row.get("prompt") or "", row.get("started_at"), why)


def _job_item(j: Dict[str, Any], why: Optional[str] = None) -> Dict[str, Any]:
    return _item("long_job", j["name"], f"{j['command']} (on {j['on']})", j.get("since"), why)


def _task_item(p: Any, why: Optional[str] = None) -> Dict[str, Any]:
    return _item("task", p.id, f"{p.title} ({p.status})", None, why)


async def _names(calls: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    from services import call_service

    try:
        return await call_service.names_for([c.get("to_number") for c in calls])
    except Exception:  # noqa: BLE001 — a name is decoration
        return {}


# --------------------------------------------------------------------- stop --

@dataclass(frozen=True)
class Target:
    kind: str      # task | event | call | promise | intention | session | long_job
    id: str
    row: Any = None


@dataclass
class Outcome:
    """What a stop did. ``stopped``, ``still`` (could not be taken back, or is
    the owner's own ask) and ``related`` (looks it: untouched) are the page's and the
    phone's too; ``goes_on`` is what one stopped thing belonged to."""
    stopped: List[Dict[str, Any]] = field(default_factory=list)
    still: List[Dict[str, Any]] = field(default_factory=list)
    related: List[Dict[str, Any]] = field(default_factory=list)
    closed: List[Any] = field(default_factory=list)
    goes_on: List[str] = field(default_factory=list)

    def public(self) -> Dict[str, Any]:
        return {"stopped": self.stopped, "still": self.still, "related": self.related}

    def lines(self) -> List[str]:
        out: List[str] = []
        for head, items in (("Ended:", self.stopped), ("Not stopped:", self.still),
                            ("Looks related — left as it is, yours to judge (stop takes these ids):", self.related)):
            if items:
                out += [head, *map(item_line, items)]
        return out + list(dict.fromkeys(self.goes_on))


def _on(ref: Dict[str, Any], refs: Set[str], words_of: Dict[str, Any], text: Any) -> bool:
    """Is this memory or promise on one of these errands? Its wake was for it,
    or its turn worked on it and its own words name it."""
    if ref.get("pursuit_id") in refs or ref.get("errand") in refs:
        return True
    return any(i in refs and i in words_of and shares_words(text, words_of[i]) for i in ref.get("pursuit_ids") or [])


async def stop(targets: Sequence[Target], *, by: str, words: str = "", result: Optional[str] = None,
               status: str = "given_up", keep_jobs: bool = False, now: Optional[datetime] = None) -> Outcome:
    """End these and everything linked to them (``_reach``: what ends whole, what
    alone). The owner's stop leaves, and says, what he asked for in the turn that stops
    it; his ``done`` also the reminders he asked for and what others owe him.
    ``status``: how a task closes. ``keep_jobs``: its script jobs run on. Nothing
    is deleted."""
    from services import call_service, commitment_service, memory_service
    from services import pursuit_logic as pl, pursuit_service as ps, scheduled_events_service as ses

    now = now or _now()
    out, all_ = Outcome(), await live(now)
    names = await _names(all_.calls.values())
    reach = _reach(targets, all_, out)
    whole, alone = reach.whole, reach.alone
    about = {ref: _about(ref, reach.named.get(ref), all_, names) for ref in whole | alone}
    tasks = {t.id: t.row for t in targets if t.kind == "task"}
    words_of = {**{ref: SimpleNamespace(title=title) for ref, (title, _n) in about.items()}, **tasks}
    questions = {i: p.waiting_on_owner for i, p in tasks.items() if p.waiting_on_owner}
    named, running = {t.id for t in targets}, current().event_id
    rec = _turn() if by == "owner" else None

    def his(row: Any, meta: Dict[str, Any]) -> Optional[str]:
        """Why this one is the owner's own ask and not what he stops, or None."""
        if by != "owner" or row.id in named:
            return None
        if row.id in getattr(rec, "made", ()):
            return "planned in this same turn; it stays"
        asked = status == "done" and meta.get("kind") == "remind" and ses.event_is_owners(row)
        return f"a reminder {owner_name()} asked for; it stays" if asked else None

    ending = []
    for row, meta in all_.events:
        call_alone = f"call:{meta.get('call_id')}" in alone
        if not (all_.event_ref(row, meta) in whole or f"event:{row.id}" in alone or call_alone):
            continue
        if (row.id == running and not row.recurrence_pattern) or (keep_jobs and meta.get("type") == "script_job"):
            continue  # this very turn is not something he cancelled; a kept job runs on
        if (why := his(row, meta)) is None:
            ending.append((row, meta))
        else:
            await _let_go(row, meta)
            out.still.append(_event_item(row, meta, why))

    # The task first: from here on nothing of it starts (``link``, ``called_off``).
    for pid, p in tasks.items():
        if p.status not in pl.CLOSED_STATUSES or (status == "done" and p.status != "done"):
            p = await ps.close(pid, status=status, result=result, by=by, now=now, jobs="keep" if keep_jobs else "stop")
        elif words or result:
            p = await ps.append_line(pid, f"(stopped) {f'{owner_name()}: ' if by == 'owner' else ''}{words or result}", now=now)
        out.closed.append(p)
        if pid in questions:
            out.stopped.append(_item("question", pid, questions[pid].get("question"), questions[pid].get("asked_at")))
    for ref in whole:
        untouch(ref)

    gone: Set[str] = set()
    for row, meta in ending:
        await ses.cancel_event(row.id)
        after = await ses.get_event(row.id)
        if after is None or after.status == "cancelled":
            why = "already running; what it has sent stays sent" if row.status == "processing" else None
            out.stopped.append(_event_item(row, meta, why))
            gone.add(row.id)
    then = "nothing follows from it" if by == "owner" else "its result still wakes you"
    for cid, row in all_.calls.items():
        if call_ref(row) not in whole and f"call:{cid}" not in alone:
            continue
        if row["status"] in LIVE_CALLS:
            out.still.append(_call_item(row, names.get(row["to_number"]),
                                        f"on the line now and can't be hung up; {then}"))
        elif not row["reported_at"]:
            await call_service.mark_reported(cid, "stopped")
    ended, failed = await _stop_sessions({r: s for r, s in all_.sessions.items() if session_live(s)
                                          and (session_ref(s) in whole or f"session:{r}" in alone)})
    out.stopped += ended
    out.still += failed
    ended, failed = await _stop_jobs([j for name, j in all_.jobs.items() if f"long_job:{name}" in alone
                                      or (all_.job_refs.get(name) in whole and not keep_jobs)])
    out.stopped += ended
    out.still += failed
    outcome = "done" if status == "done" else "dropped"
    why = _one_line(words or result or ("done" if status == "done" else "stopped"), WORDS_CHARS)

    def linked(kind: str, r: Dict[str, Any], text: Any) -> bool:
        """It is on what ends, and not from the very turn the owner ends it in: that is said, and stays."""
        ref = _json(r.get("source_ref"))
        if not _on(ref, whole, words_of, text):
            return False
        if rec is None or ref.get("turn_id") != rec.id:
            return True
        out.still.append(_item(kind, r["id"], text, r.get("due"), "from this same turn; it stays"))
        return False

    for c in all_.promises:
        stays = _owners(c) or _others(c, status == "done")
        if f"promise:{c['id']}" in alone or (not stays and linked("promise", c, c["what"])):
            if await commitment_service.close_commitment(c["id"], outcome, reason=f"{by}: {why}"):
                out.stopped.append(_item("promise", c["id"], c["what"], c.get("due")))
    # What an event is for goes with the event: retired with it (``cancel_event``), or it stays.
    behind = {str(meta["memory_id"]): row.id for row, meta in all_.events if meta.get("memory_id")}
    for m in all_.intentions:
        event = behind.get(m["id"])
        stays = event not in (None, running) and event not in gone
        if f"intention:{m['id']}" in alone or (not stays and linked("intention", m, m["content"])):
            closed, _refused = await memory_service.close_intention(m["id"], f"{outcome} — {why}", now=now)
            if closed is not None and event not in gone:
                out.stopped.append(_item("intention", m["id"], m["content"]))

    if status != "done":
        await _remember(about, reach.parts, by=by, words=words or result or "", now=now, ended=len(out.stopped))
    out.related = await _related(whole | alone, reach.wakes, tasks, out, now)
    said = [i for i in out.stopped if i["kind"] not in ("job", "question")]
    if said:
        out.closed = [await ps.append_line(p.id, "(ended with it) " + "; ".join(
            f"{KIND_WORDS[i['kind']]}: {_one_line(i['what'], 90)}" for i in said), now=now) for p in out.closed]
    return out


async def _let_go(row: Any, meta: Dict[str, Any]) -> None:
    """Off its errand, before that ends: on its own from here, so neither its
    hour (``called_off``) nor the sweep takes it."""
    from sqlalchemy import update

    from services.database import ScheduledEventModel, async_session

    left = {k: v for k, v in meta.items() if k not in ("loop", "errand")}
    async with async_session() as s:
        await s.execute(update(ScheduledEventModel).where(ScheduledEventModel.id == row.id)
                        .values(event_metadata=json.dumps(left)))
        await s.commit()


def _owners(c: Dict[str, Any]) -> bool:
    """A promise the owner made or confirmed is his: shown, never closed for him."""
    return (c.get("owner") or "owner") == "owner" or _json(c.get("source_ref")).get("kind") == "owner_confirmed"


def _others(c: Dict[str, Any], done: bool) -> bool:
    """What somebody else still owes when the owner says a task is done: not kept, so not closed as kept."""
    return done and c.get("owner") == "other"


@dataclass
class Reach:
    """What a stop ends. ``whole``: errands, with all that is on them; ``parts``
    of these, the chains of calls a stopped wake had placed. ``alone``: single
    things. ``named``: the target that named each. ``wakes``: what one of them
    came from, which goes on."""
    whole: Set[str] = field(default_factory=set)
    parts: Set[str] = field(default_factory=set)
    alone: Set[str] = field(default_factory=set)
    named: Dict[str, Target] = field(default_factory=dict)
    wakes: Set[str] = field(default_factory=set)


def _reach(targets: Sequence[Target], all_: Live, out: Outcome) -> Reach:
    """A task ends whole; so does a call with its retries, by any id of theirs,
    and all a wake started, by the wake's own (or that of the call it reads out).
    One thing of a task or of a wake ends alone: the task, or a wake that
    repeats, is named as going on, the wake's other things are ``_related``."""
    reach, on = Reach(), []
    for t in targets:
        own, ref = t.id if t.kind == "task" else f"{t.kind}:{t.id}", None
        if t.kind == "task":
            ref = own
        elif t.kind == "event":
            ref = all_.event_ref(t.row, _json(t.row.event_metadata))
        elif t.kind == "call":
            ref = call_ref(t.row)
        elif t.kind == "session":
            ref = session_ref(t.row)
        elif t.kind == "long_job":
            ref = all_.job_refs.get(t.id)
        else:
            s = _json(t.row.get("source_ref"))
            ref = s.get("pursuit_id") or s.get("errand")
        on.append(ref)
        if ref == own or (t.kind == "call" and not is_task(ref)) or (
                t.kind == "event" and str(ref).startswith("call:")):
            reach.whole.add(ref)
            reach.named.setdefault(ref, t)
        else:
            reach.alone.add(own)
            reach.named[own] = t
    reach.parts = {call_ref(c) for c in all_.calls.values() if _came_from(c) in reach.whole} - reach.whole
    reach.whole |= reach.parts
    titles = {p.id: p.title for p in all_.tasks}
    repeats = {f"event:{r.id}": r.description for r, _m in all_.events if r.recurrence_pattern}
    for ref in on:
        wake = all_.wake_of(ref)
        if ref in titles and ref not in reach.whole:
            out.goes_on.append(f"[{ref}] {titles[ref]} goes on.")
        elif wake and wake not in reach.whole:
            reach.wakes.add(wake)
            if wake in repeats:
                out.goes_on.append(f"The event it came from goes on ({wake.partition(':')[2]}: "
                                   f"{_one_line(repeats[wake])}).")
    return reach


def _about(ref: str, t: Optional[Target], all_: Live, names: Dict[str, str]) -> Tuple[str, Set[str]]:
    """How a stop of this is remembered: what it was, in the words of what was
    named, and the numbers it was about — never that of somebody who rang."""
    kind, _, rid = ref.partition(":")
    numbers = {d for c in all_.calls.values() if c["direction"] != "inbound"
               and ref in (call_ref(c), _came_from(c), f"call:{c['id']}") for d in _numbers(c["to_number"])}
    if t is not None and t.kind == "task":
        return t.row.title, numbers | _task_numbers(t.row)
    call = all_.calls.get(rid) if kind == "call" else None
    if call is None and t is not None and t.kind == "call":
        call = t.row
    if call is not None:
        who = names.get(call["to_number"]) or call["to_number"] or "someone"
        way = "the call from" if call["direction"] == "inbound" else "calling"
        return f"{way} {who}: {call['goal'] or ''}", numbers
    row = t.row if t is not None else None
    text = (row.get("what") or row.get("content") or row.get("name") if isinstance(row, dict)
            else getattr(row, "description", None)) or _ref_name(ref)
    return str(text).removeprefix("[mind wake] "), numbers | _numbers(text)


async def _stop_sessions(rows: Dict[str, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """His own live coding sessions, stopped as ``agents stop`` does."""
    from services.agents import cli

    async def one(ref: str) -> Optional[str]:
        try:
            await asyncio.wait_for(asyncio.to_thread(cli.cmd_stop, argparse.Namespace(id=ref)), SESSION_STOP_S)
            return None
        except asyncio.TimeoutError:
            return "asked to stop; no answer yet"
        except Exception as exc:  # noqa: BLE001 — said, not raised: the rest still ends
            return str(exc).removeprefix("Tool error: ")[:200] or type(exc).__name__

    refs = list(rows)
    whys = await asyncio.gather(*(one(r) for r in refs))
    return ([_session_item(r, rows[r]) for r, why in zip(refs, whys) if why is None],
            [_session_item(r, rows[r], why) for r, why in zip(refs, whys) if why is not None])


async def _stop_jobs(rows: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """His long jobs, ended as ``~/bin/jobs stop`` does. One on a machine that
    is away ends at the sweep's next look at it, and he is told that."""
    from services import jobs

    async def one(name: str) -> Optional[str]:
        try:
            await asyncio.wait_for(asyncio.to_thread(jobs.stop, name), SESSION_STOP_S)
            return None
        except asyncio.TimeoutError:
            return "asked to stop; no answer yet"
        except Exception as exc:  # noqa: BLE001 — said, not raised: the rest still ends
            return str(exc)[:200] or type(exc).__name__

    whys = await asyncio.gather(*(one(j["name"]) for j in rows))
    return ([_job_item(j) for j, why in zip(rows, whys) if why is None],
            [_job_item(j, why) for j, why in zip(rows, whys) if why is not None])


async def _remember(about: Dict[str, Tuple[str, Set[str]]], parts: Set[str], *, by: str, words: str, now: datetime,
                    ended: int) -> None:
    """One ``stop`` row for each thing he was told to stop, and for each of its parts."""
    from services import event_ledger

    for ref, (title, numbers) in about.items():
        await event_ledger.record_event_now(
            kind=LEDGER_KIND, source=by, outcome="stopped", reason=words or None, ref_id=ref,
            detail={"title": _one_line(title, 120), "at": now.isoformat(), "ended": ended,
                    "numbers": sorted(numbers)[:5], **({"part": True} if ref in parts else {})})


async def _related(stopped: Set[str], wakes: Set[str], tasks: Dict[str, Any], out: Outcome,
                   now: datetime) -> List[Dict[str, Any]]:
    """What is still live and looks like it belongs: on no errand, with the same
    number, the same words, the same turn; or started by the same wake. Never
    closed for him."""
    all_ = await live(now)
    names = await _names(all_.calls.values())
    words: Set[str] = set()
    numbers: Set[str] = set()
    for p in tasks.values():
        words |= _task_words(p)
        numbers |= _task_numbers(p)
    for c in all_.calls.values():
        if call_ref(c) in stopped or f"call:{c['id']}" in stopped:
            numbers |= _numbers(c["to_number"]) if c["direction"] != "inbound" else set()
            words |= _words(f"{names.get(c['to_number']) or ''} {'' if is_task(call_ref(c)) else c['goal']}")
    seen = {i["id"] for i in (*out.stopped, *out.still)} | {current().event_id}
    found: List[Tuple[int, Dict[str, Any]]] = []

    def look(item: Dict[str, Any], text: Any, *, same_turn: bool = False, same_wake: bool = False,
             why: str = "") -> None:
        said = _words(text)
        reason = ((0, "same number") if _numbers(text) & numbers else (1, "same words") if said & words
                  else (2, "same wake") if same_wake else (3, "same turn") if same_turn else None)
        if reason and item["id"] not in seen:
            found.append((reason[0], {**item, "why": f"{reason[1]}{why}"}))

    def sibling(ref: Optional[str]) -> bool:
        return all_.wake_of(ref) in wakes

    for row, meta in all_.events:
        ref, own = all_.event_ref(row, meta), f"event:{row.id}"
        if ref == own or sibling(ref):
            look(_event_item(row, meta), f"{row.description} {meta.get('why') or ''}",
                 same_wake=own not in wakes and sibling(ref))
    for c in all_.calls.values():
        if c["status"] in LIVE_CALLS and (call_ref(c) == f"call:{c['id']}" or sibling(call_ref(c))):
            look(_call_item(c, names.get(c["to_number"])), f"{names.get(c['to_number']) or ''} {c['to_number']}",
                 same_wake=sibling(call_ref(c)))
    for ref, row in all_.sessions.items():
        if session_live(row) and (not session_ref(row) or sibling(session_ref(row))):
            look(_session_item(ref, row), f"{row.get('name')} {row.get('prompt')}",
                 same_wake=sibling(session_ref(row)))
    for name, j in all_.jobs.items():
        ref = all_.job_refs.get(name)
        if not ref or sibling(ref):
            look(_job_item(j), f"{name} {j['command']}", same_wake=sibling(ref))
    for p in all_.tasks:
        if p.id not in stopped:
            look(_task_item(p), " ".join([p.title, *(f"{c.get('name')} {c.get('channel')}" for c in p.counterparties)]))
    for kind, rows, text_key in (("promise", all_.promises, "what"), ("intention", all_.intentions, "content")):
        for r in rows:
            ref = _json(r.get("source_ref"))
            on = ref.get("pursuit_id") or ref.get("errand")
            if on and on not in stopped and not sibling(on):
                continue
            look(_item(kind, r["id"], r[text_key], r.get("due")), r[text_key], same_wake=sibling(on),
                 same_turn=on in stopped or bool(set(ref.get("pursuit_ids") or []) & stopped),
                 why=f"; {owner_name()}'s own" if kind == "promise" and _owners(r) else "")
    return [i for _n, i in sorted(found, key=lambda x: x[0])][:MAX_RELATED]


async def settle(now: Optional[datetime] = None) -> Dict[str, int]:
    """The ``*/5`` sweep's part, code only: what reached an errand after the owner
    stopped it — a promise extraction wrote after the turn, a wake one planned
    while it ran, a session that had not answered — ends too. What was there at
    the stop and lives now was kept or taken up again, and stays."""
    from services import commitment_service, memory_service, pursuit_service as ps, scheduled_events_service as ses

    out = {"ended": 0}
    recent = {x.ref: x for x in await stops(now, hours=SETTLE_HOURS)}
    if not recent:
        return out
    whole, all_ = set(recent), await live(now)
    tasks = {r: p for r in whole if is_task(r) and (p := await ps.get(r)) is not None}
    words_of = {**recent, **tasks}
    late: Dict[str, List[str]] = {}

    def note(ref: Optional[str], what: Any) -> None:
        out["ended"] += 1
        late.setdefault(str(ref), []).append(_one_line(what, 90))

    def errand_of(row: Dict[str, Any], text: Any) -> Optional[str]:
        """The stopped errand a memory or promise written since is on."""
        ref = _json(row.get("source_ref"))
        if not _on(ref, whole, words_of, text):
            return None
        on = next(r for r in (ref.get("pursuit_id"), ref.get("errand"), *(ref.get("pursuit_ids") or [])) if r in whole)
        return on if (_aware(row.get("created_at")) or recent[on].at) >= recent[on].at else None

    for row, meta in all_.events:
        ref = all_.event_ref(row, meta)
        if ref not in whole or meta.get("from") in ("script", "script_job") or _aware(row.created_at) < recent[ref].at:
            continue
        if await ses.cancel_event(row.id):
            note(ref, row.description)
    ended, _failed = await _stop_sessions({r: s for r, s in all_.sessions.items()
                                           if session_live(s) and session_ref(s) in whole})
    for i in ended:
        note(session_ref(all_.sessions[i["id"]]), i["what"])
    ended, _failed = await _stop_jobs([
        j for name, j in all_.jobs.items() if (ref := all_.job_refs.get(name)) in whole
        and (_aware(j.get("since")) or recent[ref].at) >= recent[ref].at])   # one from before it was kept
    for i in ended:
        note(all_.job_refs[i["id"]], i["what"])
    for c in all_.promises:
        on = None if _owners(c) else errand_of(c, c["what"])
        if not on or _others(c, recent[on].done):
            continue
        if await commitment_service.close_commitment(c["id"], "done" if recent[on].done else "dropped",
                                                     reason=f"owner: {recent[on].words or 'stopped'}"):
            note(on, c["what"])
    for m in all_.intentions:
        on = errand_of(m, m["content"])
        if on and (await memory_service.close_intention(m["id"], f"{owner_name()} stopped it — {recent[on].words}", now=now))[0]:
            note(on, m["content"])
    for ref, what in late.items():
        if ref in tasks:
            await ps.append_line(ref, "(ended with it, later) " + "; ".join(what), now=now)
    if out["ended"]:
        print(f"[errands] {out['ended']} thing(s) reached an errand {owner_name()} had stopped — ended")
    return out


async def hanging(pursuit_id: str) -> List[Dict[str, Any]]:
    """What is still live on a task he closed himself (his call, so it is said
    and left): everything but its script jobs, which ``pursue`` names already."""
    all_ = await live()
    refs, tasks = {str(pursuit_id)}, {}
    from services import pursuit_service as ps

    p = await ps.get(pursuit_id)
    if p is not None:
        tasks[p.id] = p
    out = [_event_item(r, m) for r, m in all_.events
           if all_.event_ref(r, m) in refs and m.get("type") != "script_job" and r.id != current().event_id]
    out += [_session_item(r, s) for r, s in all_.sessions.items() if session_live(s) and session_ref(s) in refs]
    out += [_job_item(j) for name, j in all_.jobs.items() if all_.job_refs.get(name) in refs]
    out += [_item("promise", c["id"], c["what"], c.get("due")) for c in all_.promises
            if not _owners(c) and _on(_json(c.get("source_ref")), refs, tasks, c["what"])]
    out += [_item("intention", m["id"], m["content"]) for m in all_.intentions
            if _on(_json(m["source_ref"]), refs, tasks, m["content"])]
    return out


# ------------------------------------------------------- by id, or by words --

_ID = re.compile(r"(?:(?:task|pursuit|event|call|promise|commitment|intention|memory|session):)?#?"
                 r"(?!\d{10,}$)([0-9a-f]{8}[0-9a-f-]{0,28})", re.I)   # ten digits and more is a phone number


async def _resolve(raw: str) -> Optional[Target]:
    """The one row an id (whole, or its first 8 characters) names."""
    from sqlalchemy import select

    from services import commitment_service as cms, pursuit_service as ps
    from services.database import (CallModel, CommitmentModel, MemoryModel, PursuitModel, ScheduledEventModel,
                                   async_session)

    reg = await _registry()
    ref = raw.removeprefix("session:")
    if ref in reg:
        return Target("session", ref, reg[ref])
    going, _on_errand = await _long_jobs()
    if (name := raw.removeprefix("job:")) in going:   # a job's name is its id
        return Target("long_job", name, going[name])
    m = _ID.fullmatch(raw)
    if m is None:
        return None
    rid, hits = m.group(1).lower(), []
    async with async_session() as s:
        for kind, model in (("task", PursuitModel), ("event", ScheduledEventModel), ("call", CallModel),
                            ("promise", CommitmentModel), ("intention", MemoryModel)):
            q = select(model.id).where(model.id.like(f"{rid}%")).limit(2)
            hits += [(kind, i) for i in (await s.execute(
                q.where(MemoryModel.memory_type == "intention") if kind == "intention" else q)).scalars().all()]
        if len(hits) != 1:
            return None
        kind, found = hits[0]
        if kind == "task":
            return Target(kind, found, await ps.get(found))
        if kind == "promise":
            return Target(kind, found, next(iter(await cms.get_commitments([found])), None))
        model = {"event": ScheduledEventModel, "call": CallModel, "intention": MemoryModel}[kind]
        row = (await s.execute(select(model).where(model.id == found))).scalar_one()
        if kind == "call":
            row = {c: getattr(row, c) for c in _CALL_COLUMNS}
        elif kind == "intention":
            row = {"content": row.content, "source_ref": row.source_ref}
        return Target(kind, found, row)


async def find(words: str, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """What a few words match among what is live, and the calls of the last
    ``CALLS_DAYS``: at least half of them, or the number. Words that name
    nothing ("the calls") show what there is."""
    now = _aware(now) or _now()
    all_, want, numbers = await live(now), _words(words), _numbers(words)
    names = await _names(all_.calls.values())
    out: List[Tuple[float, Dict[str, Any]]] = []

    def look(item: Dict[str, Any], text: Any) -> None:
        share = len(_words(text) & want) / len(want) if want else 0.0 if numbers else 0.5
        if share >= 0.5 or _numbers(text) & numbers:
            out.append((share, item))

    since = (now - timedelta(days=CALLS_DAYS)).replace(tzinfo=None)
    for p in all_.tasks:
        look(_task_item(p), " ".join([p.title, p.goal, *(f"{c.get('name')} {c.get('channel')}"
                                                         for c in p.counterparties)]))
    for row, meta in all_.events:
        look(_event_item(row, meta), f"{row.description} {meta.get('why') or ''}")
    for c in all_.calls.values():
        if c["created_at"] >= since:
            name = names.get(c["to_number"])
            look(_call_item(c, name), f"{name or ''} {c['to_number']} {c['goal']}")
    for c in all_.promises:
        look(_item("promise", c["id"], c["what"], c.get("due"), f"{owner_name()}'s own" if _owners(c) else None), c["what"])
    for m in all_.intentions:
        look(_item("intention", m["id"], m["content"]), m["content"])
    for ref, row in all_.sessions.items():
        if session_live(row):
            look(_session_item(ref, row), f"{row.get('name')} {row.get('prompt')}")
    for name, j in all_.jobs.items():
        look(_job_item(j), f"{name} {j['command']}")
    return [i for _n, i in sorted(out, key=lambda x: -x[0])][:MAX_FOUND]


async def owners_words(result: Any = None) -> str:
    """What the owner said, for the record: their message in this turn when it is short
    enough to be about this, else what Edward passed as his words (a wake's own
    text, after he rang, is a pack of facts)."""
    rec, ping = _turn(), _ping()
    said = str(rec._new_text or "") if rec is not None and ping is None and rec.source not in _WAKES else ""
    if ping is not None and ping.get("ping_id") is not None:
        from sqlalchemy import text as sql

        from services.database import async_session

        try:
            async with async_session() as s:
                said = (await s.execute(sql("SELECT text FROM pings WHERE id = :id"),
                                        {"id": int(ping["ping_id"])})).scalar() or ""
        except Exception as exc:  # noqa: BLE001 — his words as Edward gave them, then
            print(f"[errands] could not read what the ping said: {exc}")
    said, given = " ".join(said.split()), " ".join(str(result or "").split())
    return said if said and len(said) <= WORDS_CHARS else given or _one_line(said, WORDS_CHARS)


async def stop_named(raw: Any, *, result: Any = None, keep_jobs: bool = False, heard: bool = False) -> str:
    """``pursue(action="stop")``: ids end what they name; words show what
    matches and end nothing. ``heard``: the owner knows of it already."""
    text = str(raw or "").strip()
    parts = [p.strip() for p in re.split(r"[,;\n]+", text) if p.strip()]
    found = [await _resolve(p) for p in parts]
    if not any(found) and not any(_ID.fullmatch(p) for p in parts):
        return _matches_text(text, await find(text))
    unknown = [p for p, t in zip(parts, found) if t is None]
    if unknown:
        raise ToolFailure(f"no task, planned event, call, promise, intention, coding session or long job has the id "
                          f"{', '.join(unknown)} — nothing was stopped. stop with words (a name, a number, what it is "
                          "about) lists what there is.")
    by = "owner" if owners_turn() else "edward"
    his = any(t.kind == "task" and t.row.status in ("active", "paused") and _owner(t.row) == "owner" for t in found)
    words = await owners_words(result) if by == "owner" else " ".join(str(result or "").split())
    out = await stop([t for t in found if t], by=by, words=words, result=_text(result) or _text(words),
                     keep_jobs=keep_jobs)
    head = "Stopped" + (f", as {owner_name()} asked" if by == "owner" else "")
    named = "; ".join(f"[{p.id}] {p.title}" for p in out.closed)
    lines = [f"{head}: {named}." if named else f"{head}."] + out.lines()
    if not out.stopped and not out.still:
        lines.append("Nothing else hung off it." if named else "It was not live any more.")
    elif by == "owner":
        lines.append(TELL_HIM)
    if by == "edward" and his and not heard:
        lines.append(NOT_HEARD)
    return "\n".join(lines)


def _text(value: Any) -> Optional[str]:
    return " ".join(str(value or "").split()) or None


def _matches_text(words: str, items: List[Dict[str, Any]]) -> str:
    if not items:
        return (f"Nothing matches “{words}” among your open tasks, planned wakes and reminders, script jobs, calls "
                f"({CALLS_DAYS} days), promises, intentions, running coding sessions and long jobs. Nothing was stopped.")
    return "\n".join([
        f"Nothing is stopped yet. What “{words}” matches — stop again with the ids that are meant (comma-separated); "
        "a task's, a call's or a wake's id ends what hangs off it too:", *map(item_line, items)])
