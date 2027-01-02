"""Out of credit is a fact, not a retry."""

from __future__ import annotations

from datetime import date

import pytest
from langchain_core.messages import HumanMessage

from services import llm_spend as ls
from tests.fixtures.fake_anthropic import FakeAnthropic, message, status_error, text

CREDIT_TEXT = ("Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to "
               "upgrade or purchase credits.")


@pytest.fixture
def anthropic_on(monkeypatch):
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    monkeypatch.setattr(ls, "_today_local", lambda: date(2026, 11, 23))

    async def _spent(*a, **k):
        return 1.0


    monkeypatch.setattr(ls, "spent_today", _spent)
    told = []

    async def _tell(msg, **kw):
        told.append((msg, kw))
        return "told"

    monkeypatch.setattr("services.reach_service.tell_owner", _tell)

    async def _none():           # No episode told before (the reach ledger)
        return None

    monkeypatch.setattr(ls, "_open_told_episode", _none)
    ls.reset_credit_state()
    clock = [1000.0]
    monkeypatch.setattr(ls, "_clock", lambda: clock[0])
    yield {"told": told, "clock": clock}
    ls.reset_credit_state()


def _model(client, **kw):
    from services.claude_chat_model import ChatClaude

    return ChatClaude(client=client, model="claude-sonnet-5-5", effort="high", retry_backoff=(0, 0), **kw)


async def test_the_api_s_credit_error_is_credit_exhausted_and_not_retried(anthropic_on):
    client = FakeAnthropic([status_error(400, "invalid_request_error", CREDIT_TEXT)] * 2)
    with pytest.raises(ls.CreditExhausted) as info:
        await _model(client).ainvoke([HumanMessage(content="hi")])
    assert len(client.calls) == 1
    assert ls.credit_out()
    assert info.value.decision.code == "credit_exhausted"


async def test_own_work_and_background_are_skipped_without_sending(anthropic_on):
    from services.call_purpose import purpose_scope
    from services.llm_rate_gate import LLMRateLimitDeferred

    ls.note_credit_exhausted()
    with purpose_scope("mind:free"):
        with pytest.raises(ls.CreditExhausted):
            await ls.check_spend("interactive")
    with pytest.raises(LLMRateLimitDeferred):
        await ls.check_spend("background", purpose="memory_service.extract")


async def test_owner_s_turn_tries_once(anthropic_on):
    ls.note_credit_exhausted()
    await ls.check_spend("interactive", purpose="turn:chat")     # Goes through


async def test_one_probe_an_hour_then_a_success_clears_it(anthropic_on):
    from services.call_purpose import purpose_scope

    ls.note_credit_exhausted()
    anthropic_on["clock"][0] += 3601
    with purpose_scope("mind:free"):
        await ls.check_spend("interactive")                      # The probe
        with pytest.raises(ls.CreditExhausted):
            await ls.check_spend("interactive")                  # And only one
    ls.record_claude_call("claude-sonnet-5-5", {"input_tokens": 1, "output_tokens": 1}, ok=True)
    assert not ls.credit_out()


async def test_the_grant_s_renewal_ends_the_episode(anthropic_on, monkeypatch):
    ls.note_credit_exhausted()
    assert ls.credit_out()
    monkeypatch.setattr(ls, "_today_local", lambda: date(2026, 12, 11))
    assert not ls.credit_out()


async def test_owner_hears_once_per_episode_and_the_ledger_is_named(anthropic_on, monkeypatch):
    import asyncio

    monkeypatch.setattr(ls, "balance_cached", lambda: 120.0)
    ls.note_credit_exhausted()
    ls.note_credit_exhausted()
    await asyncio.sleep(0)
    await ls.drain()
    told = anthropic_on["told"]
    assert len(told) == 1
    msg, kw = told[0]
    assert "my ledger" in msg and "$120.00" not in msg and "other API keys" in msg
    assert kw.get("dedupe_key", "").startswith("credit-out:")
