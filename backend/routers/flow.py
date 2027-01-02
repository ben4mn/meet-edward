"""``/api/flow`` — the owner's chats and Edward's own thinking as one list of
records (2026-12-26; ``services/flow_service.py``).

* ``GET /api/flow?show=all|mine|own|errands|others|solo&q=&before=&limit=`` —
  ``{items, next}``, newest first; ``next`` is the ``before`` of the next page.
  ``types=chat,request,thought,did,people,quiet`` keeps only those.
* ``GET /api/flow/story/{id}`` — one story and every record in it.
* ``GET /api/flow/{kind}/{id}`` — one opened ``wake``, ``errand`` or ``call``
  (a chat opens through ``/api/conversations/{id}``).
* ``POST /api/flow/wake/{id}/ask`` — the thread to ask him about it in.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query

from services import flow_service

router = APIRouter()


@router.get("/flow")
async def read_flow(show: str = "all", q: str = Query("", max_length=200), before: Optional[str] = Query(None, max_length=200),
                    limit: int = Query(40, ge=1, le=flow_service.MAX_LIMIT), types: str = Query("", max_length=80)) -> Dict[str, Any]:
    return await flow_service.page(show, q, before, limit, types)


@router.get("/flow/story/{story_id}")
async def read_story(story_id: str) -> Dict[str, Any]:
    from services import story_service

    found = await story_service.one(story_id)
    if found is None:
        raise HTTPException(status_code=404, detail="no such story")
    return found


@router.get("/flow/{kind}/{record_id}")
async def read_record(kind: str, record_id: str) -> Dict[str, Any]:
    found = await flow_service.record(f"{kind}:{record_id}")
    if found is None:
        raise HTTPException(status_code=404, detail="no such record")
    return found


@router.post("/flow/wake/{record_id}/ask")
async def ask_about_wake(record_id: str) -> Dict[str, Any]:
    cid = await flow_service.ask(record_id)
    if cid is None:
        raise HTTPException(status_code=404, detail="no such record")
    return {"conversation_id": cid}
