"""REST API for the household hub (`/hub`) — the pet-station touchscreen."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services import hub_service

router = APIRouter()


@router.get("/hub/board")
async def board():
    """Everything the pet screen renders, in one payload."""
    return await hub_service.get_board()


class LogRequest(BaseModel):
    given_by: str
    status: str = "given"      # "given" | "skipped" | "refused"
    method: str = "tap"        # "tap" | "voice"
    note: Optional[str] = None
    # The care day the tap was for (Today sends the board's; the hub's own
    # taps send none). A different one is refused, never logged as today's.
    for_care_day: Optional[str] = None


def _current_care_day():
    from services.hub_pet_service import care_day_for
    from services.hub_service import _now_local

    return care_day_for(_now_local())


@router.post("/hub/care/{item_id}/log")
async def log_care(item_id: str, req: LogRequest):
    if req.for_care_day and req.for_care_day != _current_care_day().isoformat():
        raise HTTPException(
            status_code=409,
            detail="That dose was for yesterday's care day — refresh Today",
        )
    result = await hub_service.log_care(
        item_id,
        given_by=req.given_by,
        status=req.status,
        method=req.method,
        note=req.note,
    )
    # Whoever logs a dose at the hub is standing at it.
    await hub_service.touch_hub_person(req.given_by)
    return result


@router.delete("/hub/care/{item_id}/log")
async def undo_care(item_id: str):
    """Undo today's log for an item. Prominent on the hub by design."""
    return await hub_service.undo_care(item_id)


# ---------------------------------------------------------------------------
# Who is at the hub (2026-09-24): the household, not a user
# ---------------------------------------------------------------------------

class WhoRequest(BaseModel):
    person: str


@router.get("/hub/who")
async def get_who():
    """Who is at the hub right now (``person``, null after 30 min idle) and
    who lives there (``people``, ``EDWARD_HOUSEHOLD``, owner first)."""
    return await hub_service.get_hub_person()


@router.post("/hub/who")
async def post_who(req: WhoRequest):
    """The hub's who-toggle changed (fire-and-forget from the panel)."""
    try:
        return await hub_service.set_hub_person(req.person)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

@router.get("/hub/lists")
async def lists():
    return await hub_service.get_lists()


class AddItemRequest(BaseModel):
    text: str
    created_by: str


@router.post("/hub/lists/{list_name}/items")
async def add_list_item(list_name: str, req: AddItemRequest):
    result = await hub_service.add_list_item(list_name, req.text, req.created_by)
    await hub_service.touch_hub_person(req.created_by)
    return result


class ItemDoneRequest(BaseModel):
    done: bool
    done_by: str


@router.patch("/hub/lists/items/{item_id}")
async def set_list_item_done(item_id: str, req: ItemDoneRequest):
    result = await hub_service.set_list_item_done(item_id, req.done, req.done_by)
    await hub_service.touch_hub_person(req.done_by)
    return result


@router.delete("/hub/lists/items/{item_id}")
async def delete_list_item(item_id: str):
    return await hub_service.delete_list_item(item_id)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/hub/health")
async def health():
    from services import hub_health_service

    return await hub_health_service.collect()


# ---------------------------------------------------------------------------
# Photo screensaver
# ---------------------------------------------------------------------------

@router.get("/hub/photos")
async def photos(seed: int = 0):
    """The kiosk's playlist: hidden photos dropped, the screensaver's
    filter and order applied, and what is known about each photo."""
    from services import hub_album_service

    return await hub_album_service.kiosk_listing(seed)


# The album itself (files, order, favourites, captions, tags) is one shared
# set of routes (routers/hub_album.py).
from routers.hub_album import build_album_router  # noqa: E402

router.include_router(build_album_router("owner"), prefix="/hub")


# ---------------------------------------------------------------------------
# Screensaver settings
# ---------------------------------------------------------------------------

class HubSettingsPatch(BaseModel):
    slide_seconds: Optional[int] = None
    transition: Optional[str] = None
    edward_presents: Optional[bool] = None
    order: Optional[str] = None
    only: Optional[str] = None
    show_clock: Optional[bool] = None
    show_captions: Optional[bool] = None
    memories: Optional[bool] = None
    screensaver_minutes: Optional[int] = None
    night_mode: Optional[str] = None
    night_start: Optional[int] = None
    night_end: Optional[int] = None
    show_pets: Optional[bool] = None
    weather_place: Optional[str] = None


@router.get("/hub/settings")
async def hub_settings():
    from services import hub_settings_service

    return await hub_settings_service.get_settings()


@router.patch("/hub/settings")
async def patch_hub_settings(patch: HubSettingsPatch):
    from services import hub_settings_service

    return await hub_settings_service.update_settings(
        patch.model_dump(exclude_none=True)
    )


# ---------------------------------------------------------------------------
# Canvas — Edward's universal expression surface on this screen
# ---------------------------------------------------------------------------


class CanvasRequest(BaseModel):
    kind: str
    title: Optional[str] = None
    source: Optional[str] = None
    body: Optional[str] = None
    seconds: int = 0


@router.get("/hub/canvas")
async def get_canvas(after: int = 0):
    """What is over the hub, and what Edward asked it to do since ``after``
    (a page to turn to, a timer to start) — each command once."""
    from services import hub_canvas_service, hub_command_service
    content = await hub_canvas_service.current()
    return {"content": content.as_dict() if content else None,
            "commands": await hub_command_service.pending(after)}


@router.get("/hub/live")
async def hub_live(after: int = 0, parts: Optional[str] = None, start: Optional[str] = None, days: int = 3):
    """The kiosk's one poll: the canvas and Edward's commands since
    ``after`` always, plus ``parts=glance`` (the slideshow's note and next
    event) or ``parts=home`` (the counter). A failed part is null and named
    in ``errors``; the others still answer."""
    from services import hub_live_service

    return await hub_live_service.snapshot(after=after, parts=parts, start=start, days=days)


@router.get("/hub/kiosk")
async def get_kiosk():
    """What the panel last said about itself, and why voice cannot work there (if it cannot)."""
    from services import hub_command_service
    report = await hub_command_service.report()
    return {"report": report, "voice": hub_command_service.voice_verdict(report)}


@router.post("/hub/kiosk")
async def post_kiosk(raw: Dict[str, Any]):
    from services import hub_command_service
    report = await hub_command_service.save_report(raw)
    return {"report": report, "voice": hub_command_service.voice_verdict(report)}


class AskRequest(BaseModel):
    text: str
    conversation_id: Optional[str] = None


HUB_ASK_TIMEOUT_S = 85  # under the tunnel's 100 s, though the hub is on the LAN


async def _run_hub_turn(text: str, conversation_id: str) -> str:
    """One typed question from the panel: the household's turn, exactly as
    the hub's voice runs it — never the owner's rights, and in Edward's own
    spend share."""
    from services import llm_spend
    from services.conversation_service import conversation_exists, create_conversation, increment_message_count
    from services.graph import chat_with_memory, get_graph
    from services.settings_service import get_settings

    if await conversation_exists(conversation_id):
        await increment_message_count(conversation_id)
    else:
        await create_conversation(conversation_id, text[:50], channel="voice")
    settings = await get_settings()
    with llm_spend.own_work_scope():
        return await chat_with_memory(
            turn_source="hub_voice", message=text, conversation_id=conversation_id,
            system_prompt=settings.system_prompt, model=settings.model, temperature=settings.temperature,
            graph=await get_graph(),
        )


@router.post("/hub/ask")
async def hub_ask(req: AskRequest):
    """Ask Edward from the panel's keyboard: for a hub with no microphone,
    or a kitchen too loud to talk in."""
    import asyncio
    import uuid

    text = (req.text or "").strip()[:2000]
    if not text:
        raise HTTPException(status_code=422, detail="say something first")
    conversation_id = req.conversation_id or str(uuid.uuid4())
    try:
        reply = await asyncio.wait_for(_run_hub_turn(text, conversation_id), HUB_ASK_TIMEOUT_S)
    except asyncio.TimeoutError:
        reply = "That is taking me longer than a minute. I will leave a note here when it is done."
    return {"reply": str(reply or "").strip() or "I have nothing to say to that.", "conversation_id": conversation_id}


@router.post("/hub/canvas")
async def post_canvas(req: CanvasRequest):
    from services import hub_canvas_service
    try:
        return await hub_canvas_service.show(kind=req.kind, title=req.title, source=req.source,
                                             body=req.body, seconds=req.seconds, shown_by="user")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.delete("/hub/canvas")
async def delete_canvas(by: str = "tap"):
    """A tap on the screen, or Settings. Records who dismissed it."""
    from services import hub_canvas_service
    return {"cleared": await hub_canvas_service.clear(by=by)}


# ---------------------------------------------------------------------------
# The counter (2026-11-09): messages, the shared calendar, the video shelf
# ---------------------------------------------------------------------------


class MessageRequest(BaseModel):
    body: str
    title: Optional[str] = None
    kind: str = "note"
    to: Optional[str] = None       # someone in the household, or "everyone"
    sender: str = "hub"            # who is at the panel
    seconds: int = 0


@router.get("/hub/messages")
async def hub_messages():
    from services import hub_messages_service

    return {"messages": await hub_messages_service.current()}


@router.post("/hub/messages")
async def post_hub_message(req: MessageRequest):
    """A note typed at the panel, from one of the house to the other."""
    from services import hub_messages_service

    try:
        return await hub_messages_service.post(body=req.body, title=req.title, kind=req.kind, to=req.to,
                                               sender=req.sender, seconds=req.seconds)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


class SeenRequest(BaseModel):
    person: Optional[str] = None


@router.post("/hub/messages/{message_id}/seen")
async def hub_message_seen(message_id: str, req: SeenRequest):
    from services import hub_messages_service

    if not await hub_messages_service.seen(message_id, req.person):
        raise HTTPException(status_code=404, detail="Not found")
    await hub_service.touch_hub_person(req.person)
    return {"seen": message_id}


@router.get("/hub/calendar")
async def hub_calendar(start: Optional[str] = None, days: int = 7):
    """The shared calendar, ``days`` local dates from ``start`` (default
    today). ``available: false`` when it can't be read — never an empty week."""
    from services import hub_calendar_service

    return await hub_calendar_service.window(start, days)


@router.get("/hub/videos")
async def hub_videos():
    from services import hub_video_service

    return {"videos": await hub_video_service.shelf()}


@router.get("/hub/videos/search")
async def hub_video_search(q: str = ""):
    """YouTube, searched. 502 when it cannot be reached or read."""
    from services import hub_video_service

    try:
        return {"videos": await hub_video_service.search(q)}
    except hub_video_service.SearchFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/hub/weather")
async def hub_weather():
    """The weather where the house is: now, the next hours, the week. 503
    when it has never been read, never a guess."""
    from services import hub_weather_service

    found = await hub_weather_service.current()
    if found is None:
        raise HTTPException(status_code=503, detail="The weather can't be read right now")
    return found


class PlayRequest(BaseModel):
    url: str
    title: Optional[str] = None


@router.post("/hub/videos/play")
async def hub_video_play(req: PlayRequest):
    """Tap a video on the shelf back on."""
    from services import hub_canvas_service

    try:
        return await hub_canvas_service.show(kind="video", title=req.title, source=req.url, shown_by="user")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
