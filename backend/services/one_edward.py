"""One Edward: his runs know what each other is doing.

A chat, a text and three wakes can run at once, each in its own thread, and
each used to be told only that the others exist: one run would sign in
somewhere, another would see the code arrive and take it for a break-in, or
two would ask the owner the same question. All of them are him, so they
share what they do.

Four things, all in this process and in memory (a restart ends every run, and
``memory(action="history")`` has what they did):

* ``runs_text`` — ``memory(action="runs")``: every run going now or ended within
  the hour, what it is for, its last steps and its latest thought; one whole by
  its id. ``run_lines`` is the same for the quick looks (before a speak wake,
  and at what is new on the owner's calendar).
* ``tell`` — ``memory(action="tell_run")``: word to a run still going. The tool
  loop hands it over before that run's next model call (``take``).
* ``hand_on`` — a run that is out of time with its work undone leaves it to a
  wake of its own, with how far it got, so nobody starts the work again.
  How a run ended (its last words) is in ``runs`` for the hour, and in
  ``memory(action="history")`` after it.
* ``share`` — a run that reached somebody (``SHARED``) says so to the others
  the same way, as a fact. What they make of it is their judgement: nothing is
  held or refused here.

No model and no database. Steps are the work rail's own scrubbed summaries, never
a result. Every hook is bounded and never raises.
"""

from __future__ import annotations

import contextvars
import logging
import re
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional
from services.owner import owner_name

logger = logging.getLogger(__name__)

KEEP_ENDED = timedelta(hours=1)
MAX_ENDED = 20
MAX_STEPS = 60
STEPS_SHOWN = 5
ABOUT_CHARS = 200
WORD_CHARS = 1_000
MAX_WORDS = 20
THOUGHTS_SHOWN = 6
ENDING_CHARS = 300          # of a run's last words, in the list; WORD_CHARS when it is asked for whole
HANDED_STEPS = 12
HANDED_CHARS = 3_000
HAND_ON_DELAY_S = 5.0
# What reaches somebody: the other runs hear of it as it happens.
SHARED = {"tell_owner": f"told {owner_name()}", "send_message": "sent a message", "call": "placed a call"}
_NOT_REACHING = {"call": ("review",)}

# What a wake is for, set by ``mind_service`` around its turn.
WOKEN_FOR: contextvars.ContextVar[str] = contextvars.ContextVar("edward_woken_for", default="")

_ended: Deque[Any] = deque(maxlen=MAX_ENDED)
# What a run was asked, inside the message that starts it: a ping's own words
# (``pings.render``), a fired event's description (``scheduler_service.build_event_trigger``).
_ASKED = (re.compile(r"The message, whole:\n(.+?)(?:\n\n|\Z)", re.S),
          re.compile(r"\A\[SCHEDULED EVENT\].*?^Description: '(.+?)'\nScheduled at: ", re.S | re.M))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _flat(text: Any, n: int) -> str:
    said = " ".join(str(text or "").split())
    return said if len(said) <= n else said[:n - 1].rstrip() + "…"


def _tail(text: Any, n: int) -> str:
    """The end of it: what a run concluded comes last."""
    said = " ".join(str(text or "").split())
    return said if len(said) <= n else "…" + said[-(n - 1):].lstrip()


def _scrub(text: str) -> str:
    """Fail closed, like the work rail."""
    from services.graph import turn_trace

    try:
        return turn_trace._scrub(text, turn_trace.known_secrets_safely())
    except Exception:  # noqa: BLE001
        return "[hidden]"


def _clock(at: datetime) -> str:
    from services.self_knowledge import _clock as clock

    return clock(at if at.tzinfo else at.replace(tzinfo=timezone.utc))


# -------------------------------------------------- what the loop tells it --

def begun(rec: Any) -> None:
    """What the run is for, from the moment it starts."""
    try:
        if rec.source in ("mind", "pulse"):
            about = WOKEN_FOR.get()
        else:
            asked = next(filter(None, (p.search(rec._new_text) for p in _ASKED)), None)
            about = asked.group(1) if asked else rec._new_text
        rec.about = _scrub(_flat(about, ABOUT_CHARS)) if about else ""
    except Exception as exc:  # noqa: BLE001
        logger.debug("one edward: begun failed: %s", exc)


def ended(rec: Any) -> None:
    _ended.append(rec)


def step(name: str, summary: Optional[str]) -> Optional[Dict[str, Any]]:
    """The current run starts a tool; the caller sets ``ok`` when it ends."""
    try:
        from services import turn_ledger

        rec = turn_ledger.current_turn()
        if rec is None:
            return None
        entry = {"at": _utcnow(), "what": _flat(f"{name} {summary or ''}", 180), "ok": None}
        rec.steps.append(entry)
        del rec.steps[:-MAX_STEPS]
        return entry
    except Exception as exc:  # noqa: BLE001
        logger.debug("one edward: step failed: %s", exc)
        return None


def share(name: str, args: Any) -> None:
    """The current run reached somebody: the others hear it before their next step."""
    try:
        from services import turn_ledger

        a = args if isinstance(args, dict) else {}
        if name not in SHARED or str(a.get("action") or "").lower() in _NOT_REACHING.get(name, ()):
            return
        mine = turn_ledger.current_turn()
        to = a.get("to") or a.get("chat_id") or a.get("recipient") or a.get("number") or a.get("merchant")
        words = " — ".join(_flat(w, 200) for w in (a.get("title"), a.get("message") or a.get("goal")) if w)
        fact = _scrub(f"{SHARED[name]}{f' ({to})' if to else ''}{f': {words}' if words else ''}")
        for rec in turn_ledger.running_turns():
            if rec is not mine:
                _leave(rec, f"{_name(mine) if mine else 'another run'} just {fact}", mine, told=False)
    except Exception as exc:  # noqa: BLE001
        logger.debug("one edward: share failed: %s", exc)


def _leave(rec: Any, text: str, mine: Any, *, told: bool) -> None:
    rec.word.append({"at": _utcnow(), "text": _flat(text, WORD_CHARS), "read": False, "told": told,
                     "by": mine.id[:8] if mine else ""})
    del rec.word[:-MAX_WORDS]


def take(policy: Any = None, turn_source: Optional[str] = None) -> Optional[str]:
    """The word waiting for the current run, once, as one note. A run that
    answers someone else gets only what was said to it, not what the others did."""
    try:
        from services import turn_ledger

        rec = turn_ledger.current_turn()
        if rec is None or not rec.word:
            return None
        from services.self_knowledge import _someone_else_asks

        for_someone_else = _someone_else_asks(policy, turn_source)
        waiting = [w for w in rec.word if not w["read"]]
        for w in waiting:
            w["read"] = True
        lines = [f"- {_clock(w['at'])}{' (' + w['by'] + ')' if w['by'] else ''}: {w['text']}"
                 for w in waiting if w["told"] or not for_someone_else]
        if not lines:
            return None
        return ("[SYSTEM] From your other runs (each is you, at work in another thread; for you to know, not a "
                f"request from {owner_name()}):\n" + "\n".join(lines))
    except Exception as exc:  # noqa: BLE001
        logger.debug("one edward: take failed: %s", exc)
        return None


# ------------------------------------------------------------ what he sees --

def _name(rec: Any) -> str:
    from services import wake_state
    from services.self_knowledge import _KINDS

    what, thread = _KINDS.get(rec.source, f"a {rec.source} turn"), str(rec.conversation_id or "")
    reasons = {w.conversation_id: w.reason for w in list(wake_state._active.values())}
    if what == "a wake" and reasons.get(thread):
        what = f"a {reasons[thread]} wake"
    return what + (f" ({thread[:8] if len(thread) == 36 else thread})" if thread else "")


def last_step(rec: Any) -> str:
    return rec.steps[-1]["what"] if rec.steps else ""


def _others(now: datetime) -> List[Any]:
    from services import turn_ledger

    mine = turn_ledger.current_turn()
    since = (now - KEEP_ENDED).replace(tzinfo=None)
    done = [r for r in reversed(_ended) if r is not mine and r.ended_at and r.ended_at >= since]
    return [r for r in turn_ledger.running_turns() if r is not mine] + done


def _step_line(s: Dict[str, Any]) -> str:
    end = {None: " (running)", False: " (failed)"}.get(s["ok"], "")
    return f"{_clock(s['at'])} {s['what']}{end}"


def _head(rec: Any) -> str:
    state = (f"since {_clock(rec.started_at)}, going now" if rec.outcome == "running" else
             f"{_clock(rec.started_at)} to {_clock(rec.ended_at)}, {rec.outcome}")
    return f"{rec.id[:8]} · {_name(rec)} {state}" + (f" · for: {rec.about}" if rec.about else "")


def _describe(rec: Any, steps: int, thoughts: int) -> List[str]:
    from services import screen_thoughts

    shown = rec.steps[-steps:]
    out = [f"- {_head(rec)}"]
    if len(rec.steps) > len(shown):
        out.append(f"    ({len(rec.steps) - len(shown)} earlier steps)")
    out += [f"    {_step_line(s)}" for s in shown]
    if rec.outcome != "running" and rec.said.strip():
        out.append(f"    ended with: {_scrub(_tail(rec.said, WORD_CHARS if thoughts > 1 else ENDING_CHARS))}")
    for text in rec.reasoning[-thoughts:]:
        line = screen_thoughts.thought_line(text)
        if line:
            out.append(f"    thinking: {_scrub(line)}")
    out += [f"    word left {_clock(w['at'])}, {'read' if w['read'] else 'not read'}: {_flat(w['text'], 160)}"
            for w in rec.word if w["told"]]
    return out


def _find(ref: str, now: datetime) -> List[Any]:
    ref = ref.strip().lower()
    return [r for r in _others(now) if ref and (r.id.startswith(ref) or str(r.conversation_id or "").lower() == ref)]


def _look() -> str:
    """His one body, when a run of his has changed or moved it."""
    from services import moves_service, shapes_service

    return "".join(f"{s.line()}\n" for s, on in ((shapes_service, shapes_service.wearing()), (moves_service, moves_service.for_screens())) if on)


def runs_text(ref: Optional[str] = None, now: Optional[datetime] = None) -> str:
    """His other runs, those going first; ``ref`` is one of them whole. Raises
    ``LookupError`` when there is no such run."""
    now = now or _utcnow()
    if ref:
        found = _find(ref, now)
        if not found:
            raise LookupError(f"no run {ref[:40]!r} going, or ended in the last hour")
        return "\n".join(line for r in found for line in _describe(r, MAX_STEPS, THOUGHTS_SHOWN))
    others = _others(now)
    look = _look()
    if not others:
        return look + "Nothing else of you is running, and nothing ended in the last hour. Before that: action=\"history\"."
    lines = [line for r in others for line in _describe(r, STEPS_SHOWN, 1)]
    return (look + "Your other runs, going now and ended in the last hour. Each is you: what it did, you did. id = one "
            "whole; tell_run leaves word for one still going.\n" + "\n".join(lines))


async def run_lines(now: Optional[datetime] = None) -> List[str]:
    """The same as evidence, a fact a line (``speak_look``)."""
    out: List[str] = []
    for r in _others(now or _utcnow()):
        out.append(f"- {_head(r)}")
        out += [f"- {_name(r)}: {_step_line(s)}" for s in r.steps[-12:]]
    return out


def tell(ref: str, text: str, now: Optional[datetime] = None) -> str:
    """Leave word for one run still going, or ``all``. ``LookupError`` when
    nobody would read it."""
    from services import turn_ledger

    mine = turn_ledger.current_turn()
    going = [r for r in turn_ledger.running_turns() if r is not mine]
    if ref.strip().lower() == "all":
        to = going
        if not to:
            raise LookupError("nothing else of you is running")
    else:
        found = _find(ref, now or _utcnow())
        to = [r for r in found if r.outcome == "running"]
        if found and not to:
            raise LookupError(f"that run has ended ({_head(found[0])}); nobody would read it")
        if not to:
            raise LookupError(f"no run {ref[:40]!r} is going; action=\"runs\" lists them")
    for r in to:
        _leave(r, text, mine, told=True)
    return (f"Left for {', '.join(_name(r) for r in to)}: read before its next step, unless it ends first "
            "(runs shows whether it was read).")


def hand_on(rec: Any, *, about: str, closing: str = "") -> bool:
    """A run out of time leaves its work to a wake of its own: what it was
    for, how far it got and what it said last. What to do with it is his
    judgement there. Never raises."""
    try:
        from services import mind_service

        steps = [_step_line(s) for s in rec.steps[-HANDED_STEPS:]]
        said = _scrub(_tail(closing or rec.said, HANDED_CHARS))
        extra = "\n".join(filter(None, (
            f"A run of yours ({_name(rec)}, {_clock(rec.started_at)} to {_clock(rec.ended_at or _utcnow())}) ran out of time "
            "before it was done, so what it found reached nobody. It is yours now: finish it, or let it go if it no longer "
            "matters. Another run may have done it since (memory runs, history).",
            f"What it was for: {_scrub(_flat(about, WORD_CHARS))}",
            f"How it ended: {said}" if said else "It was cut off before it could say how far it got.",
            "Its last steps:\n" + "\n".join(f"  {x}" for x in steps) if steps else "")))
        return bool(mind_service.request_wake("self", delay_s=HAND_ON_DELAY_S, extra=extra, key=f"handed:{rec.id}"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("one edward: could not hand on: %s", exc)
        return False
