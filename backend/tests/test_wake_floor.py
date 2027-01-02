"""Self-paced waking."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

NOW = datetime(2026, 10, 25, 17, 0, tzinfo=timezone.utc)


def _decide(**kw):
    from services import wake_floor

    args = dict(now=NOW, last_own_wake_at=NOW - timedelta(hours=7), pending=False, waking=False,
                hours=6.0, last_floor_at=None)
    args.update(kw)
    return wake_floor.floor_decision(**args)


# ------------------------------------------------------------------ pure --

@pytest.mark.unit
def test_the_free_tick_is_retired_and_only_the_nightly_stays():
    from services import scheduler_service as sched

    assert sched.WAKEUP_TICKS == (("nightly", "0 3 * * *"),)
    assert not hasattr(sched, "FREE_CRON")
    assert "free" in sched.RETIRED_WAKEUP_KINDS
    assert sched.is_retired_wakeup_seed({"type": "wakeup_tick", "kind": "free"})
    assert not sched.is_retired_wakeup_seed({"type": "wakeup_tick", "kind": "nightly"})
    # The reason itself stays (its room and budget); history still renders.
    assert sched.wake_reason_for_tick("free") == "free"


@pytest.mark.unit
def test_a_long_silence_outside_quiet_hours_asks_for_one_free_wake():
    assert _decide() == "wake"
    assert _decide(last_own_wake_at=None) == "wake"


@pytest.mark.unit
def test_a_pending_or_running_wake_or_a_recent_one_holds_the_floor():
    assert _decide(pending=True) == "pending"
    assert _decide(waking=True) == "waking"
    assert _decide(last_own_wake_at=NOW - timedelta(hours=5, minutes=59)) == "recent"
    assert _decide(hours=8.0) == "recent"


@pytest.mark.unit
@pytest.mark.parametrize("zone", ["Asia/Karachi", "America/Los_Angeles", "Pacific/Auckland"])
async def test_free_time_runs_at_night_too(monkeypatch, zone):
    # The night is his time as much as the day.
    from zoneinfo import ZoneInfo

    from services import mind_service, timezone_utils, wake_floor, wake_state

    asked = []
    wake_floor._reset_for_tests()
    monkeypatch.setattr(mind_service, "pending_wake_due", lambda: None)
    monkeypatch.setattr(mind_service, "request_wake", lambda reason, **kw: asked.append(reason) or True)
    monkeypatch.setattr(wake_state, "current", lambda: None)
    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: ZoneInfo(zone))

    async def scheduled(now):
        return False

    async def last(now=None):
        return NOW - timedelta(hours=13)

    monkeypatch.setattr(wake_floor, "own_wake_scheduled", scheduled)
    monkeypatch.setattr(wake_floor, "last_own_wake_at", last)
    out = await wake_floor.check(NOW)
    assert out["decision"] == "wake" and asked == ["free"]


@pytest.mark.unit
def test_no_free_wake_that_could_still_be_running_at_the_nightly():
    # A free wake may run two hours; the nightly (03:00, its own thread) rewrites the state document.
    from services import wake_floor

    assert _decide(minutes_to_nightly=30) == "nightly_soon"
    assert _decide(minutes_to_nightly=wake_floor.NIGHTLY_CLEAR_MINUTES - 1) == "nightly_soon"
    assert _decide(minutes_to_nightly=wake_floor.NIGHTLY_CLEAR_MINUTES + 1) == "wake"
    assert _decide(minutes_to_nightly=None) == "wake"


@pytest.mark.unit
def test_minutes_to_the_nightly_are_in_owners_zone():
    from zoneinfo import ZoneInfo

    from services import wake_floor

    tz = ZoneInfo("America/Chicago")
    at = datetime(2026, 11, 10, 2, 30, tzinfo=tz)
    assert wake_floor.minutes_to_nightly(at.astimezone(timezone.utc), tz) == pytest.approx(30)
    at = datetime(2026, 11, 10, 3, 5, tzinfo=tz)
    assert wake_floor.minutes_to_nightly(at.astimezone(timezone.utc), tz) == pytest.approx(24 * 60 - 5)


@pytest.mark.unit
def test_the_floor_asks_at_most_once_per_window():
    assert _decide(last_floor_at=NOW - timedelta(hours=1)) == "asked_recently"
    assert _decide(last_floor_at=NOW - timedelta(hours=6, minutes=1)) == "wake"


@pytest.mark.unit
def test_floor_hours_reads_the_env(monkeypatch):
    from services import wake_floor

    monkeypatch.delenv("EDWARD_WAKE_FLOOR_HOURS", raising=False)
    assert wake_floor.floor_hours() == 3.0
    monkeypatch.setenv("EDWARD_WAKE_FLOOR_HOURS", "3.5")
    assert wake_floor.floor_hours() == 3.5
    monkeypatch.setenv("EDWARD_WAKE_FLOOR_HOURS", "banana")
    assert wake_floor.floor_hours() == 3.0
    monkeypatch.setenv("EDWARD_WAKE_FLOOR_HOURS", "0")
    assert wake_floor.floor_hours() == 3.0


@pytest.mark.unit
async def test_check_requests_one_free_wake_per_window(monkeypatch):
    from services import mind_service, timezone_utils, wake_floor, wake_state

    asked = []
    wake_floor._reset_for_tests()
    monkeypatch.setattr(mind_service, "pending_wake_due", lambda: None)
    monkeypatch.setattr(mind_service, "request_wake", lambda reason, **kw: asked.append((reason, kw)) or True)
    monkeypatch.setattr(wake_state, "current", lambda: None)

    async def scheduled(now):
        return False

    async def last(now=None):
        return NOW - timedelta(hours=13)

    monkeypatch.setattr(wake_floor, "own_wake_scheduled", scheduled)
    monkeypatch.setattr(wake_floor, "last_own_wake_at", last)
    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: __import__("zoneinfo").ZoneInfo("America/Los_Angeles"))
    out = await wake_floor.check(NOW)
    assert out["decision"] == "wake" and out["requested"] is True
    assert [a[0] for a in asked] == ["free"]
    # Asked once: the next sweep five minutes later does not ask again.
    out = await wake_floor.check(NOW + timedelta(minutes=5))
    assert out["decision"] == "asked_recently" and len(asked) == 1


@pytest.mark.unit
async def test_a_requested_wake_in_memory_counts_as_pending(monkeypatch):
    from services import mind_service, wake_floor, wake_state

    wake_floor._reset_for_tests()
    monkeypatch.setattr(mind_service, "pending_wake_due", lambda: NOW + timedelta(minutes=3))
    monkeypatch.setattr(mind_service, "request_wake", lambda *a, **k: pytest.fail("asked while one is pending"))
    monkeypatch.setattr(wake_state, "current", lambda: None)

    async def never(*a, **k):
        pytest.fail("no DB read needed once a wake is pending")

    monkeypatch.setattr(wake_floor, "own_wake_scheduled", never)
    monkeypatch.setattr(wake_floor, "last_own_wake_at", never)
    assert (await wake_floor.check(NOW))["decision"] == "pending"


@pytest.mark.unit
async def test_the_sweep_runs_the_floor_and_survives_it_failing(monkeypatch):
    from services import care_watch, scheduler_service as sched, wake_floor
    from tests.policy_fakes import fake_module

    async def ok(now=None):
        return {"alerts": 0}

    async def broken(now=None):
        raise RuntimeError("ledger unreadable")

    fake_module(monkeypatch, "services.noticing_service", None)
    monkeypatch.setattr(care_watch, "check", ok)
    monkeypatch.setattr(wake_floor, "check", broken)
    out = await sched._run_proactive_sweep()
    assert "ledger unreadable" in out["floor_error"] and out["care"] == {"alerts": 0}

    async def fine(now=None):
        return {"decision": "recent"}

    monkeypatch.setattr(wake_floor, "check", fine)
    out = await sched._run_proactive_sweep()
    assert out["floor"] == {"decision": "recent"}


# ----------------------------------------------------------- integration --

@pytest.mark.integration
async def test_last_own_wake_skips_speak_surfaces_and_mention(clean_db):
    from services import wake_floor
    from services.database import LedgerEventModel, async_session

    base = datetime(2026, 10, 25, 8, 0)
    async with async_session() as s:
        for i, src in enumerate(("free", "speak", "surfaces", "mention")):
            s.add(LedgerEventModel(kind="mind", source=src, outcome="acted", created_at=base + timedelta(hours=i)))
        s.add(LedgerEventModel(kind="reach", source="self", outcome="note", created_at=base + timedelta(hours=5)))
        await s.commit()
    at = await wake_floor.last_own_wake_at()
    assert at == base.replace(tzinfo=timezone.utc)


@pytest.mark.integration
async def test_own_wake_scheduled_sees_a_pending_wake_me_but_not_the_nightly(clean_db):
    from services import wake_floor
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import _utcnow

    async with async_session() as s:
        s.add(ScheduledEventModel(id="n", description="n", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  recurrence_pattern="0 3 * * *", status="pending",
                                  event_metadata=json.dumps({"type": "wakeup_tick", "kind": "nightly"})))
        s.add(ScheduledEventModel(id="owner", description="owner", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  status="pending", event_metadata=json.dumps({"created_in": "chat"})))
        s.add(ScheduledEventModel(id="old", description="old", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  status="completed", event_metadata=json.dumps({"type": "mind_wake"})))
        await s.commit()
    now = datetime.now(timezone.utc)  # The rows are stamped on the real clock
    assert await wake_floor.own_wake_scheduled(now) is False
    async with async_session() as s:
        s.add(ScheduledEventModel(id="w", description="w", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  status="pending", event_metadata=json.dumps({"type": "mind_wake", "why": "x"})))
        await s.commit()
    assert await wake_floor.own_wake_scheduled(now) is True


@pytest.mark.integration
async def test_boot_cancels_a_live_free_tick(clean_db):
    from sqlalchemy import select

    from services import scheduler_service as sched
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import _utcnow

    async with async_session() as s:
        s.add(ScheduledEventModel(id="free", description="free", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  recurrence_pattern="0 13 * * *", status="pending",
                                  event_metadata=json.dumps({"type": "wakeup_tick", "kind": "free"})))
        await s.commit()
    await sched._ensure_wakeup_events()
    async with async_session() as s:
        rows = {r.id: r for r in (await s.execute(select(ScheduledEventModel))).scalars().all()}
    assert rows["free"].status == "cancelled"
    kinds = {json.loads(r.event_metadata or "{}").get("kind") for r in rows.values() if r.status == "pending"}
    assert "free" not in kinds and "nightly" in kinds


@pytest.mark.integration
async def test_a_wake_me_next_week_does_not_hold_the_floor(clean_db):
    """A wake chosen days out is his to keep, but it must not leave him asleep until then: only a wake
    due inside the floor's window counts."""
    from services import wake_floor
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import _utcnow

    async with async_session() as s:
        s.add(ScheduledEventModel(id="far", description="far", scheduled_at=_utcnow(),
                                  next_fire_at=_utcnow() + timedelta(days=6), status="pending",
                                  event_metadata=json.dumps({"type": "mind_wake", "why": "trip prep"})))
        await s.commit()
    assert await wake_floor.own_wake_scheduled(datetime.now(timezone.utc)) is False
    async with async_session() as s:
        s.add(ScheduledEventModel(id="soon", description="soon", scheduled_at=_utcnow(),
                                  next_fire_at=_utcnow() + timedelta(hours=2), status="pending",
                                  event_metadata=json.dumps({"type": "mind_wake", "why": "check Sam"})))
        await s.commit()
    assert await wake_floor.own_wake_scheduled(datetime.now(timezone.utc)) is True
