"""
Alexa integration router for Edward.

Handles:
- POST /api/alexa — Inbound Alexa custom skill webhook (public)
- GET /api/alexa/status — Connection status for frontend panel (authenticated)
- POST /api/alexa/test — Test announcement on Echo device (authenticated)
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional

router = APIRouter()


# ADAPT: an Alexa turn counts as the owner speaking.
#   How it works here: every request is verified the way Amazon requires (services/alexa_skill_verify.py),
#   so only your own skill gets in, but Alexa does not say who is talking: anyone near the Echo speaks as
#   the owner.
#   To adapt: leave ALEXA_SKILL_ID unset unless you use the skill (the route answers 503), or ask Claude to
#   pass turn_source="hub_voice" in services/alexa_service.py, which runs the turn as someone in the home.
@router.post("/alexa")
async def alexa_webhook(request: Request):
    """
    Handle incoming Alexa skill requests.

    Verifies the request (certificate chain, signature, timestamp, skill id, replay), then
    processes LaunchRequest, IntentRequest and SessionEndedRequest.
    """
    from routers.webhooks import read_capped
    from services import alexa_service, alexa_skill_verify

    if not alexa_service.is_configured():
        return JSONResponse(status_code=503, content={"error": "Alexa skill not configured"})
    raw = await read_capped(request)
    if raw is None:
        return JSONResponse(status_code=413, content={"error": "Request body too large"})
    try:
        body = await alexa_skill_verify.verify(dict(request.headers), raw, skill_id=alexa_service.ALEXA_SKILL_ID)
    except alexa_skill_verify.Rejected as exc:
        print(f"[alexa] refused an unverified request: {exc}")
        return JSONResponse(status_code=400, content={"error": "Request could not be verified"})
    return JSONResponse(content=await alexa_service.process_alexa_request(body))


@router.get("/alexa/status")
async def alexa_status():
    """Get Alexa integration status for the settings panel."""
    from services.home_assistant_service import (
        is_configured as ha_configured,
        health_check,
        get_echo_devices,
        HA_URL,
    )
    from services.alexa_service import (
        is_configured as skill_configured,
        ALEXA_SKILL_ID,
    )

    # Check HA health
    ha_healthy = False
    devices = []
    if ha_configured():
        ha_healthy = await health_check()
        if ha_healthy:
            devices = await get_echo_devices()

    return {
        "outbound": {
            "configured": ha_configured(),
            "healthy": ha_healthy,
            "ha_url": HA_URL if ha_configured() else "",
            "device_count": len(devices),
        },
        "inbound": {
            "configured": skill_configured(),
            "skill_id": (ALEXA_SKILL_ID or "")[:20] + "..." if ALEXA_SKILL_ID else "",
        },
        "devices": devices,
    }


class TestAnnounceRequest(BaseModel):
    message: str
    device: Optional[str] = None


@router.post("/alexa/test")
async def test_announce(body: TestAnnounceRequest):
    """Send a test announcement to an Echo device."""
    from services.home_assistant_service import announce, is_configured

    if not is_configured():
        return {"success": False, "error": "Home Assistant not configured"}

    result = await announce(body.message, body.device)
    return result
