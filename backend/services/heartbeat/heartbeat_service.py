"""
Heartbeat orchestrator for Edward.

Runs the listeners, the heartbeat cycle (pending events → the mind path),
active-chat gating and the briefing. The old triage classifier and its
learners were deleted in; the names ``_run_triage_cycle``,
``trigger_immediate_triage`` and ``request_triage`` stay for their callers.
"""

import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional

from services.timezone_utils import format_iso_local

from sqlalchemy import select, func, update
from services.database import async_session, HeartbeatEventModel, HeartbeatConfigModel
from services.heartbeat.listener_imessage import (
    start_imessage_listener,
    stop_imessage_listener,
    get_listener_status,
)
from services.heartbeat.listener_email import (
    start_email_listener,
    stop_email_listener,
    get_email_listener_status,
)
from services.heartbeat.listener_gmail import (
    start_gmail_listener,
    stop_gmail_listener,
    get_gmail_listener_status,
)

_heartbeat_task: asyncio.Task | None = None
_active_chats: set[str] = set()
_last_triage_at: Optional[datetime] = None
_cycle_count: int = 0
_triage_lock = asyncio.Lock()


# ===== Active chat gating =====

# How many streams hold each mark: a chat's stream, a
# voice session and a turn that outlives its stream (``chat_detached``) can
# be in one thread at once, and the first to end used to clear the mark of
# the others. A count gone stale (the set cleared directly) starts again.
_active_chat_counts: dict[str, int] = {}


def register_active_chat(conversation_id: str) -> None:
    held = _active_chat_counts.get(conversation_id, 0) if conversation_id in _active_chats else 0
    _active_chat_counts[conversation_id] = held + 1
    _active_chats.add(conversation_id)

def unregister_active_chat(conversation_id: str) -> None:
    held = _active_chat_counts.get(conversation_id, 0) if conversation_id in _active_chats else 0
    if held > 1:
        _active_chat_counts[conversation_id] = held - 1
        return
    _active_chat_counts.pop(conversation_id, None)
    _active_chats.discard(conversation_id)
    from services import story_service

    story_service.rested()

def is_user_chatting() -> bool:
    return len(_active_chats) > 0


# ===== Ambient event routing =====
#
# When a heartbeat event is escalated (high urgency) AND a chat is
# currently active, route the event as an "ambient note" into that
# conversation. The note is consumed by streaming.py's briefing assembly
# on the next turn, so it surfaces in Edward's voice rather than as an
# interrupt. (The legacy triage engine called ``route_triaged_event``; the
# mind path hands escalations to the mind instead, so nothing calls it
# today. It stays for a path that wants to interleave an escalation.)

_pending_ambient_notes: dict[str, list[str]] = {}
_ambient_last_injected_at: dict[str, datetime] = {}
def consume_ambient_notes(conversation_id: str) -> list[str]:
    """Drain pending ambient notes for a conversation. Called by the
    chat path during system-prompt assembly. After draining, the notes
    are gone — they only fire once."""
    return _pending_ambient_notes.pop(conversation_id, [])


# ===== Config =====

async def _load_config() -> HeartbeatConfigModel:
    async with async_session() as session:
        result = await session.execute(
            select(HeartbeatConfigModel).where(HeartbeatConfigModel.id == "default")
        )
        config = result.scalar_one_or_none()
        if not config:
            config = HeartbeatConfigModel(id="default")
            session.add(config)
            await session.commit()
            await session.refresh(config)
        return config


# ===== Briefing =====

BRIEFING_HOURS = 24


async def _fetch_briefing_events() -> list:
    """Fetch un-briefed events worth surfacing. Split out from
    get_pending_briefing so tests can swap the DB layer without touching
    the synthesis path."""
    async with async_session() as session:
        result = await session.execute(
            select(HeartbeatEventModel)
            .where(
                HeartbeatEventModel.triage_status.in_(["noted", "acted", "escalated"]),
                HeartbeatEventModel.briefed == False,
            )
            .order_by(HeartbeatEventModel.created_at.asc())
            .limit(10)
        )
        return list(result.scalars().all())


async def _fetch_todays_events() -> list:
    """The newest ten of the last ``BRIEFING_HOURS``, oldest first, whoever
    read them already."""
    async with async_session() as session:
        result = await session.execute(
            select(HeartbeatEventModel)
            .where(
                HeartbeatEventModel.triage_status.in_(["noted", "acted", "escalated"]),
                HeartbeatEventModel.created_at >= datetime.utcnow() - timedelta(hours=BRIEFING_HOURS),
            )
            .order_by(HeartbeatEventModel.created_at.desc())
            .limit(10)
        )
        return list(reversed(result.scalars().all()))


async def _mark_events_briefed(event_ids: list) -> None:
    """Flip briefed=True for the events just put into a briefing."""
    if not event_ids:
        return
    async with async_session() as session:
        await session.execute(
            update(HeartbeatEventModel)
            .where(HeartbeatEventModel.id.in_(event_ids))
            .values(briefed=True)
        )
        await session.commit()


def _build_raw_bullet_lines(events) -> list[str]:
    """One line per event: the briefing as the turn reads it."""
    lines = []
    for event in events:
        time_ago = _time_ago(event.created_at)
        sender = event.contact_name or event.sender or "Unknown"
        summary = (event.summary or "")[:100]
        status_label = (event.triage_status or "").upper()

        if event.source == "calendar":
            lines.append(f"- [CALENDAR] {summary} ({time_ago})")
        elif event.source == "email":
            lines.append(f"- [EMAIL] {sender}: {summary} ({time_ago})")
        elif event.source == "gmail":
            lines.append(f"- [GMAIL] {sender}: {summary} ({time_ago})")
        else:
            lines.append(f"- [{status_label}] {sender} texted: {summary} ({time_ago})")
    return lines


async def get_pending_briefing(*, drain: bool = True) -> Optional[str]:
    """What came in for the owner lately — mail, messages, calendar — as bullet
    lines, or None. It is his own post: ``streaming._came_in_for_owner`` says
    whose turns may have it.

    His own wakes ``drain`` it: what one read is marked briefed, and the next
    reads on from there. A turn of the owner's gets the last day's newest ten,
    whoever read them first: about fifty wakes run for each chat of his, and
    they had used up every line before he asked.

    Plain bullets, no model call: a Haiku
    synthesis here ran inside the reply turn, ~3.2 s before the first model
    call on a third of chat turns and 93% of pings, and the turn's own model
    reads bullets as well as prose.
    """
    events = await _fetch_briefing_events() if drain else await _fetch_todays_events()
    if not events:
        return None
    if drain:
        await _mark_events_briefed([e.id for e in events])
    return "\n".join(_build_raw_bullet_lines(events))


def _time_ago(dt: Optional[datetime]) -> str:
    """Human-readable time ago string."""
    if dt is None:
        return "recently"
    now = datetime.now(timezone.utc)
    # Handle naive datetimes
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    diff = now - dt
    minutes = int(diff.total_seconds() / 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes}m ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    return f"{days}d ago"


# ===== Status =====

async def get_heartbeat_status() -> dict:
    """Get the current heartbeat status for the API."""
    config = await _load_config()

    # Count pending events
    async with async_session() as session:
        result = await session.execute(
            select(func.count(HeartbeatEventModel.id)).where(
                HeartbeatEventModel.triage_status == "pending"
            )
        )
        pending_count = result.scalar() or 0

    next_triage_at = None
    if _last_triage_at and config.enabled:
        next_dt = _last_triage_at + timedelta(seconds=config.triage_interval_seconds)
        next_triage_at = format_iso_local(next_dt)

    # Parse allowed_senders from config JSON
    allowed_senders = []
    if config.allowed_senders:
        try:
            import json
            parsed = json.loads(config.allowed_senders)
            if isinstance(parsed, list):
                allowed_senders = parsed
        except (json.JSONDecodeError, TypeError):
            pass

    return {
        "running": _heartbeat_task is not None and not _heartbeat_task.done(),
        "enabled": config.enabled,
        "triage_interval_seconds": config.triage_interval_seconds,
        # The mind path is the only path since ; the column is still
        # stored and patched, and the panel reads it.
        "mind_enabled": bool(getattr(config, "mind_enabled", False)),
        "pending_count": pending_count,
        "last_triage_at": format_iso_local(_last_triage_at) if _last_triage_at else None,
        "next_triage_at": next_triage_at,
        "listener_status": get_listener_status(),
        "allowed_senders": allowed_senders,
        "tracks": {
            "imessage": {
                "enabled": config.imessage_enabled,
                "status": get_listener_status(),
                "poll_seconds": config.imessage_poll_seconds,
                "thread_limit_direct": config.imessage_thread_limit_direct,
                "thread_limit_group": config.imessage_thread_limit_group,
            },
            "email": {
                "enabled": config.email_enabled,
                "status": get_email_listener_status(),
                "poll_seconds": config.email_poll_seconds,
            },
            "gmail": {
                "enabled": config.gmail_enabled,
                "status": get_gmail_listener_status(),
                "poll_seconds": config.gmail_poll_seconds,
            },
        },
        # Per-track config fields for frontend
        "imessage_enabled": config.imessage_enabled,
        "imessage_poll_seconds": config.imessage_poll_seconds,
        "imessage_thread_limit_direct": config.imessage_thread_limit_direct,
        "imessage_thread_limit_group": config.imessage_thread_limit_group,
        "calendar_enabled": config.calendar_enabled,
        "calendar_poll_seconds": config.calendar_poll_seconds,
        "calendar_lookahead_minutes": config.calendar_lookahead_minutes,
        "email_enabled": config.email_enabled,
        "email_poll_seconds": config.email_poll_seconds,
        "gmail_enabled": config.gmail_enabled,
        "gmail_poll_seconds": config.gmail_poll_seconds,
    }


# ===== Triage loop =====

def _log_triage_loop_error(e: Exception) -> None:
    """Log a triage loop failure with its traceback. Bare str(e) hid the
    offending line for weeks (3,650 silent serialization failures)."""
    import traceback
    print(f"[Heartbeat] Triage loop error: {e}\n{traceback.format_exc()}")


PENDING_BATCH = 100


async def run_heartbeat_cycle(cycle_number: int) -> Optional[dict]:
    """One heartbeat cycle: the pending events (up to ``PENDING_BATCH``,
    oldest first), their SMS compliance footers stripped, handed to the mind
    path (``mind_path.run_mind_cycle``: identity filter, escalations, one
    wake). Returns the mind path's summary, or None when nothing is pending.

    The mind path is the only path.
    """
    import json
    import logging

    from services.heartbeat import mind_path
    from services.heartbeat.inbound_text import MENTION_PATTERN, normalize_inbound_message

    async with async_session() as session:
        config = (await session.execute(
            select(HeartbeatConfigModel).where(HeartbeatConfigModel.id == "default")
        )).scalar_one_or_none()
        if config is None:
            # First run (or a wiped table): the default row, column defaults.
            session.add(HeartbeatConfigModel(id="default"))
            await session.flush()

        pending_events = list((await session.execute(
            select(HeartbeatEventModel)
            .where(HeartbeatEventModel.triage_status == "pending")
            .order_by(HeartbeatEventModel.created_at.asc())
            .limit(PENDING_BATCH)
        )).scalars().all())
        if not pending_events:
            await session.commit()
            return None

        print(f"[Heartbeat] Triage cycle #{cycle_number}: {len(pending_events)} pending events")
        normalized = sum(1 for event in pending_events if normalize_inbound_message(event))
        if normalized:
            logging.getLogger(__name__).info(
                "heartbeat_sms_message_normalization_cycle %s",
                json.dumps({
                    "cycle_number": cycle_number,
                    "normalized_events": normalized,
                    "reason_codes": ["sms_footer_stripped", "sms_compliance_footer_detected"],
                }, default=str, sort_keys=True),
            )
        return await mind_path.run_mind_cycle(
            pending_events, session=session, cycle_number=cycle_number, mention_re=MENTION_PATTERN,
        )


async def _run_triage_cycle() -> None:
    """Run a single heartbeat cycle (``run_heartbeat_cycle``).

    Uses a lock to prevent concurrent cycles from racing (e.g. an immediate
    cycle triggered by @edward overlapping with the scheduled loop).
    """
    global _last_triage_at, _cycle_count

    if _triage_lock.locked():
        print("[Heartbeat] Triage cycle already running, skipping")
        return

    async with _triage_lock:
        _cycle_count += 1
        await run_heartbeat_cycle(_cycle_count)
        _last_triage_at = datetime.utcnow()


async def trigger_immediate_triage() -> None:
    """Trigger an immediate heartbeat cycle (e.g. @edward mention detected).

    Waits for any in-flight cycle to finish rather than dropping the trigger,
    so @edward mentions aren't silently lost when a scheduled cycle is mid-run.
    """
    global _cycle_count, _last_triage_at
    try:
        async with _triage_lock:
            _cycle_count += 1
            await run_heartbeat_cycle(_cycle_count)
            _last_triage_at = datetime.utcnow()
    except Exception as e:
        print(f"[Heartbeat] Immediate triage error: {e}")


# ===== Non-blocking triage requests =====
#
# The chat.db listener used to `await trigger_immediate_triage()` inline, so
# a long cycle stalled the 10s poll for its whole duration. It now sets an
# event; this runner coalesces bursts and runs one cycle per wake.

_trigger_event: Optional[asyncio.Event] = None
_trigger_task: Optional[asyncio.Task] = None
_trigger_reasons: list[str] = []


def request_triage(reason: str) -> None:
    _trigger_reasons.append(reason)
    if _trigger_event is not None:
        _trigger_event.set()


def _reset_trigger_for_tests() -> None:
    global _trigger_event, _trigger_task
    _trigger_event = None
    _trigger_task = None
    _trigger_reasons.clear()


async def _trigger_runner() -> None:
    global _trigger_event
    _trigger_event = asyncio.Event()
    if _trigger_reasons:
        _trigger_event.set()
    while True:
        await _trigger_event.wait()
        _trigger_event.clear()
        reasons = list(_trigger_reasons)
        _trigger_reasons.clear()
        if reasons:
            print(f"[Heartbeat] triage requested ({', '.join(sorted(set(reasons)))}) — running cycle")
        try:
            await trigger_immediate_triage()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[Heartbeat] requested triage failed: {e}")


async def _heartbeat_loop() -> None:
    """Main heartbeat loop — runs forever until cancelled."""
    while True:
        try:
            config = await _load_config()

            if not config.enabled:
                await asyncio.sleep(60)
                continue

            if is_user_chatting():
                print(f"[Heartbeat] User is chatting, deferring triage (active: {_active_chats})")
                await asyncio.sleep(30)
                continue

            await _run_triage_cycle()
            await asyncio.sleep(config.triage_interval_seconds)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            _log_triage_loop_error(e)
            await asyncio.sleep(60)


# ===== Start/Stop =====

async def start_heartbeat() -> None:
    """Start the heartbeat system."""
    global _heartbeat_task

    if _heartbeat_task is not None:
        return

    config = await _load_config()

    # Start each listener based on per-track config
    if config.imessage_enabled:
        await start_imessage_listener()

    if config.email_enabled:
        await start_email_listener(config)

    if config.gmail_enabled:
        await start_gmail_listener(config)

    # Start the cycle loop and the listener's trigger runner.
    global _trigger_task
    _heartbeat_task = asyncio.create_task(_heartbeat_loop())
    _trigger_task = asyncio.create_task(_trigger_runner())
    print("[Heartbeat] System started")


async def stop_heartbeat() -> None:
    """Stop the heartbeat system."""
    global _heartbeat_task

    # Stop triage loop
    if _heartbeat_task is not None:
        _heartbeat_task.cancel()
        try:
            await _heartbeat_task
        except asyncio.CancelledError:
            pass
        _heartbeat_task = None

    global _trigger_task
    if _trigger_task is not None:
        _trigger_task.cancel()
        try:
            await _trigger_task
        except asyncio.CancelledError:
            pass
        _trigger_task = None

    # Stop all listeners
    await stop_imessage_listener()
    await stop_email_listener()
    await stop_gmail_listener()
    print("[Heartbeat] System stopped")
