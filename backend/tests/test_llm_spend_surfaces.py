"""Where the Claude spend shows."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from services import llm_spend as ls

CHI = ZoneInfo("America/Chicago")


@pytest.fixture(autouse=True)
def _ten_dollar_cap(monkeypatch):
    """A $10 cap reads as a $6 background stop and a $13 hard stop."""
    monkeypatch.setenv("EDWARD_DAILY_SPEND_CAP_USD", "10")


@pytest.fixture
def chicago(monkeypatch):
    from services import timezone_utils

    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: CHI)
    monkeypatch.setattr(timezone_utils, "current_tz_name", lambda: "America/Chicago")


@pytest.fixture
def at_one_pm(monkeypatch):
    now = datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc)      # 1 pm Monday in Springfield
    monkeypatch.setattr(ls, "_now_utc", lambda: now)
    return now


def _group(purpose, model, cost, calls=1, errors=0, **tokens):
    g = {"purpose": purpose, "model": model, "priority": "interactive", "calls": calls, "errors": errors,
         "cost_usd": cost, "input_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "output_tokens": 0,
         "thinking_tokens": 0, "web_searches": 0}
    g.update(tokens)
    return g


def _credits(*, spent, before, burn):
    """$100 prepaid on Oct 11; the burn is over three days."""
    return ls.credit_view(source="prepaid", start_usd=100.0, since=date(2026, 10, 11), spent=spent,
                          spent_before_today=before, today=date(2026, 10, 12), burn_spent=burn, burn_span_days=3.0)


# --------------------------------------------------------------- pure --

@pytest.mark.unit
def test_the_block_says_where_today_stands():
    groups = [
        _group("turn:chat", "claude-opus-5-5", 1.5, calls=3, input_tokens=100),
        _group("mind:morning", "claude-opus-5-5", 2.0, calls=2, errors=1),
        _group("memory_service.extract", "claude-haiku-5-5", 0.25, calls=10),
        _group("turn:chat", "claude-haiku-5-5", 0.25, calls=1, input_tokens=50),
    ]
    credits = _credits(spent=20.0, before=16.0, burn=12.0)
    block = ls.compose_claude_block(spent=4.0, limits=ls.SpendLimits(cap=10.0, balance=84.0), day=date(2026, 10, 12),
                                    tz_name="America/Chicago", groups=groups, credits=credits)
    assert block["provider"] == "anthropic" and block["active"] is True
    assert block["day"] == "2026-10-12" and block["timezone"] == "America/Chicago"
    assert block["spent_today_usd"] == 4.0 and block["credit_left_usd"] == 80.0
    assert (block["cap_usd"], block["background_stop_usd"], block["hard_stop_usd"]) == (10.0, 6.0, 13.0)
    assert block["remaining_today_usd"] == 6.0 and block["percent_of_cap"] == 40.0
    assert block["state"] == "ok" and block["background_allowed"] is True
    assert block["calls_today"] == 16 and block["errors_today"] == 1
    assert list(block["by_purpose"]) == ["mind:morning", "turn:chat", "memory_service.extract"]
    assert block["by_purpose"]["turn:chat"]["cost_usd"] == pytest.approx(1.75)
    assert block["by_purpose"]["turn:chat"]["calls"] == 4 and block["by_purpose"]["turn:chat"]["input_tokens"] == 150
    assert list(block["by_model"]) == ["claude-opus-5-5", "claude-haiku-5-5"]
    assert block["by_model"]["claude-opus-5-5"]["cost_usd"] == pytest.approx(3.5)
    assert block["credits"]["remaining_usd"] == 80.0 and block["credits"]["days_left"] == pytest.approx(20.0)
    assert "console.anthropic.com" in block["credits"]["note"]


@pytest.mark.unit
@pytest.mark.parametrize("spent,state,own,people", [
    (5.99, "ok", True, True), (6.0, "background_paused", True, True), (10.0, "own_work_paused", False, True),
    (13.0, "stopped", False, False)])
def test_the_blocks_state_says_who_the_cap_stops(spent, state, own, people):
    limits = ls.SpendLimits(cap=10.0)
    block = ls.compose_claude_block(spent=spent, limits=limits, day=date(2026, 10, 12), tz_name="UTC",
                                    groups=[], credits=None)
    assert (block["state"], block["own_work_allowed"], block["interactive_allowed"]) == (state, own, people)
    assert block["percent_of_cap"] == pytest.approx(spent * 10, abs=0.1)


@pytest.mark.unit
def test_without_a_cap_only_the_credit_changes_the_state():
    def state(**kw):
        return ls.compose_claude_block(spent=500.0, limits=ls.SpendLimits(cap=None, **kw), day=date(2026, 10, 12),
                                       tz_name="UTC", groups=[], credits=None)

    assert state()["state"] == "ok" and state()["percent_of_cap"] is None
    out = state(credit_out=True)
    assert out["state"] == "credit_out" and not out["interactive_allowed"]


@pytest.mark.unit
def test_the_health_headline_warns_near_the_cap_and_when_the_credit_is_out():
    def head(spent, credit_out=False):
        block = ls.compose_claude_block(spent=spent, limits=ls.SpendLimits(cap=10.0, credit_out=credit_out),
                                        day=date(2026, 10, 12), tz_name="UTC",
                                        groups=[_group("turn:chat", "claude-opus-5-5", spent)],
                                        credits=_credits(spent=30.0, before=22.0, burn=9.0))
        return ls.headline(block)

    calm = head(4.0)
    assert calm["warning"] is None and calm["spent_today_usd"] == 4.0 and calm["cap_usd"] == 10.0
    assert calm["credits_remaining_usd"] == 70.0 and calm["credits_days_left"] == pytest.approx(70.0 / 3.0)
    assert calm["top_purposes"][0]["purpose"] == "turn:chat"
    assert "85%" in head(8.5)["warning"]
    assert "credit is out" in head(1.0, credit_out=True)["warning"]


# -------------------------------------------------------- the reports --

def _row(created_at, cost, **extra):
    from services.database import LLMCallModel

    fields = dict(created_at=created_at, provider="anthropic", model="claude-opus-5-5", purpose="turn:chat",
                  priority="interactive", input_tokens=10, cache_read_tokens=0, cache_write_tokens=0,
                  output_tokens=5, thinking_tokens=0, web_searches=0, cost_usd=cost, ok=True)
    fields.update(extra)
    return LLMCallModel(**fields)


async def _add(*rows):
    from services.database import async_session

    async with async_session() as s:
        for r in rows:
            s.add(r)
        await s.commit()


async def _seed():
    await _add(
        _row(datetime(2026, 10, 11, 4, 0), 50.0),                                  # Sat 11 pm: before the credits
        _row(datetime(2026, 10, 11, 15, 0), 2.0, purpose="mind:morning"),          # Sunday
        _row(datetime(2026, 10, 12, 14, 0), 3.0, purpose="turn:chat"),             # Monday (today)
        _row(datetime(2026, 10, 12, 15, 0), 1.0, purpose="memory_service.extract",
             model="claude-haiku-5-5", priority="background", ok=False, error="overloaded"),
        _row(datetime(2026, 10, 12, 16, 0), 4.5, purpose="mind:messages"),
    )


@pytest.mark.integration
async def test_the_block_reads_todays_rows_and_the_credits(clean_db, chicago, at_one_pm, monkeypatch):
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "1000")
    await _seed()
    block = await ls.claude_block(days=3)
    assert block["day"] == "2026-10-12"
    assert block["spent_today_usd"] == pytest.approx(8.5)
    assert block["state"] == "background_paused" and block["background_allowed"] is False
    assert list(block["by_purpose"]) == ["mind:messages", "turn:chat", "memory_service.extract"]
    assert block["by_model"]["claude-haiku-5-5"]["errors"] == 1
    assert block["errors_today"] == 1 and block["calls_today"] == 3
    assert block["credits"]["spent_usd"] == pytest.approx(10.5)
    assert block["credits"]["remaining_usd"] == pytest.approx(989.5)
    assert block["credits"]["renews_on"] == "2026-11-11"
    assert block["by_day"] == [
        {"day": "2026-10-10", "calls": 1, "cost_usd": 50.0},
        {"day": "2026-10-11", "calls": 1, "cost_usd": 2.0},
        {"day": "2026-10-12", "calls": 3, "cost_usd": 8.5},
    ]


@pytest.mark.integration
async def test_the_spend_report_carries_the_claude_block(clean_db, chicago, at_one_pm):
    from services.spend_report_service import build_spend_report

    await _seed()
    out = await build_spend_report(7)
    assert "claude" in out
    assert out["claude"]["spent_today_usd"] == pytest.approx(8.5)
    assert out["claude"]["by_day"]                 # a series as long as the report's window
    assert "bought" in out


@pytest.mark.integration
async def test_the_health_report_carries_the_claude_headline(clean_db, chicago, at_one_pm, monkeypatch):
    from services.health_report_service import build_report

    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "100000")
    await _seed()
    out = await build_report(7)
    claude = out["spend"]["claude"]
    assert claude["spent_today_usd"] == pytest.approx(8.5)
    assert "85%" in claude["warning"] and claude["state"] == "background_paused"
    assert "turns" in out and "storage" in out
    assert "llm_calls" in out["storage"]


@pytest.mark.unit
async def test_a_report_section_that_fails_never_sinks_the_report(monkeypatch):
    async def _boom(*a, **k):
        raise RuntimeError("database is down")

    monkeypatch.setattr(ls, "_db_groups", _boom)
    monkeypatch.setattr(ls, "_db_spent_between", _boom)
    block = await ls.claude_block()
    assert "error" in block and block["credit_out"] is False


# --------------------------------------------------------- the card --

async def test_the_fuel_card_reads_the_spend(monkeypatch):
    async def _block(days=None):
        return {"provider": "anthropic", "active": True, "spent_today_usd": 1.25, "background_allowed": True,
                "credits": {"remaining_usd": 88.0}}

    monkeypatch.setattr(ls, "claude_block", _block)
    out = await ls.fuel_status()
    assert out["provider"] == "anthropic" and out["status"] == "available"
    assert out["claude"]["spent_today_usd"] == 1.25 and out["claude"]["credits"]["remaining_usd"] == 88.0
    assert out["meter"] == {"windows": {}, "age_seconds": None, "limit_reached": False}


# ----------------------------------------------------------- the chat --

async def test_a_turn_the_cap_refuses_says_the_caps_own_sentence(monkeypatch):
    from routers import chat as chat_router
    import services.llm_utils

    def _no_llm(**_kw):
        raise AssertionError("no model call to explain a spent cap")

    monkeypatch.setattr(services.llm_utils, "build_background_llm", _no_llm)
    why = ls.spend_decision("interactive", 13.4, ls.SpendLimits(cap=10.0))

    async def _refused(*args, **kwargs):
        raise ls.LLMSpendCapReached(why.reason, why)
        yield  # pragma: no cover — an async generator that raises at once

    monkeypatch.setattr(chat_router, "stream_with_memory_events", _refused)
    events = [e async for e in chat_router._wrap_chat_stream(
        message="hi", conversation_id="conv-1", system_prompt="", model="m", temperature=0.7, graph=None,
        attachments=None)]
    contents = [e["content"] for e in events if isinstance(e, dict) and e.get("type") == "content"]
    assert contents == [why.reason]
    assert any(isinstance(e, dict) and e.get("type") == "done" for e in events)


@pytest.mark.integration
async def test_a_series_that_cannot_be_read_leaves_the_rest_of_the_block(clean_db, chicago, at_one_pm, monkeypatch):
    await _seed()

    async def _boom(*a, **k):
        raise RuntimeError("unknown time zone")

    monkeypatch.setattr(ls, "_db_by_day", _boom)
    block = await ls.claude_block(days=7)
    assert "error" not in block
    assert block["spent_today_usd"] == pytest.approx(8.5)
    assert block["by_day"] is None
