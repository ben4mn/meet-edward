"""The gate between noticing and speaking. Pure.

Why (docs/architecture/noticing.md): the noticer says what it saw; whether
that reaches the owner is decided here, from facts, before any model is
asked to speak. What goes wrong without it: relaying texts the
owner has already read, speaking in chats where they are mid-conversation,
saying the same thing twice, buzzing at night, and staying silent on the few
things that matter. So the rules are ordered and the first match wins:

  R0 the spend cap · R1 evidence · R2 stand-downs and open pings · R3 too late
  · R4 the owner is on it · R5 let the read state settle · R6 per-kind rules · R7
  not yet (the lead) · R8 one follow-up · R9 the channel · R13 two speaks a
  chat an hour (a loop breaker).

Quiet hours, the
push and daily speak budgets, the floor-only push scope, the unanswered
wait and note cap, and standing in only in a close 1:1 chat away from money,
health and security are facts in ``Decision.advice``, never a hold.

Under ``EDWARD_SPEAK_GATE=advice`` (the default) R4, R6's live
chat, the no-deadline relay and R8 are judgment, not code: they add a plain
fact to ``Decision.advice`` (and their name to ``Decision.rule``) and the
ladder carries on, so the speaker sees "the owner replied in this chat 4 min ago"
and decides. ``strict`` restores the silence. Everything else here stays code.

Two kinds read what Edward *knows* (``Noticing.knowledge``, the
``mem:`` rows the noticer's pack showed it): ``misstatement`` — the owner
just sent a checkable fact Edward's memory contradicts — and ``answerable`` —
someone asked the owner a factual question Edward can answer for certain
(a friend on the way over asks for the address, and the owner's autofill sends
the old one). A misstatement is never silenced
by the owner writing (the owner writing is the problem), settles only 90 s and pushes;
an answerable question the owner leaves for three minutes becomes ``stand_in`` —
Edward answers it there, signed — under ``EDWARD_STAND_IN``; whether the
chat is a close one (``stand_in_eligible``) and the topic is Edward's to answer
is advice.

``channel_ceiling`` folds a category's outcomes into the highest channel it
has earned. What the owner says about how they want to be
reached is read by the model, in their words (``speak_look`` and the speaker's
pack). Nothing here does I/O; the
caller (``noticing_service``) builds the ``GateContext``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Dict, Iterable, Mapping, Optional, Sequence, Tuple

from services import quiet_hours
from services.timezone_utils import clock_words
from services.owner import owner_name

SETTLE_MIN = 15
URGENT_MIN = 45
LIVE_CHAT_LINES_24H = 5
OWNER_ON_IT_MIN = 10
FLOOR_PUSH_H = 3
FOLLOW_UP_WINDOW_H = 24
PING_OPEN_HOLD_MIN = 10
# Two speaks a chat an hour: a loop breaker (the spend cap and his
# judgement govern the rest).
SPEAKS_PER_CHAT_PER_HOUR = int(os.getenv("EDWARD_SPEAKS_PER_CHAT_PER_HOUR", "2"))
PROBATION = timedelta(days=7)
# Standing in and fact-checking. The owner's own "oh wait" usually
# lands within a minute; the speaker re-reads the thread before it says a
# word, so 90 s is enough to let it land first without arriving after the
# friend has driven to the wrong house.
MISSTATEMENT_SETTLE_S = 90
# How long a friend's question waits for the owner before Edward answers it.
STAND_IN_WAIT_MIN = 3
# At most one stand-in per chat in this many hours: Edward answering for
# the owner is the exception in a conversation, never a habit.
STAND_IN_PER_CHAT_H = 6
# "Someone close": the owner wrote there at least this often lately (a
# dentist's reminder line has none of the owner's lines).
STAND_IN_MIN_OWNER_LINES = 10
STAND_IN_LOOKBACK_DAYS = 60
# Never stood in for, whatever the chat: the owner answers these himself.
STAND_IN_EXCLUDED_CATEGORIES = frozenset({"money", "health", "security"})
STAND_IN_MODES = ("off", "shadow", "on")
# Act, then tell. An unanswered
# ask in a close chat waits this long for the owner, then reaches the speaker with
# leave to reply there — not R4's ten-minutes-before window, not R6's
# "you're talking there".
STAND_IN_UNANSWERED_WAIT_MIN = 30
# Anticipation as a source : a ``prep`` noticing (code-made from their calendar)
# is said no earlier than this before the event starts, and may push only
# inside the last 12 h (the speaker pushes only if something is missing).
PREP_TRIP_LEAD = timedelta(hours=72)
# A trip's research pass (``prep:<id>:research``) speaks as soon
# as the trip is inside ten days.
PREP_RESEARCH_LEAD = timedelta(days=10)
PREP_LEAD = timedelta(hours=36)
PREP_PUSH_WITHIN = timedelta(hours=12)

# Judgment over code . A gate in code silences far more than the speaker would
# on judgment: R4 "the owner replied there", R6 "you're talking there", R8
# "said already", "no deadline: a relay". Under ``advice`` (the default) those four rules no longer return silence:
# they hand the speaker the plain fact (``Decision.advice``, ``rule``) and
# the ladder carries on; the speaker decides and may still DROP. ``strict``
# is today's gate, the one-line rollback. Too late, stand-downs, quiet hours,
# the budgets, the lock-screen secret scan and the identical-text dedupe
# (``reach_service``) stay code in both modes.
SPEAK_GATE_ENV = "EDWARD_SPEAK_GATE"
SPEAK_GATE_MODES = ("advice", "strict")


def speak_gate_mode() -> str:
    """``EDWARD_SPEAK_GATE``, read per call: ``advice`` (default) or
    ``strict``; anything else is ``advice``."""
    word = str(os.getenv(SPEAK_GATE_ENV, "advice") or "advice").strip().lower()
    return word if word in SPEAK_GATE_MODES else "advice"

KINDS = ("deadline", "conflict", "unanswered", "security", "household", "follow_through", "misstatement",
         "answerable", "prep")
CATEGORIES = ("travel", "money", "work", "social", "family", "household", "security", "health", "logistics")
FLOOR_CATEGORIES = frozenset({"travel", "household"})
# What may push inside quiet hours: only what cannot
# wait (care alerts, travel closing within 3 h). Care
# alerts are care_watch's, outside this gate; household waits for a note.
NIGHT_PUSH_CATEGORIES = frozenset({"travel"})
CATEGORY_LEAD = {"travel": timedelta(hours=3), "household": timedelta(hours=1)}
KIND_LEAD = {"household": timedelta(hours=1), "conflict": timedelta(hours=3),
             "follow_through": timedelta(hours=1), "deadline": timedelta(hours=24)}
DEFAULT_LEAD = timedelta(hours=3)

# Channels, lowest first. ``thread`` (follow-through only) and ``stand_in``
# (an answer for the owner in a close friend's chat) sit with push.
RANK = {"dropped": -2, "silent": -1, "journal": 0, "note": 1, "ambient": 2, "push": 3, "thread": 3,
        "stand_in": 3}
LADDER = ("journal", "note", "push")


# ------------------------------------------------------------- the shapes --

@dataclass(frozen=True)
class Source:
    ref: str
    chat: Optional[str]
    at: datetime
    from_me: bool
    read_at: Optional[datetime] = None


@dataclass(frozen=True)
class Noticing:
    id: str
    kind: str
    category: Optional[str]
    claim: str
    sources: Tuple[Source, ...]
    chat: Optional[str]
    who: Tuple[str, ...]
    closes_at: Optional[datetime]
    suggested: Optional[str]
    dedupe_key: Optional[str]
    sensitive: bool
    origin: str = "noticer"
    # The ``mem:<id>`` rows the noticer cited from its pack's "What Edward
    # knows". Kept apart from ``sources`` so the timing rules
    # (the newest inbound line, settling) read only messages.
    knowledge: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Surfaced:
    category: Optional[str]
    channel: Optional[str]
    outcome: Optional[str]
    at: datetime
    dedupe_key: Optional[str]
    chat: Optional[str]
    kind: Optional[str]
    refs: frozenset = frozenset()


@dataclass(frozen=True)
class GateContext:
    now: datetime                                   # aware, the owner's zone
    stood_down: frozenset = frozenset()
    busy_chats: frozenset = frozenset()             # pings open or running there
    owner_last_line: Mapping[str, datetime] = field(default_factory=dict)  # chat → the owner's latest non-echo line
    live_chats: frozenset = frozenset()             # ≥ 5 of the owner's own lines in 24 h
    open_ping_chats: frozenset = frozenset()        # the chat addressed Edward within 7 days
    history: Tuple[Surfaced, ...] = ()              # surfaced noticings, 30 days
    speaks_by_chat_1h: Mapping[str, int] = field(default_factory=dict)
    quota: str = "ok"                               # ok | exhausted
    # Chats where Edward may stand in for the owner (``stand_in_eligible``, worked
    # out by the caller) and ``EDWARD_STAND_IN``.
    stand_in_chats: frozenset = frozenset()
    stand_in_mode: str = "off"                       # off | shadow | on
    # ``EDWARD_SPEAK_GATE``: advice | strict. The default reads
    # the env when the context is built, so ``decide`` stays pure.
    gate_mode: str = field(default_factory=speak_gate_mode)


@dataclass(frozen=True)
class Decision:
    channel: str                    # dropped | silent | journal | hold | note | ambient | push | thread | stand_in
    hold_until: Optional[datetime]
    reason: str
    floor_push: bool
    # ("ambient",) beside a note for a household item past the push budget;
    # ("stand_in",) beside a misstatement's push when Edward may also put
    # the correction in that chat.
    also: Tuple[str, ...] = ()
    # Plain facts for the speaker to weigh: what a converted rule saw
    # ("The owner replied in this chat 4 min ago, at 2:56 pm") and what the ladder
    # learned about the category, joined with "; ". Never a block.
    advice: str = ""
    # The rules that would have silenced this under ``strict`` and handed
    # their fact over instead ("R4", "R6", "R8", "relay"; "+"-joined).
    rule: str = ""

    @property
    def is_fallback(self) -> bool:
        """A templated push with no model call (the spend cap, on a floor
        item)."""
        return self.channel == "push" and self.reason.startswith("fallback")


# ---------------------------------------------------------------- helpers --

def chat_key(chat: Optional[str]) -> str:
    """One spelling per chat (pings.hooks.chat_key's rule): the tail of a
    guid, "p:" plus a phone's last ten digits, else lowercased."""
    t = str(chat or "").strip()
    if ";" in t:
        t = t.rsplit(";", 1)[1].strip()
    digits = "".join(ch for ch in t if ch.isdigit())
    if len(digits) >= 10 and all(ch in "0123456789+()-. " for ch in t):
        return "p:" + digits[-10:]
    return t.lower()


def _keys(chats: Iterable[str]) -> frozenset:
    return frozenset(chat_key(c) for c in chats if c)


def _get(mapping: Mapping[str, object], chat: Optional[str]):
    key = chat_key(chat)
    for k, v in mapping.items():
        if chat_key(k) == key:
            return v
    return None


def _clock(dt: datetime) -> str:
    return dt.strftime("%-I:%M %p").lower()


def is_floor_push(n: Noticing, now: datetime) -> bool:
    """Travel or household, closing within 3 h: the only things that may
    push in week one, and push at night when they close before dawn. Never a ``prep``
   : its templated fallback would read as a text that needs him."""
    return (n.kind != "prep" and n.category in FLOOR_CATEGORIES and n.closes_at is not None
            and n.closes_at - now < timedelta(hours=FLOOR_PUSH_H))


def may_push_at(n: Noticing, now: datetime) -> bool:
    """May this floor item push now? By day, yes; in quiet hours only travel
    (a courier's gate-code text buzzed the owner at 23:10).
    Pure."""
    return not _in_quiet(now) or n.category in NIGHT_PUSH_CATEGORIES


def lead_for(n: Noticing) -> timedelta:
    """How long before ``closes_at`` it is worth saying (a category lead wins
    over a kind lead; a ``prep``'s is its own: 72 h for a trip, else 36 h)."""
    if n.kind == "prep":
        if str(n.dedupe_key or "").endswith(":research"):
            return PREP_RESEARCH_LEAD
        return PREP_TRIP_LEAD if n.category == "travel" else PREP_LEAD
    if n.category in CATEGORY_LEAD:
        return CATEGORY_LEAD[n.category]
    return KIND_LEAD.get(n.kind, DEFAULT_LEAD)


def _in_quiet(now: datetime) -> bool:
    return quiet_hours.inside(now.hour)


def _is_household(n: Noticing) -> bool:
    return n.kind == "household" or n.category == "household"


def stand_in_eligible(*, is_group: bool, sender_known: bool, owner_lines_60d: int, stood_down: bool,
                      sensitive: bool, category: Optional[str]) -> bool:
    """May Edward answer for the owner in this chat? Only a 1:1 chat
    with a known contact the owner really talks to — at least
    ``STAND_IN_MIN_OWNER_LINES`` of his own lines there in
    ``STAND_IN_LOOKBACK_DAYS`` — that has not told Edward to stay out, and
    never about something sensitive, money, health or security. A group
    hears from Edward only when it asks him (pings); a stranger never
    learns the owner's address from his assistant. Pure."""
    return (not is_group and bool(sender_known) and int(owner_lines_60d or 0) >= STAND_IN_MIN_OWNER_LINES
            and not stood_down and not sensitive and category not in STAND_IN_EXCLUDED_CATEGORIES)


def _may_stand_in(n: Noticing, ctx: "GateContext") -> bool:
    """The noticing's half of standing in: the mode is on (or shadow), the
    chat has not told Edward to stay out, and the noticing names what Edward
    knows. Which chat and topic it is are advice (``stand_in_facts``)."""
    chat = chat_key(n.chat)
    return (ctx.stand_in_mode in ("shadow", "on") and bool(chat) and chat not in _keys(ctx.stood_down)
            and bool(n.knowledge))


def _may_answer_there(n: Noticing, ctx: "GateContext") -> bool:
    """An ``unanswered`` ask Edward may take up in its own chat:
    the mode is on (or shadow) and the chat has not told him to stay out.
    The speaker does the work (a draft, prices, a lookup) and replies where
    it can; what only the owner can decide goes to the owner."""
    chat = chat_key(n.chat)
    return (n.kind == "unanswered" and ctx.stand_in_mode in ("shadow", "on") and bool(chat)
            and chat not in _keys(ctx.stood_down))


def stand_in_facts(n: Noticing, ctx: "GateContext") -> list:
    """What used to keep Edward from answering for the owner, as facts for the
    speaker. Pure."""
    out = []
    chat = chat_key(n.chat)
    if chat and chat not in _keys(ctx.stand_in_chats):
        out.append(("stand_in", f"this isn't a 1:1 chat with someone {owner_name()} talks to often (a group, someone "
                                "new, or few of their own lines there in 60 days)"))
    if n.category in STAND_IN_EXCLUDED_CATEGORIES:
        out.append(("stand_in", f"it's about {n.category}, which {owner_name()} usually answers themselves"))
    if n.sensitive:
        out.append(("stand_in", "the noticer marked it sensitive"))
    if _stood_in_recently(n, ctx):
        out.append(("stand_in", f"you already answered for {owner_name()} in this chat within {STAND_IN_PER_CHAT_H} h"))
    return out


def night_fact(now: datetime) -> str:
    """The hour as a fact."""
    return (f"it's {_clock(now)} for {owner_name()} — night ({quiet_hours.words()}): they are probably asleep, and a push now "
            "wakes them")


def _stood_in_recently(n: Noticing, ctx: "GateContext") -> bool:
    """Edward already answered for the owner in this chat within 6 h."""
    chat = chat_key(n.chat)
    since = ctx.now - timedelta(hours=STAND_IN_PER_CHAT_H)
    return any(s.channel == "stand_in" and chat_key(s.chat) == chat and s.at >= since for s in ctx.history)


# -------------------------------------------------------------- the ladder --

def ladder_state(category: Optional[str], history: Sequence[Surfaced], now: datetime) -> Dict[str, object]:
    """The fold behind ``channel_ceiling``: ``level``, and while a demotion's
    probation runs, ``restore_to`` (the level it may climb back to) and
    ``probation_ends``. Pure."""
    if category == "security":
        return {"level": "note", "restore_to": None, "probation_ends": None}
    start = LADDER.index("push") if category in FLOOR_CATEGORIES else LADDER.index("note")
    level = start
    ignored = dismissed = 0
    restore_to: Optional[int] = None         # the level a quiet week climbs back toward
    quiet_since: Optional[datetime] = None   # demoted, with no negative since

    def probation(t: datetime) -> None:
        nonlocal level, quiet_since, restore_to
        while quiet_since is not None and restore_to is not None and level < restore_to \
                and t - quiet_since >= PROBATION:
            level += 1
            quiet_since = quiet_since + PROBATION
        if restore_to is None or level >= restore_to:
            quiet_since = restore_to = None

    def demote(to: int, at: datetime) -> None:
        nonlocal level, quiet_since, restore_to
        restore_to = max(restore_to if restore_to is not None else level, level)
        level = to
        quiet_since = at

    items = sorted((h for h in history if h.category == category and h.outcome), key=lambda h: h.at)
    for h in items:
        probation(h.at)
        if h.outcome == "ignored":
            if h.channel == "push":
                ignored += 1
                if ignored >= 2 and level >= LADDER.index("push"):
                    demote(LADDER.index("note"), h.at)
                    ignored = 0
        elif h.outcome == "dismissed":
            dismissed += 1
            if dismissed >= 2 and level == LADDER.index("note"):
                demote(LADDER.index("journal"), h.at)
                dismissed = 0
        elif h.outcome in ("opened", "acted"):
            level = min(LADDER.index("push"), level + 1)
            ignored = dismissed = 0
            if restore_to is not None and level >= restore_to:
                quiet_since = restore_to = None
    probation(now)
    ends = (quiet_since + PROBATION) if (quiet_since is not None and restore_to is not None) else None
    return {"level": LADDER[level], "restore_to": LADDER[restore_to] if restore_to is not None else None,
            "probation_ends": ends}


def channel_ceiling(category: Optional[str], history: Sequence[Surfaced], now: datetime) -> str:
    """The highest channel a category has earned: a fold over its outcomes,
    oldest first. Travel and household start at push, security is pinned at
    note, everything else starts at note. Two ignored pushes in a row lower
    push to note (ignored notes never demote — Today is read once a day); two
    dismissed notes in a row lower note to journal; opened or acted raises
    one level (max push) and resets the counts; seen changes nothing; each
    seven days at a demoted level with no further negative raises it one
    level back toward where it was. Pure."""
    return str(ladder_state(category, history, now)["level"])


# ---------------------------------------------------------------- the gate --


def _d(channel: str, reason: str, floor: bool, hold_until: Optional[datetime] = None,
       also: Tuple[str, ...] = (), advice: str = "") -> Decision:
    return Decision(channel=channel, hold_until=hold_until, reason=reason, floor_push=floor, also=also,
                    advice=advice)


def _ago(now: datetime, then: datetime) -> str:
    mins = int((now - then).total_seconds() // 60)
    if mins < 1:
        return "under a minute"
    if mins < 60:
        return f"{mins} min"
    hours = mins // 60
    return f"{hours} h" if hours < 48 else f"{hours // 24} days"


# The facts the converted rules hand the speaker. Plain, in his
# second person, no verdict: he weighs them.
def advice_owner_replied(now: datetime, last: datetime, *, after: bool) -> str:
    if after:
        return f"{owner_name()} replied in this chat {_ago(now, last)} ago, at {clock_words(last, now)}"
    return f"{owner_name()} wrote in this chat {_ago(now, last)} ago, at {clock_words(last, now)}, just before their latest line"


ADVICE_LIVE_CHAT = (f"{owner_name()} is in a live conversation there now "
                    f"({LIVE_CHAT_LINES_24H} or more of their own lines in that chat in 24 h)")
ADVICE_RELAY = f"it has no deadline, so saying it would only relay a message {owner_name()} can read themselves"


def advice_said_already(now: datetime, s: "Surfaced") -> str:
    how = {"push": "a push", "note": "a note", "thread": "a reply in that chat", "stand_in": "an answer in that chat",
           "ambient": "the house screen"}.get(str(s.channel or ""), "")
    return f"you already told them this at {clock_words(s.at, now)}" + (f" ({how})" if how else "")


def decide(n: Noticing, ctx: GateContext) -> Decision:
    """Where this noticing goes now. First match wins. Pure.

    Under ``gate_mode="advice"`` R4, R6's live chat, the relay rule and R8
    add a fact instead of returning silence; every decision after them
    carries the facts (``advice``) and the rules (``rule``)."""
    facts: list = []
    d = _decide(n, ctx, facts)
    if not facts:
        return d
    advice = "; ".join([text for _rule, text in facts] + ([d.advice] if d.advice else []))
    return replace(d, advice=advice, rule="+".join(rule for rule, _text in facts))


def _decide(n: Noticing, ctx: GateContext, facts: list) -> Decision:
    now = ctx.now
    advise = ctx.gate_mode != "strict"
    floor = is_floor_push(n, now)
    chat = chat_key(n.chat)

    # R0 / R0b: the spend cap. A floor item still reaches the owner, templated.
    if ctx.quota == "exhausted":
        if floor and may_push_at(n, now):
            return _d("push", "fallback: spend cap", floor)
        return _d("journal", "spend cap", floor)

    # R1: evidence.
    refs = {s.ref for s in n.sources if s.ref}
    if not refs or n.kind not in KINDS:
        return _d("dropped", "no valid source", floor)
    if n.kind == "conflict" and len(refs) < 2:
        return _d("dropped", "a conflict needs two sources", floor)
    if n.kind == "misstatement":
        if not any(s.from_me for s in n.sources):
            return _d("dropped", f"a misstatement needs {owner_name()}'s own line", floor)
        if not n.knowledge:
            return _d("dropped", "a misstatement needs a memory that contradicts it", floor)
    if n.kind == "answerable" and all(s.from_me for s in n.sources):
        return _d("dropped", "an answerable question needs the asker's line", floor)

    # R2 / R2b: the chat said stay out; a ping is being answered there.
    if chat and chat in _keys(ctx.stood_down):
        return _d("silent", "stand-down", floor)
    if chat and chat in _keys(ctx.busy_chats):
        return _d("hold", "a ping is open there", floor, now + timedelta(minutes=PING_OPEN_HOLD_MIN))

    # R3: too late.
    if n.closes_at is not None and n.closes_at <= now:
        return _d("silent", "too late", floor)

    inbound = [s for s in n.sources if not s.from_me]
    newest_inbound = max((s.at for s in inbound), default=None)
    newest = max(s.at for s in n.sources)

    # A question Edward may not answer for the owner — a group, a
    # stranger, a quiet chat, money, health, nothing he knows, the flag
    # off — is today's ``unanswered``, rule for rule.
    asked_kind = n.kind
    if n.kind == "answerable" and not _may_stand_in(n, ctx):
        n = replace(n, kind="unanswered")
    # A misstatement Edward could also correct in the chat itself.
    correct_there = n.kind == "misstatement" and _may_stand_in(n, ctx)
    # An unanswered ask: act, then tell.
    answer_there = _may_answer_there(n, ctx)
    if correct_there or answer_there or (n.kind == "answerable" and _may_stand_in(n, ctx)):
        facts.extend(stand_in_facts(n, ctx))
    if _in_quiet(now):
        facts.append(("night", night_fact(now)))

    # R4: the owner is on it — he wrote in that chat after the newest inbound line,
    # or within ten minutes before it. A misstatement is the owner writing, so his
    # writing never silences it; a question Edward may answer is answered
    # only by a line of the owner's after it (his "sure!" two minutes before the
    # question is not an answer) — and so, in a close chat, is an unanswered
    # ask.
    own_security = n.kind == "security" and any(s.from_me for s in n.sources)
    last = _get(ctx.owner_last_line, n.chat)
    # Under advice it is a fact for the speaker, not silence.
    owner_on_it = False
    if n.kind == "answerable" or answer_there:
        owner_on_it = isinstance(last, datetime) and newest_inbound is not None and last > newest_inbound
    elif (newest_inbound is not None and not own_security
          and n.kind not in ("follow_through", "misstatement", "prep")):
        owner_on_it = isinstance(last, datetime) and last >= newest_inbound - timedelta(minutes=OWNER_ON_IT_MIN)
    if owner_on_it:
        if not advise:
            return _d("silent", f"{owner_name()} replied there at {_clock(last)}", floor)
        facts.append(("R4", advice_owner_replied(now, last, after=last > newest_inbound)))

    # R5: let the read state settle (the median read is 2.6 min). A
    # misstatement settles 90 s after the owner's line — long enough for his own
    # "oh wait"; a question Edward may answer waits three minutes for the owner.
    if n.kind == "misstatement":
        owners = max(s.at for s in n.sources if s.from_me)
        if now - owners < timedelta(seconds=MISSTATEMENT_SETTLE_S):
            return _d("hold", f"letting {owner_name()} correct himself", floor, owners + timedelta(seconds=MISSTATEMENT_SETTLE_S))
    elif n.kind == "answerable":
        if newest_inbound is not None and now - newest_inbound < timedelta(minutes=STAND_IN_WAIT_MIN):
            return _d("hold", f"giving {owner_name()} time to answer", floor,
                      newest_inbound + timedelta(minutes=STAND_IN_WAIT_MIN))
    elif (n.kind not in ("security", "prep") and (n.closes_at is None or n.closes_at > now + timedelta(minutes=URGENT_MIN))
            and now - newest < timedelta(minutes=SETTLE_MIN)):
        return _d("hold", "settling", floor, newest + timedelta(minutes=SETTLE_MIN))

    # R6: per kind.
    exact: Optional[str] = None
    if answer_there:
        # The owner talking there is not the owner answering it; R4 already read his
        # lines after the ask. Half an hour for him, then the speaker.
        ref_time = newest_inbound or newest
        if now - ref_time < timedelta(minutes=STAND_IN_UNANSWERED_WAIT_MIN):
            return _d("hold", f"giving {owner_name()} time to answer", floor,
                      ref_time + timedelta(minutes=STAND_IN_UNANSWERED_WAIT_MIN))
    elif n.kind == "unanswered":
        if chat and chat in _keys(ctx.live_chats):
            if not advise:
                return _d("silent", "you're talking there", floor)
            facts.append(("R6", ADVICE_LIVE_CHAT))
    elif n.kind == "household" and n.origin == "noticer" and n.closes_at is None:
        if not advise:
            return _d("silent", "no deadline: a relay", floor)
        facts.append(("relay", ADVICE_RELAY))
    elif n.kind == "security":
        exact = "note"

    # R7: not yet. Never for the two kinds that are about someone acting
    # on a fact now.
    if (exact is None and n.kind not in ("misstatement", "answerable") and n.closes_at is not None
            and n.closes_at - now > lead_for(n)):
        return _d("hold", "not yet", floor, n.closes_at - lead_for(n))

    # R8: one follow-up.
    window = now - timedelta(hours=FOLLOW_UP_WINDOW_H)
    for s in ctx.history:
        if s.at < window:
            continue
        same = bool(n.dedupe_key) and s.dedupe_key == n.dedupe_key
        overlap = (chat and chat_key(s.chat) == chat and s.kind in (n.kind, asked_kind)
                   and bool(set(s.refs) & refs))
        if (same or overlap) and refs <= set(s.refs):
            if not advise:
                return _d("silent", f"said already at {_clock(s.at)}", floor)
            # The identical text still cannot go twice (reach_service's
            # dedupe); something materially new may.
            facts.append(("R8", advice_said_already(now, s)))
            break

    # R9: the channel (the ladder advises; the owner's own words are the speaker's to read).
    advice = ""
    reason = "gate"
    suggested = (n.suggested or "none").strip().lower()
    ch = "note" if suggested in ("none", "", "null") else suggested
    if ch not in RANK or RANK[ch] < 0:
        ch = "note"
    if n.kind == "prep":
        # Nothing to settle and nobody to answer: a note, a push only in the
        # last 12 h; the ladder applies below.
        within = n.closes_at is not None and n.closes_at - now <= PREP_PUSH_WITHIN
        ch = "push" if within else "note"
    if n.kind in ("misstatement", "answerable") or answer_there:
        # Someone may act on the wrong fact, or is waiting on the right one:
        # a misstatement pushes, a question Edward may answer is a stand-in.
        # The ladder learned about pushes in a category, not about these, so
        # it gives no advice here.
        ch = "push" if n.kind == "misstatement" else "stand_in"
    elif exact is not None:
        ch = exact
    else:
        if ch == "thread" and not (n.kind == "follow_through" and chat and chat in _keys(ctx.open_ping_chats)):
            ch = "push"
        if ch == "ambient" and not (_is_household(n) and not n.sensitive):
            ch = "note"
        if ch != "thread":
            # What the ladder learned from being ignored is advice for the
            # speaker, never a block (the owner's answers).
            earned = channel_ceiling(n.category, ctx.history, now)
            if RANK.get(earned, 1) < RANK.get(ch, 1):
                advice = (f"{owner_name()}'s answers to {n.category or 'this kind of thing'} lately put it at {earned}, "
                          f"not {ch}: weigh that before you speak")

    fix = ("stand_in",) if correct_there and ch in ("note", "push") else ()

    # R13: two speaks a chat an hour — a loop breaker with the switch on;
    # with it off (design decision) a fact he weighs.
    if ch in ("note", "push", "thread", "stand_in"):
        per_chat = _get(ctx.speaks_by_chat_1h, n.chat) or 0
        if chat and int(per_chat) >= SPEAKS_PER_CHAT_PER_HOUR:
            from services.guardrails import guardrails_on

            if guardrails_on():
                return _d("journal", "two speaks in this chat this hour", floor, advice=advice)
            said = f"you have spoken in this chat {int(per_chat)} times in the last hour"
            advice = f"{advice}; {said}" if advice else said

    # R14.
    return _d(ch, reason, floor, also=fix, advice=advice)


# ------------------------------------------------------------ the precheck --
#
# Most noticings a speak wake drops are "the owner already answered it minutes
# later" or "the claim is backwards" (the owner's own line read as someone asking
# them): a full turn spent proving a noticing wrong. Who wrote a line and whether anyone wrote after it are
# chat.db's truth, not a judgement: the caller reads the lines, this decides.
# Only the two kinds that mean "someone is waiting on the owner" are checked.
PRECHECK_ENV = "EDWARD_NOTICE_PRECHECK"
PRECHECK_KINDS = ("unanswered", "answerable")
CORRECTION_PREFIX = f"{owner_name()} personally wrote"


def precheck_mode() -> str:
    """``EDWARD_NOTICE_PRECHECK``, read per call: ``on`` (default) or ``off``."""
    word = str(os.getenv(PRECHECK_ENV, "on") or "on").strip().lower()
    return "off" if word in ("off", "0", "false", "no") else "on"


@dataclass(frozen=True)
class ChatLine:
    """One chat.db line: ``from_me`` is chat.db's ``is_from_me``;
    ``by_edward`` a from-me line Edward sent (its ROWID read back, or signed)."""
    rowid: int
    at: datetime
    from_me: bool
    by_edward: bool
    handle: Optional[str]
    text: str


@dataclass(frozen=True)
class Precheck:
    answered: Optional[str] = None          # the fact, when someone answered the source
    answered_by: Optional[str] = None       # "The owner" | "Edward" | a handle
    answered_at: Optional[datetime] = None
    answered_rowid: Optional[int] = None
    corrected: Optional[str] = None         # the direction fact, when the claim had it backwards
    writer: Optional[str] = None            # who really wrote the sources, when corrected
    anchor_rowid: Optional[int] = None      # the line the check reads after
    from_me: Mapping[int, bool] = field(default_factory=dict)   # chat.db's truth per source ROWID


def _who(line: ChatLine) -> str:
    if line.from_me:
        return "Edward" if line.by_edward else f"{owner_name()}"
    return line.handle or "someone"


def _quote(text: str, n: int = 80) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def precheck(kind: str, sources: Sequence[ChatLine], later: Sequence[ChatLine]) -> Precheck:
    """``sources``: the noticing's own lines as chat.db has them; ``later``:
    the chat's lines after them (tapbacks already left out). The asker's line
    is the newest source not from the owner's number. None at all means the claim
    has the direction backwards: the owner wrote it, nobody is waiting on him for
    it, and the check reads for anyone else's line after his. Otherwise only
    a line from the owner's number (the owner, or Edward standing in) answers it — in a
    group, another member's chatter is not an answer to a question for the owner."""
    if kind not in PRECHECK_KINDS or not sources:
        return Precheck()
    lines = sorted(sources, key=lambda x: x.rowid)
    truth = {x.rowid: bool(x.from_me) for x in lines}
    inbound = [x for x in lines if not x.from_me]
    corrected = writer = None
    if inbound:
        anchor = inbound[-1]
        answers = (lambda x: x.from_me)
    else:
        anchor = lines[-1]
        writer = "Edward" if all(x.by_edward for x in lines) else f"{owner_name()}"
        corrected = (f"direction: chat.db says {writer} wrote the source line"
                     f"{'s' if len(lines) > 1 else ''} (is_from_me), so nobody is waiting on {owner_name()} for "
                     f"\u201c{_quote(anchor.text)}\u201d")
        answers = (lambda x: not x.from_me)
    for x in sorted(later, key=lambda y: y.rowid):
        if x.rowid <= anchor.rowid or not answers(x):
            continue
        who = _who(x)
        src_who = _who(anchor)
        fact = (f"answered: {who} wrote in this chat at {_clock(x.at)} (\u201c{_quote(x.text)}\u201d), after "
                f"{src_who}'s line at {_clock(anchor.at)} — read from chat.db, no model call")
        return Precheck(answered=fact, answered_by=who, answered_at=x.at, answered_rowid=x.rowid,
                        corrected=corrected, writer=writer, anchor_rowid=anchor.rowid, from_me=truth)
    return Precheck(corrected=corrected, writer=writer, anchor_rowid=anchor.rowid, from_me=truth)


def corrected_claim(claim: str, writer: str = f"{owner_name()}") -> str:
    """The noticer's claim with the right sender put first (no model call)."""
    if str(claim or "").startswith(CORRECTION_PREFIX) or str(claim or "").startswith("Edward himself wrote"):
        return claim
    lead = CORRECTION_PREFIX if writer == f"{owner_name()}" else "Edward himself wrote"
    return (f"{lead} the source line(s) — chat.db says they are from {owner_name()}'s number, not to them, so the "
            f"noticer had the sender backwards. The noticer's claim was: {claim}")
