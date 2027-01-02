"""
Scheduler service for Edward.

Runs an in-process asyncio loop that polls for due scheduled events
and executes them by invoking Edward's chat_with_memory() path.

Each event creates a new visible conversation (with title from event
description) so users can click the push notification to see Edward's
response. The [SCHEDULED EVENT] trigger message is filtered out in the
conversations router so only Edward's response is visible.
"""

import asyncio
import inspect
import os
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Set, Tuple
import json
import traceback
import uuid
from datetime import datetime, timedelta, timezone

from services.scheduled_events_service import (
    get_due_events,
    mark_event_completed,
    mark_event_failed,
    recover_stale_processing_events,
)
from services.timezone_utils import now_local, format_local, current_tz_name, tz_label
from services.owner import owner_name, owner_text

_scheduler_task: asyncio.Task | None = None
_POLL_INTERVAL_SECONDS = 30
# An event booked for the next moment runs then, not at the next look
# (somebody waiting for a text should not wait for the poll). Set by ``look_by``, in the process that runs the loop only.
_sooner: asyncio.Event | None = None
_loop: asyncio.AbstractEventLoop | None = None
# Backstop for events orphaned in 'processing' by an in-process crash
# (asyncio.gather used to swallow the exception, so mark_event_failed never
# ran). Run only while no event is in flight: see _recover_stale_if_idle.
_STALE_PROCESSING_SECONDS = 1800

# The poll never waits on work. Each due event
# runs as its own tracked task with its own bound; the loop moves on, or
# one pulse stuck on a hung calendar call would stop every reminder, tick
# and ``wake_me`` behind it. An ordinary event gets an hour (events do real work); the pulse
# and the wakes are bounded by their own timeouts, with this as a backstop
# above them.
EVENT_TIMEOUT_SECONDS = 3600
_EVENT_BACKSTOP_MARGIN_SECONDS = 120
# The ``*/5`` sweep is code only (the late-dose check and the noticing
# upkeep): two minutes is far above a healthy pass.
SWEEP_TIMEOUT_SECONDS = 120
# The nightly's turn: 600 s on a weekday, 900 s on Sunday (decay and the
# week's reflection). The backstop is sized for the longer one.
NIGHTLY_MAX_TIMEOUT_SECONDS = 900
_inflight: Dict[str, asyncio.Task] = {}

# A boot step that fails (Postgres still starting) is retried with backoff
# instead of leaving the scheduler dead for the process lifetime.
BOOT_RETRY_INITIAL_SECONDS = 10.0
BOOT_RETRY_MAX_SECONDS = 300.0

# Liveness the watchdog can see: the loop stamps this file after every
# successful poll. scripts/health_check.sh reads its mtime; the old check
# read the backend log's, which the /screen pollers keep fresh regardless.
DEFAULT_LIVENESS_PATH = "~/.edward-health/scheduler.alive"
_liveness_error_logged = False
_tz_warned = False


def _reset_for_tests() -> None:
    """Tests: forget in-flight events, the liveness error and the tz warning."""
    global _liveness_error_logged, _tz_warned, _paused_maybe
    _paused_maybe = False
    for task in list(_inflight.values()):
        task.cancel()
    _inflight.clear()
    _liveness_error_logged = False
    _tz_warned = False


def inflight_event_ids() -> Set[str]:
    """Events this process is executing right now."""
    return {eid for eid, task in _inflight.items() if not task.done()}


def event_route(meta: Any) -> Optional[str]:
    """Where an event's metadata sends it: ``pulse``, ``mind_wake``,
    ``wakeup_tick``, ``proactive_sweep``, ``retired`` (the
    surplus queue's tick: a leftover row is cancelled, never run as an
    ordinary turn), or None for an ordinary (legacy) event turn. Pure."""
    if not isinstance(meta, dict):
        return None
    kind = meta.get("type")
    if kind in ("expression_pulse", "widget_refresh"):
        return "pulse"
    if kind == "mind_wake":
        return "mind_wake"
    if kind == "script_job":
        return "script_job"
    if kind == "wakeup_tick":
        return "wakeup_tick"
    if kind == "proactive_sweep":
        return "proactive_sweep"
    if kind == "surplus_tick":
        return "retired"
    return None


def _event_meta(event) -> Any:
    raw = getattr(event, "event_metadata", None)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def event_timeout_for(meta: Any) -> float:
    """The bound on one event's execution. Pure."""
    route = event_route(meta)
    if route in (None, "retired"):
        return EVENT_TIMEOUT_SECONDS
    if route == "proactive_sweep":
        return SWEEP_TIMEOUT_SECONDS
    if route == "script_job":
        from services.computer.shell import DEFAULT_TIMEOUT_S

        return DEFAULT_TIMEOUT_S + 120
    from services.mind_service import PACK_TIMEOUT_SECONDS, wake_timeout_for

    reason = "surfaces" if route == "pulse" else (
        "self" if route == "mind_wake" else wake_reason_for_tick(meta.get("kind")))
    turn = wake_timeout_for(reason)
    if reason == "nightly":
        turn = max(turn, NIGHTLY_MAX_TIMEOUT_SECONDS)
    return max(EVENT_TIMEOUT_SECONDS, turn + PACK_TIMEOUT_SECONDS + _EVENT_BACKSTOP_MARGIN_SECONDS)


def boot_retry_delay(attempt: int) -> float:
    """Seconds before boot attempt ``attempt + 1``: doubling, capped. Pure."""
    return min(BOOT_RETRY_MAX_SECONDS, BOOT_RETRY_INITIAL_SECONDS * (2 ** max(0, attempt - 1)))


def liveness_path() -> Path:
    """``EDWARD_SCHEDULER_ALIVE_PATH``, else ``~/.edward-health/scheduler.alive``."""
    return Path(os.path.expanduser(os.environ.get("EDWARD_SCHEDULER_ALIVE_PATH") or DEFAULT_LIVENESS_PATH))


def stamp_liveness(now: Optional[datetime] = None) -> bool:
    """Write the poll's ISO time to the liveness file. Never raises; the
    first failure is printed once so a broken stamp is not silent."""
    global _liveness_error_logged
    path = liveness_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((now or datetime.now(timezone.utc)).isoformat() + "\n")
        return True
    except Exception as exc:  # noqa: BLE001
        if not _liveness_error_logged:
            _liveness_error_logged = True
            print(f"Scheduler: WARNING could not stamp liveness at {path}: {exc}")
        return False


# ---- the user's zone vs the host's ------------------------------------
#
# Commit 0f4396a found settings.timezone at America/Los_Angeles on a
# Central-time host Mac. Cron times are read in the user zone since then, so a
# stale setting now means the 07:00 wake fires at 09:00 Central. The guard
# warns once at start and the health report shows both; it never changes
# the setting (the Locale panel does that).

def host_timezone_name() -> Optional[str]:
    """The host's IANA zone: ``TZ``, else ``/etc/localtime``'s target (macOS
    and Linux), else ``/etc/timezone``. None when it cannot be told."""
    tz = (os.environ.get("TZ") or "").strip().lstrip(":")
    if tz:
        return tz
    try:
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in target:
            return target.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    try:
        with open("/etc/timezone") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def timezone_mismatch(user_tz: Optional[str], host_tz: Optional[str], *, at: datetime) -> bool:
    """Do the two zones disagree on the UTC offset now or half a year from
    now (so a DST-only difference counts)? Names that differ but agree
    (US/Central vs America/Chicago) do not. An unknown host is no mismatch.
    Pure."""
    if not user_tz or not host_tz:
        return False
    from zoneinfo import ZoneInfo

    try:
        u, h = ZoneInfo(user_tz), ZoneInfo(host_tz)
    except Exception:  # noqa: BLE001
        return user_tz != host_tz
    for days in (0, 182):
        t = at + timedelta(days=days)
        if t.astimezone(u).utcoffset() != t.astimezone(h).utcoffset():
            return True
    return False


def timezone_config(user_tz: Optional[str], host_tz: Optional[str], *, at: Optional[datetime] = None) -> Dict[str, Any]:
    """``{timezone, host_timezone, mismatch}`` for the health report. Pure."""
    return {"timezone": user_tz, "host_timezone": host_tz,
            "mismatch": timezone_mismatch(user_tz, host_tz, at=at or datetime.now(timezone.utc))}


async def _settings_timezone() -> Optional[str]:
    from services.settings_service import get_settings
    return getattr(await get_settings(), "timezone", None)


async def current_timezone_config() -> Dict[str, Any]:
    """The live ``timezone_config`` (reads the settings row)."""
    try:
        user_tz = await _settings_timezone()
    except Exception:  # noqa: BLE001
        user_tz = current_tz_name()
    return timezone_config(user_tz, host_timezone_name())


async def check_timezone() -> Dict[str, Any]:
    """Compare ``settings.timezone`` with the host zone; warn once if they
    differ. Called by ``start_scheduler``. Never changes the setting."""
    global _tz_warned
    cfg = await current_timezone_config()
    if cfg["mismatch"] and not _tz_warned:
        _tz_warned = True
        print(f"Scheduler: WARNING settings.timezone is {cfg['timezone']} but this host runs on "
              f"{cfg['host_timezone']}. Every cron time (the 03:00 nightly, reminders) is read in "
              f"{cfg['timezone']}. If that is not where the owner is, fix it in Settings → Locale.")
    return cfg


# The one fixed wake (proactivity rebuild): the silent 03:00
# nightly reflection — his sleep — in the owner's zone like every cron.
# Proactivity is noticing, not a schedule — the 07:00 morning, 18:00
# evening and Sunday 09:00 reflect ticks (mind rebuild Phases 3 and 7) are
# retired and their live rows cancelled at boot; the nightly runs the
# reflection on Sundays.
#
# He paces himself: there is no free-time tick. Every wake picks its own
# next look (``wake_me``);
# the only floor is ``services/wake_floor.py``, run by the ``*/5`` sweep — a
# dead-man's switch that asks for one ``free`` wake when he has none
# pending and has not woken on his own for ``EDWARD_WAKE_FLOOR_HOURS``.
WAKEUP_TICKS: tuple[tuple[str, str], ...] = (
    ("nightly", "0 3 * * *"),
)
RETIRED_WAKEUP_KINDS: tuple[str, ...] = (
    "morning_briefing", "evening_briefing", "stale_thread_check", "push_outcome_check",
    "midday_pulse", "location_pulse",
    "morning", "evening", "reflect",
    # self-paced waking replaced the 13:00 free tick.
    "free",
)
# Old kinds keep their reason so history renders.
_TICK_TO_REASON = {"morning": "morning", "morning_briefing": "morning", "evening": "evening",
                   "evening_briefing": "evening", "reflect": "reflect", "nightly": "nightly", "free": "free"}
# What the surfaces pulse is asked after the nightly (the screens wake to it).
NIGHTLY_PULSE_EXTRA = ("The nightly reflection just ran. Set the morning scene: what the widget, the household "
                       "screen and your screen on this Mac should show when the house wakes up.")


def is_retired_wakeup_seed(meta: Optional[dict]) -> bool:
    """A wake-up tick row from before the mind must be cancelled, or it
    keeps firing next to the new one."""
    if not isinstance(meta, dict) or meta.get("type") != "wakeup_tick":
        return False
    return meta.get("kind") in RETIRED_WAKEUP_KINDS


def wake_reason_for_tick(kind: Optional[str]) -> str:
    """Which wake a tick row invites; an unknown kind is a manual wake."""
    return _TICK_TO_REASON.get(kind or "", "manual")


async def _already_seeded(session, cron: str, etype: str, kind: Optional[str] = None) -> bool:
    """Is this seed's row there already? One held for credit is: it fires
    when credit is back (a restart during the outage seeded a
    second nightly beside the paused one, and both then ran every night).
    Copies of one seed are folded into the oldest, which has the history."""
    from sqlalchemy import select
    from services.database import ScheduledEventModel
    from services.scheduled_events_service import LIVE_STATUSES, _utcnow

    rows = (await session.execute(
        select(ScheduledEventModel).where(
            ScheduledEventModel.recurrence_pattern == cron,
            ScheduledEventModel.status.in_(LIVE_STATUSES),
        ).order_by(ScheduledEventModel.created_at.asc(), ScheduledEventModel.id.asc())
    )).scalars().all()
    seeds = []
    for r in rows:
        meta = _event_meta(r)
        if isinstance(meta, dict) and meta.get("type") == etype and (kind is None or meta.get("kind") == kind):
            seeds.append(r)
    for copy in seeds[1:]:
        copy.status = "cancelled"
        copy.updated_at = _utcnow()
    if len(seeds) > 1:
        await session.commit()
        print(f"Scheduler: cancelled {len(seeds) - 1} newer copy(ies) of {kind or etype} "
              f"({', '.join(c.id for c in seeds[1:])}); kept {seeds[0].id}")
    return bool(seeds)


async def _ensure_wakeup_events() -> None:
    """Idempotently register the nightly wake and the cron seeds, and cancel
    the retired tick kinds (the pre-mind ones and, the
    morning, evening and Sunday-reflect ticks), held for credit or not. The
    same rows whatever ``EDWARD_PROACTIVITY`` says: the flag is a runtime
    switch, never a reseed."""
    from sqlalchemy import select
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import LIVE_STATUSES, _next_cron_utc, _utcnow

    try:
        async with async_session() as session:
            rows = (await session.execute(
                select(ScheduledEventModel).where(ScheduledEventModel.status.in_(LIVE_STATUSES))
            )).scalars().all()
            retired = 0
            for r in rows:
                try:
                    if is_retired_wakeup_seed(json.loads(r.event_metadata or "{}")):
                        r.status = "cancelled"
                        retired += 1
                except (json.JSONDecodeError, TypeError):
                    continue
            if retired:
                await session.commit()
                print(f"Scheduler: retired {retired} pre-mind wake-up tick(s)")
    except Exception as exc:
        print(f"Scheduler: could not retire old wake-up ticks: {exc}")

    defaults = [(kind, cron, f"{kind.capitalize()} wake — the mind decides") for kind, cron in WAKEUP_TICKS]
    for kind, cron, description in defaults:
        try:
            async with async_session() as session:
                if await _already_seeded(session, cron, "wakeup_tick", kind):
                    continue
                next_fire = _next_cron_utc(cron, _utcnow())
                row = ScheduledEventModel(
                    id=str(uuid.uuid4()),
                    description=description,
                    scheduled_at=next_fire,
                    next_fire_at=next_fire,
                    recurrence_pattern=cron,
                    status="pending",
                    created_by="edward",
                    event_metadata=json.dumps(
                        {"type": "wakeup_tick", "kind": kind}
                    ),
                )
                session.add(row)
                await session.commit()
            print(f"Scheduler: registered wakeup tick {kind} (cron={cron})")
        except Exception as exc:
            print(f"Scheduler: failed to register wakeup tick {kind}: {exc}")

    await _seed_extra_cron_events()

# Non-LLM maintenance events the scheduler keeps alive. (type, cron)
# The pulse tick is cheap (signals only) and change-only:
# a model turn runs only when a surface's inputs moved — see
# expression_service.should_pulse. The sweep is code only:
# the late-dose check (care_watch) and the noticing upkeep, no model call.
# The surplus queue's */10 tick is retired (RETIRED_CRON_EVENTS).
PULSE_CRON = "*/15 * * * *"
SWEEP_CRON = "*/5 * * * *"
EXTRA_CRON_EVENTS: tuple[tuple[str, str], ...] = (
    ("expression_pulse", PULSE_CRON),
    ("proactive_sweep", SWEEP_CRON),
)
_SEED_DESCRIPTIONS = {
    "expression_pulse": "expression_pulse — Edward decides what his widget and the household screen show",
    "proactive_sweep": "proactive_sweep — Edward's checks: a late dose, things he's holding, what came of what he said",
}


def seed_description(etype: str) -> str:
    return _SEED_DESCRIPTIONS.get(etype, f"{etype} — Edward's own maintenance")


def is_stale_cron_seed(meta_type: Optional[str], recurrence_pattern: Optional[str]) -> bool:
    """Any seeded cron row on a schedule its seed no longer has."""
    for etype, cron in EXTRA_CRON_EVENTS:
        if meta_type == etype:
            return (recurrence_pattern or "") != cron
    return False


# Event types that used to be seeded and must not keep firing: the
# deterministic widget composer, and the surplus queue's tick.
RETIRED_CRON_EVENTS: tuple[str, ...] = ("widget_refresh", "surplus_tick")


async def _seed_extra_cron_events() -> None:
    from sqlalchemy import select
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import LIVE_STATUSES, _next_cron_utc, _utcnow

    # Retire old seeds first so a renamed job does not run twice.
    try:
        async with async_session() as session:
            rows = (await session.execute(
                select(ScheduledEventModel).where(ScheduledEventModel.status.in_(LIVE_STATUSES))
            )).scalars().all()
            retired = 0
            for r in rows:
                try:
                    meta = _event_meta(r)
                    _mtype = meta.get("type") if isinstance(meta, dict) else None
                    if _mtype in RETIRED_CRON_EVENTS or is_stale_cron_seed(_mtype, r.recurrence_pattern):
                        r.status = "cancelled"
                        retired += 1
                except (json.JSONDecodeError, TypeError):
                    continue
            if retired:
                await session.commit()
                print(f"Scheduler: retired {retired} old cron event(s) ({', '.join(RETIRED_CRON_EVENTS)})")
    except Exception as exc:
        print(f"Scheduler: could not retire old cron events: {exc}")

    for etype, cron in EXTRA_CRON_EVENTS:
        try:
            async with async_session() as session:
                if await _already_seeded(session, cron, etype):
                    continue
                next_fire = _next_cron_utc(cron, _utcnow())
                session.add(ScheduledEventModel(
                    id=str(uuid.uuid4()),
                    description=seed_description(etype),
                    scheduled_at=next_fire,
                    next_fire_at=next_fire,
                    recurrence_pattern=cron,
                    status="pending",
                    created_by="edward",
                    event_metadata=json.dumps({"type": etype}),
                ))
                await session.commit()
            print(f"Scheduler: registered {etype} (cron={cron})")
        except Exception as exc:
            print(f"Scheduler: could not seed {etype}: {exc}")


async def _boot() -> bool:
    """The start-up steps: reclaim what the previous process stranded in
    'processing' (nothing can legitimately be executing at process start)
    and seed the ticks. False when a step failed; never raises."""
    try:
        recovered = await recover_stale_processing_events(stale_after_seconds=0)
        if recovered:
            print(f"Scheduler: recovered {recovered} event(s) orphaned in 'processing'")
        await _ensure_wakeup_events()
        await _resume_paused_at_boot()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"Scheduler: boot step failed ({type(exc).__name__}: {exc}) — retrying with backoff")
        return False


def look_by(when: datetime) -> bool:
    """Look for due events at ``when`` (aware, or naive UTC) if that comes
    before the next look; True when the loop will. From any thread."""
    if _sooner is None or _loop is None or _scheduler_task is None or _scheduler_task.done():
        return False
    at = when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)
    delay = (at - datetime.now(timezone.utc)).total_seconds()
    if delay >= _POLL_INTERVAL_SECONDS:
        return False
    # A hair after it: the look takes what is due by its own clock.
    _loop.call_soon_threadsafe(_loop.call_later, max(0.0, delay) + 0.05, _sooner.set)
    return True


async def _until_next_look() -> None:
    try:
        await asyncio.wait_for(_sooner.wait(), timeout=_POLL_INTERVAL_SECONDS)
    except asyncio.TimeoutError:
        pass
    _sooner.clear()


async def start_scheduler() -> None:
    """Start the scheduler polling loop. Never leaves it dead: a failing
    boot step is retried by the loop with backoff."""
    global _scheduler_task, _sooner, _loop
    if _scheduler_task is not None:
        return
    _sooner, _loop = asyncio.Event(), asyncio.get_running_loop()
    try:
        await check_timezone()
    except Exception as exc:  # noqa: BLE001
        print(f"Scheduler: timezone check skipped: {exc}")
    booted = await _boot()
    _scheduler_task = asyncio.create_task(_scheduler_loop(booted=booted))
    print(f"Scheduler started (polling every {_POLL_INTERVAL_SECONDS}s)"
          + ("" if booted else " — boot will be retried before the first poll"))


async def stop_scheduler() -> None:
    """Stop the scheduler polling loop and the events it is running (an
    interrupted event stays 'processing' and is reclaimed at next start)."""
    global _scheduler_task
    tasks = [t for t in _inflight.values() if not t.done()]
    if _scheduler_task is not None:
        tasks.append(_scheduler_task)
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    _inflight.clear()
    if _scheduler_task is not None:
        _scheduler_task = None
        print("Scheduler stopped")


async def _scheduler_loop(booted: bool = True) -> None:
    """Main polling loop — runs forever until cancelled.

    Until the boot steps succeed the loop only retries them (with backoff)
    and does not poll or stamp liveness: polling first could hand this
    process's own claimed events to a late start-up reclaim, and a
    scheduler that cannot boot must look dead to the watchdog."""
    attempt = 0
    while not booted:
        attempt += 1
        await asyncio.sleep(boot_retry_delay(attempt))
        booted = await _boot()
        if booted:
            print(f"Scheduler: boot succeeded on retry {attempt}; polling now")
    while True:
        try:
            await _recover_stale_if_idle()
            await _process_due_events()
            stamp_liveness()
        except Exception as e:
            print(f"Scheduler poll error: {e}")
        await _until_next_look()


async def _recover_stale_if_idle() -> int:
    """The backstop for events stranded in 'processing', run only while this
    process is executing none. The poll no longer waits for events, so the
    pass would otherwise run beside them — and ``updated_at`` comes from
    the server's ``now()``, which lands in the session's zone: on a Postgres
    whose timezone is not UTC a row claimed a second ago looks hours old
    and would be failed or re-armed mid-flight. Every event this process
    runs is bounded well under ``_STALE_PROCESSING_SECONDS`` and marked on
    any exit, so with nothing in flight a 'processing' row is an orphan."""
    if inflight_event_ids():
        return 0
    recovered = await recover_stale_processing_events(stale_after_seconds=_STALE_PROCESSING_SECONDS)
    if recovered:
        print(f"Scheduler: recovered {recovered} stale 'processing' event(s)")
    return recovered


# Code-only routes run whatever the credit: the sweep (care alerts, the
# outbox), Edward's scripts; the pulse keeps its own hourly skip
# (expression_service). Retired seeds are cancelled as ever.
CREDIT_EXEMPT_ROUTES = frozenset({"proactive_sweep", "script_job", "pulse", "retired"})
# Set when this process paused an event; a fresh process cannot know the
# credit was out, so its boot resumes any row a previous one paused.
_paused_maybe = False


def pauses_for_credit(event) -> bool:
    """Does this event wait while the Claude credit is out? Every event that
    runs a model turn does — a wake, the nightly, an ordinary event, the owner's
    too (or what they asked for would fail all day and lapse);
    code-only routes do not, nor a wake whose legwork is an open model's
    (``mind_service.legwork_goes_on``)."""
    meta = _event_meta(event)
    if event_route(meta) == "mind_wake":
        from services.mind_service import legwork_goes_on

        return not legwork_goes_on("self", meta)
    return event_route(meta) not in CREDIT_EXEMPT_ROUTES


async def _resume_if_credit_back() -> int:
    global _paused_maybe
    from services import llm_spend

    if not _paused_maybe or llm_spend.credit_out():
        return 0
    from services.scheduled_events_service import resume_credit_paused

    n = await resume_credit_paused()
    _paused_maybe = False
    if n:
        print(f"Scheduler: credit is back — {n} paused event(s) fire once now")
    return n


async def _resume_paused_at_boot() -> int:
    """At start: the credit episode was this process's predecessor's, so
    every paused row is due once now (a still-empty account pauses it
    again at the first failure)."""
    from services.scheduled_events_service import resume_credit_paused

    n = await resume_credit_paused()
    if n:
        print(f"Scheduler: {n} event(s) paused for credit by the last process fire once now")
    return n


async def _process_due_events() -> None:
    """Fetch due events and start each as its own tracked task. Returns at
    once: the loop never waits for an event to finish. While the Claude
    credit is out, Edward's own model work is paused, not fired."""
    global _paused_maybe
    from services import llm_spend

    await _resume_if_credit_back()
    events = await get_due_events()
    if not events:
        return

    if llm_spend.credit_out():
        held = [e for e in events if pauses_for_credit(e)]
        if held:
            from services.scheduled_events_service import pause_for_credit

            await pause_for_credit([e.id for e in held])
            _paused_maybe = True
            print(f"Scheduler: credit is out — {len(held)} event(s) paused, not fired")
            ids = {e.id for e in held}
            events = [e for e in events if e.id not in ids]
        if not events:
            return

    print(f"Scheduler: {len(events)} due event(s) found")
    for event in events:
        running = _inflight.get(event.id)
        if running is not None and not running.done():
            # Still executing from an earlier poll (a stale-recovery re-arm
            # made it due again): never run the same event twice at once.
            print(f"Scheduler: event {event.id} is still running — not dispatching it again")
            continue
        _dispatch(event)


def _dispatch(event) -> asyncio.Task:
    task = asyncio.create_task(_run_event(event))
    _inflight[event.id] = task

    def _forget(t: asyncio.Task, event_id: str = event.id) -> None:
        if _inflight.get(event_id) is t:
            _inflight.pop(event_id, None)

    task.add_done_callback(_forget)
    return task


async def _run_event(event) -> None:
    """One event under its bound. An overrun is a failed event (a recurring
    one advances to its next fire), recorded in the ledger.

    An ordinary event takes its thread before the clock starts
    (``_take_event_thread``): the bound is for the event's own turn, not
    for the turn ahead of it in the thread (review of batch B).
    A reminder falling back to ``edward-mind`` during the Sunday reflection
    (900 s) used to wait for the thread inside its 600 s, be cancelled, and
    be written "timed out after 600s" — lost, and labelled as having run.
    """
    from services import thread_turns

    meta = _event_meta(event)
    bound = event_timeout_for(meta)
    slot = await _take_event_thread(event) if event_route(meta) is None else None
    try:
        # Marked held for the whole event, so its turn (and its error note)
        # runs in the thread it already holds rather than waiting on it.
        with thread_turns.holding(slot.conversation_id if slot is not None else None):
            await asyncio.wait_for(_execute_event(event), timeout=bound)
    except asyncio.TimeoutError:
        print(f"Scheduler: Event {event.id} ran past {bound:g}s — marked failed")
        try:
            await mark_event_failed(event.id, f"timed out after {bound:g}s")
        except Exception as exc:  # noqa: BLE001
            print(f"Scheduler: could not mark {event.id} failed: {exc}")
        _record_event_outcome(event, "failed", 1, error=TimeoutError(f"timed out after {bound:g}s"))
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"Scheduler: Event {event.id} crashed outside its own handling: {exc}")
        try:
            await mark_event_failed(event.id, f"{type(exc).__name__}: {exc}"[:1000])
        except Exception as mark_exc:  # noqa: BLE001
            print(f"Scheduler: could not mark {event.id} failed: {mark_exc}")
    finally:
        if slot is not None:
            slot.release()


async def _take_event_thread(event):
    """Wait for an ordinary event's thread and hold it (``thread_turns``),
    or None when the thread cannot be read — then ``_execute_event`` reads
    it again inside its own handling, which marks the event failed.

    Routed events are not taken here: a wake takes ``thread_lock`` itself.
    """
    from services import thread_turns

    return await thread_turns.acquire(event_turn_thread(event), "scheduled_event")


async def _event_conversation_id(event) -> str:
    """The thread an ordinary event fires in (``event_thread``), reading
    the source of the thread that made it."""
    from services.conversation_service import get_conversation

    source = None
    if getattr(event, "conversation_id", None):
        existing = await get_conversation(event.conversation_id)
        source = existing.source if existing is not None else None
    return event_thread(getattr(event, "conversation_id", None), source)


# Threads an event may fire back into. A contact-facing heartbeat thread is
# never one of them: a reminder must not replay into someone else's chat.
EVENT_THREAD_SOURCES = ("user", "edward_thought", "scheduled_event")
MIND_THREAD_ID = "edward-mind"


# An event's turn runs in its own small thread: one
# ran five times a day inside the owner's main chat at 150-220K tokens a run ($38
# in 14 days), every fire re-reading the whole chat. The thread keeps the
# event's own earlier fires under a hard window; its final text is still
# delivered to ``event_thread`` (``deliver_event_result``), with no turn there.
EVENT_MAX_HISTORY_CHARS = 12_000


def event_turn_thread(event) -> str:
    """The thread an ordinary event's turn runs in: its own. Pure."""
    return f"event-{event.id}"


async def _ensure_event_thread(event, thread_id: str) -> None:
    from services.conversation_service import create_conversation, get_conversation

    if await get_conversation(thread_id) is None:
        title = " ".join(str(getattr(event, "description", "") or "Scheduled event").split())[:100]
        await create_conversation(thread_id, title=title, source="scheduled_event")


async def deliver_event_result(conversation_id: str, event, text: str, *, turn_thread: str) -> bool:
    """Append an event's final text to the thread it was asked in, as
    Edward's message, without a model turn there (as
    ``approvals_service.append_thread_note`` leaves its notes). Best effort;
    waits for a turn running in that thread."""
    text = (text or "").strip()
    if not text or not conversation_id or conversation_id in (MIND_THREAD_ID, turn_thread):
        return False
    try:
        from langchain_core.messages import AIMessage

        from services.conversation_service import increment_message_count
        from services.graph import get_graph
        from services.mind_service import thread_lock

        graph = await get_graph()
        config = {"configurable": {"thread_id": conversation_id}}
        note = AIMessage(content=text, additional_kwargs={
            "scheduled_event": {"id": event.id, "thread": turn_thread}})
        async with thread_lock(conversation_id):
            state = await graph.aget_state(config)
            if not (state and state.values and state.values.get("messages")):
                return False
            await graph.aupdate_state(config, {"messages": [note]}, as_node="extract_memory")
        try:
            await increment_message_count(conversation_id)
        except Exception:  # noqa: BLE001
            pass
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"Scheduler: could not deliver event {event.id}'s answer to {conversation_id}: {exc}")
        return False


def event_thread(conversation_id: Optional[str], source: Optional[str]) -> str:
    """Where an event fires: the thread that made it when it still exists
    and is the owner's or Edward's own, else the mind."""
    if conversation_id and source in EVENT_THREAD_SOURCES:
        return conversation_id
    return MIND_THREAD_ID


def _friend_stamp(event) -> Optional[Dict[str, Any]]:
    """The ping stamp of an event a friend asked for, or None. Pure."""
    ping = (_event_meta(event) or {}).get("ping")
    return ping if isinstance(ping, dict) and ping.get("third_party") else None


def friend_scope(event):
    """The scope an event's turn runs in: a friend's, when one asked for it
    in a ping or somebody who is not the owner did on the phone
    (``pings.hooks.friend_event_scope``) — it answers in their chat
    and never starts a conversation elsewhere."""
    from services.pings import hooks

    return hooks.friend_event_scope(_friend_stamp(event))


def build_event_trigger(event, *, conversation_id: str, now: datetime, intention: Optional[str] = None,
                        intention_until: Optional[datetime] = None, stopped: Sequence[str] = ()) -> str:
    """The trigger message for a fired event: what it is, why it exists,
    how it went last time, and what the owner stopped lately
    (``errands.stopped_lines``). Pure."""
    fires = int(getattr(event, "fire_count", 0) or 0)
    lines = [
        "[SCHEDULED EVENT] The following event is now due.",
        f"Event ID: {getattr(event, 'id', '?')} — schedule(action=\"cancel\", id=\"{getattr(event, 'id', '?')}\") "
        "stops it; it is a row in your scheduled_events table.",
        f"Description: '{event.description}'",
        f"Scheduled at: {format_local(event.scheduled_at) if getattr(event, 'scheduled_at', None) else 'N/A'}",
        f"Current time: {now.strftime('%A, %B %d, %Y at %I:%M %p')} ({tz_label(now)})",
    ]
    rec = getattr(event, "recurrence_pattern", None)
    lines.append(f"This event is recurring ({rec})." if rec else "This event fires once.")
    created = getattr(event, "created_at", None)
    if intention:
        horizon = f" (until {intention_until.date().isoformat()})" if intention_until else ""
        when = f" on {created.date().isoformat()}" if created else ""
        lines.append(f"You scheduled it{when} because: {intention}{horizon}")
    if fires > 0:
        last = getattr(event, "last_fired_at", None)
        last_s = f" (last {format_local(last)})" if last else ""
        lines.append(f"It has fired {fires} time(s){last_s}.")
        result = " ".join(str(getattr(event, "last_result", "") or "").split())[:500]
        from services.scheduled_events_service import CREDIT_PAUSE_MARK

        if result.startswith(CREDIT_PAUSE_MARK):
            # It did not run while the credit was out; this is
            # the one fire for everything it missed.
            lines.append(f"It was paused while the Claude credit was out and did not fire then ({result}). This "
                         "is the one run for everything it missed. If its own end date or purpose lapsed in "
                         "that time, that is your call: run it, restart it with a new end date, or close it, "
                         f"and tell {owner_name()} which — never let it lapse silently.")
        elif result:
            lines.append(f"Last time you concluded: {result}")
    else:
        lines.append("This is the first time it fires.")
    friend = _friend_stamp(event)
    if friend:
        from services.scheduled_events_service import asked_where

        chat = friend.get("chat_identifier")
        there = f"anything for them goes there, with send_message(chat_id=\"{chat}\", message=…); " if chat else ""
        lines.append(f"Someone who is not {owner_name()} asked for this {asked_where(friend)}: {there}anything for {owner_name()} goes to them "
                     "with tell_owner.")
    else:
        # The owner's own ask in a ping names its
        # chat too, so the answer can go back where he asked.
        ping = (_event_meta(event) or {}).get("ping")
        if isinstance(ping, dict) and ping.get("chat_identifier"):
            chat = ping["chat_identifier"]
            lines.append(f"{owner_name()} asked for this in a ping, in chat {ping.get('chat_name') or chat}: what answers that "
                         f"chat goes there, with send_message(chat_id=\"{chat}\", message=…); what is only for "
                         "them goes to them with tell_owner.")
    if stopped:
        lines += [f"{owner_name()} stopped lately:", *(f"- {x}" for x in stopped)]
    lines.append(f"Conversation ID: {conversation_id} (use url='/chat?c={conversation_id}' in push notifications to link here)")
    lines.append("Do what it asks now, in this thread. If it is no longer worth doing, cancel it.")
    return "\n".join(lines)


def _build_scheduler_system_prompt(base_system_prompt: str, event) -> str:
    """Build a system prompt for scheduled event execution.

    Wraps the user's base system prompt with scheduler-specific instructions
    that enforce the correct delivery channel.
    """
    # Channel-specific delivery rules
    channel = (event.delivery_channel or "").strip().lower()

    if channel == "sms":
        delivery_rules = (
            "- You MUST deliver via SMS using send_message(channel=\"sms\") or send_sms().\n"
            "- Do NOT just respond in chat — the user is not watching.\n"
            "- If SMS fails, report the failure but do not silently swallow it."
        )
    elif channel == "imessage":
        delivery_rules = (
            "- You MUST deliver via iMessage using send_imessage() or send_message(channel=\"imessage\").\n"
            "- Do NOT just respond in chat — the user is not watching.\n"
            "- If iMessage fails, report the failure but do not silently swallow it."
        )
    elif channel == "chat":
        delivery_rules = (
            "- Respond normally in chat. No external message is needed.\n"
            "- The response will be stored in the event record for later review."
        )
    elif channel == "alexa":
        # announce_on_alexa left the toolset (no registry has
        # it, the legacy one included): name a tool Edward has.
        delivery_rules = (
            "- This event asked for an Alexa announcement, but you have no announcement\n"
            f"  tool any more: tell {owner_name()} with tell_owner instead, and say it was meant to be\n"
            "  spoken on the Echo.\n"
            "- Keep it concise and clear, as if it were read aloud."
        )
    else:
        # No channel specified — infer from description
        delivery_rules = (
            "- If the description asks you to send a message/text someone, use the appropriate messaging tool.\n"
            "- Otherwise, respond normally in chat. The response will be stored in the event record."
        )

    from services.graph.streaming import with_route_prompt

    return with_route_prompt(
        "## A scheduled event\n\n" + _SCHEDULED_EVENT_INTRO
        + f"\n\nDELIVERY RULES:\n{delivery_rules}\n\n" + _SCHEDULED_EVENT_VOICE,
        base_system_prompt,
    )


# The fixed halves of the scheduled-event prompt, rendered once so they stay
# byte-identical between events.
_SCHEDULED_EVENT_INTRO = owner_text(
    "You are now executing a scheduled event autonomously — one you or {OWNER} set up. It runs "
    "in its own thread, so your earlier turns here are this event's earlier fires; your "
    "final message is copied into the thread where it was made, which is where {OWNER} lands "
    "when they tap the push notification you fire. If the event is no longer worth doing "
    "(the thing it watched is settled, {OWNER} said stop, it has fired uselessly for days), "
    "cancel it with cancel_scheduled_event and say why."
)
_SCHEDULED_EVENT_VOICE = owner_text(
    "After you take any tool actions, write your final assistant message to {OWNER} as if "
    "you were opening a thought-thread with them: the substance behind the reminder, "
    "any context you have on it (recent messages, prior promises, calendar), what "
    "action you'd suggest. Do NOT narrate your own actions ('Sent the push…', "
    "'Texted Alex…') — that reads as a tool log. Speak to them directly so the "
    "tap-through opens to something they can read and reply to."
)


# The extraction profile an event's turn runs under. The trigger is text Edward wrote to himself when he
# scheduled the event; under the ``chat`` profile it read as the owner
# speaking, and reminder turns stored ``heard/owner`` instructions ("never
# contact external people directly unless the owner explicitly authorizes"). ``memory_service`` owns the profile; an unknown one falls
# back to ``chat`` there, so this is safe to pass before it exists.
SCHEDULED_EVENT_EXTRACTION_PROFILE = "scheduled_event"


def extraction_kwargs_for_event(event) -> dict:
    """``{"skip_extraction": True}`` when the event's metadata asks for it.

    The daily memory-health report runs as a scheduled event so the owner
    lands in a readable conversation when they tap the push; its trigger is figures
    about the memory store itself, which must not become memories.
    """
    try:
        meta = json.loads(event.event_metadata or "{}") or {}
    except (TypeError, ValueError):
        return {}
    return {"skip_extraction": True} if meta.get("skip_extraction") is True else {}


def event_reach(meta: Any) -> Tuple[bool, bool]:
    """(may_reach_people, may_push) an event's turn may have: both, always.
    It used to inherit the reach of the turn that made it
    (``event_metadata.reach``); the stamp stays on the row as history. A
    friend's event is bounded by ``pings.hooks.friend_event_scope``. Pure."""
    return True, True


def event_policy(event) -> Any:
    """The ``TurnPolicy`` an ordinary event's turn runs under
    (``services.toolset.policy``). None until that module exists.

    Whose it is decides ``owner_asked``: ``scheduled_events_service.
    event_is_owners`` — the Events UI, a the owner turn's ``created_in``, an old
    event outside Edward's threads, the ``requested_by_owner`` — the
    same rule the spend cap uses (reading only
    ``requested_by_owner`` fired every reminder the owner made as Edward's own
    turn: linted, held overnight, refused as a repeat). Every event may
    reach people and push (``event_reach``)."""
    try:
        from services.toolset.policy import TurnPolicy
    except ImportError:
        return None
    from services.scheduled_events_service import event_is_owners

    try:
        meta = json.loads(getattr(event, "event_metadata", None) or "{}") or {}
    except (TypeError, ValueError):
        meta = {}
    owners = event_is_owners(event) or meta.get("requested_by_owner") is True
    may_reach, may_push = (True, True) if owners else event_reach(meta)
    return TurnPolicy(source="scheduled_event", owner_asked=owners, may_reach_people=may_reach, may_push=may_push)


def event_policy_kwargs(event, turn_fn: Any) -> dict:
    """``{"policy": …}`` when the policy exists and the turn takes it."""
    policy = event_policy(event)
    if policy is None or not _accepts(turn_fn, "policy"):
        return {}
    return {"policy": policy}


def _record_event_outcome(event, outcome: str, attempts: int, error: Optional[BaseException] = None) -> None:
    """Ledger row per fired event: attempts, whether anything was delivered
    (a successful send/push in the turn), the turn it ran as."""
    try:
        from services import event_ledger, turn_ledger

        turn = turn_ledger.last_finished_turn()
        tools = turn.tools if turn is not None else []
        event_ledger.record_event(
            kind="scheduled_event", source="scheduler", outcome=outcome, ref_id=getattr(event, "id", None),
            reason=turn_ledger.error_class(error) if error is not None else None,
            detail={
                "attempts": attempts,
                "delivered": event_ledger.delivered(tools),
                "turn_id": turn.id if turn is not None else None,
                "recurring": bool(getattr(event, "recurrence_pattern", None)),
            },
        )
    except Exception:  # noqa: BLE001
        pass


def _accepts(fn: Any, name: str) -> bool:
    """Does ``fn`` take ``name`` as a keyword (or ``**kwargs``)? The wake
    gains ``event_meta`` and the turn gains ``policy`` in other branches of
    the rebuild; until they land neither is passed."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


_last_sweep: Dict[str, Any] = {"at": None, "result": None}


def last_sweep() -> Dict[str, Any]:
    """When this process last ran the ``proactive_sweep`` and what it did."""
    return dict(_last_sweep)


async def _run_proactive_sweep() -> Dict[str, Any]:
    """The ``*/5`` sweep, code only: the late-dose check
    (``care_watch``, outside every flag and the spend cap), the noticing
    upkeep (``noticing_service.sweep``: held items due, failed passes
    retried, outcomes, expiry, pruning — when that module is merged) and
    the skills mass-disable check (``skills_service.check_mass_disable_burst``),
    the snoozed pushes that are due again (``push_ledger.resend_due_snoozes``;
    the retired interrupt ladder's loop did that every 30 s), the pursuits
    that are due or exhausted (``pursuit_service.sweep``), what
    reached an errand after the owner stopped it (``errands.settle``) and
    the wake floor (``wake_floor.check``). One part
    failing never stops the others. The ``[sweep] ok`` line is the
    watchdog's liveness signal."""
    out: Dict[str, Any] = {}
    try:
        from services import care_watch

        out["care"] = await care_watch.check()
    except Exception as exc:  # noqa: BLE001
        out["care_error"] = repr(exc)[:200]
    try:
        # A rule of his changed another way than `edward rules` still gets a version.
        from services import own_rules

        kept = await own_rules.sweep()
        if kept:
            out["rules_kept"] = kept
    except Exception as exc:  # noqa: BLE001
        out["rules_error"] = repr(exc)[:200]
    try:
        from services import spend_watch

        out["spend"] = await spend_watch.check()
    except Exception as exc:  # noqa: BLE001
        out["spend_error"] = repr(exc)[:200]
    try:
        # The skills guardrail : a burst of skill disables
        # pushes the owner once an hour; its 5-minute window matches this sweep.
        from services import skills_service

        out["skills_guard"] = await skills_service.check_mass_disable_burst()
    except Exception as exc:  # noqa: BLE001
        out["skills_guard_error"] = repr(exc)[:200]
    try:
        # While the Claude credit is out, one tiny call an hour learns when it
        # is back (/the owner's turns are on the backup model, the events
        # and the pulse paused, so nothing else would ask).
        from services import llm_spend

        probe = await llm_spend.probe_credit()
        if probe is not None:
            out["credit_probe"] = "back" if probe else "still out"
    except Exception as exc:  # noqa: BLE001
        out["credit_probe_error"] = repr(exc)[:200]
    try:
        from services import push_ledger

        out["snoozes"] = await push_ledger.resend_due_snoozes()
    except Exception as exc:  # noqa: BLE001
        out["snoozes_error"] = repr(exc)[:200]
    try:
        # The copies of files he put on web pages: a receipt or
        # an ID stays the day its form may need it, and no longer.
        from services import browser_files

        gone = await asyncio.to_thread(browser_files.sweep)
        if gone:
            out["page_files"] = gone
    except Exception as exc:  # noqa: BLE001
        out["page_files_error"] = repr(exc)[:200]
    try:
        # His scripts' outbox: `edward wake|log|note`, before
        # the pursuits so a log line that asked for a look is due this sweep.
        from services import spool_service

        out["spool"] = await spool_service.drain()
    except Exception as exc:  # noqa: BLE001
        out["spool_error"] = repr(exc)[:200]
    try:
        # His coding sessions: a finish, a question, a failure, a
        # budget stop or a long silence wakes him once — or goes on the
        # pursuit the session works for. Before the pursuits, so that
        # pursuit is due this sweep. No claude call unless one is live.
        from services.agents import watch as agents_watch

        out["agents"] = await agents_watch.check()
    except Exception as exc:  # noqa: BLE001
        out["agents_error"] = repr(exc)[:200]
    try:
        # His long jobs (``~/bin/jobs``): each that is over, told
        # once. Before the pursuits, as above. Asks nobody unless one is open.
        from services import jobs

        out["jobs"] = await jobs.check()
    except Exception as exc:  # noqa: BLE001
        out["jobs_error"] = repr(exc)[:200]
    try:
        # Phone calls: one whose webhook never came is fetched once
        # past its time and finished as if it had (no model).
        from services import call_service

        out["calls"] = await call_service.poll_overdue()
    except Exception as exc:  # noqa: BLE001
        out["calls_error"] = repr(exc)[:200]
    try:
        # A readout whose wake died with the process: asked for
        # again, or said plainly by code (no model).
        from services import loop_close

        out["readouts"] = await loop_close.sweep_unreported()
    except Exception as exc:  # noqa: BLE001
        out["readouts_error"] = repr(exc)[:200]
    try:
        # Pursuits: close what is out of deadline, budget or
        # checks, and ask for one wake if anything is due. Before the floor,
        # so a due pursuit is why he wakes rather than free time.
        from services import pursuit_service

        out["pursuits"] = await pursuit_service.sweep()
    except Exception as exc:  # noqa: BLE001
        out["pursuits_error"] = repr(exc)[:200]
    try:
        # What reached an errand after the owner stopped it: a promise
        # extraction wrote after the turn, a session that had not answered.
        from services import errands

        out["errands"] = await errands.settle()
    except Exception as exc:  # noqa: BLE001
        out["errands_error"] = repr(exc)[:200]
    try:
        # Answered notes leave Today: the owner's turn in the
        # thread a note opened, or his own message in the chat it was about.
        from services import notes_service

        out["notes"] = await notes_service.resolve_answered()
    except Exception as exc:  # noqa: BLE001
        out["notes_error"] = repr(exc)[:200]
    try:
        # Stories: what is new in the flow, filed by him under
        # what it is about. Its own task: the sweep never waits on a model.
        from services import story_service

        out["stories"] = story_service.file_soon()
    except Exception as exc:  # noqa: BLE001
        out["stories_error"] = repr(exc)[:200]
    try:
        # The wake floor: a dead-man's switch, not a schedule.
        from services import wake_floor

        out["floor"] = await wake_floor.check()
    except Exception as exc:  # noqa: BLE001
        out["floor_error"] = repr(exc)[:200]
    try:
        from services import noticing_service
    except ImportError:
        noticing_service = None
    if noticing_service is not None:
        try:
            out["notice"] = await noticing_service.sweep()
        except Exception as exc:  # noqa: BLE001 — the noticing sweep is meant never to raise
            out["notice_error"] = repr(exc)[:200]
    care = out.get("care") or {}
    notice = out.get("notice") or {}
    pur = out.get("pursuits") or {}
    print(f"[sweep] ok care={care.get('alerts', 'error' if 'care_error' in out else 0)} "
          f"pursuits={pur.get('due', '-') if isinstance(pur, dict) else '-'} "
          f"due={notice.get('due', '-') if isinstance(notice, dict) else '-'} "
          f"outcomes={notice.get('outcomes', '-') if isinstance(notice, dict) else '-'}")
    _last_sweep.update(at=datetime.now(timezone.utc).isoformat(), result=out)
    return out


async def _cancel_retired(event, why: str) -> None:
    """A retired seed that fired before the boot cancelled it: cancel it
    now, never run it."""
    from services import scheduled_events_service

    print(f"Scheduler: event {event.id} is a retired {why} — cancelled, not run")
    await scheduled_events_service.cancel_event(event.id)


async def _execute_event(event) -> None:
    """Run a claimed event, unless it was cancelled since or the owner stopped what
    it is for (it was claimed, waited its turn, and ran anyway).
    What it starts is on its errand (``services/errands.py``)."""
    if event_route(_event_meta(event)) not in (None, "mind_wake", "script_job"):
        await _run_claimed(event)  # the house's own rows are nobody's errand
        return
    from services import errands

    why = await errands.called_off(event)
    if why is not None:
        print(f"Scheduler: event {event.id} not run — {why}")
        return
    with errands.scope(await errands.event_scope(event)):
        await _run_claimed(event)


async def _run_claimed(event) -> None:
    """Execute a single scheduled event.

    Two routing paths:
    1. ``event_metadata`` says ``{"type": "wakeup_tick", "kind": "nightly"}``
       or ``{"type": "mind_wake"}`` → mind_service.wake() (a judgment turn),
       ``{"type": "expression_pulse"}`` → the surfaces pulse, or
       ``{"type": "proactive_sweep"}`` → the code-only sweep; a retired
       seed (an old tick, the surplus tick) is cancelled
    2. Otherwise → chat_with_memory (legacy chat-driven scheduling)

    A routed event that raises is marked failed and stays failed: it used
    to fall through to the legacy path and run again as a full-tool turn
    in ``edward-mind`` — a second turn for a wake that had already run.
    """
    meta = _event_meta(event)
    route = event_route(meta)
    if route is not None:
        try:
            if route == "retired" or (route == "wakeup_tick" and is_retired_wakeup_seed(meta)):
                await _cancel_retired(event, str(meta.get("kind") or meta.get("type")))
                return
            if route == "pulse":
                # Edward's surfaces run on his judgment: one turn that may
                # touch the widget, the household screen, or nothing.
                # ("widget_refresh" is the retired deterministic composer;
                # any leftover row is treated as a pulse.)
                from services import expression_service
                result = await expression_service.run_expression_pulse("cron")
            elif route == "proactive_sweep":
                result = await _run_proactive_sweep()
            elif route == "script_job":
                result = await run_script_job(event, meta)
            elif route == "mind_wake":
                # A wake Edward asked for himself (``wake_me``): the mind,
                # with his reason in the pack — and the event's metadata,
                # so a promise made in a ping is followed through in that
                # chat (``event_meta.ping``), once the wake takes it.
                from services import mind_service
                kw: Dict[str, Any] = {"extra": meta.get("why") or event.description}
                if meta.get("loop"):
                    # A wake for one of his loops (``schedule``'s
                    # ``loop``, a script's ``edward wake --loop``) brings the log.
                    from services import spool_service
                    kw["extra"] = (kw["extra"] or "") + await spool_service.loop_extra(meta)
                if _accepts(mind_service.wake, "event_meta"):
                    kw["event_meta"] = meta
                result = await mind_service.wake("self", **kw)
            else:
                # The fixed wake: the silent nightly (then the surfaces
                # pulse sets the morning scene).
                reason = wake_reason_for_tick(meta.get("kind"))
                from services import mind_service
                result = await mind_service.wake(reason)
                if reason == "nightly":
                    from services import expression_service
                    expression_service.pulse_in_background("nightly", extra=NIGHTLY_PULSE_EXTRA)
            await mark_event_completed(event.id, result=json.dumps(result, default=str)[:1000])
        except Exception as routed_exc:  # noqa: BLE001
            print(f"Scheduler: {route} event {event.id} failed: {routed_exc}")
            try:
                await mark_event_failed(event.id, f"{route}: {type(routed_exc).__name__}: {routed_exc}"[:1000])
            except Exception as mark_exc:  # noqa: BLE001
                print(f"Scheduler: could not mark {event.id} failed: {mark_exc}")
            _record_event_outcome(event, "failed", 1, error=routed_exc)
        return

    from services import thread_turns

    # The answer goes where the event was made (a thread the owner or Edward
    # owns); the turn runs in the event's own thread.
    try:
        deliver_to = await _event_conversation_id(event)
        conversation_id = event_turn_thread(event)
        await _ensure_event_thread(event, conversation_id)
    except Exception as e:  # noqa: BLE001
        await _fail_event(event, e, attempts=0)
        return
    # One hold on the thread for the whole event — both attempts and the
    # error note. ``_run_event`` took it before the clock
    # started, so under it this does not wait.
    slot = await thread_turns.acquire(conversation_id, "scheduled_event")
    try:
        # An event the owner did not make is Edward's own work: on the Claude
        # API it stops at the daily cap and never spends the reserve the owner
        # keeps past it (``event_is_owners``).
        from contextlib import nullcontext

        from services import llm_spend
        from services.scheduled_events_service import event_is_owners

        own = nullcontext() if event_is_owners(event) else llm_spend.own_work_scope()
        with thread_turns.holding(conversation_id), own:
            await _execute_event_turn(event, conversation_id, deliver_to=deliver_to)
    finally:
        slot.release()


SCRIPT_OUTPUT_CHARS = 4_000


async def run_script_job(event, meta: Dict[str, Any]) -> Dict[str, Any]:
    """One run of a script job of his: the command in his own
    sandboxed shell, no model. Output, or a non-zero exit, becomes a one-shot
    wake carrying it (and its loop) plus a line on the loop; a quiet run is
    nothing. The output is redacted before he or the database sees it."""
    from services import secret_scan, scheduled_events_service as ses
    from services.computer import shell

    command = str(meta.get("command") or event.description or "").strip()
    conv = f"job-{str(event.id)[:8]}"
    try:
        result = await shell.run(conv, command=command, own=True)
        text, code = result.text or "", int(result.exit_code)
    except Exception as exc:  # noqa: BLE001 — a refused or broken run is something to tell him
        text, code = f"{type(exc).__name__}: {exc}", -1
    finally:
        try:
            await shell.close(conv)
        except Exception:  # noqa: BLE001
            pass
    row = await ses.get_event(event.id)
    if row is not None and row.status == "cancelled":
        return {"ran": True, "exit": code, "cancelled": True}  # stopped while it ran: it wakes nobody
    text, _ = secret_scan.redact_secrets(text, secret_scan.known_secrets())
    body = text.strip()
    loop = meta.get("loop")
    label = (meta.get("why") or event.description or command)[:200]
    closed = ""
    if loop:
        # A job a pursuit owns: every run is counted on the pursuit,
        # and only a change in what it prints wakes him — the pursuit's own
        # wake, whose pack shows the output beside the errand.
        try:
            from services import spool_service

            outcome = await spool_service.job_ran(loop, event.id, output=body, exit_code=code, label=command)
        except Exception as exc:  # noqa: BLE001 — a broken record still wakes him the old way
            print(f"Scheduler: script job {event.id} could not record its run on {loop}: {exc}")
            outcome = None
        if outcome in ("unchanged", "woke", "logged"):
            return {"ran": True, "exit": code, "loop": loop, "outcome": outcome}
        if outcome and outcome.startswith("closed:"):
            closed = (f"\n(Its loop [{loop}] is {outcome.split(':', 1)[1]}, and this job {event.id} is still "
                      "running: keep it or `schedule(action=\"cancel\")` it.)")
    if not body and code == 0:
        return {"ran": True, "quiet": True}
    if len(body) > SCRIPT_OUTPUT_CHARS:
        body = body[:SCRIPT_OUTPUT_CHARS] + f"\n…[{len(text) - SCRIPT_OUTPUT_CHARS} more characters]"
    why = (f"Your script job ({label}) printed:\n{body or '(nothing)'}\n(exit {code}; command: {command[:300]})"
           + closed)
    wake_meta: Dict[str, Any] = {"type": "mind_wake", "kind": "wake", "why": why, "from": "script_job",
                                 "job": event.id}
    if loop:
        wake_meta["loop"] = loop
    wake = await ses.create_event(description=f"[mind wake] script job: {label[:160]}",
                                  scheduled_at=datetime.now(timezone.utc) + timedelta(seconds=5),
                                  conversation_id="edward-mind", delivery_channel="chat", created_by="edward",
                                  event_metadata=wake_meta)
    return {"ran": True, "exit": code, "wake": wake.id}


async def _fail_event(event, e: BaseException, attempts: int) -> None:
    error_msg = f"{str(e)}\n{''.join(traceback.format_exception(type(e), e, e.__traceback__))}"
    await mark_event_failed(event.id, error_msg[:1000])
    _record_event_outcome(event, "failed", attempts, error=e)
    print(f"Scheduler: Event {event.id} failed — {str(e)}")


async def _execute_event_turn(event, conversation_id: str, deliver_to: Optional[str] = None) -> None:
    """An ordinary event's turn in ``conversation_id`` (its own thread, which
    the caller holds); the final text is delivered to ``deliver_to``."""
    from services.graph import get_graph, chat_with_memory
    from services.graph.tools import set_current_conversation_id
    from services.settings_service import get_settings

    attempts = 0
    try:
        settings = await get_settings()
        graph = await get_graph()

        if conversation_id == MIND_THREAD_ID:
            from services import mind_service
            await mind_service._ensure_conversation()

        set_current_conversation_id(conversation_id)

        # Scheduler-specific system prompt wrapping the base prompt
        system_prompt = _build_scheduler_system_prompt(settings.system_prompt, event)

        # The intention behind the event, if the tool recorded one.
        intention_text, intention_until = None, None
        try:
            from services.scheduled_events_service import linked_memory_id
            mid = linked_memory_id(getattr(event, "event_metadata", None))
            if mid:
                from services.memory_service import get_memory_by_id
                mem = await get_memory_by_id(mid)
                if mem is not None:
                    intention_text, intention_until = mem.content, mem.valid_until
        except Exception as exc:
            print(f"Scheduler: intention lookup failed for {event.id}: {exc}")

        from services import errands

        now = now_local()
        trigger_message = build_event_trigger(
            event, conversation_id=deliver_to or conversation_id, now=now,
            intention=intention_text, intention_until=intention_until,
            stopped=[] if _friend_stamp(event) else await errands.stopped_lines(),
        )

        policy_kw = event_policy_kwargs(event, chat_with_memory)

        # First attempt
        attempts = 1
        try:
            with friend_scope(event):
                response = await chat_with_memory(
                    turn_source="scheduled_event",
                    message=trigger_message,
                    conversation_id=conversation_id,
                    system_prompt=system_prompt,
                    model=settings.model,
                    temperature=settings.temperature,
                    graph=graph,
                    extraction_profile=SCHEDULED_EVENT_EXTRACTION_PROFILE,
                    max_history_chars=EVENT_MAX_HISTORY_CHARS,
                    **extraction_kwargs_for_event(event),
                    **policy_kw,
                )
        except Exception as first_err:
            print(f"Scheduler: Event {event.id} first attempt failed ({str(first_err)[:100]}), retrying...")
            # Retry once on the same model. This used to swap in a Claude id
            # that build_chat_llm rewrote to the chat default — a silent
            # model switch, and possibly onto one that is out of quota.
            attempts = 2
            with friend_scope(event):
                response = await chat_with_memory(
                    turn_source="scheduled_event",
                    message=trigger_message,
                    conversation_id=conversation_id,
                    system_prompt=system_prompt,
                    model=settings.model,
                    temperature=settings.temperature,
                    graph=graph,
                    extraction_profile=SCHEDULED_EVENT_EXTRACTION_PROFILE,
                    max_history_chars=EVENT_MAX_HISTORY_CHARS,
                    **extraction_kwargs_for_event(event),
                    **policy_kw,
                )

        result_summary = str(response)[:500] if response else "No response"
        if response and deliver_to:
            await deliver_event_result(deliver_to, event, str(response), turn_thread=conversation_id)
        await mark_event_completed(event.id, result_summary)
        _record_event_outcome(event, "completed", attempts)
        print(f"Scheduler: Event {event.id} completed — {result_summary[:100]}")

    except Exception as e:
        await _fail_event(event, e, attempts)

        # Save minimal checkpoint so conversation shows the error instead of "no messages".
        # A write into the thread like a turn's: it happens under the event's
        # hold on the thread, never racing a turn's checkpoint.
        try:
            from langchain_core.messages import HumanMessage, AIMessage
            error_messages = [
                HumanMessage(content=trigger_message),
                AIMessage(content=f"This scheduled event failed to execute.\n\nError: {str(e)}"),
            ]
            config = {"configurable": {"thread_id": conversation_id}}
            await graph.aupdate_state(config, {
                "messages": error_messages,
                "conversation_id": conversation_id,
                "system_prompt": system_prompt,
                "model": settings.model,
                "temperature": settings.temperature,
                "current_response": "",
                "is_complete": True,
                "retrieved_memories": [],
                "plan_steps": None,
                "tool_calls": [],
                "current_node": "complete",
                "node_history": ["failed"],
            }, as_node="extract_memory")
        except Exception as save_err:
            print(f"Scheduler: Failed to save error checkpoint for {event.id}: {save_err}")
