"""``/api/notes`` — Edward's notes on Today (UX pass 2026-09-25).

A note that needs the owner is a card on Today. "Done" expires it now (with the
rest of its card, ``also``: notes sharing a title are one card); the list
is what a "and 3 more" link opens.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services import notes_service as ns

router = APIRouter()


class DismissBody(BaseModel):
    also: Optional[List[str]] = None


@router.get("/notes")
async def list_notes(hours: float = 24, limit: int = 60):
    """Live notes, newest first (ideas have their own list)."""
    rows = await ns.recent_notes(hours=hours, limit=max(1, min(limit, 200)), unexpired_only=True)
    return {"notes": [ns.note_dict(n) for n in rows if n.kind != ns.IDEA_KIND]}


@router.post("/notes/{note_id}/dismiss")
async def dismiss_note(note_id: str, body: Optional[DismissBody] = None):
    n = await ns.dismiss_notes(note_id, (body.also if body else None) or [])
    if n is None:
        raise HTTPException(status_code=404, detail="Note not found")
    from services.today_service import forget_needs_count

    forget_needs_count()  # the number on Today's tab goes down with the card
    try:
        # The same question held on the lock screen (a Live Activity) comes
        # down with its card. Never in the way of Done.
        from services import live_activity

        live_activity.note_dismissed(note_id, (body.also if body else None) or [])
    except Exception as exc:  # noqa: BLE001
        print(f"[notes] live activity hook failed: {type(exc).__name__}")
    return {"ok": True, "dismissed": n}
