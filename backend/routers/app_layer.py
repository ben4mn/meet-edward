"""Edward's changes to the app the owner sees (:mod:`services.app_layer`).

``GET /api/app/layer`` is what the app draws over itself (the owner's session);
``/api/app/own`` and ``/api/app/see`` are his shell's (``edward app``)."""

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from routers.settings import _his_shell
from services import app_layer

router = APIRouter()


@router.get("/app/layer")
def get_layer(response: Response, have: Optional[str] = None):
    """The layer; only its version when the app already has it."""
    response.headers["Cache-Control"] = "no-store"
    now = app_layer.layer()
    return {"version": now["version"]} if have == now["version"] else now


class Trouble(BaseModel):
    version: str
    why: Literal["hid", "froze"]


@router.post("/app/trouble")
def layer_trouble(body: Trouble):
    """A device took the layer off by itself; ``edward app`` says so."""
    return {"noted": app_layer.note_trouble(body.version, body.why)}


@router.get("/app/own", response_class=PlainTextResponse)
def his_layer(request: Request):
    """``edward app``."""
    _his_shell(request)
    return app_layer.listing()


class See(BaseModel):
    page: str = "/today"
    size: Literal["phone", "desktop"] = "desktop"
    light: bool = False
    plain: bool = False
    whole: bool = False
    draft: Optional[str] = None
    base: str = app_layer.APP_URL


@router.post("/app/see", response_class=PlainTextResponse)
async def see_app(body: See, request: Request):
    """``edward app see``: a picture of a page as the owner has it, and its parts."""
    _his_shell(request)
    try:
        return app_layer.said(await app_layer.see(**body.model_dump()))
    except app_layer.CantSee as exc:
        raise HTTPException(status_code=400, detail=str(exc))
