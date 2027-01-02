"""A call is a conversation, not a delivery."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def _low(s: str) -> str:
    return " ".join(s.split()).lower()


def test_one_short_thing_per_turn_then_listen():
    from services import call_service as cs

    low = _low(cs.AGENT_PROMPT)
    assert "a call is a conversation, not a delivery" in low
    assert "one short thing per turn" in low
    assert "then stop and let them answer" in low
    # After the hello: who he is, then wait.
    assert "after you say who you are, wait for their reply" in low
    assert "never the greeting, the point and the goodbye in one turn" in low
    assert "never say goodbye before they have reacted" in low


def test_the_goal_is_an_outcome_not_a_script():
    from services import call_service as cs

    low = _low(cs.AGENT_PROMPT)
    assert "the goal is what the call should achieve, not a script" in low
    assert "never recite it or run through its steps in one go" in low


def test_are_you_there_is_answered_never_a_restart():
    from services import call_service as cs

    low = _low(cs.AGENT_PROMPT)
    for phrase in ("\"are you there?\"", "can't hear you", "answer that in a few words",
                   "carry on from where you were", "never restart the introduction or repeat the task"):
        assert phrase in low, phrase
    # Cut off: stop and answer what they said.
    assert "if they cut in, stop and respond to what they said" in low


def test_after_the_goal_he_can_keep_talking_and_ends_warmly():
    from services import call_service as cs

    low = _low(cs.AGENT_PROMPT)
    assert "once the goal is done, keep chatting if they want to" in low
    assert "end warmly when they are ready to go" in low


def test_reintroducing_is_only_for_a_new_person_after_hold():
    """A "Hello?" from the same person is not a new person."""
    from services import call_service as cs

    low = _low(cs.HOLD_PROMPT)
    assert "introduce yourself again" in low
    assert "only to a new person after a hold or transfer" in low
    assert "never to the same person asking \"hello?\"" in low


BACKCHANNELS = ("mm", "mhm", "mm-hmm", "uh-huh", "ha", "haha", "yeah", "right", "okay")
MUST_INTERRUPT = ("hello", "are you there", "wait", "stop", "no", "sorry", "what", "hang on", "edward",
                  "can you hear me")


def test_backchannels_do_not_derail_him_but_real_words_do(monkeypatch):
    from services import call_service as cs

    monkeypatch.delenv("EDWARD_CALL_TURN_EAGERNESS", raising=False)
    turn = cs.build_agent_body(webhook_id=None)["conversation_config"]["turn"]
    terms = turn["interruption_ignore_terms"]
    for t in BACKCHANNELS:
        assert t in terms, t
    for t in MUST_INTERRUPT:
        assert t not in terms, t
    # ElevenLabs' limits: up to 300 terms, each up to 20 characters.
    assert len(terms) <= 300 and all(1 <= len(t) <= 20 for t in terms)
    # Only this list: the language defaults are not merged in (their presets can include "hello" / "are you
    # there?", which must cut him off).
    assert turn["merge_with_default_ignore_terms"] is False
    assert turn["interruption_ignore_term_languages"] == []


def test_barge_in_stays_on():
    from services import call_service as cs

    body = cs.build_agent_body(webhook_id=None)
    events = body["conversation_config"]["conversation"]["client_events"]
    assert "interruption" in events and "audio" in events
    assert body["conversation_config"]["agent"].get("disable_first_message_interruptions") in (None, False)


def test_the_call_tool_says_write_an_outcome_not_a_script():
    from services.toolset.call import call

    low = _low(call.description)
    assert "goal: the outcome you want plus facts, not a script" in low


def test_the_review_names_a_monologue_or_a_restart_as_a_failure():
    from services import call_service as cs

    low = _low(" ".join(cs.review_lines("c0ffee00-0000-0000-0000-000000000000")))
    assert "monologue" in low and "restarted" in low
