"""The pulse gets novelty without a trigger."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from services import expression_service as es
from tests.test_expression_service import NOW, _const, _signals

pytestmark = pytest.mark.unit

CHI = ZoneInfo("America/Chicago")


def _snap(hours_old=None, *, source="edward", held_until=None):
    updated = (NOW - timedelta(hours=hours_old)).isoformat() if hours_old is not None else None
    return {"scene": {"pieces": [], "source": source, "updated_at": updated, "updated_by": source},
            "held_until": held_until, "lines": [], "last_said": None, "owner_at_mini": False}


def _widget(hours_old):
    return {"subtitle": "Dinner at 7", "updated_by": "edward",
            "updated_at": (NOW - timedelta(hours=hours_old)).replace(tzinfo=None).isoformat()}


def _due(**kw):
    args = dict(mini_screen=_snap(4), widget=_widget(1), last_novelty_at=None, now=NOW, tz=CHI, hours=3.0)
    args.update(kw)
    return es.novelty_due(**args)


# ------------------------------------------------------------------ pure --

def test_a_scene_that_has_stood_for_hours_is_due():
    assert _due() == "scene"
    assert _due(mini_screen=_snap(2)) is None
    assert _due(mini_screen=_snap(2), widget=_widget(5)) == "widget"
    assert _due(mini_screen=_snap(None, source="default")) == "scene", "the stock scene is old news too"


def test_never_at_night_in_owners_zone():
    for local_hour, expect in [(21, "scene"), (22, None), (2, None), (6, None), (7, "scene")]:
        now = NOW.astimezone(CHI).replace(hour=local_hour).astimezone(NOW.tzinfo)
        assert _due(now=now, mini_screen=_snap(None, source="default")) == expect, local_hour


def test_owners_hold_is_not_his_to_refresh():
    held = (NOW + timedelta(hours=1)).isoformat()
    assert _due(mini_screen=_snap(5, source="owner", held_until=held)) is None
    assert _due(mini_screen=_snap(5, source="owner", held_until=(NOW - timedelta(minutes=1)).isoformat())) == "scene"


def test_once_a_window_and_off_when_set_off():
    assert _due(last_novelty_at=NOW - timedelta(hours=1)) is None
    assert _due(last_novelty_at=NOW - timedelta(hours=3, minutes=1)) == "scene"
    assert _due(hours=0) is None


def test_no_signal_is_not_staleness():
    assert _due(mini_screen=None, widget=None) is None


def test_novelty_hours_reads_the_env(monkeypatch):
    monkeypatch.delenv("EDWARD_PULSE_NOVELTY_HOURS", raising=False)
    assert es.novelty_hours() == 3.0
    for raw, want in [("1.5", 1.5), ("0", 0.0), ("off", 0.0), ("OFF", 0.0), ("-2", 0.0), ("banana", 3.0)]:
        monkeypatch.setenv("EDWARD_PULSE_NOVELTY_HOURS", raw)
        assert es.novelty_hours() == want, raw


def test_should_pulse_runs_on_novelty_but_not_past_the_cap():
    go, why = es.should_pulse(reason="cron", changed=[], last_pulse_at=NOW, quota="ok", novelty="scene")
    assert go and "scene" in why
    assert not es.should_pulse(reason="cron", changed=[], last_pulse_at=NOW, quota="exhausted", novelty="scene")[0]
    assert not es.should_pulse(reason="cron", changed=[], last_pulse_at=NOW, quota="ok")[0]


def test_the_trigger_says_how_long_it_has_stood_and_carries_a_spark(monkeypatch):
    from services import timezone_utils

    monkeypatch.setattr(timezone_utils, "_tz", None)
    monkeypatch.setattr(timezone_utils, "_tz_name", "America/Chicago")
    text = es.build_pulse_trigger(_signals(mini_screen=_snap(4)), novelty="scene")
    assert "has been up since" in text and "4 h" in text
    assert "One idea for your screen" in text
    assert "nothing has changed" in text.lower() and "something new" in text.lower()
    assert "nothing has changed" not in es.build_pulse_trigger(_signals(mini_screen=_snap(4))).lower()


# ------------------------------------------------------------- the runs --

@pytest.fixture
def pulse(monkeypatch):
    import services.mind_service as ms
    from services import widget_service

    state = {"signals": _signals(mini_screen=_snap(4), current_widget=_widget(1)), "wakes": [], "quota": "ok"}

    async def collect(**kw):
        return state["signals"]

    async def wake(reason, **kw):
        state["wakes"].append(kw)
        await asyncio.sleep(0.01)
        return {"ok": True, "note": "Put up something new."}

    async def refresh(reason, **kw):
        return {}

    es.reset_pulse_state()
    monkeypatch.delenv("EDWARD_PULSE_NOVELTY_HOURS", raising=False)
    monkeypatch.setattr(es, "collect_signals", collect)
    monkeypatch.setattr(es, "_ensure_conversation", _const(None))
    monkeypatch.setattr(es, "recent_decisions", _const([]))
    monkeypatch.setattr(es, "_quota_state", lambda: state["quota"])
    monkeypatch.setattr(es, "refresh_widget_expression", refresh)
    monkeypatch.setattr(widget_service, "_user_tz", lambda: CHI)
    monkeypatch.setattr(ms, "wake", wake)
    yield state
    es.reset_pulse_state()


async def _after_first(pulse):
    await es.run_expression_pulse("cron")             # The first since start
    pulse["wakes"].clear()
    es._state.last_novelty_at = None                  # As if the first had not counted


async def test_a_quiet_tick_with_an_old_scene_runs_one_turn(pulse):
    await _after_first(pulse)
    out = await es.run_expression_pulse("cron")
    assert not out.get("skipped") and len(pulse["wakes"]) == 1
    assert "has been up since" in pulse["wakes"][0]["message"]
    # The next quiet tick inside the window runs nothing.
    out = await es.run_expression_pulse("cron")
    assert out["skipped"] and len(pulse["wakes"]) == 1


async def test_two_ticks_at_once_run_one_turn(pulse):
    await _after_first(pulse)
    await asyncio.gather(es.run_expression_pulse("cron"), es.run_expression_pulse("cron"))
    assert len(pulse["wakes"]) == 1


async def test_an_exhausted_day_runs_nothing(pulse):
    await _after_first(pulse)
    pulse["quota"] = "exhausted"
    out = await es.run_expression_pulse("cron")
    assert out["skipped"] and pulse["wakes"] == []


async def test_off_means_change_only(pulse, monkeypatch):
    await _after_first(pulse)
    monkeypatch.setenv("EDWARD_PULSE_NOVELTY_HOURS", "off")
    out = await es.run_expression_pulse("cron")
    assert out["skipped"] and pulse["wakes"] == []
