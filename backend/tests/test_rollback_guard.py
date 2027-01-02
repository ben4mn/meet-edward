"""The scheduler's own seeds: which ticks are live, which are retired."""

from __future__ import annotations

import pytest


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["nightly"])
def test_the_rebuilds_ticks_are_live_here(kind):
    from services.scheduler_service import WAKEUP_TICKS, is_retired_wakeup_seed

    assert is_retired_wakeup_seed({"type": "wakeup_tick", "kind": kind}) is False
    assert kind in dict(WAKEUP_TICKS)


@pytest.mark.unit
def test_the_free_tick_is_retired_since_self_paced_waking():
    # The wake floor replaced the 13:00 tick (services/wake_floor.py).
    from services.scheduler_service import WAKEUP_TICKS, is_retired_wakeup_seed

    assert is_retired_wakeup_seed({"type": "wakeup_tick", "kind": "free"}) is True
    assert "free" not in dict(WAKEUP_TICKS)


@pytest.mark.unit
def test_the_rebuilds_sweep_is_live_here():
    from services.scheduler_service import EXTRA_CRON_EVENTS, RETIRED_CRON_EVENTS

    assert "proactive_sweep" not in RETIRED_CRON_EVENTS
    assert "proactive_sweep" in dict(EXTRA_CRON_EVENTS)
