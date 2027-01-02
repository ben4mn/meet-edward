"""Edward knows where Ellis is working: the wake header and every chat turn carry one line from the
surfaces' beacons."""

from datetime import datetime, timedelta, timezone

import pytest

from services import presence_service
from services.presence_logic import Beacon

pytestmark = pytest.mark.unit


def _seed(monkeypatch, beacons):
    from services import device_service

    async def none_stored():
        return {}, {}

    monkeypatch.setattr(device_service, "owners_beacons", none_stored)
    monkeypatch.setattr(presence_service, "_registry", {b.device_id: b for b in beacons})


def test_the_wake_header_says_which_mac(monkeypatch):
    from services import mind_service

    assert mind_service._where({"owner_present": True, "active_surface": "mac:x",
                                "where": "Ellis is on their Work MacBook Pro (in use now)"}) \
        == "Ellis is on their Work MacBook Pro (in use now)"
    assert mind_service._where({"owner_present": False}) == "Ellis is away from all their screens"


@pytest.mark.asyncio
async def test_the_chat_turn_gets_a_where_line(monkeypatch):
    from services.graph import streaming

    now = datetime.now(timezone.utc)
    _seed(monkeypatch, [Beacon("mac-app-1", "Work MacBook Pro", "mac", "active", 3, now - timedelta(seconds=5))])
    line = await streaming._where_owner_line()
    assert line == "\nWhere Ellis is: Ellis looks to be on their Work MacBook Pro (in use now)."
    _seed(monkeypatch, [])
    assert await streaming._where_owner_line() == ""


@pytest.mark.asyncio
async def test_where_owner_is_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("registry gone")

    monkeypatch.setattr(presence_service, "list_beacons", boom)
    assert await presence_service.where_owner_is() is None
