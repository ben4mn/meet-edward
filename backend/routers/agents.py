"""Coding sessions: ``POST /api/agents/event`` — the hooks of Edward's
sessions — and, below, the owner's screens (the listing, a log, their
stop / message taps).

Sessions he starts with ``agents start`` carry ``--settings`` whose Stop,
StopFailure and Notification hooks POST the hook's JSON here
(``services/agents/common.hook_settings``). Only a loopback peer with no
proxy header is answered (``client_ip.is_direct_loopback``, the extension
socket's rule), so neither Next's ``/api`` rewrite nor the tunnel can reach
it; it is in ``middleware/auth.PUBLIC_ROUTES`` because a hook has no cookie.
A hook from a session he did not start (the owner's own) wakes nobody.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request

from services import client_ip

router = APIRouter()

MAX_BODY_BYTES = 256 * 1024


@router.post("/agents/event")
async def agents_event(request: Request) -> Dict[str, Any]:
    if not client_ip.is_direct_loopback(request):
        raise HTTPException(status_code=403, detail="loopback only: a session's hook posts to 127.0.0.1:8000")
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="hook body too large")
    try:
        import json

        body = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="not JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="expected a JSON object")
    from services.agents import watch

    return await watch.on_hook(body)


@router.post("/agents/review")
async def agents_review(request: Request) -> Dict[str, Any]:
    """The ``judge`` model reads a protected change of Edward's before it goes live (``agents/ship.py``)."""
    if not client_ip.is_direct_loopback(request):
        raise HTTPException(status_code=403, detail="loopback only")
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="too much to review at once")
    try:
        import json

        body = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="not JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="expected a JSON object")
    from services.agents import ship

    return await ship.review_change(body)


@router.get("/release/quiescent")
async def release_quiescent(request: Request) -> Dict[str, Any]:
    """Is anything of his running? Asked before a restart (``scripts/self_rollout.py``)."""
    if not client_ip.is_direct_loopback(request):
        raise HTTPException(status_code=403, detail="loopback only")
    from services import release_quiescence

    return release_quiescence.snapshot()


# ------------------------------------------------- The owner's screens --
# The Work room's Sessions view and Today read the listing from a cache
# (``services/agents/sessions_view.py``): never a wait on a slow command.
# Stop and message are the owner's taps — on their own sessions too — and answer 202:
# they run as tasks (the tunnel gives up at 100 s); the result rides on the
# session's ``last_op`` at the next listing. Behind the owner's cookie (not in
# PUBLIC_ROUTES).

from fastapi.responses import JSONResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402


class SessionMessage(BaseModel):
    text: str = ""


def _known(ref: str) -> None:
    from services.agents import sessions_view

    if not sessions_view.is_ref(ref) or sessions_view.find_cached(ref) is None:
        raise HTTPException(status_code=404, detail=f"I don't see a session {ref!r} right now")


@router.get("/agents/sessions")
async def agents_sessions() -> Dict[str, Any]:
    from services.agents import sessions_view

    return await sessions_view.listing()


@router.get("/agents/sessions/{ref}/log")
async def agents_session_log(ref: str) -> Dict[str, Any]:
    import asyncio

    from services.agents import sessions_view
    from services.agents.common import AgentError

    try:
        return await sessions_view.log_tail(ref)
    except AgentError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="its log took too long to read — the host may be asleep")


async def _tap(action: str, ref: str, text: Optional[str] = None) -> JSONResponse:
    from services.agents import sessions_view

    await sessions_view.ensure_listed()
    _known(ref)
    return JSONResponse(sessions_view.start_op(action, ref, text), status_code=202)


@router.post("/agents/sessions/{ref}/stop")
async def agents_session_stop(ref: str) -> JSONResponse:
    return await _tap("stop", ref)


@router.post("/agents/sessions/{ref}/message")
async def agents_session_message(ref: str, body: SessionMessage) -> JSONResponse:
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="the message is empty")
    return await _tap("message", ref, text[:4000])


@router.post("/agents/sessions/{ref}/done")
async def agents_session_done(ref: str) -> Dict[str, Any]:
    """The owner's "Done" on a finished session's Today card."""
    import asyncio

    from services.agents import sessions_view

    if not sessions_view.is_ref(ref) or not await asyncio.to_thread(sessions_view.mark_done, ref):
        raise HTTPException(status_code=404, detail=f"no session of mine {ref!r}")
    return {"ok": True, "ref": ref}
