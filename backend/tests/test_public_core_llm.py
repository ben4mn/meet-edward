"""The public build's defaults in the turn and the model layer.

* Every model call goes to the Claude API; nothing else is needed.
* The credit is counted only from a grant, a Console reading or both prepaid settings.
* The default persona names the owner with ``{OWNER}``, rendered when the system prompt is composed,
  never stored.
* A held send's prefix matches between the approvals service and the turn ledger.
"""

from __future__ import annotations

import pytest


def test_the_default_models_are_the_claude_routes():
    from models.schemas import DEFAULT_CHAT_MODEL, Settings
    from services.claude_routing import DEFAULT_ROUTES
    from services.database import SettingsModel

    assert all(r.model.startswith("claude-") for r in DEFAULT_ROUTES.values())
    assert DEFAULT_CHAT_MODEL == DEFAULT_ROUTES["chat"].model
    assert Settings().model == DEFAULT_CHAT_MODEL and Settings().provider == "anthropic"
    assert SettingsModel.__table__.c.model.default.arg == DEFAULT_CHAT_MODEL
    assert SettingsModel.__table__.c.provider.default.arg == "anthropic"


def test_the_heartbeat_defaults_are_mind_on_and_imessage_opt_in():
    from services.database import HeartbeatConfigModel

    cols = HeartbeatConfigModel.__table__.c
    assert cols.mind_enabled.default.arg is True
    assert cols.imessage_enabled.default.arg is False


# ----------------------------------------------------------------- credits --

def test_credits_are_untracked_without_a_start(monkeypatch):
    from services import llm_spend

    for name in ("EDWARD_CREDITS_START_USD", "EDWARD_CREDITS_START_DATE", "EDWARD_CREDIT_GRANT_USD"):
        monkeypatch.delenv(name, raising=False)
    assert llm_spend.prepaid_start() is None and not llm_spend.grant_settings().grant
    assert llm_spend.untracked_credit()["remaining_usd"] is None

    monkeypatch.setenv("EDWARD_CREDITS_START_USD", "100")
    assert llm_spend.prepaid_start() is None      # the date is still missing
    monkeypatch.setenv("EDWARD_CREDITS_START_DATE", "2026-10-11")
    assert llm_spend.prepaid_start()[0] == 100.0


def test_an_untracked_block_reads_as_no_credits_in_the_headline():
    from datetime import date

    from services import llm_spend

    block = llm_spend.compose_claude_block(
        spent=1.0, limits=llm_spend.SpendLimits(), day=date(2026, 10, 12), tz_name="UTC", groups=[],
        credits=llm_spend.untracked_credit())
    head = llm_spend.headline(block)
    assert head["credits_remaining_usd"] is None and head["credits_days_left"] is None


@pytest.mark.parametrize("value,cap", [(None, 5.0), ("12", 12.0), ("", None), ("0", None)])
def test_the_daily_cap_is_five_dollars_and_empty_or_zero_is_none(monkeypatch, value, cap):
    from services import llm_spend

    if value is None:
        monkeypatch.delenv("EDWARD_DAILY_SPEND_CAP_USD", raising=False)
    else:
        monkeypatch.setenv("EDWARD_DAILY_SPEND_CAP_USD", value)
    limits = llm_spend.SpendLimits.from_env()
    assert limits.cap == cap
    assert llm_spend.spend_decision("interactive", 500.0, limits).allowed is (cap is None)


def test_the_cap_sentence_names_the_owner():
    from services import llm_spend
    from services.owner import owner_name

    d = llm_spend.spend_decision("interactive", 6.0, llm_spend.SpendLimits(), autonomous=True)
    assert not d.allowed and f"{owner_name()}'s messages" in d.reason


# ----------------------------------------------------------------- persona --

def test_the_default_persona_carries_the_owner_token_and_compose_renders_it():
    from models.schemas import DEFAULT_SYSTEM_PROMPT
    from services.graph.streaming import compose_system_prompt
    from services.owner import owner_name

    assert "{OWNER}" in DEFAULT_SYSTEM_PROMPT
    out = compose_system_prompt(base=DEFAULT_SYSTEM_PROMPT)
    assert "{OWNER}" not in out and owner_name() in out


def test_compose_renders_a_name_change_without_a_database_edit(monkeypatch):
    from services.graph.streaming import compose_system_prompt

    monkeypatch.setenv("EDWARD_OWNER_NAME", "Robin")
    assert "Robin's Mac" in compose_system_prompt(base="You run on {OWNER}'s Mac.")


# --------------------------------------------------------- held sentinel ----

def test_the_held_prefix_matches_the_approvals_service():
    from services import approvals_service, turn_ledger

    assert turn_ledger.HELD_FOR_APPROVAL_PREFIX == approvals_service.WAITING_PREFIX
