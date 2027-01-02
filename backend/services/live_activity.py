"""Live Activities — Edward on the owner's lock screen.

Two kinds, one contract (a native iPhone client's; none ships in this release):

* ``working`` — a wake or a pursuit check that has run long enough to be
  worth showing, or a chat turn the owner started and then left the app on. The
  lock screen and the Dynamic Island show Edward, one line of what he is
  doing, how long he has been at it, and, at the end, what came of it.
* ``asking`` — a question Edward pushed, or a send he is holding for the owner's
  OK, kept on the lock screen with the buttons that are safe there.

**A Live Activity is one more way of reaching the owner, so the rules that make the
others bearable are code here too:**

* **Off unless turned on.** ``EDWARD_LIVE_ACTIVITIES`` = ``off`` (default) |
  ``working`` | ``on``, read per call. Off, unconfigured (no APNs key), or no
  phone that has handed over a push-to-start token: every call is a no-op.
* **Quiet hours** (22:00–07:00 in the owner's zone): nothing starts unless the owner
  asked for the work (their own chat turn, a wake they started). An
  activity already up keeps updating — updates carry no alert and never
  light the screen. A clock that cannot be read is quiet hours.
* **The silent ones stay silent.** Only the wake reasons in ``TITLES`` are
  followed; the nightly, the surfaces pulse, the noticer and anything this
  table does not name never show. A ``speak`` wake is about something in
  the owner's private messages: it shows its tools' lines and one fixed sentence.
* **Nothing private on the lock screen.** A ``working`` line is a wake's
  latest thought when ``glance_thought`` lets it out, and otherwise picked by a tool's exact
  *name* from ``PHRASES`` (the work rail's words); a tool's arguments, its
  result and the closing note are never read here. A title is a fixed
  sentence, and so is an outcome unless Edward wrote one for the card
  (``write_closing``) or titled the note he left; both pass
  ``glance_thought``'s gate, and a wake about somebody's message has neither. A
  question is exactly the text the push already put on the lock screen
  (``reach_service`` scanned, gated and, when sensitive, replaced it), scanned
  again here; a held send names who it is for and never what it says.
* **Nothing on a lock screen can send or spend.** The buttons an activity may
  offer are ``ACTIONS``: done, snooze, deny (a held send's "Don't send") and
  open. There is no approve.
* **Apple's budget.** A start and an end go at priority 10 (two per
  activity). Updates go at priority 5 — which Apple does not count against
  the hourly budget — and only when the line changed, with a floor between
  them that grows as the activity ages (``update_floor_s``): a burst of tool
  calls is one push carrying the last. A keepalive every ``KEEPALIVE_S``
  moves the stale date on, so a wake stuck in one long command does not read
  as lost; a backend that died does (the phone marks it stale by itself).
* **Every push is in the ledger** (``push_log``, source ``live:working`` /
  ``live:asking``, transport ``apns``). ``push_ledger.recent`` leaves these
  rows out of what the mind is shown as "pushes I sent the owner": they are status,
  not asks, and "not opened" would teach him the wrong thing.
* **Never raises.** ``start`` / ``update`` / ``end`` and every hook answer
  with what happened; a failed Live Activity never reaches a wake, a turn or
  a push.

What is live is this process's memory (like the widget limiter): a restart
forgets it, and so does the phone — an activity nobody refreshes goes stale
and says it lost touch, and the app ends what ``GET /api/push/live`` no
longer lists. Tokens are the only thing stored: the phone's push-to-start
token on its ``push_subscriptions`` row, and each activity's update token in
``live_activity_tokens``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services import glance_thought, push_apns
from services.owner import owner_name

logger = logging.getLogger(__name__)

MODE_ENV = "EDWARD_LIVE_ACTIVITIES"
MODES = ("off", "working", "on")

# ----------------------------------------------------------- the contract --
# What a native client decodes: a name changed here breaks it.

ATTRIBUTES_TYPE = "EdwardActivityAttributes"      # the Swift struct's name
KIND_WORKING, KIND_ASKING = "working", "asking"
KINDS = (KIND_WORKING, KIND_ASKING)
PHASES = ("working", "asking", "done", "failed", "answered")
# What a button on the lock screen may do. There is no "approve", and there
# must never be one: a send goes out from the owner's number, and anyone can
# pick up a locked phone.
ACTIONS = ("done", "snooze", "deny", "open")
LIMITS = {"title": 60, "line": 80, "question": 240, "outcome": 100}

# One line per tool of the toolset, by exact name — the work rail's words for
# a call whose argument is not known (``ToolPhrase`` in the app), except
# ``send_message``, which the rail calls a text and may be an email.
PHRASES: Dict[str, str] = {
    "bash": "Running a command…",
    "str_replace_based_edit_tool": "Working on a file…",
    "web_search": "Searching the web…",
    "web_fetch": "Reading a page…",
    "browser": "Using my browser…",
    "chrome": "Using your Chrome…",
    "look": "Looking…",
    "messages": "Checking your messages…",
    "send_message": "Sending a message…",
    "tell_owner": "Leaving you a note…",
    "memory": "Using memory…",
    "schedule": "Checking the schedule…",
    "screen": "Using the screen…",
    "plan": "Updating the plan…",
    "pursue": "Working on something long-running…",
    "call": "Making a call…",
    "devices": "Checking the devices…",
    "react": "Reacting…",
}
THINKING_LINE = "Thinking…"
GENERIC_LINE = "Working…"          # any tool this table does not name — never its name
DONE_LINE = "Done."
FAILED_LINE = "Stopped."
ASKING_LINE = "Waiting for your answer"
ANSWERED_LINE = "Answered"

# The wakes that may show, and what the activity is called. A reason that is
# not here is never followed: the nightly, the surfaces pulse, the noticer.
TITLES: Dict[str, str] = {
    "self": "Following up",
    "mention": "Answering a mention",
    "speak": "Looking into something",
    "free": "On my own time",
    "pursuit": "Working on a pursuit",
    "manual": "Thinking it over",
}
CHAT_TITLE = "Working on what you asked"
# The owner asked for these, so quiet hours do not hold them.
OWNER_ASKED_REASONS = frozenset({"manual"})
WORKING_ALERT_TAIL = "This one is taking a while, so here is how it's going."

# What came of it when Edward did not write it himself — fixed sentences,
# chosen by which tools worked.
OUTCOME_NOTE = "Done. I left you a note."
OUTCOME_NOTE_TITLED = "I left you a note: {title}"
OUTCOME_SENT = "Done. I sent a message; it's in my journal."
OUTCOME_HELD = "Done. One thing is waiting for your OK."
OUTCOME_NOTHING = "Done. Nothing needs you."
OUTCOME_UNFINISHED = "I didn't get to finish that."
OUTCOME_SPEAK = "I looked into something for you. It's in the app."
OUTCOME_ANSWERED = "I've answered. Tap to read."
OUTCOME_LEFT = "I stopped when the app closed. Open me to pick it up."
OUTCOME_SEEN = "Got it."
OUTCOME_SNOOZED = "I'll bring it back in an hour."
OUTCOME_STILL_WAITING = "Still waiting. It's on Today."
# A turn Edward stopped following while it may still be running (it outran
# the cap, or was pushed out of the table): never "Done".
OUTCOME_UNTRACKED = "I lost track of this one. Open me to see where it stands."
# What a restart says to a card it found on the phone: the work had finished and
# the card was never told, or it can no longer be kept true.
OUTCOME_FINISHED = "Done. Open me to see what came of it."
OUTCOME_RESTARTED = "I restarted and lost track of this. Open me to see where it stands."
PRIVATE_QUESTION = "Something needs you. Open me to read it."
# The alert Apple requires on a question's start. The push beside it already
# said the question, with a sound; this is a few words of its own, so the owner is
# not shown the same sentence twice (and the question is not in two banners).
ASKING_ALERT_BODY = "I'm holding this on your lock screen until you answer."

# ------------------------------------------------------------- the timing --

STALE_AFTER_S = 7 * 60           # unrefreshed this long, the phone stops believing a working activity
KEEPALIVE_S = 4 * 60             # so a refresh goes at least this often while the work is real
END_DISMISS_S = 15 * 60          # an ended working activity leaves the lock screen (HIG: 15–30 min)
ANSWER_DISMISS_S = 60            # an answered question, sooner
ASK_TTL_S = 2 * 3600             # an unanswered question is taken down; it is still on Today
START_EXPIRY_S = 120             # Apple gives up on a start for a phone that is off: late is worse than never
END_EXPIRY_S = 3600
END_GRACE_S = 20 * 60            # how long an end waits for the activity's token to arrive
TICK_S = 5.0                     # how often a followed turn's pending line is looked at
POLL_S = 5.0                     # how often a chat turn asks whether the owner has left the app
MAX_LIVE = 16                    # a turn whose end never came must not pile up
# Hard ceilings. A followed turn whose end is missed must
# not keep a card alive — and a push every four minutes — until the next
# restart: past MAX_ACTIVITY_S (longer than any wake's own bound but the two
# longest, which are well past "is he still on that?") it is taken down
# saying he lost track. MAX_UPDATES is the floor's most for that long
# (75 an hour) and counts keepalives.
MAX_ACTIVITY_S = 2.5 * 3600
MAX_UPDATES = 180
TOKEN_RECHECK_S = 30.0           # a card with no token is looked up this often, not every tick
SWEEP_MAX = 20                   # the most cards a restart pushes an end to

# When a turn has run long enough to be worth the lock screen. Most
# wakes end within half a minute. A start alerts, so an ordinary wake is not
# shown until it is plainly a long one; a pursuit check is the work the owner asked
# to see, so it shows sooner; his own chat turn shows once he has left.
WAKE_AFTER_ENV, WAKE_AFTER_S = "EDWARD_LIVE_WAKE_AFTER_S", 120.0
PURSUIT_AFTER_ENV, PURSUIT_AFTER_S = "EDWARD_LIVE_PURSUIT_AFTER_S", 60.0
CHAT_AFTER_ENV, CHAT_AFTER_S = "EDWARD_LIVE_CHAT_AFTER_S", 20.0

_TOKEN_RE = re.compile(r"[0-9a-f]{64,200}")
_ID_RE = re.compile(r"[A-Za-z0-9:_.\-]{1,120}")


def mode() -> str:
    """``off`` | ``working`` | ``on``, read per call; anything else is off."""
    raw = (os.getenv(MODE_ENV) or "").strip().lower()
    return raw if raw in MODES else "off"


def _now() -> datetime:
    """Aware UTC; tests pass ``now=`` instead."""
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> datetime:
    dt = dt or _now()
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _local_hour(now: Optional[datetime] = None) -> int:
    """The hour in the owner's zone (never the host's)."""
    from services.timezone_utils import utc_to_local

    return utc_to_local(_aware(now)).hour


def in_quiet_hours(now: Optional[datetime] = None) -> bool:
    """22:00–07:00 in the owner's zone. A clock that cannot be read is quiet."""
    try:
        from services import quiet_hours

        return quiet_hours.inside(int(_local_hour(now)))
    except Exception:  # noqa: BLE001 — fail closed: the lock screen stays dark
        return True


# ---------------------------------------------------------------- words --

def clean(text: Any, limit: int) -> str:
    """One line of at most ``limit`` characters: whitespace folded, cut on a
    word with "…" — never mid-word. Pure."""
    flat = " ".join(str(text if text is not None else "").split())
    if len(flat) <= limit:
        return flat
    cut = flat[: max(1, limit - 1)]
    if flat[len(cut)] != " " and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-—") + "…"


def line_for_tool(name: Any) -> str:
    """The line for a tool call, by the tool's exact name. Anything else — a
    custom MCP tool, a retired name, text that is not a name at all — is the
    generic line: what is not in the table is never shown. Pure."""
    return PHRASES.get(name, GENERIC_LINE) if isinstance(name, str) else GENERIC_LINE


def question_text(text: Any) -> str:
    """A question for the lock screen: one line inside the limit, and — fail
    closed — a fixed private sentence when it looks like it carries a secret
    or cannot be scanned."""
    line = clean(text, LIMITS["question"])
    try:
        from services import secret_scan

        known = secret_scan.known_secrets()
        if secret_scan.find_secrets(str(text or ""), known) or secret_scan.find_secrets(line, known):
            return PRIVATE_QUESTION
    except Exception:  # noqa: BLE001
        return PRIVATE_QUESTION
    return line or PRIVATE_QUESTION


def _safe_path(url: Any) -> str:
    """Where a tap goes: a path inside Edward's app, else Today."""
    u = str(url or "").strip()
    if u.startswith("/") and not u.startswith("//") and len(u) <= 200 and " " not in u:
        return u
    return "/today"


# ------------------------------------------------------------ an activity --

@dataclass
class Activity:
    """One Live Activity as Edward knows it. ``attributes()`` never change
    for its life; ``state()`` is what an update replaces."""
    id: str
    kind: str
    title: str
    url: str
    started_at: datetime
    phase: str
    line: str
    ref: Optional[str] = None
    steps: Optional[int] = None
    question: Optional[str] = None
    actions: Tuple[str, ...] = ()
    outcome: Optional[str] = None
    # Bookkeeping, never sent.
    last_sent_at: Optional[datetime] = field(default=None, compare=False)
    last_sent: Optional[Tuple[Any, ...]] = field(default=None, compare=False)
    ended_at: Optional[datetime] = field(default=None, compare=False)
    end_delivered: bool = field(default=False, compare=False)
    updates: int = field(default=0, compare=False)
    token_check_after: Optional[datetime] = field(default=None, compare=False)
    what: Optional[str] = field(default=None, compare=False)      # an approval's kind: send | other

    def attributes(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id, "kind": self.kind, "title": self.title, "url": self.url}
        if self.ref:
            out["ref"] = self.ref
        return out

    def state(self) -> Dict[str, Any]:
        """The content state. Dates are Unix seconds; a null is left out."""
        out: Dict[str, Any] = {"phase": self.phase, "line": self.line,
                               "started_at": int(_aware(self.started_at).timestamp())}
        if self.steps is not None:
            out["steps"] = int(self.steps)
        if self.question:
            out["question"] = self.question
        if self.actions:
            out["actions"] = list(self.actions)
        if self.outcome:
            out["outcome"] = self.outcome
        return out

    def fingerprint(self) -> Tuple[Any, ...]:
        return (self.phase, self.line, self.question, self.actions, self.outcome)

    def text(self) -> str:
        return self.outcome or self.question or self.line


def build_push(act: Activity, event: str, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The ActivityKit push for ``event`` on ``act`` — the contract's
    payloads. A start's alert has no sound: a working activity is not a ring,
    and a question's push already rang. Pure."""
    ts = int(_aware(now).timestamp())
    asking = act.kind == KIND_ASKING
    stale = int(_aware(act.started_at).timestamp() + ASK_TTL_S + 60) if asking else ts + STALE_AFTER_S
    if event == "start":
        alert = ({"title": act.title, "body": ASKING_ALERT_BODY} if asking
                 else {"title": "Edward", "body": f"{act.title}. {WORKING_ALERT_TAIL}"})
        return push_apns.build_live_payload(
            "start", act.state(), timestamp=ts, attributes_type=ATTRIBUTES_TYPE, attributes=act.attributes(),
            alert=alert, stale_date=stale, relevance_score=100 if asking else 50, input_push_token=True)
    if event == "end":
        return push_apns.build_live_payload(
            "end", act.state(), timestamp=ts, dismissal_date=ts + (ANSWER_DISMISS_S if asking else END_DISMISS_S))
    return push_apns.build_live_payload("update", act.state(), timestamp=ts, stale_date=stale)


# ------------------------------------------------------------ the limiter --

def update_floor_s(age_s: float) -> float:
    """The least time between two updates of one activity, by its age: 15 s
    for the first two minutes, 30 s to ten, then a minute. Pure."""
    if age_s < 120:
        return 15.0
    if age_s < 600:
        return 30.0
    return 60.0


def update_decision(act: Activity, now: datetime) -> str:
    """``send`` | ``keepalive`` | ``unchanged`` | ``too soon`` | ``update
    cap``. Pure."""
    since = (now - act.last_sent_at).total_seconds() if act.last_sent_at else None
    if act.fingerprint() == act.last_sent:
        if since is None or since < KEEPALIVE_S:
            return "unchanged"
        return "keepalive" if act.updates < MAX_UPDATES else "update cap"
    if act.updates >= MAX_UPDATES:
        return "update cap"
    if since is not None and 0 <= since < update_floor_s((now - _aware(act.started_at)).total_seconds()):
        return "too soon"
    return "send"


# ---------------------------------------------------------------- state --

_acts: Dict[str, Activity] = {}
_turns: Dict[str, "_Turn"] = {}
_tasks: set = set()       # work in flight (a start, an end, a followed turn)
_timers: set = set()      # sleepers (a question's time-to-live)


def _prune(now: datetime) -> None:
    for key in [k for k, a in _acts.items() if a.ended_at and (now - a.ended_at).total_seconds() > END_GRACE_S]:
        _acts.pop(key, None)
    live = [k for k, a in _acts.items() if a.ended_at is None]
    for key in live[:-MAX_LIVE] if len(live) > MAX_LIVE else []:
        _acts.pop(key, None)


def live_now() -> List[Dict[str, Any]]:
    """What Edward considers live right now — the app ends anything on the
    phone that is not here (``GET /api/push/live``). A chat turn that is
    being followed but not shown yet is listed ``pending``, so the app does
    not end the activity it started for it itself."""
    out = [{"id": a.id, "kind": a.kind, "state": "live", "content": a.state()}
           for a in _acts.values() if a.ended_at is None]
    shown = {a["id"] for a in out}
    out += [{"id": t.activity_id, "kind": KIND_WORKING, "state": "pending"}
            for t in _turns.values() if t.activity_id not in shown and t.source == "chat" and not t.done.is_set()]
    return out


# ------------------------------------------------------- tokens (the store) --

def normalize_token(raw: Any) -> Optional[str]:
    """An ActivityKit push token as lowercase hex, or ``None`` when it is
    not one. It goes into a URL path."""
    text = re.sub(r"[\s<>]", "", str(raw or "")).lower()
    return text if _TOKEN_RE.fullmatch(text) else None


_token = normalize_token


def valid_activity_id(raw: Any) -> bool:
    return isinstance(raw, str) and bool(_ID_RE.fullmatch(raw))


async def _native_row(session: Any, device_id: str) -> Any:
    from sqlalchemy import select

    from services.database import PushSubscriptionModel

    return (await session.execute(select(PushSubscriptionModel).where(
        PushSubscriptionModel.kind == push_apns.KIND, PushSubscriptionModel.device_id == device_id)
        .order_by(PushSubscriptionModel.created_at.desc()))).scalars().first()


async def save_start_token(device_id: Optional[str], token: Optional[str]) -> bool:
    """The phone's push-to-start token, kept on its device row; ``None``
    takes it away (Live Activities were turned off for the app). False when
    the token is not one or Edward does not know the phone — the app
    registers for push first. Called by ``PUT /api/push/live/start-token``."""
    device_id = (device_id or "").strip()
    value = _token(token) if token is not None else None
    if not device_id or (token is not None and value is None):
        return False
    from services.database import async_session

    async with async_session() as session:
        row = await _native_row(session, device_id)
        if row is None:
            return False
        row.live_start_token = value
        row.live_start_token_at = datetime.utcnow() if value else None
        await session.commit()
    return True


async def save_activity_token(device_id: Optional[str], activity_id: Optional[str], token: Optional[str]) -> bool:
    """One activity's update token on one phone: an upsert (ActivityKit
    changes the token when it likes — the new one replaces the old), or
    ``None`` to forget it (the activity ended or was swiped away there).
    False for a token that is not one or a phone Edward does not know."""
    device_id, activity_id = (device_id or "").strip(), (activity_id or "").strip()
    value = _token(token) if token is not None else None
    if not device_id or not _ID_RE.fullmatch(activity_id) or (token is not None and value is None):
        return False
    from sqlalchemy import delete, select

    from services.database import LiveActivityTokenModel, async_session

    now = datetime.utcnow()
    async with async_session() as session:
        if await _native_row(session, device_id) is None:
            return False
        mine = (LiveActivityTokenModel.device_id == device_id, LiveActivityTokenModel.activity_id == activity_id)
        if value is None:
            await session.execute(delete(LiveActivityTokenModel).where(*mine))
        else:
            rows = list((await session.execute(select(LiveActivityTokenModel).where(*mine))).scalars())
            for extra in rows[1:]:
                await session.delete(extra)
            if rows:
                rows[0].token, rows[0].updated_at = value, now
            else:
                session.add(LiveActivityTokenModel(device_id=device_id, activity_id=activity_id, token=value,
                                                   created_at=now, updated_at=now))
        # Leftovers: an activity cannot outlive twelve hours on the phone.
        await session.execute(delete(LiveActivityTokenModel).where(
            LiveActivityTokenModel.updated_at < now - timedelta(hours=24)))
        await session.commit()
    return True


async def _start_devices() -> List[Dict[str, Any]]:
    """The phones a Live Activity can be started on: a live native device,
    not one the owner muted, holding a push-to-start token."""
    from sqlalchemy import select

    from services.database import PushSubscriptionModel, async_session

    async with async_session() as session:
        rows = (await session.execute(select(PushSubscriptionModel).where(
            PushSubscriptionModel.kind == push_apns.KIND, PushSubscriptionModel.is_active.is_(True),
            PushSubscriptionModel.live_start_token.is_not(None)))).scalars().all()
    return [{"row_id": r.id, "device_id": r.device_id, "token": r.live_start_token, "topic": r.apns_topic,
             "environment": r.apns_env} for r in rows if r.muted is not True]


async def _update_tokens(activity_id: str) -> List[Dict[str, Any]]:
    """The update tokens for one activity — only through a live device row,
    so a phone that signed out is never pushed to."""
    from sqlalchemy import select

    from services.database import LiveActivityTokenModel, PushSubscriptionModel, async_session

    async with async_session() as session:
        rows = (await session.execute(
            select(LiveActivityTokenModel, PushSubscriptionModel)
            .join(PushSubscriptionModel, PushSubscriptionModel.device_id == LiveActivityTokenModel.device_id)
            .where(LiveActivityTokenModel.activity_id == activity_id,
                   PushSubscriptionModel.kind == push_apns.KIND,
                   PushSubscriptionModel.is_active.is_(True)))).all()
    return [{"row_id": t.id, "device_id": t.device_id, "token": t.token, "topic": d.apns_topic,
             "environment": d.apns_env} for t, d in rows]


async def _forget_start_token(row_id: str) -> None:
    from sqlalchemy import update

    from services.database import PushSubscriptionModel, async_session

    async with async_session() as session:
        await session.execute(update(PushSubscriptionModel).where(PushSubscriptionModel.id == row_id)
                              .values(live_start_token=None, live_start_token_at=None))
        await session.commit()


async def _forget_update_tokens(*, row_id: Optional[str] = None, activity_id: Optional[str] = None) -> None:
    from sqlalchemy import delete

    from services.database import LiveActivityTokenModel, async_session

    which = LiveActivityTokenModel.id == row_id if row_id else LiveActivityTokenModel.activity_id == activity_id
    async with async_session() as session:
        await session.execute(delete(LiveActivityTokenModel).where(which))
        await session.commit()


# ------------------------------------------------------------- the sends --

async def _record(act: Activity, event: str, sent: int, failed: int) -> None:
    """One ledger row per push. Never raises."""
    try:
        from services import push_ledger

        await push_ledger.record(
            source=f"live:{act.kind}", title=f"{event}: {act.title}"[:200], body=act.text(), url=act.url,
            tag=act.id, conversation_id=None, delivery_id=None, sent=sent, failed=failed, held_reason=None,
            transport="apns")
    except Exception as exc:  # noqa: BLE001
        logger.warning("live activity ledger write failed: %s", type(exc).__name__)


async def _push(act: Activity, event: str, targets: Sequence[Dict[str, Any]], now: datetime, *,
                start_tokens: bool = False) -> Dict[str, int]:
    """Send ``event`` to each target, drop what Apple calls dead, record it."""
    payload = build_push(act, event, now=now)
    stamp = int(now.timestamp())
    if event == "start":
        priority = 10
        expires = (push_apns.alert_expiry(now) if act.kind == KIND_ASKING else stamp + START_EXPIRY_S)
    elif event == "end":
        priority, expires = 10, stamp + END_EXPIRY_S
    else:
        priority, expires = 5, stamp + 60
    sent = failed = 0
    for target in targets:
        outcome = await push_apns.send_live(target["token"], payload, priority=priority, expires_at=expires,
                                            topic=target.get("topic"), environment=target.get("environment"))
        if outcome.ok:
            sent += 1
            continue
        failed += 1
        print(f"[live] {event} for {act.id} not delivered: {outcome.reason}")
        if outcome.deactivate:
            if start_tokens:
                await _forget_start_token(target["row_id"])
            else:
                await _forget_update_tokens(row_id=target["row_id"])
    await _record(act, event, sent, failed)
    return {"sent": sent, "failed": failed}


def _skipped(why: str) -> Dict[str, Any]:
    return {"sent": 0, "failed": 0, "skipped": why}


def _failed(what: str, exc: BaseException) -> Dict[str, Any]:
    logger.warning("live activity %s failed: %s: %s", what, type(exc).__name__, exc)
    return {"sent": 0, "failed": 0, "error": type(exc).__name__}


async def start(kind: str, *, activity_id: str, title: str, url: Optional[str] = "/today",
                line: Optional[str] = None, question: Optional[str] = None, actions: Sequence[str] = (),
                ref: Optional[str] = None, started_at: Optional[datetime] = None, quiet_exempt: bool = False,
                adopt_only: bool = False, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Put an activity on the owner's lock screen. Answers ``{"sent", "failed"}``
    and, when nothing was asked of Apple, ``"skipped": why``. An activity
    the app already started for itself (a chat turn's — it has registered
    an update token under this id) is adopted and brought up to date
    instead of started twice — but only when that update lands; a token
    that takes nothing is dropped and the activity is started properly.
    ``adopt_only`` stops short of that start (a chat turn the owner has not left
    yet). Never raises."""
    try:
        at = _aware(now)
        current = mode()
        if current == "off":
            return _skipped("off")
        if kind not in KINDS:
            return _skipped("unknown kind")
        if kind == KIND_ASKING and current != "on":
            return _skipped("asking is off")
        if not push_apns.is_ready():
            return _skipped("not configured")
        if not isinstance(activity_id, str) or not _ID_RE.fullmatch(activity_id):
            return _skipped("bad id")
        _prune(at)
        if activity_id in _acts and _acts[activity_id].ended_at is None:
            return _skipped("already live")
        asking = kind == KIND_ASKING
        act = Activity(
            id=activity_id, kind=kind, title=clean(title, LIMITS["title"]) or "Edward", url=_safe_path(url),
            started_at=_aware(started_at) if started_at else at, phase=kind,
            line=ASKING_LINE if asking else (clean(line, LIMITS["line"]) or THINKING_LINE),
            ref=(clean(ref, 80) or None) if ref is not None else None,
            question=question_text(question) if asking else None,
            actions=tuple(a for a in ACTIONS if a in tuple(actions or ())) if asking else ())
        leftover = await _update_tokens(activity_id)
        if leftover:
            # The app may already show it (it started the card itself as the owner
            # left). That is only true if an update actually lands: a row can
            # also be what is left of an earlier activity whose end never
            # reached the phone, and "adopting" that would leave this turn
            # invisible. So: send, and believe Apple.
            out = await _push(act, "update", leftover, at)
            if out["sent"]:
                act.last_sent_at, act.last_sent = at, act.fingerprint()
                _acts[activity_id] = act
                return {**out, "adopted": out["sent"]}
            await _forget_update_tokens(activity_id=activity_id)
        if adopt_only:
            return _skipped("not adopted")
        if not quiet_exempt and in_quiet_hours(at):
            return _skipped("quiet hours")
        devices = await _start_devices()
        if not devices:
            return _skipped("no start token")
        out = await _push(act, "start", devices, at, start_tokens=True)
        if out["sent"]:
            act.last_sent_at, act.last_sent = at, act.fingerprint()
            _acts[activity_id] = act
            print(f"[live] {kind} started: {act.id} · {act.title!r} → {out['sent']} device(s)")
        return out
    except Exception as exc:  # noqa: BLE001 — a Live Activity never fails its caller
        return _failed("start", exc)


async def update(activity_id: str, *, line: Optional[str] = None, steps: Optional[int] = None,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    """What the activity should say now. Sent only when it changed and the
    floor has passed; otherwise it waits and the latest wins — call again
    with nothing new (the followed turn's tick does) to flush it, or to
    send the keepalive. Never raises."""
    try:
        at = _aware(now)
        act = _acts.get(activity_id) if isinstance(activity_id, str) else None
        if act is None or act.ended_at is not None or mode() == "off":
            return _skipped("not live")
        if line is not None:
            act.line = clean(line, LIMITS["line"]) or act.line
        if steps is not None:
            act.steps = max(0, int(steps))
        verdict = update_decision(act, at)
        if verdict in ("unchanged", "too soon", "update cap"):
            return _skipped(verdict)
        if act.token_check_after is not None and at < act.token_check_after:
            return _skipped("no token yet")      # looked a moment ago; the token route flushes when one arrives
        tokens = await _update_tokens(activity_id)
        if not tokens:
            act.token_check_after = at + timedelta(seconds=TOKEN_RECHECK_S)
            return _skipped("no token yet")
        act.token_check_after = None
        out = await _push(act, "update", tokens, at)
        if out["sent"]:
            act.last_sent_at, act.last_sent = at, act.fingerprint()
            act.updates += 1
        return {**out, "keepalive": True} if verdict == "keepalive" else out
    except Exception as exc:  # noqa: BLE001
        return _failed("update", exc)


def update_cap_reached(activity_id: str) -> bool:
    """Has this activity sent all the updates it may (``MAX_UPDATES``)?"""
    act = _acts.get(activity_id)
    return act is not None and act.updates >= MAX_UPDATES


async def end(activity_id: str, *, phase: str = "done", outcome: Optional[str] = None,
              now: Optional[datetime] = None) -> Dict[str, Any]:
    """End it, saying what came of it. It is over on Edward's side at once;
    if the phone has not handed over the activity's token yet, the end goes
    when it does (``token_registered``). Never raises."""
    try:
        at = _aware(now)
        act = _acts.get(activity_id) if isinstance(activity_id, str) else None
        if act is None or act.ended_at is not None:
            return _skipped("not live")
        act.ended_at = at
        act.phase = phase if phase in PHASES and phase not in KINDS else "done"
        act.outcome = clean(outcome, LIMITS["outcome"]) or None
        act.actions = ()
        if act.kind == KIND_ASKING:
            act.line = ANSWERED_LINE
        else:
            act.line = FAILED_LINE if act.phase == "failed" else DONE_LINE
        return await _deliver_end(act, at)
    except Exception as exc:  # noqa: BLE001
        return _failed("end", exc)


async def _deliver_end(act: Activity, at: datetime) -> Dict[str, Any]:
    tokens = await _update_tokens(act.id)
    if not tokens:
        # The phone never handed over this activity's token (the app was not
        # running when the push started it). Wake the app with the silent
        # push it already answers: it asks what is live and ends the rest.
        # Best effort — that push has its own limiter — and never raises.
        push_apns.widget_changed(None)
        return _skipped("no token yet")
    out = await _push(act, "end", tokens, at)
    if out["sent"]:
        act.end_delivered = True
        await _forget_update_tokens(activity_id=act.id)
        print(f"[live] {act.kind} ended: {act.id} · {act.outcome!r}")
    return out


async def token_registered(activity_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The phone just handed over (or changed) this activity's update token:
    send what was waiting for it — the latest line, or the end. Never raises."""
    try:
        at = _aware(now)
        act = _acts.get(activity_id) if isinstance(activity_id, str) else None
        if act is None:
            return _skipped("not live")
        if act.ended_at is not None:
            if not act.end_delivered:
                return await _deliver_end(act, at)
            # ActivityKit hands over a last token a minute after the end
            #. Kept, it read as a live card at
            # the next restart. A chat's id is used again: a turn running
            # there has a new card, and this is its token.
            if not any(t.activity_id == activity_id for t in _turns.values()):
                await _forget_update_tokens(activity_id=activity_id)
            return _skipped("already ended")
        act.token_check_after = None
        return await update(activity_id, now=at)
    except Exception as exc:  # noqa: BLE001
        return _failed("token", exc)


# --------------------------------------------------------- after a restart --

async def _all_update_tokens() -> List[Dict[str, Any]]:
    """Every stored update token, with its phone's push details when that
    phone is still a live device (else it can only be cleared)."""
    from sqlalchemy import select

    from services.database import LiveActivityTokenModel, PushSubscriptionModel, async_session

    async with async_session() as session:
        tokens = list((await session.execute(
            select(LiveActivityTokenModel).order_by(LiveActivityTokenModel.updated_at.desc()).limit(500))).scalars())
        devices = {d.device_id: d for d in (await session.execute(select(PushSubscriptionModel).where(
            PushSubscriptionModel.kind == push_apns.KIND, PushSubscriptionModel.is_active.is_(True)))).scalars()}
    out = []
    for t in tokens:
        device = devices.get(t.device_id)
        out.append({"row_id": t.id, "activity_id": t.activity_id, "device_id": t.device_id, "token": t.token,
                    "created_at": t.created_at, "live": device is not None,
                    "topic": getattr(device, "apns_topic", None), "environment": getattr(device, "apns_env", None)})
    return out


async def _clear_update_tokens(row_ids: Sequence[str]) -> None:
    from sqlalchemy import delete

    from services.database import LiveActivityTokenModel, async_session

    if not row_ids:
        return
    async with async_session() as session:
        await session.execute(delete(LiveActivityTokenModel).where(LiveActivityTokenModel.id.in_(list(row_ids))))
        await session.commit()


async def _how_they_stood(activity_ids: Sequence[str]) -> Dict[str, str]:
    """What the records say of cards this process does not know: ``closed``
    (its end reached the phone), ``finished`` (the work ended, the card was
    never told) or ``lost`` (cut off, or nothing is known). Taking every one for
    lost would say "I restarted and lost track of this" over work that was done."""
    from sqlalchemy import select

    from services.database import PushLogModel, TurnLogModel, async_session

    out: Dict[str, str] = {}
    async with async_session() as session:
        for activity_id in activity_ids:
            last = (await session.execute(
                select(PushLogModel.title).where(PushLogModel.tag == activity_id, PushLogModel.source.like("live:%"),
                                                 PushLogModel.sent > 0)
                .order_by(PushLogModel.sent_at.desc()).limit(1))).scalar()
            closed = str(last or "").startswith("end: ")
            kind, _, ref = activity_id.partition(":")
            how = None
            if kind in ("wake", "chat"):
                mine = (TurnLogModel.id == ref if kind == "wake" else
                        (TurnLogModel.conversation_id == ref) & (TurnLogModel.source == "chat"))
                how = (await session.execute(select(TurnLogModel.outcome).where(mine)
                                             .order_by(TurnLogModel.started_at.desc()).limit(1))).scalar()
            done = how in ("completed", "exhausted")
            # A chat's card comes back with each turn there: an end in the
            # ledger may be the turn before's, so its last turn is asked too.
            if closed and (kind != "chat" or done):
                out[activity_id] = "closed"
            else:
                out[activity_id] = "finished" if done else "lost"
    return out


async def sweep_after_restart(now: Optional[datetime] = None) -> Dict[str, Any]:
    """What is live is this process's memory, so a restart orphans every
    card it had up: nothing would update it or take it down, and it would
    sit there until the phone's stale date and then until the owner opened the
    app. So, once after startup: every token row this process does not know
    whose card is still up is sent an ``end`` — work that was cut off says
    Edward restarted and lost track, work that had finished says so, a
    question says it is still on Today; a card that already had its end
    keeps it — and every such row is cleared, delivered or not. At most ``SWEEP_MAX`` cards are pushed to. Behind the
    flag; never raises."""
    try:
        if mode() == "off":
            return {"ended": 0, "cleared": 0, "skipped": "off"}
        at = _aware(now)
        mine = set(_acts) | {t.activity_id for t in _turns.values()}
        rows = [r for r in await _all_update_tokens() if r["activity_id"] not in mine]
        if not rows:
            return {"ended": 0, "cleared": 0}
        cards: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            cards.setdefault(row["activity_id"], []).append(row)
        ended = 0
        if push_apns.is_ready():
            swept = list(cards.items())[:SWEEP_MAX]
            stood = await _how_they_stood([activity_id for activity_id, _ in swept])
            for activity_id, targets in swept:
                targets = [t for t in targets if t["live"]]
                if not targets or stood[activity_id] == "closed":
                    continue
                finished = stood[activity_id] == "finished"
                asking = activity_id.startswith(("ask:", "approval:"))
                began = targets[0].get("created_at") or at
                act = Activity(id=activity_id, kind=KIND_ASKING if asking else KIND_WORKING, title="Edward",
                               url="/today", started_at=_aware(began), phase="done" if asking or finished else "failed",
                               line=ANSWERED_LINE if asking else DONE_LINE if finished else FAILED_LINE,
                               outcome=OUTCOME_STILL_WAITING if asking else OUTCOME_RESTARTED if not finished else
                               OUTCOME_ANSWERED if activity_id.startswith("chat:") else OUTCOME_FINISHED)
                try:
                    if (await _push(act, "end", targets, at))["sent"]:
                        ended += 1
                except Exception as exc:  # noqa: BLE001 — one card never costs the rest
                    logger.warning("live activity sweep could not end %s: %s", activity_id, type(exc).__name__)
        await _clear_update_tokens([r["row_id"] for r in rows])
        if ended or rows:
            print(f"[live] after the restart: ended {ended} card(s), cleared {len(rows)} token(s)")
        return {"ended": ended, "cleared": len(rows)}
    except Exception as exc:  # noqa: BLE001
        return {"ended": 0, "cleared": 0, **_failed("restart sweep", exc)}


def sweep_after_restart_soon() -> None:
    """``main.py``'s hook at the end of startup: fire-and-forget, so startup
    never waits on Apple or the database for it; nothing at all with the
    flag off; never raises."""
    try:
        if mode() != "off":
            _spawn(sweep_after_restart())
    except Exception as exc:  # noqa: BLE001
        logger.debug("live activity sweep hook failed: %s", exc)


# ------------------------------------------------------- following a turn --

def threshold_for(source: str, reason: Optional[str]) -> float:
    """How long a turn runs before it is worth the lock screen (seconds)."""
    def env(name: str, default: float) -> float:
        try:
            return max(0.0, float((os.getenv(name) or "").strip() or default))
        except ValueError:
            return default

    if source == "chat":
        return env(CHAT_AFTER_ENV, CHAT_AFTER_S)
    if reason == "pursuit":
        return env(PURSUIT_AFTER_ENV, PURSUIT_AFTER_S)
    return env(WAKE_AFTER_ENV, WAKE_AFTER_S)


@dataclass
class _Turn:
    key: str
    source: str
    reason: Optional[str]
    activity_id: str
    title: str
    url: str
    began: datetime
    threshold_s: float
    quiet_exempt: bool
    line: str = THINKING_LINE
    steps: int = 0
    final: Tuple[str, str] = ("done", OUTCOME_NOTHING)
    closing: Optional[str] = None        # his own last line for the card (``write_closing``)
    note_title: Optional[str] = None     # the note he left, when its title may be read there
    done: asyncio.Event = field(default_factory=asyncio.Event)


def _wake_reason() -> Optional[str]:
    try:
        from services.provenance_service import current_source_context

        reason = current_source_context().get("wake_reason")
        return reason.strip() if isinstance(reason, str) and reason.strip() else None
    except Exception:  # noqa: BLE001
        return None


def _follow(rec: Any) -> Optional[_Turn]:
    """The turn to follow, or ``None`` — which is the answer for everything
    but a wake whose reason is in ``TITLES`` and the owner's own chat turn."""
    key, source = getattr(rec, "id", None), getattr(rec, "source", None)
    if not isinstance(key, str) or not key or not isinstance(source, str):
        return None
    began = _now()
    if source == "mind":
        reason = _wake_reason()
        if reason not in TITLES:
            return None
        return _Turn(key=key, source=source, reason=reason, activity_id=f"wake:{key}"[:120], title=TITLES[reason],
                     url=glance_thought.wake_url(key), began=began, threshold_s=threshold_for(source, reason),
                     quiet_exempt=reason in OWNER_ASKED_REASONS)
    if source == "chat":
        conversation = getattr(rec, "conversation_id", None)
        if not isinstance(conversation, str) or not _ID_RE.fullmatch(f"chat:{conversation}"):
            return None
        return _Turn(key=key, source=source, reason=None, activity_id=f"chat:{conversation}", title=CHAT_TITLE,
                     url=f"/chat?c={conversation}", began=began, threshold_s=threshold_for(source, None),
                     quiet_exempt=True)
    return None


def _line_of(turn: _Turn) -> str:
    """What the card says now: a wake's latest thought that may be read on a
    lock screen, which stays up while its tools run ("Running a command…"
    says less than why); else the tool's phrase."""
    thought = glance_thought.for_turn(turn.key, LIMITS["line"]) if turn.source == "mind" else None
    return thought or turn.line


class NoCard(Exception):
    """His line did not go on the lock screen card; the message says why."""


def _current() -> Optional[_Turn]:
    """The followed turn this call runs inside, if there is one."""
    from services import turn_ledger

    return _turns.get(getattr(turn_ledger.current_turn(), "id", None))


def write_closing(text: Any) -> str:
    """The line this turn's card closes on, in Edward's own words ("32 steps, I left you a note" helps
    nobody). He may write it again; the last one stands. Returns the
    line as the card will say it. Raises ``NoCard`` when it cannot go."""
    turn = _current()
    if turn is None:
        raise NoCard(f"this turn has no card on {owner_name()}'s lock screen, so there is nothing to close")
    if turn.reason in glance_thought.PRIVATE_REASONS:
        raise NoCard("this wake is about somebody's message, so its card keeps its plain line")
    if not glance_thought.enabled():
        raise NoCard("your own lines on the lock screen are switched off (EDWARD_LIVE_THOUGHTS)")
    line = glance_thought.cut(glance_thought.glance_line(text), LIMITS["outcome"])
    if not line:
        raise NoCard("a lock screen lies face up on tables, and that reads as private (health, family, money, a "
                     "sum, a quotation, a number or an address). Say it without that part, or leave the plain line")
    turn.closing = line
    return line


def note_left(title: Any) -> None:
    """``tell_owner`` delivered a note Edward titled: with no closing line of
    his own, the card names it. Never raises."""
    try:
        turn = _current()
        if turn is None or turn.reason in glance_thought.PRIVATE_REASONS or not glance_thought.enabled():
            return
        room = LIMITS["outcome"] - len(OUTCOME_NOTE_TITLED.format(title=""))
        turn.note_title = glance_thought.cut(glance_thought.glance_line(title), room)
    except Exception as exc:  # noqa: BLE001 — the note is already delivered
        logger.debug("live activity note title failed: %s", exc)


def _outcome_for(turn: _Turn, rec: Any) -> Tuple[str, str]:
    """(phase, what came of it) for how the turn ended: the line he wrote for
    the card, else a fixed sentence from its outcome and which tools worked.
    A turn that did not finish, or left something waiting for the owner's OK, says
    that whatever he wrote."""
    how = getattr(rec, "outcome", None)
    if turn.source == "chat":
        if how in ("completed", "exhausted"):
            return "done", turn.closing or OUTCOME_ANSWERED
        return "failed", OUTCOME_LEFT if how == "stopped" else OUTCOME_UNFINISHED
    if how not in ("completed", "exhausted"):
        return "failed", OUTCOME_UNFINISHED
    worked = {t.get("n") for t in (getattr(rec, "tools", None) or []) if isinstance(t, dict) and t.get("ok")}
    if turn.reason == "speak":
        # One of two fixed sentences, and only by whether ``tell_owner`` worked:
        # a speak wake that decided to say nothing left nothing in the app,
        # and saying it did would be a claim that is not true.
        return "done", OUTCOME_SPEAK if "tell_owner" in worked else OUTCOME_NOTHING
    held = any(isinstance(t, dict) and t.get("held") for t in (getattr(rec, "tools", None) or []))
    if held:
        return "done", OUTCOME_HELD
    if turn.closing:
        return "done", turn.closing
    if "tell_owner" in worked:
        return "done", OUTCOME_NOTE_TITLED.format(title=turn.note_title) if turn.note_title else OUTCOME_NOTE
    if "send_message" in worked:
        return "done", OUTCOME_SENT
    return "done", OUTCOME_NOTHING


async def _app_left_since(began: datetime) -> bool:
    """Has a phone that can be started on said it went to the background
    since this turn began? (The app's one ``hidden`` beacon, which carries
    the same device id its push registration does.) A browser tab on the Mac
    going hidden is not the owner leaving the app."""
    from services import presence_service

    hidden = {getattr(b, "device_id", None) for b in presence_service.list_beacons()
              if getattr(b, "state", None) == "hidden"
              and _aware(getattr(b, "last_seen_at", None)) >= began - timedelta(seconds=2)}
    if not hidden:
        return False
    return any(d["device_id"] in hidden for d in await _start_devices())


async def _wait(turn: _Turn, seconds: float) -> bool:
    """True when the turn ended within ``seconds``."""
    try:
        await asyncio.wait_for(turn.done.wait(), timeout=max(0.0, seconds))
        return True
    except asyncio.TimeoutError:
        return False


async def _watch(turn: _Turn) -> None:
    """One followed turn, start to end. The hooks only write on ``turn``;
    every push for it is sent from here, so a turn that ends mid-start is
    still ended properly."""
    def outlived() -> bool:
        return (_now() - turn.began).total_seconds() > MAX_ACTIVITY_S

    try:
        if await _wait(turn, turn.threshold_s):
            return                                   # over before it was worth showing
        while True:
            if outlived():
                return                               # never shown, and no longer worth waiting on
            begin = dict(activity_id=turn.activity_id, title=turn.title, url=turn.url, line=_line_of(turn),
                         started_at=turn.began, quiet_exempt=turn.quiet_exempt)
            if turn.source == "chat" and not await _app_left_since(turn.began):
                # The owner is still looking at the app. The only card there can be
                # is one the app started itself: adopt it if its token takes
                # an update, and start nothing over his shoulder.
                if await _update_tokens(turn.activity_id):
                    if (await start(KIND_WORKING, adopt_only=True, **begin)).get("adopted"):
                        break
                if await _wait(turn, POLL_S):
                    return
                continue
            out = await start(KIND_WORKING, **begin)
            if not (out.get("sent") or out.get("adopted")):
                return                               # off, quiet hours, no phone: this turn is not shown
            break
        if turn.source == "mind":
            push_apns.widget_changed(None)           # the widget says it too (its own limiter)
        while not await _wait(turn, TICK_S):
            if outlived() or update_cap_reached(turn.activity_id):
                # Its end was missed, or it has said all it may: the card
                # comes down rather than sit there claiming work.
                turn.final = ("failed", OUTCOME_UNTRACKED)
                break
            await update(turn.activity_id, line=_line_of(turn), steps=turn.steps)
        phase, outcome = turn.final
        act = _acts.get(turn.activity_id)
        if act is not None:
            act.steps = turn.steps
        await end(turn.activity_id, phase=phase, outcome=outcome)
        if turn.source == "mind":
            glance_thought.reset()
            push_apns.widget_changed(None)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("live activity watch failed: %s: %s", type(exc).__name__, exc)
    finally:
        if _turns.get(turn.key) is turn:
            _turns.pop(turn.key, None)


def _spawn(coro: Any, *, timer: bool = False) -> Optional["asyncio.Task"]:
    """Fire-and-forget on the running loop; with no loop, nothing."""
    try:
        task = asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()
        return None
    bucket = _timers if timer else _tasks
    bucket.add(task)
    task.add_done_callback(bucket.discard)
    return task


def on_turn(hook: Any, rec: Any, *args: Any) -> None:
    """``turn_ledger``'s one hook: a turn began, a tool started or finished,
    the turn ended. Costs a dictionary lookup when Live Activities are off or
    the turn is not one that shows; reads a tool's *name* and nothing else of
    what the turn did; never raises."""
    try:
        if hook == "begin":
            if mode() == "off":
                return
            turn = _follow(rec)
            if turn is None:
                return
            while len(_turns) >= MAX_LIVE:
                # The oldest is let go to make room. It may well still be
                # running, so its card says he lost track — never "Done".
                evicted = _turns.pop(next(iter(_turns)))
                evicted.final = ("failed", OUTCOME_UNTRACKED)
                evicted.done.set()
            if _spawn(_watch(turn)) is not None:
                _turns[turn.key] = turn
            return
        turn = _turns.get(getattr(rec, "id", None)) if isinstance(getattr(rec, "id", None), str) else None
        if turn is None:
            return
        if hook == "tool_started":
            turn.line = line_for_tool(args[0] if args else None)
        elif hook == "tool_finished":
            turn.steps += 1
            turn.line = THINKING_LINE
        elif hook == "end":
            turn.final = _outcome_for(turn, rec)
            turn.done.set()
    except Exception as exc:  # noqa: BLE001 — the lock screen never breaks a turn
        logger.debug("live activity turn hook failed: %s", exc)


# ----------------------------------------------------------------- asking --

async def _ask(*, activity_id: str, ref: str, title: str, question: str, url: Optional[str],
               actions: Sequence[str], quiet_exempt: bool, what: Optional[str] = None) -> None:
    out = await start(KIND_ASKING, activity_id=activity_id, title=title, url=url, question=question,
                      actions=actions, ref=ref, quiet_exempt=quiet_exempt)
    if out.get("sent"):
        if activity_id in _acts:
            _acts[activity_id].what = what
        _spawn(_expire(activity_id), timer=True)


async def _expire(activity_id: str) -> None:
    """A question nobody answered comes down; it is still on Today."""
    try:
        await asyncio.sleep(ASK_TTL_S)
        await end(activity_id, phase="done", outcome=OUTCOME_STILL_WAITING)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.debug("live activity expiry failed: %s", exc)


_note_acts: Dict[str, str] = {}     # a Today note's id → the question's activity id


def note_dismissed(note_id: Any, also: Any = ()) -> None:
    """``POST /api/notes/{id}/dismiss``'s hook: the owner pressed Done on the note's
    card on Today, so the same question on the lock screen comes down.
    Never raises."""
    try:
        ids = [note_id, *(also or ())]
        for one in ids:
            activity_id = _note_acts.pop(one, None) if isinstance(one, str) else None
            if activity_id and activity_id in _acts and _acts[activity_id].ended_at is None:
                _spawn(end(activity_id, phase="answered", outcome=OUTCOME_SEEN))
    except Exception as exc:  # noqa: BLE001
        logger.debug("live activity note hook failed: %s", exc)


def note_pushed(*, title: Any, body: Any, message: Any, url: Any, ledger_id: Any,
                quiet_exempt: bool = False, note_id: Any = None) -> None:
    """``reach_service.tell_owner``'s hook, after a push that reached a device.
    When what Edward said asks a question, the question is held on the lock
    screen — **beside** the push, not instead of it: the push is the reach of
    record (the ledger, the PWA's standby, Done / Snooze) and the only one
    that rings. ``title`` and ``body`` are exactly what the push showed
    (already scanned, gated and, when sensitive, replaced); ``message`` is
    only asked whether it is a question. Fire-and-forget; never raises."""
    try:
        if mode() != "on" or not isinstance(ledger_id, str) or not ledger_id.strip():
            return
        from services.offer_grammar import asks_a_question

        if not (asks_a_question(str(message or "")) or asks_a_question(str(body or ""))):
            return
        ref = ledger_id.strip()
        activity_id = f"ask:{ref}"[:120]
        if isinstance(note_id, str) and note_id:
            # The push's full text is in a note on Today; Done there answers this.
            while len(_note_acts) >= 64:
                _note_acts.pop(next(iter(_note_acts)))
            _note_acts[note_id] = activity_id
        _spawn(_ask(activity_id=activity_id, ref=ref, title=str(title or "Edward"), question=str(body or ""),
                    url=url, actions=("done", "snooze", "open"), quiet_exempt=bool(quiet_exempt)))
    except Exception as exc:  # noqa: BLE001
        logger.debug("live activity ask hook failed: %s", exc)


def approval_question(tool_name: Any, args: Any) -> str:
    """What a held send's activity says: who it is for, never what it says."""
    from services import approvals_service

    call = approvals_service.structured_call(str(tool_name or ""), args)
    who = clean(call.get("recipient"), 40)
    channel = call.get("channel")
    if who and channel == "email":
        return f"An email to {who} is waiting for your OK. Nothing has been sent."
    if who and channel in ("imessage", "sms", "whatsapp", "message"):
        return f"A message to {who} is waiting for your OK. Nothing has been sent."
    return "Something I want to do is waiting for your OK. Nothing has been done."


_SEND_CHANNELS = frozenset({"imessage", "sms", "whatsapp", "message", "email"})
# What a decided approval's card says, by what was being approved — "Sent."
# is only ever said of a send that was delivered.
_DECIDED: Dict[str, Dict[str, str]] = {
    "send": {"denied": "Not sent.", "expired": "Expired. Nothing was sent."},
    "other": {"approved": "Approved.", "denied": "Declined. Nothing was done.",
              "expired": "Expired. Nothing was done."},
}


def approval_kind(tool_name: Any) -> str:
    """``send`` (a message or an email) or ``other`` (typing
    into a page, a hosted page …). Pure."""
    from services import approvals_service

    name = str(tool_name or "")
    return "send" if approvals_service.structured_call(name, {}).get("channel") in _SEND_CHANNELS else "other"


def approval_waiting(approval_id: Any, tool_name: Any, args: Any, pushed: Any) -> None:
    """``approvals_service.request``'s hook, after its push: the held send
    waits on the lock screen with "Don't send" and "Review" — never Approve.
    Only a send gets "Don't send" (the button's words would be wrong on
    anything else); every other approval gets "Review" alone.
    Nothing starts when the push did not reach a device (held for quiet
    hours, no device). Never raises."""
    try:
        if mode() != "on" or not isinstance(pushed, dict) or int(pushed.get("sent") or 0) <= 0:
            return
        aid = int(approval_id)
        if aid <= 0:
            return
        from services import approvals_service

        what = approval_kind(tool_name)
        _spawn(_ask(activity_id=f"approval:{aid}", ref=str(aid), title=approvals_service.decision_title(tool_name),
                    question=approval_question(tool_name, args),
                    url="/approvals",
                    actions=("deny", "open") if what == "send" else ("open",), quiet_exempt=False, what=what))
    except Exception as exc:  # noqa: BLE001
        logger.debug("live activity approval hook failed: %s", exc)


def approval_decided(approval_id: Any, result: Any) -> None:
    """The approval is over — the owner decided it (``approvals_service.decide``),
    or it expired unanswered (``expire_stale``) — so its card comes down,
    saying what happened in words that fit what it was. ``result`` carries
    ``status`` (``approved`` | ``denied`` | ``expired``), ``delivered`` and,
    when the caller has it, ``tool_name``. Never raises."""
    try:
        activity_id = f"approval:{int(approval_id)}"
        act = _acts.get(activity_id)
        if act is None or act.ended_at is not None:
            return
        result = result if isinstance(result, dict) else {}
        what = approval_kind(result["tool_name"]) if result.get("tool_name") else (act.what or "other")
        status = result.get("status") if result.get("status") in ("approved", "expired") else "denied"
        if what == "send" and status == "approved":
            outcome = "Sent." if result.get("delivered") else "Approved, but it didn't go through. Open me."
        else:
            outcome = _DECIDED[what][status]
        _spawn(end(activity_id, phase="answered", outcome=outcome))
    except Exception as exc:  # noqa: BLE001
        logger.debug("live activity decision hook failed: %s", exc)


def push_answered(ledger_id: Any, how: Any = None) -> None:
    """The push ledger's ack / snooze routes' hook: the owner answered the push —
    from the notification, the PWA or the activity's own button — so the
    question comes down everywhere. Never raises."""
    try:
        if not isinstance(ledger_id, str):
            return
        activity_id = f"ask:{ledger_id.strip()}"[:120]
        if activity_id not in _acts:
            return
        _spawn(end(activity_id, phase="answered", outcome=OUTCOME_SNOOZED if how == "snooze" else OUTCOME_SEEN))
    except Exception as exc:  # noqa: BLE001
        logger.debug("live activity answer hook failed: %s", exc)


# ------------------------------------------------------------------ tests --

async def drain(timeout: float = 5.0) -> None:
    """Tests: wait for the work in flight (not the sleepers) — bounded, so a
    followed turn a test never ended cannot hang its teardown."""
    for _ in range(50):
        pending = [t for t in _tasks if not t.done()]
        if not pending:
            return
        _done, late = await asyncio.wait(pending, timeout=timeout)
        if late:
            return


def reset_for_tests() -> None:
    for task in list(_tasks) + list(_timers):
        task.cancel()
    _tasks.clear()
    _timers.clear()
    _acts.clear()
    _turns.clear()
    _note_acts.clear()
