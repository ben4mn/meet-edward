"""Read and save the settings row, and what each kind of turn runs on."""

from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from models import Settings, SettingsUpdate
from services.settings_service import get_settings, update_settings

router = APIRouter()

@router.get("/settings", response_model=Settings)
async def read_settings():
    """Get the current Edward settings."""
    try:
        settings = await get_settings()
        return settings
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/settings", response_model=Settings)
async def save_settings(settings_update: SettingsUpdate):
    """Update Edward's settings. Any ``model`` is saved as sent: one that is
    not a current Claude id changes nothing (``llm_utils.turn_model_for``)."""
    try:
        settings = await update_settings(settings_update)
        return settings
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/settings/models")
async def get_available_models():
    """What each kind of turn runs on (``services/claude_routing.py``)."""
    from services.llm_utils import background_model, voice_model
    from services.mind_service import routing_summary

    return {
        "provider": "anthropic",
        "background_model": background_model(),
        "voice_model": voice_model(),
        **routing_summary(),
    }


@router.get("/settings/fuel")
async def fuel():
    """What was spent today, what credit is left, and whether calls go out."""
    from services.llm_spend import fuel_status

    return await fuel_status()


class SwitchChange(BaseModel):
    id: str
    value: Any = None  # null: back to the default


async def _change(body: SwitchChange, by: str) -> dict:
    from services import switches_service

    try:
        return await switches_service.change(body.id, body.value, by=by)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"there is no setting called {body.id}")
    except switches_service.BadValue as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/settings/board")
async def settings_board():
    """The settings page: sections of switches and ways to each panel."""
    from services import switches_service

    return await switches_service.board()


@router.patch("/settings/board")
async def change_setting(body: SwitchChange):
    """One switch, set for good; answers its row as it now stands."""
    return await _change(body, "owner")


def _his_shell(request: Request) -> None:
    """Only a program on this Mac: a loopback peer with no proxy header, and
    no page in a browser there (which would send an Origin)."""
    from services import client_ip

    if not client_ip.is_direct_loopback(request) or "origin" in request.headers or "sec-fetch-site" in request.headers:
        raise HTTPException(status_code=403, detail="only Edward's own shell asks here")


@router.get("/settings/own", response_class=PlainTextResponse)
async def his_settings(request: Request, word: str = ""):
    """``edward settings [WORD]``: the same switches as text, or those about it."""
    _his_shell(request)
    from services import switches_service

    return switches_service.text(await switches_service.board(), word)


class RuleChange(BaseModel):
    rule: str
    why: str = ""
    text: Optional[str] = None  # the whole of it, or old and new
    old: Optional[str] = None
    new: Optional[str] = None
    undo: bool = False
    to: Optional[int] = None
    default: bool = False
    thread: Optional[str] = None
    theirs: bool = False  # somebody else is behind the turn


@router.get("/rules/own", response_class=PlainTextResponse)
async def his_rules(request: Request, rule: Optional[str] = None, version: Optional[int] = None,
                    default: bool = False, history: bool = False):
    """``edward rules``: the words he runs on, one of them, or their history."""
    _his_shell(request)
    from services import own_rules

    try:
        if history:
            return await own_rules.history(rule)
        return await own_rules.show(rule, version=version, default=default) if rule else await own_rules.listing()
    except own_rules.BadRule as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/rules/own")
async def change_his_rule(body: RuleChange, request: Request):
    """``edward rules edit | undo``: live at once, the old version kept."""
    _his_shell(request)
    from services import own_rules

    try:
        return await own_rules.change(body.rule, why=body.why, new_text=body.text, old=body.old, new=body.new,
                                      undo=body.undo, to=body.to, reset=body.default, thread=body.thread, theirs=body.theirs)
    except own_rules.BadRule as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/settings/own")
async def change_his_setting(body: SwitchChange, request: Request):
    """``edward set ID VALUE``."""
    _his_shell(request)
    return await _change(body, "edward")
