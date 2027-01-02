"""Edward on the phone."""

from __future__ import annotations

import re

import pytest

pytestmark = pytest.mark.unit


def test_the_prompt_uses_only_the_variables_every_call_sends():
    """``provision_calls.py --agent-only`` can push the prompt before or after a deploy: a variable the
    running code does not send would break calls."""
    from services import call_service as cs

    used = set(re.findall(r"\{\{(\w+)\}\}", cs.AGENT_PROMPT))
    assert used == {"goal", "context", "voicemail_rule"}
    sent = cs.build_outbound_body(to="+12015550100", goal="g", context="c", agent_id="a",
                                  phone_number_id="p")["conversation_initiation_client_data"]["dynamic_variables"]
    assert used <= set(sent)


def test_it_waits_for_hello_then_says_it_is_edward_owners_ai():
    from services import call_service as cs

    assert cs.AGENT_FIRST_MESSAGE == ""
    body = cs.build_agent_body(webhook_id=None)
    assert body["conversation_config"]["agent"]["first_message"] == ""
    low = cs.AGENT_PROMPT.lower()
    assert "let them say hello" in low and "edward, ellis's ai" in low
    assert "if anyone asks, say you are an ai assistant calling for ellis" in low


def test_it_reads_the_call():
    from services import call_service as cs

    low = cs.AGENT_PROMPT.lower()
    # Who he is, then the rooms: business and strangers, family and the upset, friends.
    assert "british" in low and "deadpan" in low
    assert "a business or a stranger" in low and "professional" in low
    assert "family, or anyone upset: warm and plain" in low
    assert "ellis's friends" in low and "not a help line" in low
    # The craft of a funny call: react, one bit at a time, material from the person, callbacks; never stock
    # material or a joke explained.
    for craft in ("react to what they just said", "one bit at a time", "your material is them",
                  "a callback beats a new joke", "no stock jokes", "never \"here's another one\"",
                  "never explain a joke"):
        assert craft in low, craft
    for line in ("bodies", "health", "grief"):
        assert line in low, line
    assert "brief, warm and plain, like a capable assistant" not in low


def test_the_plumbing_rules_stay():
    from services import call_service as cs

    low = cs.AGENT_PROMPT.lower()
    # Past the goal he checks instead of refusing.
    for rule in ("end_call", "say goodbye once", "never keep talking to silence", "card numbers",
                 "within the goal; for anything past it, check first"):
        assert rule in low, rule


def test_the_playbook_says_the_agent_waits_and_wants_the_person_not_jokes():
    from services.loops_seed import CALLS_SKILL_TEXT

    low = CALLS_SKILL_TEXT.lower()
    assert "lets them say hello" in low
    assert "never jokes to recite" in low
    assert 'opens with "hi, this is edward' not in low
