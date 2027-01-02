"""``/api/pursuits`` — what Edward is working at over days (2026-11-08).

The owner's side of a pursuit: see what he is working on and its log, start one
themselves ("track this price"), retime or re-budget it, pause it, close it.
Edward's side is the ``pursue`` tool; the logic both share is
``services/pursuit_logic.py``.

Nothing here runs a check. ``POST /api/pursuits/{id}/check`` only moves
``next_check_at`` to now and answers **202** — the sweep picks it up within
five minutes and the wake runs in its own tracked task. That is deliberate:
the Cloudflare tunnel gives up at 100 s (a 524), so a route that
synchronously ran an hour-long pursuit check would work on localhost and
fail in the owner's hand, which is the nastiest version of that bug.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services import errands
from services import pursuit_logic as pl
from services import pursuit_service as ps
from services import question_service

router = APIRouter()


class PursuitCreate(BaseModel):
    title: str = Field(..., max_length=200)
    goal: str = Field(..., max_length=2_000)
    every_hours: Optional[float] = None
    budget_usd: Optional[float] = None
    within_days: Optional[float] = None
    # An errand: where to look, the most the owner will pay, their terms.
    sources: Optional[List[str]] = None
    ceiling_usd: Optional[float] = None
    terms: Optional[str] = Field(None, max_length=2_000)


class FindState(BaseModel):
    key: str = Field(..., max_length=1_200)
    state: str = Field(..., max_length=20)


class PursuitUpdate(BaseModel):
    status: Optional[str] = None
    # The owner's Pass on a find, or its undo (2026-12-20): {key, state}.
    find: Optional[FindState] = None
    every_hours: Optional[float] = None
    budget_usd: Optional[float] = None
    result: Optional[str] = None
    note: Optional[str] = None
    sources: Optional[List[str]] = None
    ceiling_usd: Optional[float] = None
    terms: Optional[str] = Field(None, max_length=2_000)
    # The owner's answer to the question that waits on them: "the owner: …" on
    # the log, the wait cleared, the pursuit due.
    answer: Optional[str] = Field(None, max_length=2_000)


def _hours_to_seconds(hours: Optional[float]) -> Optional[int]:
    if hours is None:
        return None
    try:
        return max(1, int(float(hours) * 3600))
    except (TypeError, ValueError):
        return None


@router.get("/pursuits")
async def list_pursuits(include_closed: bool = False, limit: int = 50) -> dict:
    """What he is working on. ``include_closed`` adds the finished and
    abandoned ones, newest first, with their logs — what came of a pursuit is
    the point of keeping it."""
    statuses = pl.STATUSES if include_closed else pl.OPEN_STATUSES
    now = datetime.now(timezone.utc)
    # Where the owner asked each (their page links the thread).
    rows = await ps.with_origins(await ps.list_pursuits(statuses=statuses, limit=limit))
    return {
        "pursuits": [ps.public(p, now) for p in rows],
        "active": sum(1 for p in rows if p.status == "active"),
        "summary": pl.summary_line(rows, now),
    }


@router.post("/pursuits", status_code=201)
async def create_pursuit(body: PursuitCreate) -> dict:
    """The owner starts one themselves. ``created_by="owner"``, which is why a wake may
    not close it as done without saying what came of it."""
    deadline = None
    if body.within_days is not None:
        deadline = datetime.now(timezone.utc) + timedelta(days=max(0.0, float(body.within_days)))
    try:
        p = await ps.start(title=body.title, goal=body.goal,
                           cadence_seconds=_hours_to_seconds(body.every_hours),
                           budget_usd=body.budget_usd, deadline=deadline, created_by="owner",
                           sources=body.sources, ceiling_usd=body.ceiling_usd, terms=body.terms)
    except pl.PursuitRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ps.public(p)


@router.get("/pursuits/{pursuit_id}")
async def get_pursuit(pursuit_id: str) -> dict:
    p = await ps.get(pursuit_id)
    if p is None:
        raise HTTPException(status_code=404, detail="No such pursuit")
    return ps.public((await ps.with_origins([p]))[0])


@router.patch("/pursuits/{pursuit_id}")
async def update_pursuit(pursuit_id: str, body: PursuitUpdate) -> dict:
    """Retime it, re-budget it, add a line to the log, answer what waits on
    the owner (``answer``, ), or move its status. The owner's close may say nothing;
    Edward's may not. A close ends what hangs off it too (2026-12-21) and
    says so: ``stopped``, ``still`` (what could not be taken back; on ``done``
    his own reminders too) and ``related`` (looks it, untouched), each
    ``{kind, id, what, when, why}``."""
    ended: dict = {}
    p = await ps.get(pursuit_id)
    if p is None:
        raise HTTPException(status_code=404, detail="No such pursuit")
    try:
        if body.answer is not None:
            p = await _answer(pursuit_id, body.answer)
        if body.find is not None:
            p = await ps.set_find_state(pursuit_id, body.find.key, body.find.state, by="owner")
        if body.sources is not None or body.ceiling_usd is not None or body.terms is not None:
            p = await ps.set_terms(pursuit_id, sources=body.sources, ceiling_usd=body.ceiling_usd,
                                   terms=body.terms)
        if body.note:
            p = await ps.add_note(pursuit_id, body.note,
                                  next_check_in_seconds=_hours_to_seconds(body.every_hours))
        elif body.every_hours is not None or body.budget_usd is not None:
            p = await _retime(pursuit_id, body.every_hours, body.budget_usd)
        if body.status is not None:
            if body.status not in pl.STATUSES:
                raise HTTPException(status_code=400,
                                    detail=f"status is one of {', '.join(pl.STATUSES)}")
            if body.status in pl.CLOSED_STATUSES:
                out = await errands.stop([errands.Target("task", p.id, p)], by="owner", status=body.status,
                                         words=body.result or "", result=body.result)
                p, ended = out.closed[0], out.public()
            else:
                p = await ps.close(pursuit_id, status=body.status, result=body.result, by="owner")
        elif body.result:
            p = await ps.add_note(pursuit_id, body.result)
    except pl.PursuitRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**ps.public((await ps.with_origins([p]))[0]), **ended}


async def _answer(pursuit_id: str, text: str):
    """The answer of a client that names the task and not the question: the
    same door as the card's (``question_service``). With nothing waiting it
    is the owner's word on the log."""
    q = await question_service.find(f"{question_service.TASK_REF}{pursuit_id}")
    if q is None:
        return await ps.answer(pursuit_id, text)
    try:
        await question_service.answer(q.id, client_id=str(uuid.uuid4()), text=text)
    except question_service.BadAnswer as exc:
        raise pl.PursuitRefused(str(exc)) from exc
    return await ps.get(pursuit_id)


async def _retime(pursuit_id: str, every_hours: Optional[float],
                  budget_usd: Optional[float]):
    """Change the cadence and the budget without writing a log line."""
    from sqlalchemy import select

    from services.database import PursuitModel, async_session

    now = datetime.now(timezone.utc)
    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == pursuit_id))).scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="No such pursuit")
        if every_hours is not None:
            row.cadence_seconds = pl.clean_cadence(_hours_to_seconds(every_hours),
                                                   default=row.cadence_seconds)
            if row.status == "active":
                row.next_check_at = ps._naive(
                    pl.schedule_next(ps.to_pursuit(row), now, row.cadence_seconds))
        if budget_usd is not None:
            row.budget_usd = pl.clean_budget(budget_usd, default=row.budget_usd)
        row.updated_at = ps._naive(now)
        await s.commit()
        await s.refresh(row)
        return ps.to_pursuit(row)


@router.post("/pursuits/{pursuit_id}/check", status_code=202)
async def check_now(pursuit_id: str) -> dict:
    """"Look now": bring ``next_check_at`` forward and let the sweep do it.

    **202, never a synchronous run.** A pursuit check is a full wake — up to
    an hour of tools — and the tunnel gives up at 100 s. See the module
    docstring.
    """
    from sqlalchemy import select

    from services.database import PursuitModel, async_session

    now = datetime.now(timezone.utc)
    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == pursuit_id))).scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="No such pursuit")
        if row.status in pl.CLOSED_STATUSES:
            raise HTTPException(status_code=400, detail=f"That pursuit is {row.status}")
        row.status = "active"
        row.next_check_at = ps._naive(now)
        row.updated_at = ps._naive(now)
        await s.commit()
    return {"queued": True, "id": pursuit_id,
            "detail": "He'll pick it up on the next sweep (within five minutes)."}


@router.delete("/pursuits/{pursuit_id}")
async def delete_pursuit(pursuit_id: str) -> dict:
    """The owner's delete. Edward has no delete at all — he gives up on a pursuit
    and keeps the log, because what came of it is what he learns from. An open
    one is stopped first, so nothing it started outlives it."""
    from sqlalchemy import delete as sa_delete

    from services.database import PursuitModel, async_session

    p = await ps.get(pursuit_id)
    if p is not None and p.status not in pl.CLOSED_STATUSES:
        await errands.stop([errands.Target("task", p.id, p)], by="owner")
    async with async_session() as s:
        result = await s.execute(sa_delete(PursuitModel).where(PursuitModel.id == pursuit_id))
        await s.commit()
    if not result.rowcount:
        raise HTTPException(status_code=404, detail="No such pursuit")
    return {"deleted": True, "id": pursuit_id}
