"""Presence beacons: which of the owner's screens is awake, and are they at it?

``POST /api/presence/beacon`` is on the auth middleware's public list so a
script on another Mac (or his Mac app) can call it with the
widget token in the *body* — never in the URL. A signed-in browser tab can
omit the token; its session cookie is checked instead. The widget token is
owner-equivalent for chat (``POST /api/widget/chat`` runs owner turns with
it), so it belongs only on the owner's own devices.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from services import auth_service, presence_service
from services.widget_service import verify_token

router = APIRouter()


class BeaconBody(BaseModel):
    token: Optional[str] = None
    device_id: str = Field(..., min_length=1, max_length=120)
    device_name: Optional[str] = None
    kind: str
    state: str = "active"
    idle_seconds: int = 0
    app: Optional[str] = None
    account: Optional[str] = Field(None, max_length=200)
    capabilities: List[str] = Field(default_factory=list)


async def _authorized(request: Request, body: BeaconBody) -> bool:
    if body.token:
        return await verify_token(body.token, touch=False)
    cookie = request.cookies.get("edward_token")
    return bool(cookie and auth_service.verify_token(cookie))


@router.post("/presence/beacon")
async def post_beacon(body: BeaconBody, request: Request):
    if not await _authorized(request, body):
        raise HTTPException(status_code=401, detail="Invalid token")
    try:
        await presence_service.record_beacon(body.model_dump(exclude={"token"}))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    state = await presence_service.get_attention_state(fresh=True)
    return {"ok": True, "attention": state.as_dict()}


class AliasBody(BaseModel):
    alias: Optional[str] = Field(None, max_length=120)


@router.patch("/presence/devices/{device_id}")
async def name_device(device_id: str, body: AliasBody):
    """The owner's name for one of their devices ("Work MacBook Pro"); null clears it."""
    if not await presence_service.set_alias(device_id, body.alias):
        raise HTTPException(status_code=404, detail="No such device")
    return {"ok": True, "device_id": device_id, "alias": body.alias}


@router.get("/presence/state")
async def get_state():
    state = await presence_service.get_attention_state(fresh=True)
    return {"attention": state.as_dict(), "beacons": [b.as_dict() for b in presence_service.list_beacons()]}
