"""``/api/calls`` — Edward's phone calls, for the owner: the ones he
placed and, since 2026-12-21, the ones that came in (``direction: inbound``).

Read only: what each call was for, why he called (his ``reason``, in his
words), what started it (``source``, the wake and the journal entry), the
outcome, and the transcript. The ``call`` tool places calls; the signed
webhook (``POST /api/webhook/elevenlabs``) fills them in.

* ``GET /api/calls?limit=30`` — newest first, no transcript; ``who`` is what
  Contacts calls the number, else what his own task does ("Acme Insurance").
  Beside them ``number``, his own, and ``answers``, whether it is set up to
  be rung.
* ``GET /api/calls/usage`` — credits, Twilio's balance, this month's calls.
* ``GET /api/calls/{id}`` — one call with ``context``, ``max_minutes``,
  ``error`` and ``transcript: [{role: edward|them, text, t_s}]``, where what he
  looked up on the line carries ``kind: "checked"``; 404 for an unknown id,
  ``[]`` for a call with no transcript yet (never a 500).

Timestamps are Z-suffixed UTC, like the rest of the API.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query

router = APIRouter()

LIST_FIELDS = ("id", "created_at", "ended_at", "status", "direction", "to_number", "goal", "reason", "source", "call_result",
               "summary", "duration_s", "cost_usd", "conversation_id",
               # additive (beyond the contract): the wake it ran in and the two journal entries
               "wake_reason", "thought_id", "followup_thought_id",
               # learning from calls (2026-12-20): his review
               "goal_met")
DETAIL_FIELDS = LIST_FIELDS + ("context", "max_minutes", "error", "lesson", "reviewed_at")


def _z(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.replace(microsecond=0).isoformat() + "Z"


def _view(row: Any, fields) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for f in fields:
        v = getattr(row, f, None)
        out[f] = _z(v) if isinstance(v, datetime) else v
    return out


@router.get("/calls")
async def list_calls(limit: int = Query(30, ge=1, le=200)) -> Dict[str, Any]:
    from sqlalchemy import select

    from services.database import CallModel, async_session

    async with async_session() as session:
        rows = (await session.execute(select(CallModel).order_by(CallModel.created_at.desc()).limit(limit)))\
            .scalars().all()
    from services import call_answer, call_service

    names = await call_service.names_for(r.to_number for r in rows)
    return {"calls": [_view(r, LIST_FIELDS) | {"who": names.get(r.to_number)} for r in rows],
            "number": call_answer.own_number(), "answers": call_answer.is_set_up()}


@router.get("/calls/usage")
async def calls_usage() -> Dict[str, Any]:
    """What calling has left: ElevenLabs credits, Twilio's balance, this
    local month's calls (``call_service.usage``; never a 500)."""
    from services import call_service

    return await call_service.usage()


@router.get("/calls/{call_id}")
async def get_call(call_id: str) -> Dict[str, Any]:
    from sqlalchemy import select

    from services import call_service
    from services.database import CallModel, async_session

    async with async_session() as session:
        row = (await session.execute(select(CallModel).where(CallModel.id == call_id))).scalars().first()
    if row is None:
        raise HTTPException(status_code=404, detail="no such call")
    out = _view(row, DETAIL_FIELDS) | {"who": (await call_service.names_for([row.to_number])).get(row.to_number)}
    out["transcript"] = call_service.transcript_view(row.transcript_json, row.asks_json, row.duration_s)
    return out
