"""REST API endpoints for the owner's iPhone widget."""

import uuid

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from services.widget_service import (
    get_or_create_token,
    regenerate_token,
    verify_token,
    get_widget_state,
    widget_mood,
)

router = APIRouter()


@router.get("/widget")
async def get_widget(token: str = Query(..., description="Widget access token")):
    """Fetch widget JSON for the phone. Authenticated via query param token.
    ``mood`` is ``"think"`` while a wake or the pulse runs, else null
    (``widget_service.widget_mood``: in memory, never raises); ``mind`` is
    what he is on now and his last thought, each fit for a lock screen, with
    the path a tap opens (``glance_thought.mind``)."""
    if not await verify_token(token):
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    from services import glance_thought

    state = await get_widget_state()
    return {**await _with_hidden_riddle(state), "mood": widget_mood(), "mind": await glance_thought.mind()}


async def _with_hidden_riddle(state: dict) -> dict:
    """(2026-12-19): a riddle still owed its answer rides a hidden
    field, ``riddle: {question, answer, asked_at}``, that the widget never
    draws — for a widget that can show it on a tap;
    the reveal card the day after is still his. The picture's note (his
    ``why``, read aloud by the native widget) loses the answer while it is
    owed. Never fails the route."""
    try:
        from datetime import datetime, timezone

        from services import widget_card_store, widget_cards

        riddle = widget_cards.hidden_riddle(await widget_card_store.recent_cards(), datetime.now(timezone.utc))
    except Exception as exc:  # noqa: BLE001
        print(f"[widget] hidden riddle unavailable: {type(exc).__name__}: {exc}")
        riddle = None
    out = {**state, "riddle": riddle}
    picture = state.get("picture")
    if riddle and isinstance(picture, dict) and picture.get("note"):
        out["picture"] = {**picture, "note": widget_cards.scrub_answer(picture["note"], riddle["answer"])}
    return out


@router.get("/widget/picture")
async def get_widget_picture(token: str = Query(..., description="Widget access token")):
    """The picture Edward drew for the widget (picture mode), as a PNG."""
    if not await verify_token(token, touch=False):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    from services.widget_service import get_widget_picture_png

    png = await get_widget_picture_png()
    if png is None:
        raise HTTPException(status_code=404, detail="No picture on the widget")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/widget/cards")
async def widget_cards_list(limit: int = Query(30, ge=1, le=200)):
    """What Edward drew on the widget and where each card came from:
    newest first, each with its provenance and one line on why
    (``widget_cards.provenance_phrase``). The owner's cookie only (the middleware);
    the phone's ``GET /api/widget`` never carries provenance."""
    from services import widget_card_store, widget_cards

    cards = await widget_card_store.recent_cards(limit=limit)
    out = []
    for c in reversed(cards):
        prov = c.get("provenance")
        out.append({"id": c["id"], "at": c["at"].isoformat().replace("+00:00", "Z") if c.get("at") else None,
                    "kind": c["kind"], "title": c["title"], "note": c["note"], "source": c["source"],
                    "provenance": prov, "why": widget_cards.provenance_phrase(prov),
                    "own": widget_cards.cites_owner(c)})
    return {"cards": out}


class WidgetChatRequest(BaseModel):
    token: str
    message: str


@router.post("/widget/chat")
async def widget_chat(req: WidgetChatRequest):
    """Send a message to Edward from the widget.

    Authenticated via widget token. Returns conversation_id + response text.
    The turn is the owner's (``widget`` is an owner source,
    services/toolset/policy.py: every read, sends, pushes), so the widget
    token is owner-equivalent for chat: whoever holds it can talk to Edward
    as the owner. Keep it private; ``POST /api/widget/token/regenerate``
    replaces a leaked one.
    """
    if not await verify_token(req.token):
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    from services.graph import get_graph, chat_with_memory
    from services.settings_service import get_settings
    from services.conversation_service import create_conversation

    settings = await get_settings()
    graph = await get_graph()
    conversation_id = str(uuid.uuid4())

    title = req.message[:50].strip()
    if len(req.message) > 50:
        title += "..."
    await create_conversation(conversation_id, title)

    response = await chat_with_memory(
        turn_source="widget",
        message=req.message,
        conversation_id=conversation_id,
        system_prompt=settings.system_prompt,
        model=settings.model,
        temperature=settings.temperature,
        graph=graph,
    )

    return {
        "conversation_id": conversation_id,
        "response": response,
    }


@router.get("/widget/token")
async def get_widget_token():
    """Get the current widget token (cookie-authenticated via middleware)."""
    token = await get_or_create_token()
    return {"token": token}


@router.post("/widget/token/regenerate")
async def regenerate_widget_token():
    """Regenerate the widget token (cookie-authenticated via middleware)."""
    token = await regenerate_token()
    return {"token": token}


@router.post("/widget/refresh")
async def refresh_widget():
    """Recompose the widget now from the hub board (Settings button / debugging).
    Forces past the custom-content hold and drops any stale script."""
    from services.widget_expression_service import refresh_widget_expression

    out = await refresh_widget_expression("manual", force=True)
    return {"refreshed": out is not None, "subtitle": (out or {}).get("subtitle")}


@router.post("/widget/pulse")
async def pulse_widget():
    """Ask Edward to look at his surfaces now (Settings button / debugging)."""
    from services.expression_service import run_expression_pulse

    return await run_expression_pulse("manual")
