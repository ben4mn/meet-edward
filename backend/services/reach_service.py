"""``tell_owner`` — the one way Edward reaches the owner.

Every reach goes through this door (docs/architecture/push-and-notes.md,
noticing.md), so each can see what the others said, and the rules that make
it bearable are code, not prompt:

* **where it came from** (the origin table, ``RULES``): Edward's own turns
  and the household's are linted (advice only). With ``EDWARD_GUARDRAILS``
  on (the default) a push of his own words waits as a note in quiet hours,
  and the nightly, free time and the surfaces pulse only ever leave a note
  (``guarded``); with it off he judges the hour himself and the result tells
  him it is night. An unknown origin cannot reach the owner;
* **the egress secret scan**: a model may never put a secret on the lock
  screen (refused); a templated notice has it redacted;
* **the high-risk words** (``push_safety_gate``) on an urgent autonomous
  reach: it goes, with nothing on the lock screen (the full text in a note);
* **the offer grammar** (``offer_grammar.lint``) for Edward's own words, as
  advice on the result;
* **one follow-up**: the same thing twice in 24 h is refused to a model and
  skipped for code — for a model, "the same" is the same or nearly the same
  words on that key: materially new text on it goes, and its ledger row says
  ``follow_up``;
* **quiet hours** (``EDWARD_QUIET_HOURS``, in the owner's zone), for the
  origins that hold them.

A quiet-hours downgrade is a success with the reason ("Left it as a note —
quiet hours (10 pm–7 am)…"). A refusal is a ``Tool error:`` string
the model can act on. It raises only when nothing at all could be delivered.
Every call writes one ``ledger_events`` row (``kind="reach"``).
"""

from __future__ import annotations

import contextvars
import dataclasses
import json
import logging
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from services import question_card, quiet_hours
from services.offer_grammar import PUSH_MAX_CHARS, asks_a_question
from services.owner import owner_name, owner_text

logger = logging.getLogger(__name__)

FOLLOW_UP_WINDOW_H = 24
SOURCE_PREFIX = "reach:"
# Pushes that never count against the budget (push_log.source values).
EXEMPT_SOURCES = ("reach:owner", "reach:ping:owner", "reach:ping:other", "reach:care", "reach:credit")
# The owner's own turns, their self-chat included (``toolset.policy.OWNER_SOURCES``).
OWNER_TURN_SOURCES = ("chat", "voice", "widget", "alexa", "ping_owner")
# The household hub's live voice (``toolset.policy.HUB_VOICE_SOURCE``): its
# own origin, ``hub`` — never the owner's.
HUB_TURN_SOURCE = "hub_voice"
# A question from a live call (``toolset.policy.PHONE_SOURCE``): what somebody
# on the phone wants the owner told reaches them as a friend's text does.
PHONE_TURN_SOURCE = "phone"
SENSITIVE_CATEGORIES = frozenset({"health", "family"})

# What ``tell_owner`` returns on a delivered push, and when ``note_fallback``
# is off and the push did not land (care_watch reads both; its
# ``PUSHED_PREFIX`` is rendered from the same text).
PUSHED = owner_text("Pushed to {OWNER}'s phone")
NOT_DELIVERED = "Not delivered"

REFUSE_NO_REACH = f"Tool error: this turn can't reach {owner_name()}"
REFUSE_SECRET = f"Tool error: that would put a secret on {owner_name()}'s lock screen — say it without the value."
REFUSE_EMPTY = f"Tool error: nothing to tell {owner_name()} — say what you saw and one question."
REFUSE_REPEAT = f"Tool error: you told {owner_name()} this at {{clock}} — once is enough unless something new happened."

LEFT_A_NOTE = f"Left {owner_name()} a note on Today."


# ------------------------------------------------------------- origins --

@dataclass(frozen=True)
class Rule:
    """One row of the origin table."""
    lint: bool                  # Edward's own words: the offer grammar applies
    counts: bool                # Edward's own (kept for the ledger's reading; there is no budget)
    quiet: str                  # "exempt" | "note" (urgent → note in quiet hours) | "gate" (trust the caller)
    may_push: bool = True
    code: bool = False          # templated by code: secrets redacted, repeats skipped silently
    refuse: bool = False        # this turn cannot reach the owner at all
    dedupe: bool = True         # one follow-up per thing


# Edward's own words: linted as advice; ``guarded`` holds them at night.
MODEL_RULE = Rule(lint=True, counts=True, quiet="exempt")
RULES: Dict[str, Rule] = {
    "owner": Rule(lint=False, counts=False, quiet="exempt", dedupe=False),
    # Deduped by their callers: the ping runner throttles each notice per
    # hour, and every failed ping is its own thing; care_watch keys each dose
    # and must be able to retry a push that did not land.
    "ping:owner": Rule(lint=False, counts=False, quiet="exempt", code=True, dedupe=False),
    "ping:other": Rule(lint=False, counts=False, quiet="note", code=True, dedupe=False),
    "care": Rule(lint=False, counts=False, quiet="exempt", code=True, dedupe=False),
    "fallback": Rule(lint=False, counts=True, quiet="gate", code=True),
    # Spend alerts: templated, held to a note in quiet hours, one per
    # threshold a day (the caller's dedupe_key).
    "spend": Rule(lint=False, counts=False, quiet="note", code=True),
    # Out of Claude credit, and back: one push per episode, any hour, or the
    # owner learns of the outage from someone else; keyed by the episode.
    "credit": Rule(lint=False, counts=False, quiet="exempt", code=True),
    # A script of Edward's own (``edward note``, the spool): his words written
    # ahead of time, so not linted; repeats are his to manage.
    "script": Rule(lint=False, counts=False, quiet="exempt", code=True, dedupe=False),
    "speak": Rule(lint=True, counts=True, quiet="gate"),
    "self": MODEL_RULE,
    "manual": MODEL_RULE,
    "mention": MODEL_RULE,
    "scheduled_event": MODEL_RULE,
    # A friend's ping turn (a third party asked): a note overnight.
    "ping": Rule(lint=True, counts=True, quiet="note"),
    "worker": MODEL_RULE,
    # The household hub's voice (``hub_voice``): someone in the owner's home,
    # not necessarily the owner, relaying what matters ("the dog threw up").
    # It may not text the owner, so this is how it reaches them: their words,
    # not Edward's offer (no lint), said once, never a secret.
    "hub": Rule(lint=False, counts=True, quiet="exempt"),
    "nightly": MODEL_RULE,
    # Free time: showing the owner something he made or found (no lint).
    "free": Rule(lint=False, counts=False, quiet="exempt", may_push=True),
    # The surfaces pulse: one of his own turns.
    "surfaces": Rule(lint=False, counts=False, quiet="exempt"),
    "other": Rule(lint=False, counts=False, quiet="exempt", may_push=False, refuse=True),
}
# With the guardrails on: never held are the owner's own turns and what code
# sends about care, credit and a ping of theirs; these wakes never push.
NEVER_HELD = ("owner", "ping:owner", "care", "credit")
NOTES_ONLY = ("nightly", "free", "surfaces")
_MIND_REASON = re.compile(r"[a-z_]{1,24}")


def _guardrails_on() -> bool:
    from services.guardrails import guardrails_on

    return guardrails_on()


def rule_for(origin: str) -> Rule:
    """The origin's row; an unlisted origin (a wake reason this table does not
    name) is Edward's own turn: linted and counted. Pure."""
    return RULES.get(origin, MODEL_RULE)


def guarded(origin: str, rule: Rule, *, night_ok: bool = False) -> Rule:
    """The rule with ``EDWARD_GUARDRAILS`` on: Edward's own words wait as a
    note in quiet hours, and ``NOTES_ONLY`` origins leave no more than one. ``night_ok``:
    a speak wake about travel that closes within hours may ring at night. Pure."""
    if origin in NEVER_HELD:
        return rule
    held = rule.quiet == "exempt" or (origin == "speak" and not night_ok)
    return dataclasses.replace(rule, quiet="note" if held else rule.quiet,
                               may_push=rule.may_push and origin not in NOTES_ONLY)


def derive_origin(explicit: Optional[str] = None, *, scope: bool = False, policy_owner_asked: Optional[bool] = None,
                  ping_third_party: Optional[bool] = None, purpose: Optional[str] = None,
                  turn_source: Optional[str] = None, caller_module: Optional[str] = None) -> str:
    """Who is reaching the owner. An explicit origin wins (unknown →
    ``other``, refused); then a live ``speak_scope``; then the turn policy
    saying the owner asked; then the current ping (the owner's own →
    ``owner``, a friend's → ``ping``); then the ``mind:<reason>`` / ``pulse``
    purpose; then the turn's source (the household hub's voice → ``hub``);
    then — for the ping runner, until its call passes ``origin`` — a caller
    in ``services.pings`` is a ping notice
    (``ping:other``: exempt from the budget, a note at night). Nothing at
    all → ``other``. Pure."""
    if explicit:
        e = str(explicit).strip().lower()
        return e if e in RULES else "other"
    if scope:
        return "speak"
    if policy_owner_asked:
        return "owner"
    if ping_third_party is not None:
        return "ping" if ping_third_party else "owner"
    p = (purpose or "").strip().lower()
    if p:
        if p == "pulse" or p.startswith("surplus:"):
            return "surfaces"
        if p.startswith("mind:"):
            reason = p[len("mind:"):]
            if reason == "surfaces":
                return "surfaces"
            if reason.startswith("notice"):      # the noticer and its eval never reach the owner
                return "other"
            if reason in RULES:
                return reason
            return reason if _MIND_REASON.fullmatch(reason) else "other"
    ts = (turn_source or "").strip().lower()
    if ts in OWNER_TURN_SOURCES:
        return "owner"
    if ts == "pulse":
        return "surfaces"
    if ts == "mind":
        return "self"
    if ts in ("scheduled_event", "worker"):
        return ts
    if ts == HUB_TURN_SOURCE:
        return "hub"
    if ts == PHONE_TURN_SOURCE:
        return "ping"
    if (caller_module or "").startswith("services.pings"):
        return "ping:other"
    return "other"


def _caller_module() -> Optional[str]:
    """The first ``services.*`` module up the stack that is not this one."""
    import sys

    try:
        frame = sys._getframe(2)
    except ValueError:
        return None
    for _ in range(40):
        if frame is None:
            return None
        name = str(frame.f_globals.get("__name__") or "")
        if name.startswith("services.") and name != __name__:
            return name
        frame = frame.f_back
    return None


def _context() -> Dict[str, Any]:
    """What the running turn says about itself, each piece feature-detected
    (the turn policy, the current ping, the call purpose, the turn record)."""
    out: Dict[str, Any] = {"policy_owner_asked": None, "ping_third_party": None, "purpose": None,
                           "turn_source": None, "caller_module": _caller_module()}
    try:
        from services.toolset.policy import current_policy

        pol = current_policy()
        if pol is not None:
            out["policy_owner_asked"] = bool(getattr(pol, "owner_asked", False))
    except Exception:  # noqa: BLE001 — not merged, or no policy this turn
        pass
    try:
        from services.pings.hooks import current_ping

        ping = current_ping()
        if ping:
            out["ping_third_party"] = bool(ping.get("third_party"))
    except Exception:  # noqa: BLE001
        pass
    try:
        from services.call_purpose import current_purpose

        out["purpose"] = current_purpose()
    except Exception:  # noqa: BLE001
        pass
    try:
        from services.turn_ledger import current_turn

        rec = current_turn()
        out["turn_source"] = getattr(rec, "source", None) if rec is not None else None
    except Exception:  # noqa: BLE001
        pass
    return out


# ----------------------------------------------------------- the scope --

@dataclass
class SpeakScope:
    """Set around a speak wake. ``tell_owner`` reads the origin,
    the channel ceiling, ``who`` for the lint, the dedupe key and whether it
    is private; it appends each delivery to ``delivered`` so the caller sees
    what reached the owner (the object is shared with the tool tasks the turn runs
    in, because contextvars copy the reference)."""
    noticing_id: Optional[str]
    channel: str
    floor_push: bool = False
    who: Tuple[str, ...] = ()
    sensitive: bool = False
    dedupe_key: Optional[str] = None
    category: Optional[str] = None
    closes_at: Optional[datetime] = None
    delivered: List[Dict[str, Any]] = field(default_factory=list)


_scope: contextvars.ContextVar[Optional[SpeakScope]] = contextvars.ContextVar("edward_speak_scope", default=None)


@contextmanager
def speak_scope(noticing_id: Optional[str], channel: str, floor_push: bool = False, who: Sequence[str] = (),
                sensitive: bool = False, dedupe_key: Optional[str] = None, *, category: Optional[str] = None,
                closes_at: Optional[datetime] = None) -> Iterator[SpeakScope]:
    scope = SpeakScope(noticing_id=noticing_id, channel=str(channel or "note"), floor_push=bool(floor_push),
                       who=tuple(str(w) for w in (who or ()) if w), sensitive=bool(sensitive),
                       dedupe_key=dedupe_key, category=category, closes_at=closes_at)
    token = _scope.set(scope)
    try:
        yield scope
    finally:
        _scope.reset(token)


def current_scope() -> Optional[SpeakScope]:
    return _scope.get()


# ------------------------------------------------------------- helpers --

def _now() -> datetime:
    """Aware UTC on the one clock; tests replace it."""
    from services import timezone_utils

    return timezone_utils.now_utc()


def _naive(dt: datetime) -> datetime:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)


def _clock(dt: datetime) -> str:
    """"7:34 pm" in the owner's zone — the one clock format."""
    from services.timezone_utils import utc_to_local

    return utc_to_local(dt).strftime("%-I:%M %p").lower()


def _in_quiet_hours(now: datetime) -> bool:
    from services import quiet_hours
    from services.timezone_utils import utc_to_local

    return quiet_hours.inside(utc_to_local(now).hour)


async def autonomous_pushes_today(now: Optional[datetime] = None) -> Optional[int]:
    """Edward's own pushes that reached a device today (the owner's local
    day): every ``reach:*`` source but the owner's asks, ping notices and
    care alerts.
    ``None`` when the ledger cannot be read."""
    from services import push_ledger

    return await push_ledger.count_sent_today(SOURCE_PREFIX, exclude=EXEMPT_SOURCES, now=now or _now())


def normalize_key(text: Optional[str]) -> str:
    """A dedupe key from words: lowercased alphanumerics, single-spaced,
    clipped to the ledger's ref width. Pure."""
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))[:80]


# "Once is enough" means the same thing once: a reach on a
# key already used in 24 h goes when its words are materially new — a word overlap below this with every earlier reach on
# the key — and is refused as before when they are the same or nearly. Each
# delivered reach stores a fingerprint of its words (short hashes, never the
# text); an earlier row without one counts as the same.
FINGERPRINT_WORDS = 40
NEAR_IDENTICAL_OVERLAP = 0.6


def text_fingerprint(text: Optional[str]) -> str:
    """The message's distinct words (3+ letters), first ``FINGERPRINT_WORDS``,
    each as 4 hex digits of a hash, space-separated — small enough for the
    ledger's detail and never the text itself. Pure."""
    import hashlib

    seen: List[str] = []
    for w in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if len(w) < 3 or w in seen:
            continue
        seen.append(w)
        if len(seen) >= FINGERPRINT_WORDS:
            break
    return " ".join(hashlib.sha1(w.encode()).hexdigest()[:4] for w in seen)


def text_overlap(a: Optional[str], b: Optional[str]) -> float:
    """Jaccard overlap of two fingerprints (1.0 = the same words). Pure."""
    sa, sb = set((a or "").split()), set((b or "").split())
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / len(sa | sb)


def _scan_enabled() -> bool:
    from services.taint_service import SCAN_ENV, _OFF

    return (os.getenv(SCAN_ENV) or "on").strip().lower() not in _OFF


def _find_secrets(text: str) -> list:
    from services import secret_scan

    return secret_scan.find_secrets(text, secret_scan.known_secrets())


_REDACTED_MARKER = re.compile(r"\[redacted: [^\]]*\]")


def redact(text: Optional[str]) -> Optional[str]:
    """Every secret span in ``text`` replaced with ``[secret]`` —
    ``secret_scan.redact_secrets`` when it exists, else the scan's own
    rules and the process's known values. A text the scan still flags after
    that is replaced whole."""
    if not text:
        return text
    from services import secret_scan

    known = secret_scan.known_secrets()
    out: Optional[str] = None
    fn = getattr(secret_scan, "redact_secrets", None)
    if callable(fn):
        for args in ((text, known), (text,)):
            try:
                got = fn(*args)
            except TypeError:
                continue
            except Exception:  # noqa: BLE001
                break
            if isinstance(got, str):
                out = got
                break
            if isinstance(got, tuple) and got and isinstance(got[0], str):
                out = got[0]
                break
        if out is not None:
            # The scan's marker is ``[redacted: <kind>]``; what the owner and
            # the noticer read says ``[secret]`` (no internal vocabulary).
            out = _REDACTED_MARKER.sub("[secret]", out)
    if out is None:
        out = text
        for _kind, pattern, group, validator, _keep in getattr(secret_scan, "_RULES", []):
            def _sub(m: "re.Match[str]", group: int = group, validator: Any = validator) -> str:
                if validator is not None and not validator(m):
                    return m.group(0)
                s, e = m.span(group)
                ms = m.start(0)
                whole = m.group(0)
                return whole[: s - ms] + "[secret]" + whole[e - ms:]
            out = pattern.sub(_sub, out)
        for value in known.values():
            if value and len(value) >= secret_scan.MIN_KNOWN_SECRET_CHARS:
                out = out.replace(value, "[secret]")
    if secret_scan.find_secrets(out, known):
        return "(a message with what looks like a secret in it — open Edward to read it)"
    return out


def push_head(message: str, limit: Optional[int] = None) -> str:
    """What a push shows: the message itself when it fits, else its first
    sentences up to ``offer_grammar.PUSH_MAX_CHARS`` (or a word-boundary
    cut with "…"). A lock screen keeps about 180 characters. Pure."""
    import re as _re

    text = " ".join(str(message or "").split())
    cap = int(limit or PUSH_MAX_CHARS)
    if len(text) <= cap:
        return text
    head = ""
    for sentence in _re.split(r"(?<=[.!?])\s+", text):
        candidate = f"{head} {sentence}".strip()
        if len(candidate) > cap:
            break
        head = candidate
    if head:
        return head
    cut = text[:cap - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return f"{cut}…"


def _sensitive_body(closes_at: Optional[datetime]) -> str:
    if closes_at is not None:
        return f"Something needs you before {_clock(closes_at)} — tap to read"
    return "Something needs you — tap to read"


def _default_link(link: Optional[str]) -> Tuple[str, Optional[str]]:
    """(where the tap goes, the conversation the push points at). A wake's
    reach opens the journal entry it is writing; anything
    else, the link given, else Today."""
    thread_id = entry_id = None
    try:
        from services import thought_journal

        entry_id = thought_journal.current_entry_id()
        try:
            from services.graph.tools import get_current_conversation_id

            thread_id = get_current_conversation_id()
        except Exception:  # noqa: BLE001
            thread_id = None
        url = thought_journal.entry_url(link, thread_id, entry_id)
    except Exception:  # noqa: BLE001
        url = link
    return (url or "/today"), (entry_id or thread_id)


async def _write_reach_row(*, origin: str, outcome: str, key: Optional[str], reason: Optional[str],
                           detail: Dict[str, Any], now: datetime) -> Optional[int]:
    """One ``ledger_events`` row (kind ``reach``), stamped with ``now`` so the
    follow-up window reads the same clock. Never raises."""
    try:
        from services.database import LedgerEventModel, async_session
        from services.event_ledger import MAX_REASON_CHARS, bounded_detail

        row = LedgerEventModel(kind="reach", source=str(origin)[:60], outcome=str(outcome)[:20],
                               reason=(" ".join(str(reason).split())[:MAX_REASON_CHARS] if reason else None),
                               ref_id=(key[:80] if key else None), detail_json=bounded_detail(detail),
                               created_at=_naive(now))
        async with async_session() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return row.id
    except Exception as exc:  # noqa: BLE001
        logger.warning("reach ledger write failed (%s/%s): %s", origin, outcome, exc)
        return None


async def _delivered_at(key: str, now: datetime) -> Optional[datetime]:
    """When this key last reached the owner (push or note) within the follow-up
    window, as aware UTC; ``None`` if it has not."""
    if not key:
        return None
    try:
        from sqlalchemy import select

        from services.database import LedgerEventModel, async_session

        since = _naive(now) - timedelta(hours=FOLLOW_UP_WINDOW_H)
        async with async_session() as session:
            at = (await session.execute(
                select(LedgerEventModel.created_at).where(
                    LedgerEventModel.kind == "reach", LedgerEventModel.ref_id == key[:80],
                    LedgerEventModel.outcome.in_(("push", "note", "downgraded")),
                    LedgerEventModel.created_at >= since, LedgerEventModel.created_at <= _naive(now))
                .order_by(LedgerEventModel.created_at.desc()).limit(1))).scalar_one_or_none()
        return at.replace(tzinfo=timezone.utc) if at is not None else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("reach dedupe read failed: %s", exc)
        return None


async def delivered_within(key: str, *, hours: float) -> bool:
    """Did this key reach the owner (push or note) in the last ``hours``? For
    code callers whose "once" is longer than the follow-up window (a grant
    period). Unreadable → False (telling twice beats never)."""
    k = normalize_key(key)
    if not k:
        return False
    try:
        from sqlalchemy import select

        from services.database import LedgerEventModel, async_session

        now = _now()
        since = _naive(now) - timedelta(hours=float(hours))
        async with async_session() as session:
            hit = (await session.execute(
                select(LedgerEventModel.id).where(
                    LedgerEventModel.kind == "reach", LedgerEventModel.ref_id == k,
                    LedgerEventModel.outcome.in_(("push", "note", "downgraded")),
                    LedgerEventModel.created_at >= since).limit(1))).scalar_one_or_none()
        return hit is not None
    except Exception as exc:  # noqa: BLE001
        logger.warning("reach delivered_within read failed: %s", exc)
        return False


async def _prior_reaches(key: str, now: datetime) -> List[Tuple[datetime, Optional[str]]]:
    """Every reach on this key within the follow-up window, newest first:
    (when, as aware UTC; its word fingerprint, or None when it has none).
    An unreadable ledger is one prior with no fingerprint (fail closed:
    the repeat is refused)."""
    if not key:
        return []
    try:
        from sqlalchemy import select

        from services.database import LedgerEventModel, async_session

        since = _naive(now) - timedelta(hours=FOLLOW_UP_WINDOW_H)
        async with async_session() as session:
            rows = (await session.execute(
                select(LedgerEventModel.created_at, LedgerEventModel.detail_json).where(
                    LedgerEventModel.kind == "reach", LedgerEventModel.ref_id == key[:80],
                    LedgerEventModel.outcome.in_(("push", "note", "downgraded")),
                    LedgerEventModel.created_at >= since, LedgerEventModel.created_at <= _naive(now))
                .order_by(LedgerEventModel.created_at.desc()).limit(20))).all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("reach dedupe read failed: %s", exc)
        return [(now, None)]
    out: List[Tuple[datetime, Optional[str]]] = []
    for at, detail_json in rows:
        try:
            words = (json.loads(detail_json or "{}") or {}).get("words")
        except (TypeError, ValueError):
            words = None
        out.append((at.replace(tzinfo=timezone.utc), words if isinstance(words, str) and words else None))
    return out


def repeat_of(message: str, priors: Sequence[Tuple[datetime, Optional[str]]]) -> Tuple[Optional[datetime], float]:
    """(when the matching earlier reach went, the highest overlap): a
    prior counts as the same when its words overlap this message's at
    ``NEAR_IDENTICAL_OVERLAP`` or more, or it has no fingerprint. Pure."""
    fp = text_fingerprint(message)
    best = 0.0
    for at, words in priors:
        overlap = 1.0 if words is None else text_overlap(fp, words)
        best = max(best, overlap)
        if overlap >= NEAR_IDENTICAL_OVERLAP:
            return at, overlap
    return None, best


async def _noticing_key(noticing_id: Optional[str]) -> Optional[str]:
    if not noticing_id:
        return None
    try:
        from sqlalchemy import select

        from services.database import NoticingModel, async_session

        async with async_session() as session:
            return (await session.execute(select(NoticingModel.dedupe_key)
                                          .where(NoticingModel.id == noticing_id))).scalar_one_or_none()
    except Exception:  # noqa: BLE001
        return None


async def _record_on_noticing(noticing_id: Optional[str], *, channel: str, push_log_id: Optional[str],
                              note_id: Optional[str], now: datetime) -> None:
    if not noticing_id:
        return
    try:
        from sqlalchemy import update

        from services.database import NoticingModel, async_session

        values: Dict[str, Any] = {"surfaced_at": _naive(now), "channel": channel, "status": "spoken",
                                  "updated_at": _naive(now)}
        if push_log_id:
            values["push_log_id"] = str(push_log_id)[:36]
        if note_id:
            values["note_id"] = str(note_id)[:36]
        async with async_session() as session:
            await session.execute(update(NoticingModel).where(NoticingModel.id == noticing_id).values(**values))
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("reach could not record on noticing %s: %s", noticing_id, exc)


async def _deliver_push(*, title: str, body: str, url: str, origin: str,
                        conversation_id: Optional[str]) -> Dict[str, Any]:
    """The owner's channel when ``services.owner_channel`` exists, else Web
    Push. Quiet hours were already applied here, so the transport never
    holds. Raises on a transport failure."""
    try:
        from services import owner_channel  # absent → push
    except ImportError:
        owner_channel = None  # type: ignore[assignment]
    if owner_channel is not None:
        return await owner_channel.deliver(title=title, body=body, url=url, origin=origin,
                                         conversation_id=conversation_id)
    from services import push_service

    if not push_service.can_deliver():   # Web Push or APNs
        return {"sent": 0, "error": "push is not configured"}
    return await push_service.send_push_notification(
        title=title, body=body, url=url, tag="edward-reach", source=f"{SOURCE_PREFIX}{origin}"[:40],
        conversation_id=conversation_id, respect_quiet_hours=False)


async def _tag_push(push_log_id: str, **about: str) -> None:
    """The push ledger row names what it is about, so a Reply lands there:
    ``pursuit_id``, ``note_id`` (the question card).
    Never raises: the push already went."""
    try:
        from sqlalchemy import update

        from services.database import PushLogModel, async_session

        async with async_session() as session:
            await session.execute(update(PushLogModel).where(PushLogModel.id == str(push_log_id))
                                  .values(**{k: str(v)[:64] for k, v in about.items()}))
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("reach could not tag push %s with %s: %s", push_log_id, ", ".join(about), exc)


def _title_from(message: str) -> str:
    first = re.split(r"(?<=[.?!])\s", message.strip(), maxsplit=1)[0]
    return (first[:57] + "…") if len(first) > 60 else first


def _note_linked(args: Dict[str, Any], result: str, *, channel: Optional[str] = None) -> None:
    """A wake's entry is written even when the journal cannot write the full
    one (thought_journal.note_linked) — under the act the journal knows how
    to title ("Pushed you: …", "Left you a note: …")."""
    try:
        from services import thought_journal

        if thought_journal.current_entry_id():
            if channel == "push":
                name, act = "send_push_notification", {"title": args.get("title") or "", "body": args.get("message")}
            elif channel == "note":
                name, act = "leave_note", {"title": args.get("title") or "", "body": args.get("message")}
            else:
                name, act = "tell_owner", args
            thought_journal.note_linked(name, act, result)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------ tell_owner --

def follow_up_key(message: str) -> str:
    """The one-follow-up key when the caller, the speak scope and the
    noticing give none: the message's own words — never the title, which is
    often generic ("Edward", "Heads up": every ping
    notice shared the key "edward"). Pure."""
    return normalize_key(message)


async def tell_owner(message: str, title: Optional[str] = None, urgent: bool = False, link: Optional[str] = None,
                   *, origin: Optional[str] = None, noticing_id: Optional[str] = None,
                   dedupe_key: Optional[str] = None, note_fallback: bool = True,
                   pursuit_id: Optional[str] = None, needs_you: Optional[bool] = None,
                   ask: Optional[Dict[str, Any]] = None) -> str:
    """Reach the owner: a note on Today, or ``urgent`` for a push when it can't
    wait. Returns a success sentence (a downgrade says why), or a string
    starting ``Tool error:`` for the model to act on. Raises only when
    neither a push nor a note could be delivered. ``pursuit_id``: the
    task this update is about — on the reach row, the note and the push, so
    a Reply lands on it. ``needs_you`` (a pursuit's question) makes the
    note a needs-you card whatever its words. ``ask`` (``question_card``: ``{id, choices, pick, why}``) is the question's card:
    a push shows the choices as numbered lines and always leaves the note
    that carries them. ``note_fallback=False`` (a caller retrying a push it
    already left a note for) returns ``NOT_DELIVERED …`` instead of leaving
    another note."""
    now = _now()
    scope = _scope.get()
    ctx = _context() if not origin else {}
    origin = derive_origin(origin, scope=scope is not None, **ctx)
    rule = rule_for(origin)
    # ``EDWARD_GUARDRAILS=off``: Edward's own words are never
    # refused, held to a note, redacted or stopped as a repeat — the facts
    # (night, a repeat) ride on the result. Code-templated notices (spend,
    # care, pings' failure notes) keep their own dedupe and quiet hours:
    # they are the system's, not his choices.
    guards = _guardrails_on()
    if guards:
        rule = guarded(origin, rule, night_ok=bool(scope is not None and scope.floor_push
                                                   and (scope.category or "") == "travel"))
    free = not rule.code and not guards
    if free:
        rule = dataclasses.replace(rule, refuse=False, may_push=True,
                                   quiet="exempt" if rule.quiet == "note" else rule.quiet)
    facts: List[str] = []
    message = (message or "").strip()
    title = (title or "").strip() or None
    ask = dict(ask or {})
    ask_id = ask.pop("id", None)
    choices = question_card.numbered(ask)
    asks = bool(choices) or (bool(needs_you) if needs_you is not None else asks_a_question(message))
    noticing_id = noticing_id or (scope.noticing_id if scope else None)
    detail: Dict[str, Any] = {"urgent": bool(urgent), "noticing_id": noticing_id}
    if choices:
        detail["choices"] = len(ask["choices"])
    if pursuit_id:
        detail["pursuit_id"] = str(pursuit_id)

    async def refused(reason: str, text: str, key: Optional[str] = None) -> str:
        await _write_reach_row(origin=origin, outcome="refused", key=key, reason=reason, detail=detail, now=now)
        print(f"[reach] refused {origin}: {reason}")
        return text

    if rule.refuse:
        return await refused("this turn can't reach the owner", REFUSE_NO_REACH)
    if not message:
        return await refused("empty", REFUSE_EMPTY)

    # The egress secret scan: never a secret on the lock screen.
    private = False
    if _scan_enabled() and not free:
        try:
            hits = _find_secrets(f"{title or ''}\n{message}\n{choices}")
        except Exception as exc:  # noqa: BLE001 — fail closed: nothing leaves unscanned
            hits = [exc]
        if hits:
            if not rule.code:
                kinds = ",".join(sorted({getattr(h, "kind", "scan_error") for h in hits}))
                return await refused(f"secret ({kinds})", REFUSE_SECRET)
            message = redact(message) or ""
            title = redact(title) if title else None

    # High-risk words in an urgent reach the owner did not ask for (never
    # refused): it goes, with nothing on the lock screen.
    if urgent and origin != "owner":
        from services.push_safety_gate import classify_high_risk_push_label_text

        if classify_high_risk_push_label_text(f"{title or ''} {message} {choices}"):
            private = True

    # The offer grammar, for Edward's own words. A wording-shape miss is
    # ADVICE, not a veto: the model already judged this worth telling the
    # owner, and refusing on grammar makes him go silent. We still lint,
    # still deliver, and hand the note back on the tool result so he can do
    # better next time.
    lint_advice: Optional[str] = None
    if rule.lint:
        from services.offer_grammar import lint, problems_text

        who = scope.who if scope else ()
        # A push and anything the speaker says is an offer (the whole
        # grammar); a note from Edward's other turns may simply tell.
        problems = lint(message, who=who, kind="push" if urgent else ("offer" if origin == "speak" else "note"))
        if title:
            problems += lint(title, kind="title")
        if problems:
            lint_advice = problems_text(problems)

    # One follow-up per thing.
    key = normalize_key(dedupe_key or (scope.dedupe_key if scope else None) or await _noticing_key(noticing_id)
                        or follow_up_key(message))
    if rule.dedupe:
        if rule.code:
            # Code keys one thing a day (a spend threshold, a fallback);
            # its numbers change, the thing does not.
            prior = await _delivered_at(key, now)
            if prior is not None:
                clock = _clock(prior)
                await _write_reach_row(origin=origin, outcome="skipped", key=key, reason=f"repeat of {clock}",
                                       detail=detail, now=now)
                return f"Already told {owner_name()} at {clock} — skipped the repeat."
        else:
            priors = await _prior_reaches(key, now)
            if priors:
                same, overlap = repeat_of(message, priors)
                if same is not None and free:
                    facts.append(f"(fact: you told {owner_name()} much the same at {_clock(same)}.)")
                    detail["repeat_of"] = same.isoformat()
                elif same is not None:
                    clock = _clock(same)
                    return await refused(f"repeat of {clock}", REFUSE_REPEAT.format(clock=clock), key)
                # Materially new on a key already used: it goes,
                # and the ledger says so.
                detail["follow_up"] = {"of": priors[0][0].isoformat(), "overlap": round(overlap, 2)}
                print(f"[reach] {origin}: new words on {key[:40]!r} since {_clock(priors[0][0])} "
                      f"(overlap {overlap:.2f}) — letting it through")
    detail["words"] = text_fingerprint(message)

    # The channel.
    channel = "push" if urgent else "note"
    why: Optional[str] = None
    if channel == "push":
        if not rule.may_push:
            channel, why = "note", f"the {origin} never pushes"
        elif rule.quiet == "note" and _in_quiet_hours(now):
            channel, why = "note", f"quiet hours ({quiet_hours.words()}); it's on Today for the morning"

    sensitive = private
    closes_at = None
    if scope is not None:
        sensitive = sensitive or scope.sensitive or (scope.category or "") in SENSITIVE_CATEGORIES
        closes_at = scope.closes_at

    url, conversation_id = _default_link(link)
    push_log_id = note_id = None
    delivered = None
    overflow = False
    if channel == "push":
        push_title = "Edward" if sensitive else (title or "Edward")
        body = _sensitive_body(closes_at) if sensitive else (
            question_card.text_only(message, ask, limit=PUSH_MAX_CHARS) if choices else push_head(message))
        # Past what a lock screen shows, the push carries its head and the
        # whole thing goes in the note it opens.
        overflow = not sensitive and body != message
        try:
            res = await _deliver_push(title=push_title[:200], body=body, url=url, origin=origin,
                                      conversation_id=conversation_id)
        except Exception as exc:  # noqa: BLE001 — fall back to a note below
            logger.warning("reach push failed (%s): %s", origin, exc)
            res = {"sent": 0, "error": f"{type(exc).__name__}"}
        if int((res or {}).get("sent") or 0) > 0:
            delivered = "push"
            push_log_id = (res or {}).get("ledger_id")
            if pursuit_id and push_log_id:
                await _tag_push(push_log_id, pursuit_id=pursuit_id)
            if conversation_id:
                try:
                    from services.conversation_service import mark_user_notified

                    await mark_user_notified(conversation_id)
                except Exception:  # noqa: BLE001
                    pass
        else:
            err = (res or {}).get("error")
            channel, why = "note", (f"the push failed ({err})" if err and "configured" not in str(err)
                                    else "the push reached no device")
            if not note_fallback:
                await _write_reach_row(origin=origin, outcome="failed", key=key, reason=why, detail=detail, now=now)
                print(f"[reach] {origin} → nothing ({why}; no note asked for)")
                return f"{NOT_DELIVERED} — {why}."

    if channel == "note" or (delivered == "push" and (sensitive or overflow)):
        from services import notes_service

        note_id = await notes_service.leave_note(kind="mind", title=(title or _title_from(message))[:200],
                                                 body=message, url=url, needs_you=asks,
                                                 **({"ask": {**ask, "thread": conversation_id}} if asks else {}),
                                                 **({"note_id": ask_id} if ask_id else {}),
                                                 **({"pursuit_id": pursuit_id} if pursuit_id else {}))
        if note_id is None and delivered is None:
            await _write_reach_row(origin=origin, outcome="failed", key=key, reason="no push, no note",
                                   detail=detail, now=now)
            raise RuntimeError("reach_service: neither a push nor a note could be delivered")
        if delivered is None:
            delivered = "note"
        elif asks and note_id and push_log_id:
            await _tag_push(push_log_id, note_id=note_id)

    if delivered == "push":
        # A question that was pushed is also held on the lock screen (a Live
        # Activity; nothing unless EDWARD_LIVE_ACTIVITIES=on) — with exactly
        # what the push showed, and the note that carries the rest, so Done
        # on Today takes it down. The reach is already delivered: nothing
        # here may change that, whatever it does.
        try:
            from services import live_activity

            live_activity.note_pushed(title=push_title[:200], body=body, message=message, url=url,
                                      ledger_id=push_log_id, quiet_exempt=rule.quiet == "exempt", note_id=note_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("reach: the live activity hook failed: %s", type(exc).__name__)

    outcome = "push" if delivered == "push" else ("downgraded" if urgent else "note")
    detail.update({"channel": delivered, "push_log_id": push_log_id, "note_id": note_id})
    await _write_reach_row(origin=origin, outcome=outcome, key=key, reason=why, detail=detail, now=now)
    await _record_on_noticing(noticing_id, channel=delivered, push_log_id=push_log_id, note_id=note_id, now=now)
    if scope is not None:
        scope.delivered.append({"channel": delivered, "push_log_id": push_log_id, "note_id": note_id,
                                "at": now.isoformat()})
    if delivered == "push":
        result = f"{PUSHED}." + (" (A private line on the lock screen; the full offer is in a note.)"
                                             if sensitive else "")
        if origin != "owner" and _in_quiet_hours(now):
            result += (f" It's {_clock(now)} for {owner_name()} — night ({quiet_hours.words()}): they are probably asleep, and this "
                       "push rang their phone, unless Sleep is holding it silent.")
    elif urgent:
        result = f"Left it as a note — {why}." if why else LEFT_A_NOTE
    else:
        result = LEFT_A_NOTE
    if choices:
        result += f" It is a card with {len(ask['choices'])} choices; what {owner_name()} picks comes back as their own turn."
    if lint_advice:
        result = f"{result} (Landed it. For a sharper offer next time: {lint_advice})"
    if facts:
        result = " ".join([result, *facts])
    print(f"[reach] {origin} → {delivered}" + (f" ({why})" if why else "") + f" · {(title or message)[:60]!r}")
    _note_linked({"title": title or _title_from(message), "message": message[:200], "urgent": bool(urgent)}, result,
                 channel=delivered)
    return result
