"""The gate every model call passes (``services/llm_rate_gate``): the spend rules say whether it goes
(``llm_spend.check_spend``), and background calls keep their distance from each other."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from services import llm_spend as ls
from services.llm_rate_gate import LLMRateGate, LLMRateLimitDeferred


class _Clock:
    def __init__(self):
        self.now, self.slept = 1000.0, []

    def time(self):
        return self.now

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture(autouse=True)
def _ten_dollar_cap(monkeypatch):
    """A $10 cap reads as a $6 background stop and a $13 hard stop."""
    monkeypatch.setenv("EDWARD_DAILY_SPEND_CAP_USD", "10")


@pytest.fixture
def clock():
    return _Clock()


@pytest.fixture
def gate(monkeypatch, clock):
    g = LLMRateGate(clock=clock.time, sleep=clock.sleep)
    monkeypatch.setattr("services.llm_rate_gate._gate", g)
    return g


@pytest.fixture
def spent(monkeypatch):
    """Today's spend as the table reports it (Springfield day)."""
    from services import timezone_utils

    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: ZoneInfo("America/Chicago"))

    class S:
        usd = 0.0

    async def _spent(start, end):
        return S.usd

    monkeypatch.setattr(ls, "_db_spent_between", _spent)
    return S


# ------------------------------------------------------------- the gate --

async def test_background_defers_at_its_share_of_the_cap(gate, spent):
    spent.usd = 6.0
    with pytest.raises(LLMRateLimitDeferred) as err:
        await gate.acquire_spend("background", purpose="memory_service.extract")
    assert "$6.00" in str(err.value) and gate.calls_last_hour() == 0


async def test_an_evals_own_stop_takes_the_caps_place(gate, spent, monkeypatch):
    monkeypatch.setenv("EDWARD_EVAL_SPEND_STOP_USD", "50")
    spent.usd = 20.0
    assert await gate.acquire_spend("interactive", purpose="mind:free") is True
    spent.usd = 50.0
    ls.reset_cache()
    with pytest.raises(ls.LLMSpendCapReached):
        await gate.acquire_spend("interactive", purpose="mind:free")


async def test_a_wake_is_refused_at_the_cap_and_owners_turn_past_the_reserve(gate, spent):
    spent.usd = 12.0
    with pytest.raises(ls.LLMSpendCapReached):
        await gate.acquire_spend("interactive", purpose="mind:evening")
    assert await gate.acquire_spend("interactive", purpose="turn:chat") is True
    spent.usd = 13.0
    ls.reset_cache()
    with pytest.raises(ls.LLMSpendCapReached):
        await gate.acquire_spend("interactive", purpose="turn:chat")


@pytest.mark.parametrize("cap", ["", "0"])
@pytest.mark.parametrize("priority,purpose", [("background", "memory_service.extract"), ("triage", "x"),
                                              ("interactive", "turn:chat"), ("interactive", "mind:evening")])
async def test_with_no_cap_every_kind_of_call_runs_on_a_big_day(gate, spent, monkeypatch, cap, priority, purpose):
    monkeypatch.setenv("EDWARD_DAILY_SPEND_CAP_USD", cap)
    spent.usd = 500.0
    assert await gate.acquire_spend(priority, purpose=purpose) is True


async def test_background_calls_keep_their_distance_and_nobody_else_waits(gate, clock, spent):
    for _ in range(3):
        await gate.acquire_spend("background")
    assert clock.slept == [gate.BACKGROUND_MIN_INTERVAL_SECONDS] * 2
    for priority in ("interactive", "triage", "interactive"):
        await gate.acquire_spend(priority)
    assert len(clock.slept) == 2


async def test_the_last_hours_calls_are_counted(gate, clock, spent):
    for priority in ("triage", "interactive", "background"):
        await gate.acquire_spend(priority)
    assert gate.calls_last_hour() == 3
    clock.now += 3601
    assert gate.calls_last_hour() == 0


@pytest.mark.parametrize("usd,credit_out,state", [(1.0, False, "ok"), (10.0, False, "exhausted"),
                                                  (1.0, True, "exhausted")])
async def test_the_pulse_and_the_minds_quota_word_follows_the_cap_and_the_credit(gate, spent, usd, credit_out, state):
    from services import expression_service, mind_service

    spent.usd = usd
    await ls.spent_today()
    if credit_out:
        ls._credit_out_at = 1.0
    try:
        assert expression_service.quota_state() == mind_service.quota_state() == state
    finally:
        ls.reset_credit_state()


# ------------------------------------------- /api/mind/now's quota --
#
# "The animation is a claim, so it must be true".

def _next_chicago_midnight(now_utc):
    from datetime import timedelta

    chi = ZoneInfo("America/Chicago")
    local = now_utc.astimezone(chi).date() + timedelta(days=1)
    return datetime.combine(local, datetime.min.time(), tzinfo=chi).astimezone(timezone.utc)


async def test_mind_now_rests_him_once_the_days_cap_is_spent(gate, spent):
    from services import wake_state

    spent.usd = 11.0
    await ls.spent_today()
    q = wake_state._quota_now()
    assert q["exhausted"] is True and q["period"] == "day"
    assert q["used_percent"] == pytest.approx(110.0)
    assert q["resets_at"] == _next_chicago_midnight(datetime.now(timezone.utc))


async def test_mind_now_rests_him_while_the_credit_is_out(gate, spent, monkeypatch):
    from services import wake_state

    monkeypatch.setenv("EDWARD_DAILY_SPEND_CAP_USD", "")
    spent.usd = 500.0
    await ls.spent_today()
    q = wake_state._quota_now()
    assert q["exhausted"] is False and q["used_percent"] is None      # no cap to be a percent of
    ls._credit_out_at = 1.0
    try:
        assert wake_state._quota_now()["exhausted"] is True
    finally:
        ls.reset_credit_state()


async def test_mind_now_under_the_cap_is_not_resting(gate, spent):
    from services import wake_state

    spent.usd = 4.0
    await ls.spent_today()
    q = wake_state._quota_now()
    assert q["exhausted"] is False and q["used_percent"] == pytest.approx(40.0) and q["period"] == "day"


async def test_a_skipped_wake_names_the_credit(gate, spent, monkeypatch):
    from services import mind_service

    notes = []

    async def _record_now(**kw):
        notes.append(kw["note"])

    monkeypatch.setattr(mind_service, "_record_now", _record_now)
    spent.usd = 10.5
    await ls.spent_today()
    ls._credit_out_at = 1.0
    try:
        out = await mind_service.wake("morning")
    finally:
        ls.reset_credit_state()
    assert out.get("skipped") is True
    assert notes and "credit is out" in notes[0]


async def test_a_skipped_wake_names_the_days_cap(gate, spent, monkeypatch):
    from services import mind_service

    notes = []

    async def _record_now(**kw):
        notes.append(kw["note"])

    monkeypatch.setattr(mind_service, "_record_now", _record_now)
    spent.usd = 10.5
    await ls.spent_today()
    out = await mind_service.wake("morning")
    assert out.get("skipped") is True and notes and "spend cap" in notes[0]
