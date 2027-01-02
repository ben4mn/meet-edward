"""Pursuits — a goal Edward works at over days, pure logic.

Tasks that take a while (tracking a price, waiting for an answer) and are come
back to later. Everything else Edward does is one turn long: a wake reads its
pack, acts, and forgets; `wake_me` could bring him back at a time but not back to
a *thing*. A pursuit is the thing: a title, what done looks like, how often
to look, a running log he writes himself, and a budget. The sweep finds the
ones that are due, one `pursuit` wake picks them all up, and each one's
notes are the memory of it — better than a chat thread, because he curates
them and they stay bounded.

This module is pure so the pacing, the stopping and the rendering are
testable without a database (``tests/test_pursuit_logic.py``). The I/O is in
``pursuit_service``; the tool is ``toolset/pursue.py``.

Why a pursuit stops, in order of precedence: the owner closed it, the goal is met,
the deadline passed, the budget is gone, or it has looked too many times
without getting anywhere. The last two matter: an indefinite loop with
indefinite tool usage is how a daily cap is spent every day.
"""

from __future__ import annotations

import hashlib
import json
import re
import dataclasses
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from services import question_card
from services.owner import owner_name

# A pursuit's lifecycle. ``active`` is the only state the sweep looks at.
STATUSES = ("active", "paused", "done", "given_up")
OPEN_STATUSES = ("active", "paused")
CLOSED_STATUSES = ("done", "given_up")

# How often a pursuit may ask to be looked at. The floor is the sweep's own
# cadence — asking for less than five minutes just means every sweep.
MIN_CADENCE_SECONDS = 300
MAX_CADENCE_SECONDS = 30 * 24 * 3600
DEFAULT_CADENCE_SECONDS = 6 * 3600

# What one pursuit expects to spend. A fact, never a stop: passing it tells the owner once (``budget_passed``)
# and the pursuit keeps going; any budget may be set (no cap).
DEFAULT_BUDGET_USD = 10.0
# The look count's old limit, kept only as the column's default: looks are
# counted and shown, never a stop. Only the deadline (the owner's or his) closes.
DEFAULT_MAX_CHECKS = 200

# The notes log: his own running account of the pursuit. Bounded, because it
# goes into every pack that carries this pursuit.
MAX_NOTE_CHARS = 2_000
MAX_NOTES_CHARS = 20_000
MAX_NOTES_KEPT = 40
# What stays of a line with a coding session's older answer when the log is full.
OLD_ANSWER_CHARS = 800
# How many due pursuits one wake is handed. More than this and the pack
# stops being a pack.
MAX_DUE_PER_WAKE = 5


# A goal-pursuit: an errand over days — several sources, several
# counterparties, a ceiling the owner gave. Bounded because they ride in the pack.
MAX_SOURCES = 20
MAX_SOURCE_CHARS = 200
MAX_COUNTERPARTIES = 40
MAX_JOBS = 20
MAX_TERMS_CHARS = 1_000
# Where a deal with one counterparty stands. Any state may follow any other:
# re-engaging a seller he dropped is his call, not a transition table's.
COUNTERPARTY_STATES = ("contacted", "replied", "negotiating", "holding", "dropped")


class PursuitRefused(ValueError):
    """The pursuit cannot be created or changed as asked."""


@dataclass(frozen=True)
class Pursuit:
    """A pursuit as the pure layer sees it. Timestamps are aware UTC."""

    id: str
    title: str
    goal: str
    status: str = "active"
    cadence_seconds: int = DEFAULT_CADENCE_SECONDS
    next_check_at: Optional[datetime] = None
    last_check_at: Optional[datetime] = None
    checks: int = 0
    max_checks: int = DEFAULT_MAX_CHECKS
    budget_usd: float = DEFAULT_BUDGET_USD
    spent_usd: float = 0.0
    deadline: Optional[datetime] = None
    notes: Sequence[str] = ()
    result: Optional[str] = None
    created_by: str = "owner"
    conversation_id: Optional[str] = None
    created_at: Optional[datetime] = None
    # What this loop watches (``watch_logic``); None = nothing.
    watch: Optional[Dict[str, Any]] = None
    # Per chat, how its matches have gone (``watch_logic.churn_*``, ).
    watch_churn: Optional[Dict[str, Any]] = None
    # A goal, not only a reply-watcher: where he looks,
    # who he is dealing with, the most the owner will pay and on what terms, and
    # the script jobs that do the repeated looking. Empty on older rows.
    sources: Sequence[str] = ()
    counterparties: Sequence[Dict[str, Any]] = ()
    ceiling_usd: Optional[float] = None
    terms: Optional[str] = None
    jobs: Sequence[str] = ()
    # What each owned script job last printed: per job id, {label,
    # runs, last_run, exit, output, hash, changed_at} (``record_job_run``).
    job_runs: Optional[Dict[str, Any]] = None
    # Whose goal it is: ``edward`` = something he wants for himself;
    # ``owner`` (and every older row) = work for the owner.
    owner: str = "owner"
    closed_at: Optional[datetime] = None
    # What a hunt turned up for the owner (``upsert_find``): each
    # listing once, with its state. Empty on older rows.
    finds: Sequence[Dict[str, Any]] = ()
    # Who closed it : ``owner`` (his word, his page),
    # ``edward`` (a wake's own done / give_up) or ``sweep`` (it ran out on
    # its own); None on older rows and open ones.
    closed_by: Optional[str] = None
    # When the owner last heard about it: a reach that names it after it
    # ended, or the floor's note. stamps it on every update.
    last_told_at: Optional[datetime] = None
    # A pause with an end: the sweep makes it active again then.
    resume_at: Optional[datetime] = None
    # Where the owner asked for it (``origin_label``): {label, link,
    # owners_chat}, resolved from ``conversation_id`` by the service; None
    # when unknown or not one of the owner's threads.
    origin: Optional[Dict[str, Any]] = None
    # Waiting on the owner: ``{"question", "asked_at"}`` — the one question
    # that blocks a step; None when nothing is asked.
    waiting_on_owner: Optional[Dict[str, Any]] = None
    # How often the owner wants to hear: his words ("every few days",
    # "only when there's one to buy"); None when he said nothing.
    updates: Optional[str] = None
    # What he does next: one line he sets with a note; None = unsaid.
    next_step: Optional[str] = None


def is_own(p: Any) -> bool:
    """A goal of his own, not work for the owner. Pure."""
    return getattr(p, "owner", "owner") == "edward"


OWN_GOAL_PREFIX = "For myself: "


# A loop with no cadence (``cadence_seconds == 0``) looks only
# when something it watches arrives, or when he asks for a next look.
NO_CADENCE = 0


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def clean_title(title: Any) -> str:
    text = " ".join(str(title or "").split())[:120]
    if not text:
        raise PursuitRefused("a pursuit needs a title — what are you working on?")
    return text


def clean_goal(goal: Any) -> str:
    """What done looks like. Required, and deliberately so: a pursuit with no
    finish line is a subscription, and it would run until the budget died."""
    text = " ".join(str(goal or "").split())[:1_000]
    if not text:
        raise PursuitRefused(
            "a pursuit needs a goal: what has to be true for this to be done? "
            f"('the Mirror is under $500 and I've told {owner_name()}')")
    return text


def clean_cadence(seconds: Any, default: int = DEFAULT_CADENCE_SECONDS) -> int:
    """How often to look, clamped rather than refused — he is pacing himself,
    not filling in a form."""
    try:
        value = int(float(seconds))
    except (TypeError, ValueError):
        return default
    if value <= 0:
        return default
    return max(MIN_CADENCE_SECONDS, min(MAX_CADENCE_SECONDS, value))


def wake_share(cost_usd: Any, share: Any) -> float:
    """One pursuit's part of a wake's cost: a wake handed
    ``share`` pursuits charges each the same part, so the parts add up to
    what the wake really cost. Never negative, never a divide by zero."""
    try:
        cost = float(cost_usd or 0.0)
    except (TypeError, ValueError):
        return 0.0
    try:
        n = int(share or 1)
    except (TypeError, ValueError):
        n = 1
    return max(0.0, cost) / max(1, n)


def clean_budget(usd: Any, default: float = DEFAULT_BUDGET_USD) -> float:
    try:
        value = float(usd)
    except (TypeError, ValueError):
        return default
    if value <= 0 or value != value or value == float("inf"):
        return default
    return value


def clean_note(note: Any, max_chars: int = MAX_NOTE_CHARS) -> str:
    return " ".join(str(note or "").split())[:max_chars]


def append_note(notes: Sequence[str], note: str, now: datetime, max_chars: int = MAX_NOTE_CHARS) -> List[str]:
    """One line on the log, stamped, newest last, oldest dropped. Stamped
    because a pursuit is read weeks later and "still $700" means nothing
    without a date. A coding session's answer is the only line longer than
    a note (``max_chars``) and is kept elsewhere too: an older one is cut to
    its start before any note of his is dropped."""
    note = clean_note(note, max_chars)
    if not note:
        return list(notes or ())
    stamp = _aware(now).strftime("%Y-%m-%d %H:%M")
    out = list(notes or ()) + [f"[{stamp}] {note}"]
    out = out[-MAX_NOTES_KEPT:]
    # And a hard character budget, so one pursuit cannot own a pack.
    answers = [i for i, n in enumerate(out[:-1]) if len(_STAMP.sub("", n)) > MAX_NOTE_CHARS]
    while len(out) > 1 and sum(len(n) + 1 for n in out) > MAX_NOTES_CHARS:
        if answers:
            i = answers.pop(0)
            out[i] = out[i][:OLD_ANSWER_CHARS].rstrip() + "… (cut for room; `agents status` has it whole)"
        else:
            out.pop(0)
    return out


def heard_from_someone(p: Pursuit) -> bool:
    """Did the owner answer, a message arrive or a call end since the last look?
    Then somebody may be waiting on this one. Pure."""
    since = f"[{_aware(p.last_check_at):%Y-%m-%d %H:%M}]" if p.last_check_at else ""
    return any(n[18:].startswith((f" {owner_name()}: ", " arrived: ", " (call ")) and n[:18] >= since for n in p.notes or ())


def schedule_next(p: Pursuit, now: datetime, cadence_seconds: Optional[int] = None) -> Optional[datetime]:
    """When to look again. His own cadence, never before the floor; None
    for a loop with no cadence (it looks when what it watches arrives)."""
    if cadence_seconds is None and p.cadence_seconds == NO_CADENCE:
        return None
    cadence = clean_cadence(cadence_seconds if cadence_seconds is not None else p.cadence_seconds,
                            default=p.cadence_seconds or DEFAULT_CADENCE_SECONDS)
    return _aware(now) + timedelta(seconds=cadence)


def stop_reason(p: Pursuit, now: datetime) -> Optional[str]:
    """Why this pursuit must stop looking, or None: closed, paused, or past
    its deadline. Pure. Its budget and its look count are facts,
    never a stop (``budget_passed``)."""
    if p.status in CLOSED_STATUSES:
        return f"already {p.status.replace('_', ' ')}"
    if p.status == "paused":
        return "paused"
    deadline = _aware(p.deadline)
    if deadline is not None and _aware(now) >= deadline:
        return f"its deadline passed ({deadline:%Y-%m-%d %H:%M} UTC)"
    return None


BUDGET_PASSED_MARK = "Passed its budget"


def budget_passed(p: Pursuit) -> bool:
    """Whether this pursuit spent past its budget and the owner was not yet told for
    this budget (the log carries the mark with the amount). Pure."""
    if p.status != "active" or float(p.spent_usd or 0.0) < float(p.budget_usd or 0.0):
        return False
    mark = f"{BUDGET_PASSED_MARK} (${float(p.budget_usd or 0.0):.2f})"
    return not any(mark in n for n in (p.notes or ()))


def budget_passed_note(p: Pursuit) -> str:
    """The log line and the owner's note when a pursuit passes its budget."""
    return (f"{BUDGET_PASSED_MARK} (${float(p.budget_usd):.2f}): ${float(p.spent_usd):.2f} spent on "
            f"\"{p.title}\" so far. It keeps going; nothing stops it but its deadline or a close.")


def is_due(p: Pursuit, now: datetime) -> bool:
    """Whether the sweep should hand this pursuit to a wake."""
    if stop_reason(p, now) is not None:
        return False
    due = _aware(p.next_check_at)
    if due is None:
        # No time set: a new cadenced loop is due at once; one with no
        # cadence waits for what it watches.
        return p.cadence_seconds != NO_CADENCE
    return due <= _aware(now)


def due_pursuits(pursuits: Sequence[Pursuit], now: datetime,
                 limit: int = MAX_DUE_PER_WAKE) -> List[Pursuit]:
    """The pursuits a wake is handed, longest-overdue first. Pure."""
    ready = [p for p in pursuits or () if is_due(p, now)]
    ready.sort(key=lambda p: (_aware(p.next_check_at) or _aware(p.created_at)
                              or datetime(1970, 1, 1, tzinfo=timezone.utc)))
    return ready[:max(0, limit)]


def exhausted(pursuits: Sequence[Pursuit], now: datetime) -> List[tuple]:
    """Active pursuits that must stop, with why — the sweep closes these in
    code rather than paying a model to notice (``given_up``, never a delete:
    the log is the point)."""
    out = []
    for p in pursuits or ():
        if p.status != "active":
            continue
        why = stop_reason(p, now)
        if why and why not in ("paused",):
            out.append((p, why))
    return out


# The end, as a fact. The judgement check's last look:
# $0.30 of $10 left and the deadline tomorrow were in the pack, and twice he
# planned a next look past the deadline and told the owner nothing. A look whose
# successor will not happen says so in its due line.
# A loop with no cadence has no "next look" to compare a deadline with: a
# deadline within this counts.
LAST_LOOK_NO_CADENCE = timedelta(hours=24)


def ending(p: Pursuit, now: datetime) -> Optional[str]:
    """Why this look is the last, or None: the deadline falls before the next
    look (the only thing that ends a pursuit on its own; the
    budget and the looks are facts). Only an active pursuit inside its
    deadline. Pure."""
    if p.status != "active" or stop_reason(p, now) is not None:
        return None
    deadline = _aware(p.deadline)
    if deadline is not None:
        nxt = schedule_next(p, now) or (_aware(now) + LAST_LOOK_NO_CADENCE)
        if nxt >= deadline:
            return "deadline"
    return None


def ending_line(p: Pursuit, now: datetime, tz: Any = None) -> Optional[str]:
    """The due line's "Last look: …", with the numbers behind it. Pure."""
    why = ending(p, now)
    if why is None:
        return None
    facts = [f"the deadline is {day_label(p.deadline, tz)}, before the next look"]
    tell = f"Wrap it up and tell {owner_name()}, or extend it" if not is_own(p) else "Wrap it up, or extend it"
    return (f"Last look: after this it stops on its own ({why}: {'; '.join(facts)}). {tell}: "
            f"`pursue(action=\"note\", id=\"{p.id}\", note=…, within_days=…)`.")


def day_label(dt: Optional[datetime], tz: Any = None) -> str:
    """"Mon 4 Jan" in the owner's zone (``tz``; else the user's cached zone,
    else UTC)."""
    if dt is None:
        return "?"
    if tz is None:
        try:
            from services.timezone_utils import get_user_tz

            tz = get_user_tz()
        except Exception:  # noqa: BLE001
            tz = timezone.utc
    local = _aware(dt).astimezone(tz)
    return f"{local:%a} {local.day} {local:%b}"


# A pause with an end: a date reads as this hour in the owner's zone.
RESUME_HOUR = 8


def parse_until(raw: Any, now: datetime, tz: Any = None) -> Optional[datetime]:
    """When a pause ends: a number of days, or a date (``2027-01-04``, at
    ``RESUME_HOUR`` in the owner's zone) or a date-time (naive = the owner's zone). None
    for nothing given; ``PursuitRefused`` for words it cannot read or a time
    already past. Pure but for ``tz``."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    tz = tz or timezone.utc
    now = _aware(now)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        days = float(raw)
    else:
        text = str(raw).strip()
        try:
            days = float(text)
        except ValueError:
            days = None
        if days is None:
            try:
                if len(text) <= 10:
                    d = datetime.strptime(text, "%Y-%m-%d")
                    at = datetime(d.year, d.month, d.day, RESUME_HOUR, 0, tzinfo=tz)
                else:
                    at = datetime.fromisoformat(text.replace("Z", "+00:00"))
                    at = at if at.tzinfo else at.replace(tzinfo=tz)
            except ValueError as exc:
                raise PursuitRefused(f"until is a date or a number of days, not {raw!r}") from exc
            at = at.astimezone(timezone.utc)
            if at <= now:
                raise PursuitRefused(f"until {text} has already passed")
            return at
    if days <= 0:
        raise PursuitRefused("until is a date or a number of days ahead")
    return now + timedelta(days=days)


def paused_word(p: Pursuit, tz: Any = None) -> str:
    """" (paused)" or " (paused until Mon 4 Jan)" for a paused pursuit;
    "" otherwise."""
    if p.status != "paused":
        return ""
    return f" (paused until {day_label(p.resume_at, tz)})" if p.resume_at else " (paused)"


def end_reason(p: Pursuit) -> str:
    """Why an automatic stop stopped, from its result. Pure."""
    text = " ".join(str(p.result or "").split())
    for prefix in ("Stopped on its own:", "Stopped on its own"):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
    return text.rstrip(".") or "it ran out"


_STAMP = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\]\s*")


def last_log_line(p: Pursuit) -> Optional[str]:
    """His last real line on the log: not the close's own line. Pure."""
    for n in reversed(list(p.notes or ())):
        text = _STAMP.sub("", str(n)).strip()
        if text and not text.startswith(("(given_up)", "(done)", "(the floor)")):
            return text
    return None


def ended_lines(ended: Sequence[Pursuit], now: datetime) -> List[str]:
    """A ``pursuit`` wake's section for the owner's pursuits the sweep stopped
    that the owner has not heard about: each with why and its log. Pure."""
    if not ended:
        return []
    lines = [f"Ended on its own since your last look (the sweep stopped it; {owner_name()} hasn't heard):"]
    for p in ended:
        when = f", {_age(p.closed_at, now)}" if p.closed_at else ""
        lines.append(f"  - [{p.id}] {p.title} — {end_reason(p)}{when}; the log is below.")
        lines.append(f"    Done when: {p.goal}")
        if p.counterparties:
            lines.extend(f"    {x}" for x in goal_lines(p) if not x.startswith("Sources"))
        lines.append("    Your log:")
        lines.extend(f"      {n}" for n in (p.notes or ()) or ("(empty)",))
    lines.append(f"  Tell {owner_name()} what you did and why it stopped (one note can carry them all). "
                 "To keep one going: `pursue(action=\"note\", id=…, budget_usd=…, within_days=…)`, then "
                 "`pursue(action=\"resume\", id=…)`.")
    return lines


def floor_note(p: Pursuit) -> tuple:
    """The floor's one plain note when nothing named an automatic stop
    within the hours after it ((d)): ``(title, body)``. The truth
    record, not a composer. Pure."""
    title = f"Stopped: {p.title}"
    body = f"{title} ({end_reason(p)})."
    last = last_log_line(p)
    if last:
        body += f" Last line: {last}"
    return title[:200], body


_TITLE_WORDS = re.compile(r"[a-z0-9$]+")
_SMALL = frozenset("the a an and or of for to on in at by my me his her it is be with from about".split())


def names_pursuit(text: Any, p: Pursuit) -> bool:
    """Whether a reach's words name this pursuit: its id (a link to its
    page), or at least half of its title's words (a person paraphrases
    "Three quotes for new gutters" as "the gutter quotes"). Pure."""
    words = str(text or "").casefold()
    if p.id and str(p.id).casefold() in words:
        return True
    want = [w for w in _TITLE_WORDS.findall(str(p.title or "").casefold()) if len(w) > 2 and w not in _SMALL]
    if not want:
        return False
    have = set(_TITLE_WORDS.findall(words))
    return sum(1 for w in want if w in have) * 2 >= len(want)


# ---------------------------------------------------------------------------
# Updates belong to the task
# ---------------------------------------------------------------------------
#
# A ``tell_owner(pursuit=…)`` stamps ``last_told_at`` and a "(told the owner) …" log
# line; the pack's due line says where the owner asked and when he last heard, so
# how often to write is his judgement with the facts in hand.

TOLD_PREFIX = f"(told {owner_name()}) "
TOLD_LOG_CHARS = 160
TOLD_QUOTE_CHARS = 80
_TOLD = re.compile(fr"^(?:\(told {owner_name()}\)|Told {owner_name()}:?)\s*", re.I)


def page_link(p: Any) -> str:
    """The owner's page for this pursuit (the Working on panel). Pure."""
    return f"/settings/pursuits?p={p.id}"


def origin_label(conversation_id: Optional[str], *, source: Optional[str], title: Optional[str],
                 ping: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Where the owner asked, as the pack says it: ``{label, link, owners_chat}``.
    One of his chats (``source="user"``) is linked and is where an update
    and a Reply go; a ping thread names his self-chat or the group; any
    other thread (a wake's, a journal entry) is not where the owner asked. Pure."""
    if not conversation_id:
        return None
    if source == "user":
        name = " ".join(str(title or "").split())[:60] or "a chat"
        return {"label": f"chat “{name}”", "link": f"/chat?c={conversation_id}", "owners_chat": True}
    if ping is not None:
        if ping.get("kind") == "owner_direct":
            label = "their self-chat"
        elif ping.get("is_group"):
            label = f"a group chat ({ping.get('chat_name') or ping.get('chat_identifier') or 'iMessage'})"
        else:
            who = ping.get("sender_label") or ping.get("chat_name") or "iMessage"
            label = f"an iMessage ({who})"
        return {"label": label, "link": None, "owners_chat": False}
    return None


def update_link(p: Any) -> str:
    """Where an update with no link of its own goes: the chat the owner asked in,
    else his page for the pursuit. Pure."""
    origin = getattr(p, "origin", None) or {}
    if origin.get("owners_chat") and origin.get("link"):
        return str(origin["link"])
    return page_link(p)


def told_log_line(message: Any) -> str:
    """The log's record of an update: "(told the owner) <first 160 chars>". Pure."""
    text = " ".join(str(message or "").split())
    if len(text) > TOLD_LOG_CHARS:
        text = text[:TOLD_LOG_CHARS].rstrip() + "…"
    return TOLD_PREFIX + text


def last_told_quote(p: Any) -> Optional[str]:
    """The newest update on the log, as a short quote; None when none. Pure."""
    for n in reversed(list(getattr(p, "notes", None) or ())):
        text = _STAMP.sub("", str(n)).strip()
        if _TOLD.match(text):
            said = _TOLD.sub("", text).strip()
            if len(said) > TOLD_QUOTE_CHARS:
                said = said[:TOLD_QUOTE_CHARS - 1].rstrip() + "…"
            return said or None
    return None


def _ago_words(then: Optional[datetime], now: datetime) -> str:
    then = _aware(then)
    if then is None:
        return "never"
    secs = max(0.0, (_aware(now) - then).total_seconds())
    if secs < 3600:
        return "just now" if secs < 90 else f"{int(secs // 60)} minutes ago"
    if secs < 48 * 3600:
        h = int(secs // 3600)
        return "an hour ago" if h == 1 else f"{h} hours ago"
    return f"{int(secs // 86400)} days ago"


def told_line(p: Any, now: datetime, tz: Any = None) -> Optional[str]:
    """The due line's "the owner asked in: … · last heard from you: …", or "the owner
    hasn't heard from you about this since they asked". None on his own
    goals. Pure but for ``tz``."""
    if is_own(p):
        return None
    parts: List[str] = []
    origin = getattr(p, "origin", None)
    if origin:
        where = f"{owner_name()} asked in: {origin.get('label')}"
        if getattr(p, "created_at", None) is not None:
            where += f", {day_label(p.created_at, tz)}"
        if origin.get("link"):
            where += f" ({origin['link']})"
        parts.append(where)
    if getattr(p, "last_told_at", None) is not None:
        heard = f"last heard from you: {_ago_words(p.last_told_at, now)}"
        quote = last_told_quote(p)
        if quote:
            heard += f" ('{quote}')"
        parts.append(heard)
    else:
        parts.append(f"{owner_name()} hasn't heard from you about this since they asked")
    # How often he wants to hear: his words, or that he said nothing
    # — the "last heard" part stays last.
    wish = getattr(p, "updates", None)
    if wish:
        parts.insert(len(parts) - 1, f"{owner_name()}'s wish for updates: “{wish}”")
    else:
        parts[-1] = f"{owner_name()} didn't say how often; " + parts[-1]
    return " · ".join(parts)


# ---- how often the owner hears ----------------------------------
#
# The nothing-new cases were right only because the owner's wish sat in the free
# text of ``terms``. Now it is its own field, empty when he said nothing; the
# Sunday nightly lists his open tasks with when he last heard, so a roundup is
# Edward's call — never a code push.

MAX_UPDATES_CHARS = 300


MAX_NEXT_STEP_CHARS = 200


def clean_next_step(raw: Any) -> Optional[str]:
    """What he does next, one line, bounded; None when empty. Pure."""
    text = " ".join(str(raw or "").split())[:MAX_NEXT_STEP_CHARS]
    return text or None


def clean_updates(raw: Any) -> Optional[str]:
    """The owner's words on how often he wants to hear, one line, bounded; None
    when empty. Pure."""
    text = " ".join(str(raw or "").split())[:MAX_UPDATES_CHARS]
    return text or None


def roundup_lines(pursuits: Sequence[Any], now: datetime, tz: Any = None) -> List[str]:
    """The Sunday nightly's "the owner's tasks this week": each open task of the owner's
    with when he last heard, his wish, and the last line on its log. Empty
    when he has none. Pure but for ``tz``."""
    seen: set = set()
    rows: List[str] = []
    for p in pursuits or ():
        if is_own(p) or p.status not in OPEN_STATUSES or p.id in seen:
            continue
        seen.add(p.id)
        heard = told_line(dataclasses.replace(p, origin=None), now, tz) or ""
        line = f"  - [{p.id}] {p.title} ({p.status}) — {heard}"
        last = last_log_line(p)
        if last:
            line += f"; last on its log: {last}"
        rows.append(line)
    if not rows:
        return []
    return [f"{owner_name()}'s tasks this week (one roundup note covering them, or none, is your call; an update "
            "names its task with tell_owner(pursuit=…)):"] + rows


def update_word(dt: Optional[datetime], now: datetime, tz: Any = None) -> Optional[str]:
    """Today's "Last update: Tue": today, yesterday, a weekday within the
    week, else "14 Dec", in the owner's zone. None when the owner never had one."""
    if dt is None:
        return None
    if tz is None:
        try:
            from services.timezone_utils import get_user_tz

            tz = get_user_tz()
        except Exception:  # noqa: BLE001
            tz = timezone.utc
    then = _aware(dt).astimezone(tz).date()
    today = _aware(now).astimezone(tz).date()
    days = (today - then).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    local = _aware(dt).astimezone(tz)
    if days < 7:
        return f"{local:%a}"
    return f"{local.day} {local:%b}"


# ---- waiting on the owner --------------------------------------
#
# A blocker was a generic note, and "I asked, no answer" lived only in his
# free-text log. Now the question is state: when it was asked and what, in the
# pack and on Today; his answer is the owner's word on the log. Whether to remind
# once is his judgement — no code reminder.

MAX_QUESTION_CHARS = 500
MAX_ANSWER_CHARS = 2_000
ASKED_PREFIX = f"(asked {owner_name()}) "
_ANSWER_VIA = {"reply": "from the lock screen", "chat": "in the chat they asked in", "app": "in the app"}


def clean_question(raw: Any) -> str:
    """One line, bounded; refused when empty. Pure."""
    text = " ".join(str(raw or "").split())[:MAX_QUESTION_CHARS]
    if not text:
        raise PursuitRefused("ask needs the question: `pursue(action=\"ask\", id=…, question=\"…\")`")
    return text


def clean_answer(raw: Any) -> str:
    text = " ".join(str(raw or "").split())[:MAX_ANSWER_CHARS]
    if not text:
        raise PursuitRefused("the answer is empty")
    return text


def iso_z(dt: datetime) -> str:
    return _aware(dt).astimezone(timezone.utc).replace(tzinfo=None, microsecond=0).isoformat() + "Z"


def waiting_since(p: Any) -> Optional[datetime]:
    """When the open question was asked, or None. Pure."""
    w = getattr(p, "waiting_on_owner", None) or {}
    raw = str(w.get("asked_at") or "").strip()
    if not raw:
        return None
    try:
        return _aware(datetime.fromisoformat(raw.replace("Z", "+00:00")))
    except ValueError:
        return None


def waiting_line(p: Any, now: datetime, tz: Any = None) -> Optional[str]:
    """The pack's "Waiting on the owner since Tue (2 days ago): <question>", or
    None when nothing is asked. Pure but for ``tz``."""
    w = getattr(p, "waiting_on_owner", None) or {}
    question = str(w.get("question") or "").strip()
    if not question:
        return None
    at = waiting_since(p)
    when = f"since {update_word(at, now, tz)} ({_ago_words(at, now)})" if at is not None else "since they were asked"
    # By its id he takes it down himself, long after its note ran out (``tell_owner(resolve=…)``).
    nid = f" (note_id: {str(w['id'])[:8]})" if w.get("id") else ""
    return f"Waiting on {owner_name()} {when}: {question}{nid}"


def asked_line(question: str, card: Optional[Dict[str, Any]] = None) -> str:
    """The question on the log, with the choices he gave: the log is all he
    has when the answer is "2". Pure."""
    choices = question_card.inline(card or {}, mine="my pick")
    return ASKED_PREFIX + question + (f" [{choices}]" if choices else "")


def _asked(waiting: Optional[Dict[str, Any]]) -> str:
    """The question a log line is about, short. Pure."""
    q = str((waiting or {}).get("question") or "").strip()
    return q if len(q) <= TOLD_QUOTE_CHARS else q[:TOLD_QUOTE_CHARS - 1].rstrip() + "…"


def answer_line(answer: str, waiting: Optional[Dict[str, Any]], *, via: str = "app") -> str:
    """The owner's answer on the log: "the owner: <answer> (to "<question>", <where>)".
    Pure."""
    q = _asked(waiting)
    where = _ANSWER_VIA.get(via, via)
    to = f"to “{q}”, " if q else ""
    return f"{owner_name()}: {answer} ({to}{where})"


def settled_line(outcome: str, waiting: Optional[Dict[str, Any]]) -> str:
    """A question he took down himself, on the log. Pure."""
    return f"(settled) “{_asked(waiting)}”" + (f": {outcome}" if outcome else "")


def reply_head(p: Any) -> str:
    """How a Reply's quote names the task: "[<id>] <title>". Pure."""
    return f"[{p.id}] {p.title}"


def _age(then: Optional[datetime], now: datetime) -> str:
    then = _aware(then)
    if then is None:
        return "never"
    secs = max(0.0, (_aware(now) - then).total_seconds())
    if secs < 90:
        return "just now"
    if secs < 3600:
        return f"{int(secs // 60)}m ago"
    if secs < 48 * 3600:
        return f"{int(secs // 3600)}h ago"
    return f"{int(secs // 86400)}d ago"


def _in(then: Optional[datetime], now: datetime) -> str:
    then = _aware(then)
    if then is None:
        return "now"
    secs = (then - _aware(now)).total_seconds()
    if secs <= 0:
        return "now"
    if secs < 3600:
        return f"in {int(secs // 60)}m"
    if secs < 48 * 3600:
        return f"in {int(secs // 3600)}h"
    return f"in {int(secs // 86400)}d"


def pack_lines(due: Sequence[Pursuit], others: Sequence[Pursuit], now: datetime) -> List[str]:
    """The pursuit section of a wake's pack: what is due, with its whole log,
    and one line each for what else is open. Pure.

    The log is the whole point — this is how he comes back to a thing rather
    than starting it again. It is already bounded by ``append_note``.
    """
    lines: List[str] = []
    if due:
        lines.append("What you are working on, due now (this is why you are awake):")
        for p in due:
            left = p.budget_usd - p.spent_usd
            mine = " (your own)" if is_own(p) else ""
            money = (f"${left:.2f} of ${p.budget_usd:.2f} left" if left >= 0 else
                     f"${p.spent_usd:.2f} spent, past its ${p.budget_usd:.2f} budget")
            head = (f"  - [{p.id}] {p.title}{mine} — checked {p.checks}x, last {_age(p.last_check_at, now)}, "
                    f"{money}")
            if p.deadline is not None:
                head += f", deadline {_aware(p.deadline):%a %d %b}"
            lines.append(head)
            lines.append(f"    Done when: {p.goal}")
            heard = told_line(p, now)
            if heard:
                lines.append(f"    {heard}")
            waiting = waiting_line(p, now)
            if waiting:
                lines.append(f"    {waiting}")
            last = ending_line(p, now)
            if last:
                lines.append(f"    {last}")
            # An errand: the owner's ceiling, each counterparty, each owned
            # job's last output, the spend, what changed since the last look.
            lines.extend(f"    {x}" for x in errand_lines(p, now))
            if p.watch:
                from services.watch_logic import churn_lines, describe

                lines.append(f"    Watching: {describe(p.watch)} — \"arrived:\" lines are what came in")
                lines.extend(f"    {x}" for x in churn_lines(p.watch, p.watch_churn, now))
            if p.cadence_seconds == NO_CADENCE:
                lines.append("    Next look: when what it watches brings something in, or the "
                             "`next_check_in_hours` you name in a note.")
            if p.notes:
                lines.append("    Your log so far:")
                lines.extend(f"      {n}" for n in p.notes)
            else:
                lines.append("    Your log so far: empty — this is the first look.")
        if any(is_errand(p) for p in due):
            lines.append(f"    A listing worth {owner_name()}'s attention is `pursue(action=\"find\", id=…, find={{title, price, "
                         "url, image, market, why})`: it shows on their page with its photo and link; the same link "
                         "again is the same find.")
        lines.append("    For each one: do the work, then `pursue(action=\"note\", id=…, note=…, "
                     "next_check_in_hours=…)`. `pursue(action=\"done\", id=…, result=…)` when the goal is met, "
                     "`give_up` when it cannot be. A pursuit you neither note nor close is asked again at its "
                     "cadence, and silence is not progress.")
    if others:
        lines.append("Also open, not due yet:")
        for p in others:
            since = waiting_since(p)
            lines.append(f"  - [{p.id}] {p.title} — next look {_in(p.next_check_at, now)}"
                         + paused_word(p)
                         + (f" · waiting on {owner_name()} since {update_word(since, now)}"
                            if getattr(p, "waiting_on_owner", None) and since is not None else ""))
    return lines


def today_card(p: Pursuit, now: datetime, tz: Any = None) -> Dict[str, Any]:
    """One pursuit as Today (and the Swift app) shows it: what he is working
    on, how it's going, when he looks again, when the owner last had an update
   . Pure but for ``tz`` (the owner's zone when not given)."""
    last = p.notes[-1] if p.notes else None
    return {
        "id": p.id,
        "title": p.title,
        # His own reads as his wherever a card is shown.
        "goal": (OWN_GOAL_PREFIX + p.goal) if is_own(p) else p.goal,
        "mine": is_own(p),
        "status": p.status,
        "checks": p.checks,
        "last_note": last,
        "last_check_ago": _age(p.last_check_at, now) if p.last_check_at else None,
        "next_check_in": (None if p.status != "active" else
                          "when something it watches arrives"
                          if p.cadence_seconds == NO_CADENCE and p.next_check_at is None
                          else _in(p.next_check_at, now)),
        "spent_usd": round(float(p.spent_usd or 0.0), 2),
        "budget_usd": round(float(p.budget_usd or 0.0), 2),
        "result": p.result,
        # A hunt's finds: Today says "Found: …" for the newest.
        "finds_new": sum(1 for f in p.finds or () if f.get("state") == "new"),
        "top_find": top_find(p.finds),
        # "Last update: Tue" — when a tell_owner(pursuit=…) last reached the owner.
        "last_update": update_word(p.last_told_at, now, tz),
        # the question that waits on the owner, and since when.
        "waiting_on_owner": _waiting_card(p, now, tz),
        # a status board's lines — what the last update said, what he
        # does next, until when a pause holds, where the owner asked.
        "last_told": last_told_quote(p) if p.last_told_at is not None else None,
        "next_step": p.next_step if p.status in OPEN_STATUSES else None,
        "paused_until": day_label(p.resume_at, tz) if p.status == "paused" and p.resume_at else None,
        "asked_in": _asked_in(p),
    }


def _asked_in(p: Pursuit) -> Optional[Dict[str, Any]]:
    """Where the owner asked, for his page: {label, link}; None on his own
    goals and when unknown. Pure."""
    origin = p.origin or {}
    if is_own(p) or not origin.get("label"):
        return None
    return {"label": str(origin["label"]), "link": origin.get("link") or None}


def _waiting_card(p: Pursuit, now: datetime, tz: Any = None) -> Optional[Dict[str, Any]]:
    w = p.waiting_on_owner or {}
    if not str(w.get("question") or "").strip():
        return None
    since = waiting_since(p)
    # The same card the note and the chat show; a question from before it had
    # an id is named by its task.
    return {**question_card.public(w.get("id") or f"task:{p.id}", w["question"], w, asked_at=w.get("asked_at")),
            "since": update_word(since, now, tz) if since is not None else None}


def summary_line(pursuits: Sequence[Pursuit], now: datetime) -> Optional[str]:
    """One line for a glanceable surface, or None when he is working on
    nothing. Pure."""
    active = [p for p in pursuits or () if p.status == "active"]
    if not active:
        return None
    if len(active) == 1:
        p = active[0]
        return f"Working on: {p.title} (checked {p.checks}x, next look {_in(p.next_check_at, now)})"
    return f"Working on {len(active)} things, next look {_in(min((_aware(p.next_check_at) or _aware(now)) for p in active), now)}"


# ---------------------------------------------------------------------------
# A goal-pursuit: sources, counterparties, a ceiling, jobs
# ---------------------------------------------------------------------------
#
# An errand kept only as a reminder's prompt text checks the same site every
# hour, messages nobody and dies with its event's end date. These are the facts
# an errand needs to outlive a turn. The ceiling is a fact he reads, never a
# gate: an offer over it is written down as over it.


def _texts(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                return _texts(json.loads(text))
            except ValueError:
                pass
        return [x for x in re.split(r"[,\n]", text)]
    if isinstance(raw, (list, tuple)):
        return [str(x) for x in raw if x is not None]
    return [str(raw)]


def clean_sources(raw: Any) -> List[str]:
    """Where he looks: sites, chats, inboxes. A list or a comma/newline
    string; whitespace folded, case-insensitive duplicates dropped, bounded."""
    out: List[str] = []
    seen = set()
    for item in _texts(raw):
        text = " ".join(item.split())[:MAX_SOURCE_CHARS]
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            out.append(text)
    return out[:MAX_SOURCES]


_USD = re.compile(r"\$?\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\b", re.IGNORECASE)


def parse_usd(raw: Any) -> Optional[float]:
    """The first dollar amount in a number or a phrase ("$260 delivered",
    "1.2k"), or None."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    m = _USD.search(str(raw))
    if not m:
        return None
    try:
        value = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return value * 1000 if m.group(2) else value


# Sites a hunt names in its own words, as ``sources`` spell them.
_SITE_WORDS = (("facebook marketplace", r"facebook marketplace|\bfb marketplace|\bmarketplace\b"),
               ("craigslist", r"craigslist"), ("offerup", r"offer ?up"), ("ebay", r"\bebay\b"),
               ("newegg", r"newegg"), ("amazon", r"\bamazon\b"), ("micro center", r"micro ?center"),
               ("best buy", r"best ?buy"), ("nextdoor", r"nextdoor"), ("mercari", r"mercari"))
_CEILING_WORDS = re.compile(r"\b(?:under|below|max(?:imum)?|up to|no more than|at most|<=?|≤)\s*\$\s?(\d[\d,]*(?:\.\d+)?)",
                            re.IGNORECASE)


def infer_terms(title: Any, goal: Any) -> tuple:
    """The sources and the ceiling a start's own words name ("under $150",
    "on Facebook Marketplace and Craigslist"), for when it passed neither:
    the judgement check's hunts kept them in the prose and the owner's page had
    none. Returns ``(sources, ceiling_or_None)``. Pure."""
    text = f"{title or ''} {goal or ''}"
    found = []
    for name, rx in _SITE_WORDS:
        m = re.search(rx, text, re.IGNORECASE)
        if m:
            found.append((m.start(), name))
    sources = [name for _at, name in sorted(found)]
    m = _CEILING_WORDS.search(text)
    ceiling = clean_ceiling(m.group(1)) if m else None
    return sources, ceiling


def clean_ceiling(raw: Any) -> Optional[float]:
    """The most the owner will pay, in dollars; None when not given or not a
    positive amount."""
    value = parse_usd(raw)
    return round(value, 2) if value is not None and value > 0 else None


def clean_terms(raw: Any) -> Optional[str]:
    text = " ".join(str(raw or "").split())[:MAX_TERMS_CHARS]
    return text or None


def clean_jobs(raw: Any) -> List[str]:
    out: List[str] = []
    for item in _texts(raw):
        text = item.strip()[:64]
        if text and text not in out:
            out.append(text)
    return out[-MAX_JOBS:]


def _money(v: float) -> str:
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"


def _short(raw: Any, n: int) -> str:
    return " ".join(str(raw or "").split())[:n]


def upsert_counterparty(counterparties: Sequence[Dict[str, Any]], raw: Any, now: datetime,
                        ceiling_usd: Optional[float] = None) -> tuple:
    """Add or change one counterparty (matched by name, case-insensitively).
    Returns ``(counterparties, log_line)``. A new one starts ``contacted``;
    a field not given keeps its value. Raises ``PursuitRefused`` only for a
    missing name or a state that is not one of ``COUNTERPARTY_STATES``."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = {"name": raw}
    if not isinstance(raw, dict):
        raise PursuitRefused("counterparty is {name, channel, state, offer, note}")
    name = _short(raw.get("name") or raw.get("who"), 80)
    if not name:
        raise PursuitRefused("a counterparty needs a name: who is it (the seller, the shop)?")
    state = raw.get("state")
    if state is not None:
        state = str(state).strip().casefold()
        if state not in COUNTERPARTY_STATES:
            raise PursuitRefused(f"a counterparty's state is one of {', '.join(COUNTERPARTY_STATES)}, "
                                 f"not {raw.get('state')!r}")
    stamp = _aware(now).strftime("%Y-%m-%d %H:%M")
    out = [dict(c) for c in counterparties or ()]
    found = next((c for c in out if str(c.get("name", "")).casefold() == name.casefold()), None)
    before = found.get("state") if found else None
    if found is None:
        found = {"name": name, "channel": None, "state": "contacted", "offer": None, "offer_usd": None,
                 "note": None, "since": stamp}
        out.append(found)
    if state:
        found["state"] = state
    if raw.get("channel"):
        found["channel"] = _short(raw["channel"], 120)
    offer = raw.get("offer", raw.get("last_offer"))
    if offer not in (None, ""):
        found["offer"] = _short(offer, 160)
        found["offer_usd"] = parse_usd(offer)
    if raw.get("note"):
        found["note"] = _short(raw["note"], 300)
    found["updated"] = stamp
    out = out[-MAX_COUNTERPARTIES:]

    where = f" ({found['channel']})" if found.get("channel") else ""
    move = (f"{before} → {found['state']}" if before and before != found["state"]
            else found["state"])
    line = f"{found['name']}{where}: {move}"
    if offer not in (None, ""):
        line += f", offer {found['offer']}"
        if (ceiling_usd is not None and found.get("offer_usd") is not None
                and found["offer_usd"] > ceiling_usd):
            line += f" — over {owner_name()}'s ceiling of {_money(ceiling_usd)}"
    if raw.get("note"):
        line += f" — {found['note']}"
    return out, line


def counterparty_line(c: Dict[str, Any], ceiling_usd: Optional[float] = None) -> str:
    bits = [str(c.get("name") or "?")]
    if c.get("channel"):
        bits[0] += f" ({c['channel']})"
    bits.append(str(c.get("state") or "contacted"))
    if c.get("offer"):
        over = (ceiling_usd is not None and c.get("offer_usd") is not None
                and float(c["offer_usd"]) > ceiling_usd)
        bits.append(f"offer {c['offer']}" + (" (over the ceiling)" if over else ""))
    if c.get("updated"):
        bits.append(f"since {c['updated']}")
    text = " — ".join(bits)
    return text + (f": {c['note']}" if c.get("note") else "")


def goal_lines(p: Pursuit) -> List[str]:
    """The errand half of a pursuit, as lines: sources, the owner's ceiling and
    terms, each counterparty, the script jobs it owns. Empty for a pursuit
    that has none of them (every pursuit before ). Pure; ``show`` uses
    it, and the pursuit pack is 's to render."""
    lines: List[str] = []
    if p.sources:
        lines.append("Sources: " + "; ".join(p.sources))
    if p.ceiling_usd is not None or p.terms:
        bits = []
        if p.ceiling_usd is not None:
            bits.append(f"ceiling {_money(p.ceiling_usd)}")
        if p.terms:
            bits.append(f"terms: {p.terms}")
        lines.append(f"{owner_name()}'s " + "; ".join(bits))
    if p.updates:
        lines.append(f"{owner_name()}'s wish for updates: {p.updates}")
    if p.next_step and p.status in OPEN_STATUSES:
        lines.append(f"Next step: {p.next_step}")
    if p.counterparties:
        lines.append(f"Counterparties ({len(p.counterparties)}):")
        lines.extend(f"  - {counterparty_line(c, p.ceiling_usd)}" for c in p.counterparties)
    if p.jobs:
        lines.append("Script jobs it owns: " + ", ".join(p.jobs))
    return lines


# ---------------------------------------------------------------------------
# The errand in the pack, and the script jobs it owns
# ---------------------------------------------------------------------------
#
# Repeated checks should be code, not Sonnet wakes. A
# script job he owns runs with no model; what it printed is remembered per
# job (``record_job_run``), and only a change in it wakes him. The pack shows
# the errand at a glance: facts, never rules.

# What a job's last output keeps for the pack (it is on the log in full too).
JOB_OUTPUT_CHARS = 600
# An unchanged output is shown shorter: it is context, not news.
JOB_OUTPUT_UNCHANGED_CHARS = 200
# Free time points at a cadenced pursuit a wake has looked at this often with
# no script job of its own.
SCRIPTABLE_MIN_LOOKS = 5


def _stamp(dt: datetime) -> str:
    """A job run's stamp: Z-suffixed UTC to the second (compared to a look)."""
    return _aware(dt).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_stamp(raw: Any) -> Optional[datetime]:
    text = str(raw or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def job_fingerprint(output: Any, exit_code: Any) -> str:
    """What makes two runs "the same": the output with whitespace folded,
    and the exit code."""
    text = " ".join(str(output or "").split())
    return hashlib.sha1(f"{exit_code}\n{text}".encode("utf-8")).hexdigest()[:16]


def record_job_run(runs: Optional[Dict[str, Any]], job_id: str, *, output: Any, exit_code: Any,
                   now: datetime, label: Any = None) -> tuple:
    """Remember one run of an owned script job. Returns ``(runs, changed)``.

    Every run is counted. A quiet run (nothing printed, exit 0) is never a
    change and keeps the last output. Otherwise the run is a change when its
    output (whitespace folded) or its exit code differs from the last one
    that printed — the first that prints always is. Pure."""
    job_id = str(job_id)
    out = {str(k): dict(v) for k, v in (runs or {}).items() if isinstance(v, dict)}
    j = out.get(job_id) or {"runs": 0}
    j["runs"] = int(j.get("runs") or 0) + 1
    j["last_run"] = _stamp(now)
    if label:
        j["label"] = _short(label, 120)
    try:
        code = int(exit_code)
    except (TypeError, ValueError):
        code = -1
    text = str(output or "").strip()
    changed = False
    if text or code != 0:
        fp = job_fingerprint(text, code)
        changed = fp != j.get("hash")
        if changed:
            j["hash"] = fp
            j["exit"] = code
            j["output"] = text[:JOB_OUTPUT_CHARS]
            j["changed_at"] = _stamp(now)
    out[job_id] = j
    if len(out) > MAX_JOBS:
        keep = sorted(out, key=lambda k: str(out[k].get("last_run") or ""))[-MAX_JOBS:]
        out = {k: out[k] for k in out if k in keep}
    return out, changed


def is_errand(p: Pursuit) -> bool:
    """A goal-pursuit rather than a reply-watcher."""
    return bool(p.sources or p.counterparties or p.ceiling_usd is not None or p.terms or p.jobs or p.finds)


def _tally(counterparties: Sequence[Dict[str, Any]]) -> str:
    states: Dict[str, int] = {}
    for c in counterparties:
        s = str(c.get("state") or "contacted")
        states[s] = states.get(s, 0) + 1
    return ", ".join(f"{n} {s}" for s, n in states.items())


def changes_since(p: Pursuit, since: Optional[datetime]) -> List[str]:
    """What moved on an errand after ``since`` (his last look): counterparties
    updated, job outputs changed, lines on the log. Pure."""
    since = _aware(since)
    if since is None:
        return []
    out: List[str] = []
    for c in p.counterparties or ():
        at = _parse_stamp(c.get("updated"))
        if at is not None and at > since:
            out.append(f"{c.get('name')} {c.get('state') or 'contacted'}")
    for job_id in p.jobs or ():
        j = (p.job_runs or {}).get(job_id) or {}
        at = _parse_stamp(j.get("changed_at"))
        if at is not None and at > since:
            out.append(f"{job_id}'s output changed")
    fresh = 0
    for n in p.notes or ():
        m = re.match(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\]", str(n))
        at = _parse_stamp(m.group(1)) if m else None
        if at is not None and at >= since.replace(second=0, microsecond=0):
            fresh += 1
    if fresh:
        out.append(f"{fresh} new log line{'' if fresh == 1 else 's'}")
    return out


def job_lines(p: Pursuit, now: datetime) -> List[str]:
    """Each owned script job: how often it ran, its last output and whether
    that is new since his last look. Pure."""
    since = _aware(p.last_check_at)
    lines: List[str] = []
    for job_id in p.jobs or ():
        j = (p.job_runs or {}).get(job_id)
        if not j:
            lines.append(f"  - {job_id}: not run yet")
            continue
        label = f" ({j['label']})" if j.get("label") else ""
        head = f"  - {job_id}{label}: ran {int(j.get('runs') or 0)}x, last {_age(_parse_stamp(j.get('last_run')), now)}"
        changed_at = _parse_stamp(j.get("changed_at"))
        if changed_at is None:
            lines.append(head + "; printed nothing yet")
            continue
        head += f" (exit {j.get('exit', 0)})"
        new = since is None or changed_at > since
        if since is None:
            head += f"; output changed {_age(changed_at, now)}:"
        elif new:
            head += f"; output changed {_age(changed_at, now)} — new since your last look:"
        else:
            head += f"; output unchanged since {_age(changed_at, now)}:"
        lines.append(head)
        text = str(j.get("output") or "")
        if not new:
            text = text[:JOB_OUTPUT_UNCHANGED_CHARS] + ("…" if len(text) > JOB_OUTPUT_UNCHANGED_CHARS else "")
        lines.extend(f"      {ln}" for ln in text.splitlines() if ln.strip())
    return lines


def errand_lines(p: Pursuit, now: datetime) -> List[str]:
    """A due errand at a glance, for the pursuit pack: what changed since his
    last look, the owner's ceiling and terms and the spend, the sources, each
    counterparty (state, offer, last word), each owned job's last output.
    Empty for a reply-watcher, which renders exactly as before. Pure."""
    if not is_errand(p):
        return []
    lines: List[str] = []
    if p.last_check_at is not None:
        moved = changes_since(p, p.last_check_at)
        lines.append(f"Since your last look ({_age(p.last_check_at, now)}): "
                     + ("; ".join(moved) if moved else "nothing new on its counterparties, jobs or log") + ".")
    money: List[str] = []
    if p.ceiling_usd is not None:
        money.append(f"{owner_name()}'s ceiling {_money(p.ceiling_usd)}")
    if p.terms:
        money.append(f"their terms: {p.terms}")
    money.append(f"spent so far ${p.spent_usd:.2f} of its ${p.budget_usd:.2f} model budget")
    lines.append("; ".join(money))
    if p.sources:
        lines.append("Sources: " + "; ".join(p.sources))
    if p.counterparties:
        since = _aware(p.last_check_at)
        lines.append(f"Counterparties ({len(p.counterparties)}: {_tally(p.counterparties)}):")
        for c in p.counterparties:
            at = _parse_stamp(c.get("updated"))
            mark = " [new since your last look]" if since is not None and at is not None and at > since else ""
            lines.append(f"  - {counterparty_line(c, p.ceiling_usd)}{mark}")
    if p.jobs:
        lines.append(f"Script jobs it owns ({len(p.jobs)}; a change in what one prints wakes you, "
                     "the same output again does not):")
        lines.extend(job_lines(p, now))
    lines.extend(find_lines(p))
    return lines


def errand_brief(p: Pursuit, now: datetime) -> Optional[str]:
    """One line for an open errand that is not due (every wake). Pure."""
    if not is_errand(p):
        return None
    bits: List[str] = []
    if p.ceiling_usd is not None:
        bits.append(f"ceiling {_money(p.ceiling_usd)}")
    if p.counterparties:
        bits.append(f"{len(p.counterparties)} counterpart{'y' if len(p.counterparties) == 1 else 'ies'} "
                    f"({_tally(p.counterparties)})")
    if p.jobs:
        changes = [_parse_stamp(((p.job_runs or {}).get(j) or {}).get("changed_at")) for j in p.jobs]
        changes = [c for c in changes if c is not None]
        job = f"{len(p.jobs)} script job{'' if len(p.jobs) == 1 else 's'}"
        if changes:
            job += f", last output change {_age(max(changes), now)}"
        bits.append(job)
    bits.append(f"${p.spent_usd:.2f} spent")
    return "Errand: " + "; ".join(bits)


def scriptable(p: Pursuit) -> bool:
    """A pursuit a wake keeps checking on a clock with no script job of its
    own — the check a script could do with no model."""
    return (p.status == "active" and p.cadence_seconds != NO_CADENCE and not p.jobs
            and int(p.checks or 0) >= SCRIPTABLE_MIN_LOOKS)


def script_pointer_lines(pursuits: Sequence[Pursuit]) -> List[str]:
    """Free time's pointer at those (facts and a way, never a rule). Pure."""
    found = [p for p in pursuits or () if scriptable(p)]
    if not found:
        return []
    lines = ["Pursuits a wake checks on a clock, with no script job of their own:"]
    for p in found:
        hours = max(1, int(p.cadence_seconds // 3600))
        lines.append(f"  - [{p.id}] {p.title}: looked at {p.checks}x by a wake every {hours}h "
                     f"(${p.spent_usd:.2f} so far). If a look repeats the same check, it could be a script of "
                     f"yours (`schedule(action=\"add\", kind=\"script\", loop=\"{p.id}\")`) that runs with no model "
                     "and wakes you only when what it prints changes.")
    return lines


# ---------------------------------------------------------------------------
# Finds: what a hunt turned up, on the owner's page
# ---------------------------------------------------------------------------
#
# A find is one listing he
# judged worth showing — title, price, the market it beats, the link, a photo,
# why — kept on the pursuit so the owner's page shows it and the next look knows
# what the owner has already seen (a listing is one find whatever its query
# string). The owner's "Pass" is a state, and a line on the log to learn from.

FIND_STATES = ("new", "told", "dismissed", "gone")
MAX_FINDS = 30
_FIND_DROP_FIRST = ("dismissed", "gone")
# How a find the owner's page already had is told (``upsert_find``); a look with only
# those did nothing (``mind_service.wake_outcome``).
FIND_AGAIN = "find again ("


def _web_url(raw: Any) -> Optional[str]:
    text = str(raw or "").strip()
    return text[:1_000] if re.match(r"^https?://[^\s/]+", text, re.I) else None


def find_key(url: Optional[str], title: str) -> str:
    """One listing, one key: the link without its query, fragment or
    trailing slash (host lowercased); else the title. Pure."""
    if url:
        m = re.match(r"^(https?)://([^/?#]+)([^?#]*)", url, re.I)
        if m:
            return f"{m.group(2).lower()}{m.group(3).rstrip('/')}"
    return "title:" + " ".join(title.split()).casefold()[:120]


def upsert_find(finds: Sequence[Dict[str, Any]], raw: Any, now: datetime,
                ceiling_usd: Optional[float] = None) -> tuple:
    """Add a find or update the one with the same key. Returns ``(finds,
    log_line, fresh)``. A new one is ``new``; a field not given keeps its
    value; only http(s) links and photos are kept. Raises ``PursuitRefused``
    for a find with neither title nor link, or an unknown state."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = {"title": raw}
    if not isinstance(raw, dict):
        raise PursuitRefused("find is {title, price, url, image, market, source, why, state}")
    url = _web_url(raw.get("url") or raw.get("link"))
    title = _short(raw.get("title"), 160)
    if not title and not url:
        raise PursuitRefused("a find needs a title or its link: what did you find?")
    state = raw.get("state")
    if state not in (None, ""):
        state = str(state).strip().casefold()
        if state not in FIND_STATES:
            raise PursuitRefused(f"a find's state is one of {', '.join(FIND_STATES)}, not {raw.get('state')!r}")
    else:
        state = None
    stamp = _aware(now).strftime("%Y-%m-%d %H:%M")
    out = [dict(f) for f in finds or ()]
    key = find_key(url, title or url or "")
    found = next((f for f in out if f.get("key") == key), None)
    fresh = found is None
    if fresh:
        found = {"key": key, "title": title or url, "price": None, "price_usd": None, "market": None,
                 "market_usd": None, "url": url, "image": None, "source": None, "why": None, "state": "new",
                 "first_seen": stamp}
        out.append(found)
    if title:
        found["title"] = title
    if url:
        found["url"] = url
    if "image" in raw or "photo" in raw:
        found["image"] = _web_url(raw.get("image") or raw.get("photo"))
    for field, n in (("source", 80), ("why", 400)):
        if raw.get(field):
            found[field] = _short(raw[field], n)
    for field in ("price", "market"):
        if raw.get(field) not in (None, ""):
            found[field] = _short(raw[field], 120)
            found[f"{field}_usd"] = parse_usd(raw[field])
    if state:
        found["state"] = state
    found["updated"] = stamp
    while len(out) > MAX_FINDS:
        drop = next((f for f in out if f.get("state") in _FIND_DROP_FIRST and f is not found), None)
        out.remove(drop if drop is not None else out[0])

    bits = [found["title"]]
    if found.get("price"):
        bits.append(str(found["price"]))
        if ceiling_usd is not None and found.get("price_usd") is not None and found["price_usd"] > ceiling_usd:
            bits[-1] += f" (over {owner_name()}'s ceiling of {_money(ceiling_usd)})"
    if found.get("market"):
        bits.append(f"market {found['market']}")
    if found.get("source"):
        bits.append(str(found["source"]))
    if found.get("url"):
        bits.append(str(found["url"]))
    head = "find: " if fresh else f"{FIND_AGAIN}already on {owner_name()}'s page since {found['first_seen']}, {found['state']}): "
    return out, head + " — ".join(bits), fresh


def top_find(finds: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The newest find the owner has not passed on, or None. Pure."""
    for f in reversed(list(finds or ())):
        if f.get("state") in ("new", "told"):
            return dict(f)
    return None


def set_find_state(finds: Sequence[Dict[str, Any]], key: str, state: str, now: datetime) -> tuple:
    """Move one find (the owner's Pass, or its undo). Returns ``(finds, find)``."""
    state = str(state or "").strip().casefold()
    if state not in FIND_STATES:
        raise PursuitRefused(f"a find's state is one of {', '.join(FIND_STATES)}")
    out = [dict(f) for f in finds or ()]
    found = next((f for f in out if f.get("key") == str(key)), None)
    if found is None:
        raise PursuitRefused(f"no find with key {key!r}")
    found["state"] = state
    found["updated"] = _aware(now).strftime("%Y-%m-%d %H:%M")
    return out, found


_FIND_WORDS = {"new": "new, not told", "told": f"told {owner_name()}", "dismissed": f"{owner_name()} passed", "gone": "gone"}


def find_lines(p: Pursuit) -> List[str]:
    """The finds as the pack shows them: what the owner's page already has, so a
    listing is not reported twice and a pass is seen. Pure."""
    if not p.finds:
        return []
    tally: Dict[str, int] = {}
    for f in p.finds:
        tally[_FIND_WORDS.get(str(f.get("state")), str(f.get("state")))] = (
            tally.get(_FIND_WORDS.get(str(f.get("state")), str(f.get("state"))), 0) + 1)
    lines = [f"Finds on {owner_name()}'s page ({len(p.finds)}: {', '.join(f'{n} {w}' for w, n in tally.items())}; "
             "`pursue(action=\"find\")` adds or updates one — the same link is the same find):"]
    for f in list(p.finds)[-12:]:
        bits = [str(f.get("title") or "?")]
        if f.get("price"):
            bits.append(str(f["price"]))
        if f.get("market"):
            bits.append(f"market {f['market']}")
        bits.append(_FIND_WORDS.get(str(f.get("state")), str(f.get("state"))))
        if f.get("url"):
            bits.append(str(f["url"]))
        lines.append("  - " + " — ".join(bits))
    return lines
