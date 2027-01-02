"""Pay-per-token spend: the model call ledger, the daily cap and the credit.
Every token is paid for from a prepaid balance.

**The ledger.** ``record_claude_call`` prices a call
(``services/llm_pricing.py``) and writes one ``llm_calls`` row with its
spend label — ``mind:<reason>``, ``pulse``, ``turn:<source>``, a caller's
module (``call_purpose.current_purpose`` first, then the model's own
``purpose``, then the stack walk), plus the turn's source, id and
conversation.

**The daily cap** (the owner's local day, ``settings.timezone``;
``EDWARD_DAILY_SPEND_CAP_USD``, $5 by default; empty or 0 is no cap)::

    background                       stops at  cap × share    ($5 × 0.6 = $3)
    Edward's own turns (wakes, the
      pulse, events he made)         stop at   cap            ($5)
    people's turns                   stop past cap + reserve  ($5 + $3 = $8)

Background work done *for a person's own turn* (``PEOPLE_TURN_SOURCES``:
the memory extraction of what they just said) runs on that turn's limit: a
refused extraction is dropped, not queued. With
``EDWARD_EVAL_SPEND_STOP_USD`` set (test tooling: the judgement and ping
checks on a ``*_test`` database) that stop takes the cap's place.
``EDWARD_TURN_MAX_USD`` and ``EDWARD_AUTONOMOUS_TURN_MAX_USD`` bound one turn
(``toolset/policy.turn_cap_usd``). ``spend_watch`` warns the owner as the
credit falls and on a big day.

Edward's own work is marked (a purpose scope — ``mind:*``, ``pulse`` — or
``own_work_scope()``) and never counts as the owner's, whatever turn record
it runs under. ``check_spend('background')`` raises ``LLMRateLimitDeferred``;
``interactive`` / ``triage`` raise ``LLMSpendCapReached``, whose message is a
sentence Edward can say as it is.

**The day's total** is cached in memory (``CACHE_TTL_SECONDS``) and bumped
at once by every call this process records, so the check costs nothing per
call. A cold or stale cache reads the table, so the stop holds across a
restart and sees what other processes (an eval, a script) spent. An
unreadable table fails *open* with a WARNING — the owner must be answered.

**The credit left** is a fact (the pack's "Credit left", the warnings), never
a limit, and optional. It is counted from one of:

* a monthly grant, when ``EDWARD_CREDIT_GRANT_USD`` is set: it renews on
  ``EDWARD_CREDIT_GRANT_DAY`` (1) and expires unspent, plus
  ``EDWARD_CREDIT_EXTRA_USD`` bought on top;
* prepaid credits, when ``EDWARD_CREDITS_START_USD`` and
  ``EDWARD_CREDITS_START_DATE`` are both set;
* a real balance read off the Console (``edward credit AMOUNT``), which wins
  over both from the moment it was read.

With none of them the credit is ``untracked`` and everything else works the
same. No ordinary key can read the real balance and other API keys may draw
on it, so this is an estimate (``CREDITS_NOTE``).

How ``ChatClaude`` (``services/claude_chat_model.py``) uses it, before and
after **every** HTTP request — the first, each ``pause_turn`` continuation
and the one retry (``ChatClaude._admit`` / ``_record``)::

    await get_llm_rate_gate().acquire_spend(priority, purpose=...)   # the first request
    await llm_spend.check_spend(priority, purpose=...)               # the others
    ... the request ...
    llm_spend.record_claude_call(model, request_usage, purpose=..., priority=...,
                                 latency_ms=..., ttft_ms=..., ok=..., error=...,
                                 conversation_id=..., served_model=response_model)

The check sits outside the code that records the request, so a refused
call sends and records nothing. ``record_claude_call`` is synchronous,
fire-and-forget and never raises; it returns the call's cost in USD. Failed
requests are recorded too (``ok=False``, whatever usage arrived), each on
its own usage — never a turn's summed usage.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set, Tuple

from services import llm_pricing
from services.llm_rate_gate import LLMRateLimitDeferred
from services.owner import owner_name

logger = logging.getLogger(__name__)

# Fire-and-forget row writes; tests/conftest.py turns them off for unit
# tests (a write on a loop about to close).
WRITES_ENABLED = True

ANTHROPIC = "anthropic"

DEFAULT_DAILY_CAP_USD = 5.0
DEFAULT_BACKGROUND_SHARE = 0.6
DEFAULT_INTERACTIVE_RESERVE_USD = 3.0
DEFAULT_CREDIT_GRANT_DAY = 1
# The health report warns past this share of the cap.
WARN_FRACTION = 0.8
# Test tooling only: real-money evals on a ``*_test`` database stop here (a
# local day's total, dollars). Never set in production.
EVAL_STOP_ENV = "EDWARD_EVAL_SPEND_STOP_USD"

# The day's total is re-read from the table at most this often (it is
# bumped in memory by every call in between).
CACHE_TTL_SECONDS = 30.0
# The credit left is a sum over up to 400 days, far too expensive to run on
# every call, so it is cached. It is a fact, never a limit. Whoever reads the
# balance anyway (``credits_status``) remembers it.
BALANCE_CACHE_TTL_SECONDS = 600.0
# Near a limit the cache is not trusted for long: each process caches for
# 30 s, so one could admit calls against a total missing what another had
# just committed. Within this many dollars of the limit that decides a call, a
# reading older than NEAR_LIMIT_MAX_AGE_SECONDS is refreshed.
NEAR_LIMIT_USD = 0.50
NEAR_LIMIT_MAX_AGE_SECONDS = 2.0
# After a failed read, try the table again this soon.
RETRY_AFTER_FAILURE_SECONDS = 5.0
# A reload waits at most this long for this process's pending row writes,
# so a row is not counted both in the table and as pending.
SETTLE_TIMEOUT_SECONDS = 1.0
# Burn rate for ``days_left``: the trailing three days.
BURN_WINDOW_DAYS = 3
# The ``ledger_events`` kind a real balance is kept under.
CREDIT_READING = "credit_reading"
# ``llm_calls`` is kept this long (the other ledgers 30 days): the credits
# remaining are a sum since the purchase date.
RETENTION_DAYS = 400

CREDITS_NOTE = ("tracked locally from this ledger; other API keys on the account draw on the same credit, "
                "so console.anthropic.com is the authoritative balance")
CREDITS_UNTRACKED_NOTE = ("not tracked: `edward credit AMOUNT` or EDWARD_CREDITS_START_USD with "
                          "EDWARD_CREDITS_START_DATE starts a count; console.anthropic.com has the balance")
# What the ledger's figure is: Edward's own spend, never the account's
# balance — other keys draw on the same credit and this ledger cannot see them.
OWN_SPEND_LABEL = ("my own spend (this ledger only; other API keys on the account share the credit and "
                   "are not seen here)")

# Turns in which the owner is speaking — memory_service.OWNER_SPEAKS_SOURCES
# (pinned equal by tests): background work inside one runs on their limit.
OWNER_TURN_SOURCES = ("chat", "voice", "widget", "alexa", "ping_owner", "owner_ping")
# Whose turn's memory work runs past the background line: the owner's, and the
# household speaking to him (``hub_voice``: the hub's voice and /hub/ask).
PEOPLE_TURN_SOURCES = OWNER_TURN_SOURCES + ("hub_voice",)

_STR_LIMITS = {"provider": 20, "model": 60, "purpose": 60, "priority": 20, "turn_source": 40, "turn_id": 40,
               "conversation_id": 200}
MAX_ERROR_CHARS = 500


# ------------------------------------------------------------ config --

def _env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip().lstrip("$"))
    except (TypeError, ValueError):
        return default
    if value != value or value < minimum:   # NaN or below the floor
        return default
    return value


@dataclass(frozen=True)
class GrantSettings:
    """``grant`` 0: no monthly grant."""

    grant: float = 0.0
    day: int = DEFAULT_CREDIT_GRANT_DAY
    extra: float = 0.0


def grant_settings() -> GrantSettings:
    """The monthly grant from the environment, read per call; unset is none."""
    day = int(_env_float("EDWARD_CREDIT_GRANT_DAY", float(DEFAULT_CREDIT_GRANT_DAY), minimum=1.0))
    return GrantSettings(
        grant=_env_float("EDWARD_CREDIT_GRANT_USD", 0.0),
        day=min(31, max(1, day)),
        extra=_env_float("EDWARD_CREDIT_EXTRA_USD", 0.0),
    )


def prepaid_start() -> Optional[Tuple[float, date]]:
    """``EDWARD_CREDITS_START_USD`` and ``EDWARD_CREDITS_START_DATE``
    (YYYY-MM-DD), or None unless both are set and readable."""
    usd = _env_float("EDWARD_CREDITS_START_USD", -1.0)
    try:
        since = date.fromisoformat((os.getenv("EDWARD_CREDITS_START_DATE") or "").strip())
    except ValueError:
        return None
    return (usd, since) if usd >= 0 else None


def _grant_date(year: int, month: int, day: int) -> date:
    import calendar

    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def grant_period(today: date, grant_day: int) -> Tuple[date, date]:
    """(the last grant date on or before ``today``, the next one). A grant
    day past a month's end is that month's last day. Pure."""
    this = _grant_date(today.year, today.month, grant_day)
    if today >= this:
        y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        return this, _grant_date(y, m, grant_day)
    y, m = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return _grant_date(y, m, grant_day), this


def eval_stop_usd() -> Optional[float]:
    """An eval's own hard stop (``EDWARD_EVAL_SPEND_STOP_USD``), else None.
    Test tooling only; production never sets it. Read per call."""
    value = _env_float(EVAL_STOP_ENV, 0.0)
    return value if value > 0 else None


@dataclass(frozen=True)
class SpendLimits:
    """The day's limits, and where the credit stands.

    ``cap`` is None when there is no daily cap. ``balance`` is the credit left
    when the owner's local day began; None means not known or not tracked.
    ``credit_out``: the API has said the credit is out: nothing is left,
    whatever this ledger estimates, until a successful call."""

    cap: Optional[float] = DEFAULT_DAILY_CAP_USD
    share: float = DEFAULT_BACKGROUND_SHARE
    reserve: float = DEFAULT_INTERACTIVE_RESERVE_USD
    balance: Optional[float] = None
    #: The next grant, when there is a monthly one; days from today, today included.
    days_left: Optional[int] = None
    renews_on: Optional[date] = None
    grant: float = 0.0
    credit_out: bool = False

    @property
    def background_stop(self) -> Optional[float]:
        return None if self.cap is None else self.cap * self.share

    @property
    def hard_stop(self) -> Optional[float]:
        return None if self.cap is None else self.cap + self.reserve

    def credit_left(self, spent_today: float) -> Optional[float]:
        if self.credit_out:
            return 0.0
        return None if self.balance is None else self.balance - float(spent_today)

    @classmethod
    def from_env(cls) -> "SpendLimits":
        """The environment only; the balance and the period are attached by
        ``limits_now``. An empty or 0 cap is no cap; an unreadable one is the
        default."""
        raw = os.getenv("EDWARD_DAILY_SPEND_CAP_USD")
        cap = 0.0 if raw is not None and not raw.strip() else _env_float("EDWARD_DAILY_SPEND_CAP_USD", DEFAULT_DAILY_CAP_USD)
        g = grant_settings()
        return cls(cap=cap if cap > 0 else None,
                   share=min(1.0, _env_float("EDWARD_BACKGROUND_SPEND_SHARE", DEFAULT_BACKGROUND_SHARE)),
                   reserve=_env_float("EDWARD_INTERACTIVE_RESERVE_USD", DEFAULT_INTERACTIVE_RESERVE_USD),
                   grant=g.grant + g.extra if g.grant else 0.0)

    def with_balance(self, balance: Optional[float]) -> "SpendLimits":
        return replace(self, balance=balance)

    def with_period(self, today: date) -> "SpendLimits":
        g = grant_settings()
        if not g.grant:
            return replace(self, days_left=None, renews_on=None)
        renews = grant_period(today, g.day)[1]
        return replace(self, days_left=max(1, (renews - today).days), renews_on=renews)

    def to_dict(self) -> Dict[str, Any]:
        return {"cap_usd": self.cap, "background_share": self.share, "background_stop_usd": self.background_stop,
                "interactive_reserve_usd": self.reserve, "hard_stop_usd": self.hard_stop,
                "balance_usd": self.balance, "days_to_renewal": self.days_left,
                "renews_on": self.renews_on.isoformat() if self.renews_on else None,
                "grant_usd": self.grant, "credit_out": self.credit_out}


# ------------------------------------------------------------- pure --

class LLMSpendCapReached(Exception):
    """An interactive or triage call refused for money: the day's cap, an
    eval's own hard stop, or the credit is out (``CreditExhausted``).

    The message is a sentence in Edward's voice (the chat path shows it as
    it is). ``decision`` is the ``SpendDecision`` behind it. Deliberately
    not an ``LLMRateLimitDeferred``: nothing should quietly retry it."""

    def __init__(self, message: str, decision: Optional["SpendDecision"] = None):
        super().__init__(message)
        self.decision = decision


def _usd(value: float) -> str:
    return f"${value:,.2f}"


class CreditExhausted(LLMSpendCapReached):
    """The API said the credit balance is too low: a fact, not
    a retry. A ``LLMSpendCapReached`` so every handler of the day's cap (the
    chat's error line, the ping runner's templates) treats it the same."""


@dataclass(frozen=True)
class SpendDecision:
    """``code``: ``ok`` | ``background_share`` | ``cap`` (Edward's own turns)
    | ``hard_stop`` (past cap + reserve) | ``credit_out`` | ``eval_stop``
    (test tooling)."""

    allowed: bool
    code: str
    reason: str
    spent: float
    limit: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {"allowed": self.allowed, "code": self.code, "reason": self.reason, "spent": self.spent,
                "limit": self.limit}


def spend_decision(priority: Optional[str], spent: float, limits: SpendLimits, *, autonomous: bool = False,
                   owners_turn: bool = False, eval_stop: Optional[float] = None) -> SpendDecision:
    """May a call at ``priority`` run with ``spent`` dollars spent today?
    ``owners_turn``: background work done for a person's own turn (the memory
    extraction of what they said), which runs on that turn's limit. Pure."""
    if limits.credit_out:
        renews = f"; it renews {limits.renews_on.strftime('%b %-d')}" if limits.renews_on else ""
        return SpendDecision(False, "credit_out", (
            "Anthropic says the Claude credit is out; other API keys may share it and my ledger can't see "
            f"them, so nothing is left until a call succeeds{renews}"), spent, 0.0)
    if eval_stop is not None:
        if spent < eval_stop:
            return SpendDecision(True, "ok", f"{_usd(spent)} of this eval's {_usd(eval_stop)} today", spent, eval_stop)
        return SpendDecision(False, "eval_stop", (
            f"this eval has spent {_usd(spent)} today, its own hard stop is {_usd(eval_stop)} "
            f"({EVAL_STOP_ENV}, test tooling)"), spent, eval_stop)
    if limits.cap is None:
        left = limits.credit_left(spent)
        tail = f"; about {_usd(left)} of credit left by my ledger" if left is not None else ""
        return SpendDecision(True, "ok", f"{_usd(spent)} spent on Claude today{tail}", spent)
    background = (priority or "interactive").strip().lower() == "background"
    cap, stop, kept = limits.cap, limits.hard_stop, _usd(limits.reserve)
    if background and not owners_turn:
        stop = limits.background_stop
        if spent >= stop:
            return SpendDecision(False, "background_share", (
                f"my background work stops at {_usd(stop)} a day ({limits.share:.0%} of the {_usd(cap)} cap) and I've "
                f"spent {_usd(spent)} on Claude today; it starts again after midnight (what you tell me is still "
                f"remembered until {_usd(limits.hard_stop)})"), spent, stop)
        return SpendDecision(True, "ok", f"{_usd(spent)} of {_usd(stop)} for background work today", spent, stop)
    if autonomous:
        if spent >= cap:
            return SpendDecision(False, "cap", (
                f"I've spent {_usd(spent)} on Claude today, which reaches my {_usd(cap)} daily cap, so my own work "
                f"(wakes, the screens) waits until midnight; {owner_name()}'s messages still have a {kept} reserve"),
                spent, cap)
        return SpendDecision(True, "ok", f"{_usd(spent)} of the {_usd(cap)} cap today", spent, cap)
    if spent >= stop:
        so = "remembering what you said waits until midnight" if background else (
            "I can't answer until midnight. Raising EDWARD_DAILY_SPEND_CAP_USD lets me back in sooner")
        return SpendDecision(False, "hard_stop", (
            f"I've spent {_usd(spent)} on Claude today — past my {_usd(cap)} daily cap and the {kept} I keep for "
            f"you — so {so}."), spent, stop)
    return SpendDecision(True, "ok", f"{_usd(spent)} of {_usd(stop)} (cap plus your reserve) today", spent, stop)


def is_autonomous(purpose: Optional[str], turn_source: Optional[str] = None) -> bool:
    """Edward's own turn (a wake, the pulse) rather than the owner's. Pure."""
    p = str(purpose or "")
    return p.startswith("mind:") or p == "pulse" or turn_source in ("mind", "pulse")


# Edward's own work that no purpose label names: an ordinary scheduled
# event the owner did not make (``scheduler_service._execute_event``). Tasks
# created inside — the turn's extraction, a worker it spawns — inherit it.
_own_work: contextvars.ContextVar[bool] = contextvars.ContextVar("edward_own_work", default=False)


@contextmanager
def own_work_scope() -> Iterator[None]:
    """Every Claude call made inside (and in tasks created inside) is
    Edward's own: it stops at the cap, never in the owner's reserve, and waits
    while the credit is out."""
    token = _own_work.set(True)
    try:
        yield
    finally:
        _own_work.reset(token)


def in_own_work() -> bool:
    return bool(_own_work.get())


# The inverse: the owner's own turn that no turn source names. Spend only;
# policy, trust and provenance still read the turn's own source.
_owners_turn: contextvars.ContextVar[bool] = contextvars.ContextVar("edward_owners_turn", default=False)


@contextmanager
def owners_turn_scope() -> Iterator[None]:
    """Every Claude call made inside (and in tasks created inside) is the owner's
    turn: it has their reserve, and still tries while the credit is out."""
    token = _owners_turn.set(True)
    try:
        yield
    finally:
        _owners_turn.reset(token)


def in_owners_turn() -> bool:
    return bool(_owners_turn.get())


def local_day_bounds(now_utc: datetime, tz: Any) -> Tuple[date, datetime, datetime]:
    """(The owner's local date, its start and end as naive UTC — the column's
    convention). ``now_utc`` naive is read as UTC. Pure."""
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    day = now_utc.astimezone(tz).date()
    return day, _local_midnight_utc(day, tz), _local_midnight_utc(day + timedelta(days=1), tz)


def _local_midnight_utc(day: date, tz: Any) -> datetime:
    return datetime.combine(day, dtime.min, tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)


def _bounded(value: Any, limit: int) -> Optional[str]:
    if value is None or value == "":
        return None
    return str(value)[:limit]


def _int_or_none(value: Any) -> Optional[int]:
    try:
        return None if value is None else int(round(float(value)))
    except (TypeError, ValueError):
        return None


def utc_now() -> datetime:
    """Now as naive UTC (the column's convention), from the module clock."""
    return _now_utc().astimezone(timezone.utc).replace(tzinfo=None)


def call_row(*, model: Any, usage: Any, purpose: Any = None, priority: Any = None, latency_ms: Any = None,
             ttft_ms: Any = None, ok: Any = True, error: Any = None, conversation_id: Any = None,
             turn_source: Any = None, turn_id: Any = None, provider: str = ANTHROPIC,
             served_model: Any = None, created_at: Optional[datetime] = None) -> Dict[str, Any]:
    """The ``llm_calls`` row for one call: priced, bounded. Pure."""
    priced = llm_pricing.price(model, usage, served_model=served_model)
    error_text = None if error is None or error == "" else " ".join(str(error).split())[:MAX_ERROR_CHARS]
    return {
        "created_at": created_at if isinstance(created_at, datetime) else utc_now(),
        "provider": _bounded(provider, _STR_LIMITS["provider"]) or ANTHROPIC,
        "model": _bounded(served_model or model, _STR_LIMITS["model"]),
        "purpose": _bounded(purpose, _STR_LIMITS["purpose"]),
        "priority": _bounded(priority, _STR_LIMITS["priority"]),
        "input_tokens": priced.input_tokens,
        "cache_read_tokens": priced.cache_read_tokens,
        "cache_write_tokens": priced.cache_write_tokens,
        "output_tokens": priced.output_tokens,
        "thinking_tokens": priced.thinking_tokens,
        "web_searches": priced.web_searches,
        "cost_usd": round(float(priced.total), 8),
        "latency_ms": _int_or_none(latency_ms),
        "ttft_ms": _int_or_none(ttft_ms),
        "ok": bool(ok) if ok is not None else True,
        "error": error_text,
        "conversation_id": _bounded(conversation_id, _STR_LIMITS["conversation_id"]),
        "turn_source": _bounded(turn_source, _STR_LIMITS["turn_source"]),
        "turn_id": _bounded(turn_id, _STR_LIMITS["turn_id"]),
    }


def credit_view(*, spent: float, spent_before_today: float, today: date, burn_spent: float, burn_span_days: float,
                start_usd: float, since: date, source: str, grant: float = 0.0, extra: float = 0.0,
                renews_on: Optional[date] = None, reading: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What is left of ``start_usd`` counted from ``since``, and how long it
    lasts at the recent burn. ``source``: ``grant`` | ``prepaid`` |
    ``console`` (a real balance, ``record_credit_reading``). ``renews_on``
    only with a monthly grant. Pure."""
    remaining = start_usd - spent
    burn = (burn_spent / burn_span_days) if burn_span_days > 0 else 0.0
    days_left: Optional[float] = 0.0 if remaining <= 0 else remaining / burn if burn > 0 else None
    return {
        "source": source,
        "grant_usd": grant,
        "extra_usd": extra,
        "start_usd": start_usd,
        "period_start": since.isoformat(),
        "renews_on": renews_on.isoformat() if renews_on else None,
        "days_to_renewal": max(1, (renews_on - today).days) if renews_on else None,
        "spent_usd": spent,
        "own_spend_usd": spent,
        "label": OWN_SPEND_LABEL,
        "remaining_usd": remaining,
        "left_at_day_start_usd": start_usd - spent_before_today,
        "burn_per_day_usd": burn,
        "burn_window_days": BURN_WINDOW_DAYS,
        "days_left": days_left,
        "reading": reading,
        "note": CREDITS_NOTE,
    }


def untracked_credit() -> Dict[str, Any]:
    """Nobody has said what there is to count from."""
    return {"source": "untracked", "remaining_usd": None, "days_left": None, "renews_on": None,
            "note": CREDITS_UNTRACKED_NOTE}


def _episode_span(ep: Dict[str, Any]) -> str:
    def day(value: Any) -> str:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%b %-d")

    start = day(ep["start"])
    return f"{start} – {day(ep['end'])}" if ep.get("end") else f"since {start}, still on"


def when_out(first_person: bool = False) -> str:
    """What running out means, with a backup model and without."""
    if failover_mode() == "off":
        return ("When it runs out I can't answer until it's back." if first_person else
                f"When it runs out you can't answer anyone, {owner_name()} included, until it is back.")
    if first_person:
        return f"When it runs out {_backup_name()} answers you and everyone else; most of my own work waits."
    return (f"When it runs out your backup, {_backup_name()}, still answers {owner_name()} and everyone else; what waits is "
            "your own work on Claude.")


def _pace(view: Dict[str, Any]) -> Tuple[str, bool]:
    """(where the recent burn leads, does it run out before the renewal?). A
    fact, never a cap. ("", False) when nothing was spent lately or nothing
    is tracked. Pure."""
    burn, left = float(view.get("burn_per_day_usd") or 0.0), float(view.get("remaining_usd") or 0.0)
    if burn <= 0 or left <= 0:
        return "", False
    window = int(view.get("burn_window_days") or BURN_WINDOW_DAYS)
    line = f"Pace: about {_usd(burn)} a day over the last {window} days"
    lasts, days = left / burn, int(view.get("days_to_renewal") or 0)
    if not days or not view.get("renews_on"):
        n = max(1, int(lasts))
        return f"{line}; at that the credit lasts about {n} more day{'s' if n != 1 else ''}.", False
    if lasts >= days:
        return f"{line}; at that the credit lasts to the renewal.", False
    renews = date.fromisoformat(str(view["renews_on"]))
    out = renews - timedelta(days=days) + timedelta(days=int(lasts))
    return (f"{line}; at that the credit runs out about {out:%b} {out.day}, before it renews on {renews:%b} "
            f"{renews.day}. {when_out()} About {_usd(left / days)} a day would last until then."), True


def pace_line(view: Dict[str, Any]) -> str:
    """The pace alone, for a wake that carries no budget line: only when the
    credit runs out before it renews. Pure."""
    try:
        if view.get("credit_out"):
            return ""
        line, short = _pace(view)
        return line if short else ""
    except (KeyError, TypeError, ValueError):
        return ""


def _counted_from(view: Dict[str, Any]) -> str:
    reading = view.get("reading")
    if not reading:
        return ("by this ledger (an estimate, not the account's balance; `edward credit AMOUNT` starts the count "
                "from what the Console really shows).")
    day = _utc_to_local_day(reading["at"])
    return f"by this ledger, counted from the {_usd(float(reading['usd']))} the Console showed on {day:%b} {day.day}."


def _utc_to_local_day(iso_z: str) -> date:
    return datetime.fromisoformat(iso_z.replace("Z", "+00:00")).astimezone(_user_tz()).date()


def budget_line(view: Dict[str, Any], *, spent_today: Optional[float] = None) -> str:
    """The pack's budget facts in one line: today against the daily cap, and
    the credit left when it is tracked. The ledger's figure is his own spend,
    never the account's balance. Pure but for the cap's setting."""
    try:
        line = "Budget, my own spend:"
        cap = SpendLimits.from_env().cap
        if spent_today is not None:
            line += f" {_usd(float(spent_today))} today"
            line += f" of the {_usd(cap)} a day my own work may use." if cap is not None else "."
        elif cap is not None:
            line += f" at most {_usd(cap)} a day."
        grant, extra = float(view.get("grant_usd") or 0.0), float(view.get("extra_usd") or 0.0)
        if view.get("source") == "grant" and grant:
            renews = date.fromisoformat(str(view["renews_on"])).strftime("%b %-d")
            month = f"${grant:,.0f}" + (f" (+{_usd(extra)} bought)" if extra else "")
            line += f" {_usd(float(view.get('spent_usd') or 0.0))} of this month's {month} grant, which renews {renews}."
        if view.get("credit_out"):
            line += (" Anthropic says the credit is out right now, so nothing is left whatever this ledger "
                     f"estimates; {owner_name()}'s turns still try and one call an hour checks whether it is back.")
        elif view.get("remaining_usd") is not None:
            line += f" Credit left: {_usd(float(view['remaining_usd']))} " + _counted_from(view)
            pace, _short = _pace(view)
            line += f" {pace}" if pace else ""
        last = view.get("last_credit_out")
        if last and last.get("start"):
            line += f" Last time the credit ran out: {_episode_span(last)}."
        return line if line != "Budget, my own spend:" else ""
    except (KeyError, TypeError, ValueError):
        return ""


GROUP_FIELDS = ("calls", "errors", "cost_usd", "input_tokens", "cache_read_tokens", "cache_write_tokens",
                "output_tokens", "thinking_tokens", "web_searches")


def group_spend(rows: Iterable[Dict[str, Any]], key: str) -> Dict[str, Dict[str, Any]]:
    """Per ``key`` (purpose, model): the summed fields of grouped rows,
    dearest first. ``rows`` carry ``GROUP_FIELDS``. Pure."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        name = str(r.get(key) or "unknown")
        g = out.setdefault(name, {f: 0 for f in GROUP_FIELDS})
        for f in GROUP_FIELDS:
            g[f] += float(r.get(f) or 0) if f == "cost_usd" else int(r.get(f) or 0)
    for g in out.values():
        g["cost_usd"] = round(g["cost_usd"], 6)
    return dict(sorted(out.items(), key=lambda kv: (-kv[1]["cost_usd"], -kv[1]["calls"], kv[0])))


def compose_claude_block(*, spent: float, limits: SpendLimits, day: date, tz_name: str, groups: List[Dict[str, Any]],
                         credits: Optional[Dict[str, Any]],
                         by_day: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The ``claude`` block of ``/api/health/spend`` and
    ``/api/settings/fuel``. Pure."""
    left = limits.credit_left(spent)
    cap, background = limits.cap, spend_decision("background", spent, limits)
    own_allowed = spend_decision("interactive", spent, limits, autonomous=True).allowed
    interactive_allowed = spend_decision("interactive", spent, limits).allowed
    state = ("credit_out" if limits.credit_out else "stopped" if not interactive_allowed
             else "own_work_paused" if not own_allowed else "background_paused" if not background.allowed else "ok")
    out: Dict[str, Any] = {
        "provider": ANTHROPIC,
        "active": True,
        "day": day.isoformat(),
        "timezone": tz_name,
        "spent_today_usd": round(spent, 4),
        **limits.to_dict(),
        "remaining_today_usd": round(max(0.0, cap - spent), 4) if cap is not None else None,
        "percent_of_cap": round(spent / cap * 100.0, 1) if cap else None,
        "credit_left_usd": None if left is None else round(left, 4),
        "state": state,
        "background_allowed": background.allowed,
        "background_reason": background.reason,
        "own_work_allowed": own_allowed,
        "interactive_allowed": interactive_allowed,
        "calls_today": sum(int(g.get("calls") or 0) for g in groups),
        "errors_today": sum(int(g.get("errors") or 0) for g in groups),
        "by_purpose": group_spend(groups, "purpose"),
        "by_model": group_spend(groups, "model"),
        "credits": credits,
    }
    if by_day is not None:
        out["by_day"] = by_day
    return out


def headline(block: Dict[str, Any]) -> Dict[str, Any]:
    """``spend.claude`` for the health report: the numbers a health check
    reads first, and a warning when the credit is out or past
    ``WARN_FRACTION`` of the cap. Pure."""
    credits = block.get("credits") or {}
    spent, cap = float(block.get("spent_today_usd") or 0.0), float(block.get("cap_usd") or 0.0)
    warning = None
    if block.get("credit_out") or credits.get("credit_out"):
        warning = "Anthropic says the Claude credit is out: nothing runs until it is back."
    elif cap > 0 and spent > WARN_FRACTION * cap:
        warning = (f"Claude spend today is {_usd(spent)} — {spent / cap:.0%} of the {_usd(cap)} daily cap "
                   f"(background stops at {_usd(float(block.get('background_stop_usd') or 0.0))}).")
    keys = ("provider", "active", "day", "timezone", "spent_today_usd", "cap_usd", "background_share",
            "background_stop_usd", "interactive_reserve_usd", "hard_stop_usd", "remaining_today_usd",
            "percent_of_cap", "credit_left_usd", "state", "background_allowed", "calls_today", "errors_today")
    out = {k: block.get(k) for k in keys}
    out.update({
        "credits_remaining_usd": credits.get("remaining_usd"),
        "credits_renews_on": credits.get("renews_on"),
        "credits_days_left": credits.get("days_left"),
        "credits_note": credits.get("note"),
        "top_purposes": [{"purpose": k, "cost_usd": v["cost_usd"], "calls": v["calls"]}
                         for k, v in list((block.get("by_purpose") or {}).items())[:5]],
        "warning": warning,
    })
    return out


# ----------------------------------------------------------- context --

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _clock() -> float:
    return time.monotonic()


def _user_tz():
    from services import timezone_utils

    return timezone_utils.get_user_tz()


def _user_tz_name() -> str:
    from services import timezone_utils

    try:
        return timezone_utils.current_tz_name()
    except Exception:  # noqa: BLE001
        return str(_user_tz())


def _tool_conversation_id() -> Optional[str]:
    import sys

    mod = sys.modules.get("services.graph.tools")
    getter = getattr(mod, "get_current_conversation_id", None) if mod is not None else None
    try:
        cid = getter() if getter is not None else None
    except Exception:  # noqa: BLE001
        cid = None
    return str(cid) if cid else None


def call_context(purpose: Optional[str] = None, conversation_id: Optional[str] = None) -> Dict[str, Optional[str]]:
    """The labels a call carries: a job's ``purpose_scope`` wins over the model's own label, else the
    stack walk names the caller; the turn (``turn_ledger.current_turn``)
    gives its source, id and conversation. Never raises."""
    ctx: Dict[str, Optional[str]] = {"purpose": None, "turn_source": None, "turn_id": None,
                                     "conversation_id": conversation_id or None}
    try:
        from services.call_purpose import current_purpose

        ctx["purpose"] = current_purpose() or purpose or None
    except Exception:  # noqa: BLE001
        ctx["purpose"] = purpose or None
    try:
        from services.turn_ledger import current_turn

        rec = current_turn()
    except Exception:  # noqa: BLE001
        rec = None
    if rec is not None:
        ctx["turn_source"] = getattr(rec, "source", None)
        ctx["turn_id"] = getattr(rec, "id", None)
        ctx["conversation_id"] = ctx["conversation_id"] or getattr(rec, "conversation_id", None)
    if not ctx["conversation_id"]:
        ctx["conversation_id"] = _tool_conversation_id()
    if not ctx["purpose"]:
        try:
            from services.event_ledger import caller_label

            ctx["purpose"] = caller_label()
        except Exception:  # noqa: BLE001
            pass
    return ctx


# ------------------------------------------------- the day's total --

@dataclass
class _DayCache:
    day: Optional[date] = None
    base: float = 0.0            # today's spend as of the last read (table + writes pending then)
    mark: float = 0.0            # ``_recorded`` when ``base`` was taken
    loaded_at: Optional[float] = None


_cache = _DayCache()
_recorded = 0.0                  # every dollar this process recorded (monotone)
_inflight = 0.0                  # recorded, row not yet committed
# Dollars recorded whose row never reached the table (writes off, no event
# loop, a failed insert), by the owner's local day: a re-read of the table adds
# them back, so a lost write never lowers the day's total.
_unwritten: Dict[date, float] = {}
_pending: Set["asyncio.Task"] = set()
_last_read_warning: Optional[float] = None
_last_cap_log: Dict[str, float] = {}


def reset_cache() -> None:
    """Forget the day's total and everything this process recorded — what
    a restart does. For tests."""
    global _cache, _recorded, _inflight, _last_read_warning
    reset_balance_cache()
    _cache = _DayCache()
    _recorded = 0.0
    _inflight = 0.0
    _unwritten.clear()
    _pending.clear()
    _last_read_warning = None
    _last_cap_log.clear()


def _note_recorded(cost: float) -> None:
    global _recorded
    _recorded += max(0.0, float(cost or 0.0))


def _note_unwritten(created_at: Optional[datetime], cost: float) -> None:
    """Keep a cost whose row did not land, against its local day."""
    try:
        when = created_at if isinstance(created_at, datetime) else utc_now()
        day, _s, _e = local_day_bounds(when, _user_tz())
    except Exception:  # noqa: BLE001
        return
    _unwritten[day] = _unwritten.get(day, 0.0) + max(0.0, float(cost or 0.0))
    for old in [d for d in _unwritten if d < day - timedelta(days=1)]:
        _unwritten.pop(old, None)


def _total() -> float:
    return _cache.base + (_recorded - _cache.mark)


def _cache_age() -> float:
    """Seconds since the day's total was last read from the table (infinite
    when never)."""
    if _cache.loaded_at is None:
        return float("inf")
    return max(0.0, _clock() - _cache.loaded_at)


def spent_today_cached(now: Optional[datetime] = None) -> Optional[float]:
    """Today's spend from memory (no I/O), or None when the cache holds no
    reading for today — the in-memory decisions use it."""
    try:
        day, _s, _e = local_day_bounds(now or _now_utc(), _user_tz())
    except Exception:  # noqa: BLE001
        return None
    if _cache.day != day or _cache.loaded_at is None:
        return None
    return _total()


async def _settle_pending() -> None:
    """Let this process's in-flight row writes land (bounded) before the
    table is read, so a row is not counted there and as pending too."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    mine = [t for t in list(_pending) if not t.done() and t.get_loop() is loop]
    if mine:
        try:
            await asyncio.wait(mine, timeout=SETTLE_TIMEOUT_SECONDS)
        except Exception:  # noqa: BLE001
            pass


async def spent_today(now: Optional[datetime] = None, *, fresh: bool = False) -> float:
    """Dollars spent on the owner's local day so far: the cached total while it
    is fresh, else the table re-read (plus this process's pending writes).
    Never raises; an unreadable table fails open (logged)."""
    global _last_read_warning
    now = now or _now_utc()
    day, start, end = local_day_bounds(now, _user_tz())
    c = _cache
    if (not fresh and c.day == day and c.loaded_at is not None
            and _clock() - c.loaded_at < CACHE_TTL_SECONDS):
        return _total()
    await _settle_pending()
    pending, mark, lost = _inflight, _recorded, _unwritten.get(day, 0.0)
    try:
        in_table = await _db_spent_between(start, end)
    except Exception as exc:  # noqa: BLE001
        mono = _clock()
        if _last_read_warning is None or mono - _last_read_warning >= 300:
            _last_read_warning = mono
            logger.warning("CLAUDE_SPEND could not read today's spend (%s: %s); the cap is not enforced "
                           "until it can", type(exc).__name__, exc)
        if c.day == day and c.loaded_at is not None:
            c.loaded_at = _clock() - CACHE_TTL_SECONDS + RETRY_AFTER_FAILURE_SECONDS
            return _total()
        c.day, c.base, c.mark = day, pending + lost, mark
        c.loaded_at = _clock() - CACHE_TTL_SECONDS + RETRY_AFTER_FAILURE_SECONDS
        return _total()
    c.day, c.base, c.mark, c.loaded_at = day, float(in_table) + pending + lost, mark, _clock()
    return _total()


# ------------------------------------------------------------ check --

def _record_deferral(reason: str, purpose: Optional[str]) -> None:
    """A ``rate_gate`` / ``deferred`` row: which background job was turned away, and why."""
    try:
        from services import event_ledger

        source = purpose or event_ledger.caller_label()
        event_ledger.record_event(kind="rate_gate", source=source, outcome="deferred", reason=f"claude spend: {reason}")
    except Exception:  # noqa: BLE001
        pass


def _log_cap(decision: SpendDecision, purpose: Optional[str]) -> None:
    """One WARNING per code a minute — every refused call is not news."""
    mono = _clock()
    last = _last_cap_log.get(decision.code)
    if last is not None and mono - last < 60:
        return
    _last_cap_log[decision.code] = mono
    logger.warning("CLAUDE_SPEND_CAP code=%s spent=%.2f limit=%s purpose=%s — %s", decision.code, decision.spent,
                   "-" if decision.limit is None else f"{decision.limit:.2f}", purpose or "-", decision.reason)


# The credit left, remembered so a fact line can read it without a sum.
# ``None`` always means "not known".
_balance: Optional[float] = None
_balance_at: Optional[float] = None
_balance_day: Optional[date] = None


def reset_balance_cache() -> None:
    global _balance, _balance_at, _balance_day, _episodes_cache, _episodes_at
    _balance, _balance_at, _balance_day = None, None, None
    _episodes_cache, _episodes_at = None, None


def _today_local() -> Optional[date]:
    try:
        return local_day_bounds(_now_utc(), _user_tz())[0]
    except Exception:  # noqa: BLE001
        return None


def remember_balance(remaining: Any, day: Optional[date] = None) -> None:
    """Keep the credit left when the owner's local ``day`` began (it does not
    move during the day). Called by whoever read it anyway; rubbish (``None``,
    NaN, infinity) is not remembered."""
    global _balance, _balance_at, _balance_day
    try:
        value = float(remaining)
    except (TypeError, ValueError):
        return
    if value != value or value in (float("inf"), float("-inf")):
        return
    _balance, _balance_at, _balance_day = value, _clock(), day or _today_local()


def balance_cached() -> Optional[float]:
    """The credit left when today began, if read today and recently enough."""
    if _balance is None or _balance_at is None:
        return None
    if _clock() - _balance_at > BALANCE_CACHE_TTL_SECONDS:
        return None
    if _balance_day is not None and _balance_day != _today_local():
        return None
    return _balance


# ---- out of credit -------------------------------------------
# The API's 400 "credit balance is too low" starts an episode: own work and
# background are skipped without sending, the owner's turns still try (once: the
# error is not retryable), one own-work call an hour goes through as a probe,
# the grant's renewal or any successful call ends it, and the owner hears once.
CREDIT_PROBE_SECONDS = 3600.0
CREDIT_ERROR_MARK = "credit balance is too low"
_credit_out_at: Optional[float] = None
_credit_renews: Optional[date] = None
_credit_probe_at: Optional[float] = None
_credit_told: bool = False
_credit_out_wall: Optional[datetime] = None    # when the episode began, aware UTC (for the owner's push)
# Whether a successful call should look for an episode the owner was told about
# and not yet told is over. True at process start, so a restart in
# the middle of an episode still ends with "back on Claude".
_back_pending: bool = True


def reset_credit_state(*, process: bool = False) -> None:
    """End the in-memory episode (the grant renewed, or a call succeeded).
    ``process=True`` also forgets what this process knows about telling the owner
    — a fresh backend (tests use it to stand in for a restart)."""
    global _credit_out_at, _credit_renews, _credit_probe_at, _credit_told, _credit_out_wall, _back_pending
    _credit_out_at, _credit_renews, _credit_probe_at, _credit_told = None, None, None, False
    _credit_out_wall = None
    if process:
        _back_pending = True


def credit_out() -> bool:
    """Is an out-of-credit episode on? The grant's renewal ends it."""
    if _credit_out_at is None:
        return False
    today = _today_local()
    if _credit_renews is not None and today is not None and today >= _credit_renews:
        reset_credit_state()
        return False
    return True


def clear_credit_out() -> None:
    if _credit_out_at is not None:
        logger.warning("CLAUDE_CREDIT a call succeeded: the out-of-credit episode is over")
    reset_credit_state()


def _renews_sentence() -> str:
    """" The grant renews Mar 1." with a monthly grant, else nothing."""
    today, g = _today_local(), grant_settings()
    return f" The grant renews {grant_period(today, g.day)[1].strftime('%b %-d')}." if today is not None and g.grant else ""


def credit_exhausted_sentence() -> str:
    """What Edward says when the API is out of credit. Never quotes a
    balance: other keys may share it and this ledger cannot see them, so any
    "left" it computed would be a guess the API just contradicted."""
    return ("Anthropic says the Claude credit is used up, so I can't think right now." + _renews_sentence()
            + " Adding credit at console.anthropic.com gets me back.")


def credit_exhausted_error() -> "CreditExhausted":
    text = credit_exhausted_sentence()
    return CreditExhausted(text, SpendDecision(False, "credit_exhausted", text, spent_today_cached() or 0.0))


# ---- telling the owner -------------------------------------------------
# The first credit error of an episode pushes once, quiet hours or not (the
# ``credit`` origin), and the first successful call after it pushes "back on
# Claude". The episode's key lives in the reach ledger, so a restart
# mid-episode neither pushes again nor forgets to say it is over.
FAILOVER_ENV = "EDWARD_LLM_FAILOVER"
CREDIT_OUT_TITLE = "I'm out of Claude credit"
CREDIT_BACK_TITLE = "I'm back on Claude"
CREDIT_REACH_ORIGIN = "credit"
_OUT_PREFIX = "credit out "      # the reach ledger's normalized key (reach_service.normalize_key)
_BACK_PREFIX = "credit back "
TOLD_LOOKBACK_DAYS = 62          # an episode older than two grant periods is history


def failover_mode() -> str:
    """``EDWARD_LLM_FAILOVER``: ``on`` (default: people's turns run on the
    backup model, ``claude_routing.backup_model``, while the credit is out),
    ``off``, or ``force`` (they run on it now, credit or not — for the ping
    eval; never leave it on). Always ``off`` without an ``OPENROUTER_API_KEY``.
    Read per call."""
    from services.open_models import api_key

    if not api_key():
        return "off"
    raw = (os.getenv(FAILOVER_ENV) or "").strip().lower()
    if raw in ("off", "0", "false", "no", "none"):
        return "off"
    return "force" if raw == "force" else "on"


def _backup_name() -> str:
    """The backup model as the owner would say it: "DeepSeek"."""
    from services.claude_routing import backup_model

    vendor = backup_model().split("/", 1)[0]
    return {"deepseek": "DeepSeek"}.get(vendor, vendor)


def _owner_clock(when: datetime) -> str:
    """"2:00 am Dec 3" on the owner's clock (the one clock format)."""
    try:
        from services.timezone_utils import utc_to_local

        local = utc_to_local(when)
    except Exception:  # noqa: BLE001 — the push must still go
        local = when
    return local.strftime("%-I:%M %p").lower() + local.strftime(" %b %-d")


def credit_out_push_text(started: datetime) -> str:
    """The body of the one credit-out push: its first two sentences (what
    the lock screen shows, ``reach_service.push_head``) say when it started
    and what still works. Never a balance. Pure but for the date and the
    clock."""
    if failover_mode() != "off":
        works = f"Your chats, voice and pings still get answers from my backup model, {_backup_name()}; my own work waits."
    else:
        works = "Nothing gets an answer until it's back, yours too."
    return (f"Claude credit ran out at {_owner_clock(started)}. {works}{_renews_sentence()} Adding credit at "
            "console.anthropic.com gets me back (my ledger can't see what other API keys spend).")


async def credit_out_push_facts(started: datetime) -> str:
    """Today's spend and its top spenders, appended to the credit-out push. Best effort: an
    unreadable ledger adds nothing."""
    try:
        from services import spend_watch

        spent = await spent_today()
        top = await spend_watch.top_spenders()
        return " " + spend_watch.facts_sentence(spent_today=spent, top=top)
    except Exception as exc:  # noqa: BLE001 — the push goes without the facts
        logger.warning("credit-out push: today's spend unreadable: %s", exc)
        return ""


def credit_back_push_text(since: Optional[str]) -> str:
    return ("A Claude call just went through, so the credit is back and I'm on Claude again"
            + (f" (out since {since})" if since else "") + ".")


def _episode_key(started: datetime) -> str:
    stamp = started.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    return f"credit-out:{stamp}"


async def _open_told_episode() -> Optional[str]:
    """The reach key of the newest credit-out the owner was told about whose
    "back" has not been told, else ``None``. Raises when the ledger can't
    be read (the caller decides)."""
    from sqlalchemy import select

    from services.database import LedgerEventModel, async_session

    since = _now_utc().astimezone(timezone.utc).replace(tzinfo=None) - timedelta(days=TOLD_LOOKBACK_DAYS)
    delivered = ("push", "note", "downgraded")
    async with async_session() as session:
        key = (await session.execute(
            select(LedgerEventModel.ref_id).where(
                LedgerEventModel.kind == "reach", LedgerEventModel.ref_id.like(_OUT_PREFIX + "%"),
                LedgerEventModel.outcome.in_(delivered), LedgerEventModel.created_at >= since)
            .order_by(LedgerEventModel.created_at.desc()).limit(1))).scalar_one_or_none()
        if not key:
            return None
        back = (await session.execute(
            select(LedgerEventModel.id).where(
                LedgerEventModel.kind == "reach", LedgerEventModel.ref_id == _BACK_PREFIX + key[len(_OUT_PREFIX):],
                LedgerEventModel.outcome.in_(delivered)).limit(1))).scalar_one_or_none()
    return None if back is not None else key


async def _tell_credit_out(started: datetime) -> None:
    """One push per episode. An episode the owner already heard about (this one,
    from before a restart) is not told twice; an unreadable ledger tells
    them anyway — a duplicate beats silence."""
    try:
        from services import reach_service

        try:
            if await _open_told_episode():
                logger.info(f"CLAUDE_CREDIT {owner_name()} already knows the credit is out (an open episode); no second push")
                return
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"credit-out: the reach ledger is unreadable (%s); telling {owner_name()} anyway", exc)
        await reach_service.tell_owner(credit_out_push_text(started) + await credit_out_push_facts(started),
                                     title=CREDIT_OUT_TITLE, urgent=True,
                                     origin=CREDIT_REACH_ORIGIN, dedupe_key=_episode_key(started))
    except Exception as exc:  # noqa: BLE001 — telling them must never break a call
        logger.warning(f"could not tell {owner_name()} the credit is out: %s", exc)


async def _tell_credit_back() -> None:
    try:
        from services import reach_service

        key = await _open_told_episode()
        if not key:
            return
        suffix = key[len(_OUT_PREFIX):]
        since = None
        try:
            parts = suffix.split()           # "2026 12 03t08 00z"
            started = datetime(int(parts[0]), int(parts[1]), int(parts[2][:2]), int(parts[2][3:]),
                               int(parts[3][:2]), tzinfo=timezone.utc)
            since = _owner_clock(started)
        except Exception:  # noqa: BLE001 — the time is a nicety
            since = None
        await reach_service.tell_owner(credit_back_push_text(since), title=CREDIT_BACK_TITLE, urgent=True,
                                     origin=CREDIT_REACH_ORIGIN, dedupe_key=_BACK_PREFIX + suffix)
        logger.warning(f"CLAUDE_CREDIT told {owner_name()} the credit is back")
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"could not tell {owner_name()} the credit is back: %s", exc)


def _spawn(coro) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return
    task = loop.create_task(coro)
    _pending.add(task)
    task.add_done_callback(_pending.discard)


def note_credit_exhausted() -> None:
    """The API said the credit is out: start (or keep) the episode; the owner
    gets one push per episode."""
    global _credit_out_at, _credit_renews, _credit_probe_at, _credit_told, _credit_out_wall, _back_pending
    if not credit_out():
        _credit_out_at = _clock()
        _credit_out_wall = _now_utc()
        _credit_probe_at = _credit_out_at
        today, g = _today_local(), grant_settings()
        _credit_renews = grant_period(today, g.day)[1] if today is not None and g.grant else None
        logger.warning("CLAUDE_CREDIT the API says the credit is out: own work and background wait "
                       f"(a probe an hour); {owner_name()}'s turns still try")
    _back_pending = True
    if _credit_told:
        return
    _credit_told = True
    _spawn(_tell_credit_out(_credit_out_wall or _now_utc()))


def note_claude_success() -> None:
    """A Claude call succeeded: the episode (if any) is over, and the owner hears
    it once if they were told it began — also across a restart or a renewal."""
    global _back_pending
    if _credit_out_at is not None:
        clear_credit_out()
    if _back_pending:
        _back_pending = False
        _spawn(_tell_credit_back())


def _credit_probe_due() -> bool:
    """One own-work call an hour goes out to learn whether credit is back."""
    global _credit_probe_at
    now = _clock()
    if _credit_probe_at is None or now - _credit_probe_at >= CREDIT_PROBE_SECONDS:
        _credit_probe_at = now
        return True
    return False


def _credit_probe_pending() -> bool:
    """Is the hour's probe still unspent? (Does not spend it.)"""
    return _credit_probe_at is None or _clock() - _credit_probe_at >= CREDIT_PROBE_SECONDS


CREDIT_PROBE_PURPOSE = "credit_probe"


async def probe_credit() -> Optional[bool]:
    """While the credit is out, at most once an hour, one tiny Claude call
    to learn whether it is back: the owner's turns run on the
    backup model and Edward's own events and pulse are paused, so nothing
    else may reach the API to find out. The */5 sweep calls it. ``True``:
    back; ``False``: still out; ``None``: not tried (credit in, or this
    hour's probe already went). Never raises."""
    global _credit_probe_at
    if not credit_out() or not _credit_probe_pending():
        return None
    try:
        from langchain_core.messages import HumanMessage

        from services import llm_utils
        from services.call_purpose import purpose_scope

        with own_work_scope(), purpose_scope(CREDIT_PROBE_PURPOSE):
            llm = llm_utils.build_background_llm(max_tokens=16, priority="background")
            await llm.ainvoke([HumanMessage(content="Reply with the word ok.")])
    except Exception as exc:  # noqa: BLE001 — a failed probe is the answer, not a fault
        logger.info("CLAUDE_CREDIT probe: still out (%s)", type(exc).__name__)
    finally:
        if credit_out():
            _credit_probe_at = _clock()
    back = not credit_out()
    if back:
        logger.warning("CLAUDE_CREDIT probe: the credit is back")
    return back


def _ledger_limits() -> SpendLimits:
    """The environment, the period and the credit this ledger estimates was
    left this morning (when known) — what the gate decides with, so the owner's
    turns and the hourly probe still reach the API (the only judge) during an
    out-of-credit episode."""
    limits = SpendLimits.from_env().with_balance(balance_cached())
    today = _today_local()
    return limits.with_period(today) if today is not None else limits


def limits_now() -> SpendLimits:
    """The limits as they truly stand: the ledger's, except that once the
    API has said the credit is out nothing is left until a successful call
    proves otherwise."""
    limits = _ledger_limits()
    if credit_out():
        return replace(limits, balance=0.0, credit_out=True)
    return limits


async def check_spend(priority: str = "interactive", purpose: Optional[str] = None,
                      open_model: bool = False) -> None:
    """Before a Claude call: return when it may run, else raise.

    Two things refuse: an out-of-credit episode, for Edward's own work and
    background (the owner's turns and the hourly probe still try), and the
    day's cap (``spend_decision``; an eval's own stop in its place).
    ``background`` raises ``LLMRateLimitDeferred``; ``interactive`` /
    ``triage`` raise ``LLMSpendCapReached``. Reads nothing while there is no
    limit. ``open_model``: the call is OpenRouter's to bill, so Claude's
    credit does not hold it; its dollars count toward the day all the same."""
    p = (priority or "interactive").strip().lower()
    limits = _ledger_limits()
    ctx = call_context(purpose)
    label = ctx.get("purpose")
    source = ctx.get("turn_source")
    edwards = in_own_work() or is_autonomous(label, source)
    people = source in PEOPLE_TURN_SOURCES or in_owners_turn()
    owners = not edwards and (p != "background" or people)
    if credit_out() and not owners and not open_model and not _credit_probe_due():
        err = credit_exhausted_error()
        if p == "background":
            _record_deferral(str(err), label)
            raise LLMRateLimitDeferred(f"Claude spend gate: background LLM call deferred — {err}")
        _log_cap(err.decision, label)
        raise err

    stop = eval_stop_usd()
    if stop is None and limits.cap is None:
        return
    spent = await spent_today()

    def decide(total: float) -> SpendDecision:
        return spend_decision(p, total, limits, autonomous=edwards, owners_turn=people and not edwards, eval_stop=stop)

    decision = decide(spent)
    if (decision.allowed and decision.limit is not None and decision.limit - spent <= NEAR_LIMIT_USD
            and _cache_age() > NEAR_LIMIT_MAX_AGE_SECONDS):
        decision = decide(await spent_today(fresh=True))
    if decision.allowed:
        return
    if p == "background":
        _record_deferral(decision.reason, label)
        raise LLMRateLimitDeferred(f"Claude spend gate: {p} LLM call deferred — {decision.reason}")
    _log_cap(decision, label)
    raise LLMSpendCapReached(decision.reason, decision)


def background_decision_cached() -> Tuple[bool, str]:
    """(may background work run, why) — no I/O; an unread day counts as
    nothing spent."""
    d = spend_decision("background", spent_today_cached() or 0.0, limits_now())
    return d.allowed, d.reason


def quota_state_cached() -> str:
    """``ok`` or ``exhausted`` for Edward's own turns: the credit is out or
    the day's cap is reached — the pulse's and the mind's quota word. No
    I/O."""
    return "ok" if spend_decision("interactive", spent_today_cached() or 0.0, limits_now(), autonomous=True).allowed \
        else "exhausted"


# The notes a wake skipped for money leaves in the ledger;
# frontend/lib/mindLog.ts reads the first.
QUOTA_SKIP_NOTE = "the Claude credit is out"
CAP_SKIP_NOTE = "today's spend cap is reached"


def quota_skip_note() -> str:
    return QUOTA_SKIP_NOTE if credit_out() else CAP_SKIP_NOTE


def next_local_midnight(now: Optional[datetime] = None) -> datetime:
    """When the owner's local day ends, as an aware UTC datetime."""
    now = now or _now_utc()
    _day, _start, end = local_day_bounds(now, _user_tz())
    return end.replace(tzinfo=timezone.utc)


def quota_now(now: Optional[datetime] = None) -> Dict[str, Any]:
    """``GET /api/mind/now``'s ``quota`` (no I/O): the share of the day's cap
    spent (None without one) and whether Edward's own turns wait."""
    try:
        resets_at: Optional[datetime] = next_local_midnight(now)
    except Exception:  # noqa: BLE001
        resets_at = None
    cap, spent = SpendLimits.from_env().cap, spent_today_cached()
    used = round(spent / cap * 100.0, 1) if cap and spent is not None else None
    return {"used_percent": used, "exhausted": quota_state_cached() == "exhausted", "resets_at": resets_at,
            "period": "day"}


# ----------------------------------------------------------- record --

def _schedule_write(row: Dict[str, Any], cost: float) -> bool:
    global _inflight
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False   # no loop (a sync caller, shutdown): counted in memory only
    _inflight += cost
    task = loop.create_task(_write(row, cost))
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return True


async def _write(row: Dict[str, Any], cost: float) -> None:
    global _inflight
    landed = False
    try:
        landed = await _insert(row)
    finally:
        if not landed:
            _note_unwritten(row.get("created_at"), cost)
        _inflight = max(0.0, _inflight - cost)


async def _insert(row: Dict[str, Any]) -> bool:
    try:
        from services.database import async_session, LLMCallModel

        async with async_session() as session:
            session.add(LLMCallModel(**row))
            await session.commit()
    except Exception as exc:  # noqa: BLE001 — a ledger that cannot write is not an outage
        logger.warning("llm_calls write failed (the call still counts in memory): %s", exc)
        return False
    try:
        from services import turn_ledger

        turn_ledger.maybe_prune()
    except Exception:  # noqa: BLE001
        pass
    return True


def _build(model, usage, purpose, priority, latency_ms, ttft_ms, ok, error, conversation_id, served_model,
           provider_name) -> Dict[str, Any]:
    ctx = call_context(purpose, conversation_id)
    return call_row(model=model, usage=usage, purpose=ctx["purpose"], priority=priority, latency_ms=latency_ms,
                    ttft_ms=ttft_ms, ok=ok, error=error, conversation_id=ctx["conversation_id"],
                    turn_source=ctx["turn_source"], turn_id=ctx["turn_id"], provider=provider_name,
                    served_model=served_model)


def record_claude_call(model: Any, usage: Any, purpose: Optional[str] = None, priority: Optional[str] = "interactive",
                       latency_ms: Any = None, ttft_ms: Any = None, ok: bool = True, error: Any = None,
                       conversation_id: Optional[str] = None, *, served_model: Any = None,
                       provider: str = ANTHROPIC) -> float:
    """Price one Claude call, count it toward today at once, and write its
    ``llm_calls`` row in the background. Returns the cost in USD; never
    raises (a broken record returns 0.0).

    ``model`` is the model asked for; ``served_model`` the one that
    answered when a server-side fallback served it (``response.model``).
    ``usage`` is the response's ``usage`` (an SDK object or a dict; for a
    stream, the final cumulative usage)."""
    try:
        row = _build(model, usage, purpose, priority, latency_ms, ttft_ms, ok, error, conversation_id,
                     served_model, provider)
        cost = float(row["cost_usd"])
        _note_recorded(cost)
        if ok and provider == ANTHROPIC:
            note_claude_success()
        if not (WRITES_ENABLED and _schedule_write(row, cost)):
            _note_unwritten(row["created_at"], cost)
        return cost
    except Exception as exc:  # noqa: BLE001
        logger.debug("record_claude_call failed: %s", exc)
        return 0.0


async def record_claude_call_now(model: Any, usage: Any, purpose: Optional[str] = None,
                                 priority: Optional[str] = "interactive", latency_ms: Any = None, ttft_ms: Any = None,
                                 ok: bool = True, error: Any = None, conversation_id: Optional[str] = None, *,
                                 served_model: Any = None, provider: str = ANTHROPIC) -> float:
    """``record_claude_call``, awaiting the row's write. Never raises."""
    global _inflight
    try:
        row = _build(model, usage, purpose, priority, latency_ms, ttft_ms, ok, error, conversation_id,
                     served_model, provider)
        cost = float(row["cost_usd"])
    except Exception as exc:  # noqa: BLE001
        logger.debug("record_claude_call_now failed: %s", exc)
        return 0.0
    _note_recorded(cost)
    if ok and provider == ANTHROPIC:
        note_claude_success()
    _inflight += cost
    await _write(row, cost)
    return cost


async def drain() -> None:
    """Wait for pending row writes and tells (tests, shutdown). Only this
    loop's tasks: one left on a closed loop (a test's) never finishes, and
    waiting on it hung forever."""
    loop = asyncio.get_running_loop()
    while True:
        mine = [t for t in list(_pending) if t.get_loop() is loop and not t.done()]
        for t in list(_pending):
            if t.get_loop() is not loop and (t.done() or t.get_loop().is_closed()):
                _pending.discard(t)
        if not mine:
            return
        await asyncio.gather(*mine, return_exceptions=True)


# -------------------------------------------------------------- I/O --

async def _db_spent_between(start: datetime, end: datetime) -> float:
    from sqlalchemy import func, select
    from services.database import async_session, LLMCallModel

    async with async_session() as session:
        value = (await session.execute(
            select(func.coalesce(func.sum(LLMCallModel.cost_usd), 0))
            .where(LLMCallModel.created_at >= start, LLMCallModel.created_at < end)
        )).scalar_one()
    return float(value or 0)


async def _db_spent_since(since: datetime) -> float:
    from sqlalchemy import func, select
    from services.database import async_session, LLMCallModel

    async with async_session() as session:
        value = (await session.execute(
            select(func.coalesce(func.sum(LLMCallModel.cost_usd), 0)).where(LLMCallModel.created_at >= since)
        )).scalar_one()
    return float(value or 0)


async def _db_groups(start: datetime, end: datetime) -> List[Dict[str, Any]]:
    from sqlalchemy import false, func, select
    from services.database import async_session, LLMCallModel

    m = LLMCallModel
    async with async_session() as session:
        rows = (await session.execute(
            select(
                m.purpose, m.model, m.priority,
                func.count().label("calls"),
                func.count().filter(m.ok == false()).label("errors"),
                func.coalesce(func.sum(m.cost_usd), 0).label("cost_usd"),
                func.coalesce(func.sum(m.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(m.cache_read_tokens), 0).label("cache_read_tokens"),
                func.coalesce(func.sum(m.cache_write_tokens), 0).label("cache_write_tokens"),
                func.coalesce(func.sum(m.output_tokens), 0).label("output_tokens"),
                func.coalesce(func.sum(m.thinking_tokens), 0).label("thinking_tokens"),
                func.coalesce(func.sum(m.web_searches), 0).label("web_searches"),
            )
            .where(m.created_at >= start, m.created_at < end)
            .group_by(m.purpose, m.model, m.priority)
        )).all()
    return [dict(r._mapping) for r in rows]


async def _db_by_day(since: datetime, tz_name: str) -> List[Dict[str, Any]]:
    from sqlalchemy import text
    from services.database import async_session

    async with async_session() as session:
        rows = (await session.execute(text(
            "SELECT ((created_at AT TIME ZONE 'UTC') AT TIME ZONE :tz)::date AS day, "
            "COUNT(*) AS calls, COALESCE(SUM(cost_usd), 0) AS cost_usd "
            "FROM llm_calls WHERE created_at >= :since GROUP BY 1 ORDER BY 1"
        ), {"tz": tz_name, "since": since})).all()
    return [{"day": r.day.isoformat(), "calls": int(r.calls), "cost_usd": round(float(r.cost_usd), 4)} for r in rows]


def _iso_z(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat() + "Z"


def group_credit_episodes(rows: Iterable[Tuple[datetime, Optional[datetime]]]) -> List[Dict[str, Any]]:
    """Out-of-credit episodes from ``(credit error at, first successful call
    after it)`` rows: errors that share the same next success are one
    episode, which ends at that success (``None``: still on). Newest first.
    Pure."""
    episodes: List[Dict[str, Any]] = []
    by_end: Dict[Optional[datetime], Dict[str, Any]] = {}
    for at, next_ok in sorted(rows, key=lambda r: r[0]):
        ep = by_end.get(next_ok)
        if ep is None:
            ep = {"start": at, "end": next_ok, "last_error": at, "errors": 0}
            by_end[next_ok] = ep
            episodes.append(ep)
        ep["last_error"] = max(ep["last_error"], at)
        ep["errors"] += 1
    return [{"start": _iso_z(e["start"]), "end": _iso_z(e["end"]), "last_error": _iso_z(e["last_error"]),
             "errors": e["errors"]} for e in reversed(episodes)]


async def credit_out_episodes(limit: int = 20) -> List[Dict[str, Any]]:
    """Every out-of-credit episode ``llm_calls`` remembers (400 days),
    reconstructed from the API's "credit balance is too low" rows: each
    runs from its first such error to the next successful call. Newest
    first, at most ``limit``."""
    from sqlalchemy import text

    from services.database import async_session

    async with async_session() as session:
        rows = (await session.execute(text(
            "SELECT e.created_at AS at, "
            "(SELECT MIN(o.created_at) FROM llm_calls o WHERE o.ok AND o.created_at > e.created_at) AS next_ok "
            "FROM llm_calls e WHERE NOT e.ok AND e.error ILIKE :mark ORDER BY e.created_at"
        ), {"mark": f"%{CREDIT_ERROR_MARK}%"})).all()
    return group_credit_episodes([(r.at, r.next_ok) for r in rows])[:max(1, int(limit))]


_episodes_cache: Optional[List[Dict[str, Any]]] = None
_episodes_at: Optional[float] = None


async def _episodes_cached() -> List[Dict[str, Any]]:
    """``credit_out_episodes`` at most once per balance TTL (the pack reads
    the grant every wake)."""
    global _episodes_cache, _episodes_at
    if _episodes_cache is None or _episodes_at is None or _clock() - _episodes_at > BALANCE_CACHE_TTL_SECONDS:
        _episodes_cache, _episodes_at = await credit_out_episodes(), _clock()
    return _episodes_cache


def _with_truth(view: Dict[str, Any], episodes: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """The ledger's view with what the API has said: during an episode
    nothing is left (the ledger's estimate kept beside it), and the last
    episode rides along."""
    out = dict(view)
    out["credit_out"] = credit_out()
    if out["credit_out"]:
        out["ledger_remaining_usd"] = out.get("remaining_usd")
        out["remaining_usd"] = 0.0
        out["days_left"] = 0.0
    out["last_credit_out"] = episodes[0] if episodes else None
    return out


async def record_credit_reading(usd: float, at: Optional[datetime] = None) -> Dict[str, Any]:
    """The balance the Console really showed (``edward credit AMOUNT``): the
    count of what is left starts from it, until a monthly grant renews. Raises
    when it cannot be written."""
    from services import event_ledger

    at = at or _now_utc()
    detail = {"usd": round(float(usd), 2), "at": _iso_z(at)}
    if await event_ledger.record_event_now(kind=CREDIT_READING, source="console", outcome="read", detail=detail) is None:
        raise RuntimeError("the credit reading could not be saved")
    reset_balance_cache()
    return detail


async def _credit_reading(since: Optional[datetime]) -> Optional[Dict[str, Any]]:
    """The newest reading (taken at or after ``since``, naive UTC), or None."""
    from sqlalchemy import select

    from services.database import LedgerEventModel, async_session

    async with async_session() as session:
        raw = (await session.execute(
            select(LedgerEventModel.detail_json).where(LedgerEventModel.kind == CREDIT_READING)
            .order_by(LedgerEventModel.id.desc()).limit(1))).scalar_one_or_none()
    reading = json.loads(raw) if raw else None
    return reading if reading and (since is None or _naive_utc(reading["at"]) >= since) else None


def _naive_utc(iso_z: str) -> datetime:
    return datetime.fromisoformat(iso_z.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)


async def credits_status(now: Optional[datetime] = None) -> Dict[str, Any]:
    """What is left of the credit (``credit_view``): from a Console reading,
    else the monthly grant's period, else the prepaid start; ``untracked``
    with none of them. Remembers the credit left when today began."""
    now = now or _now_utc()
    now_naive = now.astimezone(timezone.utc).replace(tzinfo=None) if now.tzinfo else now
    tz = _user_tz()
    today, today_start, _end = local_day_bounds(now, tz)
    g, prepaid = grant_settings(), prepaid_start()
    period_start, renews_on = grant_period(today, g.day) if g.grant else (None, None)
    reading = await _credit_reading(_local_midnight_utc(period_start, tz) if period_start else None)
    if prepaid and not period_start and reading and _naive_utc(reading["at"]) < _local_midnight_utc(prepaid[1], tz):
        reading = None                 # a newer purchase than the last look at the Console
    if reading:
        start_utc, start_usd, source = _naive_utc(reading["at"]), float(reading["usd"]), "console"
    elif period_start:
        start_utc, start_usd, source = _local_midnight_utc(period_start, tz), g.grant + g.extra, "grant"
    elif prepaid:
        start_utc, start_usd, source = _local_midnight_utc(prepaid[1], tz), prepaid[0], "prepaid"
    else:
        return _with_truth(untracked_credit(), await _episodes_or_none())
    spent = await _db_spent_since(start_utc)
    spent_before_today = (spent - await _db_spent_since(today_start)) if today_start > start_utc else 0.0
    window_start = now_naive - timedelta(days=BURN_WINDOW_DAYS)
    if source != "console":
        window_start = max(window_start, start_utc)
    burn_spent, span_days = 0.0, 1.0
    if now_naive > window_start:
        burn_spent = await _db_spent_since(window_start)
        span_days = max(1.0, (now_naive - window_start).total_seconds() / 86400.0)
    view = credit_view(spent=spent, spent_before_today=spent_before_today, today=today, burn_spent=burn_spent,
                       burn_span_days=span_days, start_usd=start_usd, since=local_day_bounds(start_utc, tz)[0],
                       source=source, grant=g.grant, extra=g.extra if g.grant else 0.0, renews_on=renews_on,
                       reading=reading)
    # ``limits_now`` needs this figure and must not pay for the sum itself.
    remember_balance(view.get("left_at_day_start_usd"), today)
    return _with_truth(view, await _episodes_or_none())


async def _episodes_or_none() -> Optional[List[Dict[str, Any]]]:
    try:
        return await _episodes_cached()
    except Exception as exc:  # noqa: BLE001 — the episodes are a fact beside the balance, not the balance
        logger.warning("credit-out episodes unreadable: %s", exc)
        return None


async def claude_block(days: Optional[int] = None) -> Dict[str, Any]:
    """Today's Claude spend by purpose and model, the cap and where it
    stands, and the credits — for the spend report, the health report and
    the usage card. ``days`` adds a per-local-day series. Never raises:
    a failed read comes back as ``{"error": …}`` with the limits."""
    limits = limits_now()
    tz = _user_tz()
    tz_name = _user_tz_name()
    now = _now_utc()
    day, start, end = local_day_bounds(now, tz)
    try:
        spent = await spent_today(now, fresh=True)
        groups = await _db_groups(start, end)
        credits = await credits_status(now)
        # ``credits_status`` remembers the balance, which the limits carry.
        limits = limits_now()
    except Exception as exc:  # noqa: BLE001 — one section must not sink a report
        logger.warning("claude spend block unavailable: %s", exc)
        return {"provider": ANTHROPIC, "active": True, "day": day.isoformat(), "timezone": tz_name,
                **limits.to_dict(), "error": f"{type(exc).__name__}: {str(exc)[:160]}",
                "credits": {"note": CREDITS_NOTE}}
    by_day = None
    if days:
        try:
            since = _local_midnight_utc(day - timedelta(days=max(1, int(days)) - 1), tz)
            by_day = await _db_by_day(since, tz_name)
        except Exception as exc:  # noqa: BLE001 — the series is a nicety; the rest stands
            logger.warning("claude spend series unavailable: %s", exc)
    out = compose_claude_block(spent=spent, limits=limits, day=day, tz_name=tz_name, groups=groups, credits=credits)
    if days:
        out["by_day"] = by_day          # None when the series could not be read
    return out


async def fuel_status() -> Dict[str, Any]:
    """``GET /api/settings/fuel``: the ``claude`` block and what the apps'
    fuel card reads beside it. ``meter`` (a weekly window) stays there,
    empty: installed apps read it."""
    from services.llm_rate_gate import get_llm_rate_gate

    block = await claude_block()
    allowed, reason = background_decision_cached()
    return {
        "provider": ANTHROPIC,
        "status": "throttled" if block.get("interactive_allowed") is False else "available",
        "plan_type": None,
        "meter": {"windows": {}, "age_seconds": None, "limit_reached": False},
        "background_allowed": bool(block.get("background_allowed", allowed)),
        "background_reason": str(block.get("background_reason") or reason),
        "background_ceiling_percent": 0.0,
        "cooldown_remaining": 0.0,
        "calls_last_hour": get_llm_rate_gate().calls_last_hour(),
        "claude": block,
    }
