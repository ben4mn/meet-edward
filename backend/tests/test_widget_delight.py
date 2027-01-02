"""The widget is Edward's to delight Ellis with."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from services import expression_service as es
from tests.test_expression_service import _signals

pytestmark = pytest.mark.unit

CHI = ZoneInfo("America/Chicago")
AFTERNOON = datetime(2026, 10, 24, 21, 0, tzinfo=timezone.utc)
NIGHT = datetime(2026, 10, 25, 4, 0, tzinfo=timezone.utc)


def test_prompt_no_longer_tells_edward_to_leave_the_widget_alone():
    p = es.EXPRESSION_SYSTEM_PROMPT
    assert "Unlike the widget" not in p
    assert "a glance, not a feed" not in p
    assert "delight" in p.lower()
    assert "missed chance" in p


def test_widget_is_due_after_hours_of_the_same_card_by_day():
    old = (AFTERNOON - timedelta(hours=4)).replace(tzinfo=None).isoformat()
    assert es.widget_due(old, None, AFTERNOON, CHI)
    fresh = (AFTERNOON - timedelta(minutes=40)).replace(tzinfo=None).isoformat()
    assert not es.widget_due(fresh, None, AFTERNOON, CHI)


def test_widget_is_never_due_at_night():
    old = (NIGHT - timedelta(hours=9)).replace(tzinfo=None).isoformat()
    assert not es.widget_due(old, None, NIGHT, CHI)


def test_a_recent_nudge_waits_even_if_edward_left_it_alone():
    old = (AFTERNOON - timedelta(hours=6)).replace(tzinfo=None).isoformat()
    assert not es.widget_due(old, AFTERNOON - timedelta(hours=1), AFTERNOON, CHI)
    assert es.widget_due(old, AFTERNOON - timedelta(hours=4), AFTERNOON, CHI)


def test_a_missing_widget_is_due():
    assert es.widget_due(None, None, AFTERNOON, CHI)


def test_quiet_cron_tick_runs_when_the_widget_is_due():
    go, why = es.should_pulse(reason="cron", changed=[], last_pulse_at=AFTERNOON, quota="ok", widget_due=True)
    assert go and "widget" in why
    assert not es.should_pulse(reason="cron", changed=[], last_pulse_at=AFTERNOON, quota="ok")[0]
    assert not es.should_pulse(reason="cron", changed=[], last_pulse_at=AFTERNOON, quota="exhausted", widget_due=True)[0]


def test_trigger_carries_a_widget_idea():
    t = es.build_pulse_trigger(_signals(), rng=random.Random(1))
    assert "widget idea" in t.lower()
    assert any(s in t for s in es.WIDGET_SPARKS)


def test_trigger_asks_for_something_new_when_due():
    t = es.build_pulse_trigger(_signals(), rng=random.Random(1), widget_stale=True)
    assert "the widget has said the same thing" in t.lower()
    assert "widget_picture" in t
