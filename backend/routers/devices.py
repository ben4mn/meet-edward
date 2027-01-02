"""The devices Edward is on (2026-12-29): their names, places and location
sharing. Rules: ``services/device_service.py``."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services import device_service

router = APIRouter()


class SharingBody(BaseModel):
    sharing: str
    paused_until: Optional[datetime] = None
    name: Optional[str] = Field(None, max_length=120)
    kind: str = "iphone-pwa"
    app: Optional[str] = Field(None, max_length=200)
    device_token: Optional[str] = None
    bundle_id: Optional[str] = None
    environment: Optional[str] = None


class FixBody(BaseModel):
    lat: float
    lon: float
    accuracy_m: Optional[float] = Field(None, ge=0)
    at: datetime
    place: Optional[str] = Field(None, max_length=300)


class DeviceBody(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    set_place: Optional[str] = Field(None, max_length=300)


async def change_sharing(by: str, device_id: str, body: SharingBody) -> Dict[str, Any]:
    from services import push_apns

    env = (body.environment or "").strip().lower()
    try:
        return {"device": await device_service.set_sharing(
            device_id, body.sharing, by=by, paused_until=body.paused_until, name=body.name, kind=body.kind,
            app=body.app, apns_token=push_apns.normalize_device_token(body.device_token),
            apns_topic=body.bundle_id if push_apns.valid_bundle_id(body.bundle_id) else None,
            apns_env=env if env in push_apns.HOSTS else None)}
    except device_service.NotYours:
        raise HTTPException(status_code=403, detail="That device is somebody else's.")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


async def take_fix(by: str, device_id: str, body: FixBody) -> Dict[str, Any]:
    try:
        return {"device": await device_service.report(device_id, by=by, lat=body.lat, lon=body.lon,
                                                      accuracy_m=body.accuracy_m, at=body.at, place=body.place)}
    except device_service.NotYours:
        raise HTTPException(status_code=403, detail="That device is somebody else's.")
    except device_service.NotSharing as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/devices")
async def get_devices():
    return {"devices": await device_service.listing()}


@router.patch("/devices/{device_id}")
async def patch_device(device_id: str, body: DeviceBody):
    try:
        device = await device_service.rename(device_id, by="owner", name=body.name, set_place=body.set_place)
    except device_service.NotYours:
        raise HTTPException(status_code=403, detail="That device is somebody else's.")
    if device is None:
        raise HTTPException(status_code=404, detail="No such device")
    return {"device": device}


@router.patch("/devices/{device_id}/sharing")
async def patch_sharing(device_id: str, body: SharingBody):
    return await change_sharing("owner", device_id, body)


@router.post("/devices/{device_id}/fix")
async def post_fix(device_id: str, body: FixBody):
    return await take_fix("owner", device_id, body)
