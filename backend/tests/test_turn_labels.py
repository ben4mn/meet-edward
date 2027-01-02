"""Spend labels: a turn with no job scope of its own labels its own model ``turn:<turn_source>``
(``streaming._build_llm``); an outer job scope (``mind:*``, ``pulse``) always wins."""

from __future__ import annotations

import pytest

from services import llm_utils
from services.call_purpose import purpose_scope
from services.graph import streaming

pytestmark = pytest.mark.unit


def _label(llm):
    return llm._call_context()["purpose"]


def _extract():
    return llm_utils.build_background_llm(priority="triage")


def test_turn_purpose():
    assert streaming.turn_purpose("scheduled_event", None) == "turn:scheduled_event"
    assert streaming.turn_purpose(None, None) == "turn:background"
    assert streaming.turn_purpose("mind", "mind:evening") is None


@pytest.mark.parametrize("source", ["scheduled_event", "heartbeat", "chat"])
def test_a_turn_labels_its_own_calls_and_enrichment_keeps_its_callers(source):
    assert _label(streaming._build_llm("claude-sonnet-5-6", source)) == f"turn:{source}"
    assert _label(_extract()) == "tests.test_turn_labels._extract"


@pytest.mark.parametrize("scope,source", [("mind:evening", "mind"), ("pulse", "pulse")])
def test_an_outer_job_scope_names_every_call_it_causes(scope, source):
    turn = streaming._build_llm("claude-sonnet-5-6", source)
    with purpose_scope(scope):
        assert _label(turn) == _label(_extract()) == scope
