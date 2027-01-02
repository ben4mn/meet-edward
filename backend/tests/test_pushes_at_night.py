"""Pushes and the night."""

from datetime import datetime, timezone

import pytest

from services import reach_service
from tests.test_reach_service import GOOD, FakePush

pytestmark = pytest.mark.integration

DAY = datetime(2026, 10, 11, 20, 0, tzinfo=timezone.utc)        # 15:00 Springfield
NIGHT = datetime(2026, 10, 12, 4, 30, tzinfo=timezone.utc)      # 23:30 Springfield
DAWN = datetime(2026, 10, 11, 11, 45, tzinfo=timezone.utc)      # 06:45 Springfield


@pytest.fixture
def push(monkeypatch):
    from services import push_service, timezone_utils

    fake = FakePush()
    monkeypatch.setattr(push_service, "send_push_notification", fake)
    monkeypatch.setattr(push_service, "is_configured", lambda: True)
    monkeypatch.setattr(timezone_utils, "_tz", None)
    monkeypatch.setattr(timezone_utils, "_tz_name", "America/Chicago")
    monkeypatch.setattr(reach_service, "_now", lambda: DAY)
    monkeypatch.delenv("EDWARD_OWNER_CHANNEL", raising=False)
    return fake


def _offer(i: int) -> str:
    return f"BA's 9:3{i} pm text says gate {i} changed. Want me to check it? (not done)"


async def _self_push(i: int) -> str:
    return await reach_service.tell_owner(_offer(i), title=f"Gate {i}", urgent=True, origin="self")


async def test_by_default_there_is_no_daily_push_cap(clean_db, push):
    for i in range(1, 6):
        assert (await _self_push(i)).startswith("Pushed"), i
    assert len(push.calls) == 5


async def test_care_ping_and_owner_pushes_are_not_counted(clean_db, push):
    await reach_service.tell_owner("Biscuit's 6:00 pm dose isn't logged", urgent=True, origin="care", dedupe_key="c1")
    await reach_service.tell_owner("Biscuit's 6:00 am dose isn't logged", urgent=True, origin="care", dedupe_key="c2")
    await reach_service.tell_owner("I couldn't answer your ping in Trivia crew", urgent=True, origin="ping:owner")
    await reach_service.tell_owner("Quinn pinged me and I couldn't answer", urgent=True, origin="ping:other")
    await reach_service.tell_owner("call mom", urgent=True, origin="owner")
    assert await reach_service.autonomous_pushes_today() == 0
    assert (await _self_push(1)).startswith("Pushed")
    assert (await _self_push(2)).startswith("Pushed")
    assert await reach_service.autonomous_pushes_today() == 2


async def test_quiet_hours_turn_an_urgent_self_reach_into_a_note(clean_db, push, monkeypatch):
    monkeypatch.setattr(reach_service, "_now", lambda: NIGHT)
    out = await _self_push(1)
    assert out.startswith("Left it as a note") and "10 pm" in out
    assert push.calls == []


async def test_owners_own_ping_notice_at_2330_still_pushes(clean_db, push, monkeypatch):
    monkeypatch.setattr(reach_service, "_now", lambda: NIGHT)
    out = await reach_service.tell_owner("I couldn't answer your ping in Trivia crew", urgent=True, origin="ping:owner")
    assert out.startswith("Pushed")


async def test_a_friends_ping_notice_at_2330_is_a_note(clean_db, push, monkeypatch):
    monkeypatch.setattr(reach_service, "_now", lambda: NIGHT)
    out = await reach_service.tell_owner("Quinn pinged me and I couldn't answer", urgent=True, origin="ping:other")
    assert out.startswith("Left it as a note") and push.calls == []


async def test_a_care_alert_at_0645_pushes(clean_db, push, monkeypatch):
    monkeypatch.setattr(reach_service, "_now", lambda: DAWN)
    out = await reach_service.tell_owner("Biscuit's 6:00 am dose isn't logged", urgent=True, origin="care")
    assert out.startswith("Pushed")


async def test_owner_asked_at_night_pushes(clean_db, push, monkeypatch):
    monkeypatch.setattr(reach_service, "_now", lambda: NIGHT)
    assert (await reach_service.tell_owner("wake me", urgent=True, origin="owner")).startswith("Pushed")


@pytest.mark.parametrize("category,pushed", [("travel", True), ("work", False)])
async def test_speak_at_night_pushes_only_for_travel_about_to_close(clean_db, push, monkeypatch, category, pushed):
    monkeypatch.setattr(reach_service, "_now", lambda: NIGHT)
    with reach_service.speak_scope(noticing_id=None, channel="push", floor_push=True, who=("BA",),
                                   sensitive=False, dedupe_key="ba", category=category):
        out = await reach_service.tell_owner(GOOD, title="XY123", urgent=True)
    assert out.startswith("Pushed") is pushed
