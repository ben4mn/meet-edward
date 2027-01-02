"""Is anything of his running? ``GET /api/release/quiescent``, asked before a restart would cut it short.

Busy is, in this process: ``wake:<reason>``, ``turn:<thread>`` (a turn holding its thread's lock), ``ping:<chat>``,
``detached:<thread>`` (a chat turn running on without its page), ``event:<id>`` and ``voice:<thread>``. A source that
cannot be read counts as busy: better to wait than to guess. Never raises.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List

logger = logging.getLogger(__name__)


def _wakes() -> List[str]:
    from services import wake_state

    return [w.reason for w in list(wake_state._active.values())]


def _turns() -> List[str]:
    from services import mind_service, wake_state

    waking = {w.conversation_id for w in list(wake_state._active.values())}
    locks = mind_service._thread_locks.get(asyncio.get_running_loop()) or {}
    return [conv for conv, lock in list(locks.items()) if lock.locked() and conv not in waking]


def _pings() -> List[str]:
    from services.pings import hooks

    return list(hooks.chats_in_flight())


def _detached() -> List[str]:
    from services import chat_detached

    return [conv for conv, runs in list(chat_detached._runs.items()) if any(r.running for r in runs)]


def _events() -> List[str]:
    from services import scheduler_service

    return list(scheduler_service.inflight_event_ids())


def _voice() -> List[str]:
    from routers import voice_ws

    live = [s for s in list(voice_ws.LIVE_SESSIONS) if s.active or (s._detached_task and not s._detached_task.done())]
    return [str(s.conversation_id or "?") for s in live]


SOURCES: Dict[str, Callable[[], List[str]]] = {
    "wake": _wakes, "turn": _turns, "ping": _pings, "detached": _detached, "event": _events, "voice": _voice}


def snapshot() -> Dict[str, Any]:
    busy: List[str] = []
    for name, read in SOURCES.items():
        try:
            busy += sorted(f"{name}:{x}" for x in read())
        except Exception as exc:  # noqa: BLE001
            logger.warning("quiescent: %s unreadable: %s", name, exc)
            busy.append(f"unreadable:{name}")
    return {"quiescent": not busy, "busy": busy}
