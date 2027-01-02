"""Calling: turn-taking and what is left."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from services import call_service as cs


# ----------------------------------------------------- turn-taking --

def test_the_agent_waits_after_a_pause_and_can_still_be_interrupted(monkeypatch):
    monkeypatch.delenv("EDWARD_CALL_TURN_EAGERNESS", raising=False)
    monkeypatch.delenv("EDWARD_CALL_TURN_TIMEOUT_S", raising=False)
    body = cs.build_agent_body(webhook_id=None)
    turn = body["conversation_config"]["turn"]
    assert turn["turn_eagerness"] == "patient"
    assert turn["speculative_turn"] is False
    assert turn["soft_timeout_config"]["timeout_seconds"] == -1
    assert turn["turn_timeout"] >= 7
    agent = body["conversation_config"]["agent"]
    assert agent.get("disable_first_message_interruptions") in (None, False)
    # Interruptions stay on: nothing here turns them off.
    assert "interruption" not in str(turn.get("interruption_ignore_terms", ""))


def test_turn_taking_is_env_overridable(monkeypatch):
    monkeypatch.setenv("EDWARD_CALL_TURN_EAGERNESS", "normal")
    monkeypatch.setenv("EDWARD_CALL_TURN_TIMEOUT_S", "12")
    turn = cs.build_agent_body(webhook_id=None)["conversation_config"]["turn"]
    assert turn["turn_eagerness"] == "normal" and turn["turn_timeout"] == 12.0
    monkeypatch.setenv("EDWARD_CALL_TURN_EAGERNESS", "sloth")  # Not a value: the default
    monkeypatch.setenv("EDWARD_CALL_TURN_TIMEOUT_S", "nope")
    turn = cs.build_agent_body(webhook_id=None)["conversation_config"]["turn"]
    assert turn["turn_eagerness"] == "patient" and turn["turn_timeout"] == cs.DEFAULT_TURN_TIMEOUT_S


def test_agent_only_provisioning_applies_the_turn_settings():
    [step] = cs.provision_plan(twilio_number="+12015557754", twilio_sid="AC1", twilio_token="t",
                               agent_id="agent_1", webhook_id=None, agent_only=True)
    assert step["method"] == "PATCH"
    assert step["body"]["conversation_config"]["turn"]["turn_eagerness"] == "patient"


# ------------------------------------------------------------ usage --

@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "xi_test_key")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok_test")
    cs._USAGE_CACHE.clear()
    seen = []
    answers = {
        "elevenlabs": {"character_count": 4_000, "character_limit": 10_000,
                       "next_character_count_reset_unix": 1_767_225_600},
        "twilio": {"balance": "12.34", "currency": "USD", "account_sid": "ACtest"},
    }

    async def fake_get(which):
        seen.append(which)
        a = answers[which]
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(cs, "_usage_get", fake_get)
    return {"seen": seen, "answers": answers}


async def _call(created_at: datetime, **fields):
    from services.database import CallModel, async_session

    async with async_session() as s:
        row = CallModel(status=fields.pop("status", "done"), to_number="+12015550100", goal="g",
                        created_at=created_at, **fields)
        s.add(row)
        await s.commit()
        return row.id


async def test_usage_reads_credits_balance_and_this_month(clean_db, remote):
    now = datetime(2026, 12, 20, 18, 0)
    await _call(now - timedelta(days=1), duration_s=120, cost_usd=0.20, cost_credits=1_000)
    await _call(now - timedelta(days=2), duration_s=60, cost_usd=0.10, cost_credits=500)
    await _call(datetime(2026, 11, 20, 12, 0), duration_s=600, cost_usd=1.0, cost_credits=5_000)  # Last month
    out = await cs.usage(now=now)
    assert out["credits_used"] == 4_000 and out["credits_limit"] == 10_000 and out["credits_left"] == 6_000
    assert out["resets_at"].endswith("Z")
    assert out["calls_this_month"] == 2
    assert out["minutes_this_month"] == pytest.approx(3.0)
    assert out["spent_usd_this_month"] == pytest.approx(0.30)
    assert out["avg_cost_per_min_usd"] == pytest.approx(0.30 / 3.0, rel=1e-3)
    # 6,500 credits over 13 minutes of all past calls = 500/min → 6,000 left = 12 min
    assert out["est_minutes_left"] == pytest.approx(12.0)
    assert out["twilio_balance_usd"] == pytest.approx(12.34)
    assert out["error"] is None


async def test_the_month_is_owners_local_month(clean_db, remote, monkeypatch):
    from services import timezone_utils

    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: __import__("zoneinfo").ZoneInfo("America/Chicago"))
    now = datetime(2026, 12, 1, 12, 0)
    await _call(datetime(2026, 12, 1, 3, 0), duration_s=60, cost_usd=0.1)   # Nov 30, 21:00 local
    await _call(datetime(2026, 12, 1, 7, 0), duration_s=60, cost_usd=0.1)   # Dec 1, 01:00 local
    out = await cs.usage(now=now)
    assert out["calls_this_month"] == 1


async def test_no_history_means_no_estimate(clean_db, remote):
    out = await cs.usage(now=datetime(2026, 12, 20, 18, 0))
    assert out["calls_this_month"] == 0 and out["minutes_this_month"] == 0
    assert out["avg_cost_per_min_usd"] is None and out["est_minutes_left"] is None
    assert out["credits_left"] == 6_000


async def test_a_failed_remote_is_nulls_and_an_error_never_a_500(clean_db, remote):
    remote["answers"]["elevenlabs"] = cs.CallError("ElevenLabs answered 401: bad key")
    out = await cs.usage(now=datetime(2026, 12, 20, 18, 0))
    assert out["credits_used"] is None and out["credits_left"] is None and out["resets_at"] is None
    assert out["twilio_balance_usd"] == pytest.approx(12.34)
    assert "ElevenLabs" in out["error"] and "xi_test_key" not in out["error"]


async def test_the_remote_reads_are_cached(clean_db, remote):
    now = datetime(2026, 12, 20, 18, 0)
    await cs.usage(now=now)
    await cs.usage(now=now)
    assert sorted(remote["seen"]) == ["elevenlabs", "twilio"]
    cs._USAGE_CACHE.clear()
    await cs.usage(now=now)
    assert len(remote["seen"]) == 4


async def test_unconfigured_twilio_is_a_null_balance(clean_db, remote, monkeypatch):
    monkeypatch.delenv("TWILIO_ACCOUNT_SID")
    out = await cs.usage(now=datetime(2026, 12, 20, 18, 0))
    assert out["twilio_balance_usd"] is None and "twilio" not in remote["seen"]


async def test_the_usage_route(clean_db, remote):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from routers import calls

    app = FastAPI()
    app.include_router(calls.router, prefix="/api")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost:8000") as c:
        r = await c.get("/api/calls/usage")
    assert r.status_code == 200
    keys = {"credits_used", "credits_limit", "credits_left", "resets_at", "calls_this_month", "minutes_this_month",
            "spent_usd_this_month", "avg_cost_per_min_usd", "est_minutes_left", "twilio_balance_usd", "error"}
    assert set(r.json()) == keys
