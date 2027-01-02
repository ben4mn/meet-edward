"""``/api/wishlist`` — what Edward means to change about himself.

Edward files wishes with ``edward wish`` and builds them himself (``agents
evolve``); this router is the Settings → Work → Improving myself page. The
owner can ask for a change (``source: "owner"``), put one first, or drop one:
that leaves a line on it, so Edward knows it was the owner.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services import wishlist_service as ws

router = APIRouter()


class WishCreate(BaseModel):
    title: str = Field(..., max_length=ws.MAX_TITLE)
    why: str = ""
    detail: Optional[str] = None
    priority: Optional[int] = 2


class WishUpdate(BaseModel):
    status: Optional[str] = None
    title: Optional[str] = Field(None, max_length=ws.MAX_TITLE)
    why: Optional[str] = None
    detail: Optional[str] = None
    priority: Optional[int] = None
    # the plan item that covers it ("" clears it).
    roadmap_id: Optional[str] = Field(None, max_length=20)


def _status_or_400(status: Optional[str]) -> Optional[str]:
    if status is None:
        return None
    try:
        return ws.normalize_status(status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/wishlist")
async def list_wishlist(status: Optional[str] = None):
    """Every wish, open ones first; ``?status=`` narrows to one status."""
    return {"items": await ws.list_wishes(status=_status_or_400(status))}


@router.post("/wishlist")
async def add_wish(body: WishCreate):
    """The owner adds a wish of their own."""
    if not body.title.strip():
        raise HTTPException(status_code=400, detail="a wish needs a title")
    return await ws.add_wish(
        title=body.title,
        why=body.why,
        detail=body.detail,
        priority=body.priority if body.priority is not None else 2,
        source="owner",
    )


@router.patch("/wishlist/{wish_id}")
async def update_wish(wish_id: str, body: WishUpdate):
    """Edit any field; the status must be one of the allowed list."""
    status = _status_or_400(body.status)
    item = await ws.update_wish(
        wish_id,
        status=status,
        title=body.title,
        why=body.why,
        detail=body.detail,
        priority=body.priority,
        roadmap_id=body.roadmap_id,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="No such wish")
    if status == "declined":
        item = await ws.note_wish(wish_id, ws.DROPPED_BY_OWNER) or item
    return item


@router.delete("/wishlist/{wish_id}")
async def delete_wish(wish_id: str):
    return {"deleted": await ws.delete_wish(wish_id)}
