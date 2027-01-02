"""The pulse's "what I did" line is its reply, never a note to Ellis."""

from __future__ import annotations

import pytest

from services import event_ledger
from services import expression_service as es
from tests.test_expression_service import _signals
from tests.test_pulse_change_only import pulse  # noqa: F401

pytestmark = pytest.mark.unit


def _closing_ask() -> str:
    text = es.build_pulse_trigger(_signals())
    return text[text.index("Decide what, if anything"):]


@pytest.mark.parametrize("where", ["system prompt", "trigger"])
def test_the_line_is_the_reply_and_is_not_sent_to_owner(where):
    text = es.EXPRESSION_SYSTEM_PROMPT if where == "system prompt" else _closing_ask()
    assert "your reply" in text
    assert "`edward note`" in text and "`tell_owner`" in text, "the two ways it reached Today are named"
    assert "not a note to Ellis" in text


def test_nothing_asks_the_pulse_for_a_note_of_what_it_did():
    assert "one-line note" not in es.EXPRESSION_SYSTEM_PROMPT
    assert "one-line note" not in es.build_pulse_trigger(_signals())


def test_leaving_things_alone_is_said_in_the_reply_too():
    line = next(l for l in es.EXPRESSION_SYSTEM_PROMPT.splitlines() if "Doing nothing is a real choice" in l)
    assert "in your reply" in line.split("Doing nothing is a real choice", 1)[1]


def test_the_prompt_says_where_the_reply_goes_and_the_trigger_shows_it_there():
    assert '"Your last notes"' in es.EXPRESSION_SYSTEM_PROMPT
    assert "Your last notes" in es.build_pulse_trigger(_signals())


def test_telling_owner_something_he_needs_is_still_his():
    tail = es.EXPRESSION_SYSTEM_PROMPT.split("your reply", 1)[-1]
    assert "something Ellis needs" in tail
    policy = es.pulse_policy()
    assert policy.may_push and policy.may_reach_people


async def test_what_the_prompt_says_is_true_the_reply_is_recorded_and_shown_back(pulse, monkeypatch):  # noqa: F811
    """The wake's note is the turn's final text: it becomes the ``decision`` row's reason, which
    ``recent_decisions`` renders under "Your last notes"."""
    rows = []
    monkeypatch.setattr(event_ledger, "record_event", lambda **kw: rows.append(kw))
    await es.run_expression_pulse("manual")
    [row] = [r for r in rows if r["kind"] == "decision"]
    assert (row["source"], row["reason"]) == ("pulse", "Left it.")
    [shown] = es.decision_lines([{"outcome": row["outcome"], "reason": row["reason"], "detail_json": None}])
    assert shown.endswith("Left it.")
    assert shown in es.build_pulse_trigger(_signals(recent_pulse_notes=[shown]))
