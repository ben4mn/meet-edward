"""``POST /api/questions/{id}/answer`` — the owner answers a question's card (2026-12-21).

One route for every place the card is drawn: Today, the task's page and the chat it was left in. A Reply on the lock
screen (``POST /api/push/reply``) ends in the same function, ``question_service.answer``.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services import chat_detached, question_service

router = APIRouter()

ANSWER_MAX_CHARS = 4000


class AnswerBody(BaseModel):
    """``choice``: the index he tapped. ``text``: what he typed instead. ``client_id``: the app's id for this one
    answer; a retry with the same id starts nothing."""
    choice: Optional[int] = None
    text: str = ""
    client_id: str


@router.post("/questions/{question_id}/answer", status_code=202)
async def answer_question(question_id: str, body: AnswerBody) -> dict:
    """His own turn starts in the chat the question came from, and this answers at once: ``{status, conversation_id,
    turn_id, new_thread, ask}`` — ``ask`` is the card with his answer on it. ``status`` ``already_answered``: it was,
    and nothing changed."""
    client_id = chat_detached.clean_client_id(body.client_id)
    if client_id is None:
        raise HTTPException(status_code=400, detail="client_id required (letters, digits, : _ . -)")
    try:
        out = await question_service.answer(question_id, client_id=client_id, choice=body.choice,
                                            text=body.text[:ANSWER_MAX_CHARS])
    except question_service.BadAnswer as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if out is None:
        raise HTTPException(status_code=404, detail="I can't find that question any more.")
    return out
