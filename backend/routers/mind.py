"""``/api/mind`` — wake Edward's mind by hand and read what it decided.

The scheduler and the heartbeat invite wakes on their own; these
endpoints are for the owner and for verification.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from services import mind_service
from services.owner import owner_name

router = APIRouter()


class WakeRequest(BaseModel):
    reason: str = "manual"
    extra: str | None = None


@router.post("/mind/wake", status_code=202)
async def wake(req: WakeRequest):
    """Start a wake and answer at once (2026-09-25). A wake runs for minutes
    and a PWA served through a tunnel (Cloudflare gives up after 100 s, a
    524) cannot wait for it, so the wake runs as a tracked task (``request_wake``);
    ``GET /api/mind/now`` shows it running and ``/mind/recent`` its row.
    A press while the same wake is still pending or running joins it."""
    if req.reason not in mind_service.REASONS:
        raise HTTPException(status_code=400, detail=f"unknown reason {req.reason!r}; expected one of {list(mind_service.REASONS)}")
    started = mind_service.request_wake(req.reason, delay_s=0, extra=req.extra)
    return {"accepted": True, "reason": req.reason, "joined": not started}


@router.get("/mind/now")
async def now():
    """Edward's own live state for the PWA's live Edward (2026-09-25): the
    wake or pulse turn running now, his last wakes, the next one, what waits
    on the owner, the quota meter and his hands. Every source degrades on its
    own; never a 500. (The owner's device presence is ``/api/presence``.)"""
    from services import wake_state

    return await wake_state.snapshot()


@router.get("/mind/shape")
async def shape():
    """Only his body (``mind/now``'s ``wearing`` and ``moving``), for a screen that
    asks nothing else about him: the kitchen's."""
    from services import moves_service, shapes_service

    on = shapes_service.wearing()
    return {"wearing": {k: on.get(k) for k in ("shape", "name", "until")} if on else None,
            "moving": moves_service.for_screens()}


@router.get("/mind/wake/{turn_id}")
async def one_wake(turn_id: str):
    """One wake, running or over: the screen a tap on its lock screen card
    or on the widget opens (``glance_thought.wake_page``)."""
    from services import glance_thought

    if not glance_thought.valid_turn(turn_id):
        raise HTTPException(status_code=404, detail="no such wake")
    return await glance_thought.wake_page(turn_id)


@router.get("/mind/recent")
async def recent(limit: int = Query(20, ge=1, le=200)):
    return {"wakes": await mind_service.recent(limit=limit)}


@router.get("/mind/log")
async def log(days: int = Query(7, ge=1, le=90)):
    """Every wake with its pushes."""
    return await mind_service.log(days=days)


@router.get("/mind/intentions")
async def intentions():
    return {"intentions": await mind_service.open_intentions()}


@router.post("/mind/intentions/{memory_id}/close")
async def close_intention(memory_id: str):
    """"Stop watching" on an intention with no wake behind it (one with a
    wake is cancelled through ``PATCH /api/events/{id}``, which retires it).
    The memory stays, closed; never a delete."""
    from services import memory_service

    existing = await memory_service.get_memory_by_id(memory_id)
    if existing is None or existing.memory_type != "intention":
        raise HTTPException(status_code=404, detail="no such intention")
    closed, why = await memory_service.close_intention(memory_id, f"{owner_name()} said to stop watching this.")
    if closed is None:
        raise HTTPException(status_code=409, detail=why)
    return {"closed": True, "id": memory_id}


class SeenRequest(BaseModel):
    ids: list[str] = []


@router.post("/mind/thoughts/seen")
async def thoughts_seen(req: SeenRequest):
    """The owner has had these receipts on screen (Today's "What I did", the Edward
    tab's rows): they stop being "new". Never a demand, so never a badge
   ."""
    from services import wake_state

    return {"seen": await wake_state.mark_thoughts_seen(req.ids)}
