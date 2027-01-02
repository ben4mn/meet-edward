"""Tests for ``tool use guidance``."""

from __future__ import annotations

import pytest

from services.graph import tool_policy as tp
from tests.test_expression_service import _signals

pytestmark = pytest.mark.unit


def test_the_manual_says_look_before_you_say_you_dont_know():
    from services.toolset.manual import TOOL_MANUAL

    line = next(l for l in TOOL_MANUAL.splitlines() if "don't know" in l)
    for word in ("memory", "messages", "screen", "web_search", "prices"):
        assert word in line, word


def test_the_manual_opens_tool_work_with_a_line_in_chat_but_not_in_texts():
    from services.toolset.manual import TOOL_MANUAL

    line = next(l for l in TOOL_MANUAL.splitlines() if "one short line" in l)
    assert "chat" in line and "voice" in line
    assert "about to do" in line
    assert "text" in line.split("about to do", 1)[1], "texts are named as the exception"


def test_the_pulse_is_not_told_it_reaches_nobody():
    """The pulse is one of his own turns and may reach people."""
    from services import expression_service as es

    text = es.build_pulse_trigger(_signals())
    tail = text[text.index("Decide what, if anything"):]
    assert "reaches nobody" not in tail


class TestSameErrorStop:
    ERR = "Tool error: Edward for Mac didn't answer (timed out after 8s)"

    def test_third_identical_error_from_one_tool_is_refused_whatever_the_args(self):
        t = tp.FailureTracker()
        for i in range(2):
            args = {"action": "say", "screen": "desktop", "text": f"hi {i}"}
            assert t.refusal("screen", args) is None
            t.record("screen", args, is_error=True, text=self.ERR.replace("8s", f"{8 + i}s"))
        out = t.refusal("screen", {"action": "say", "screen": "desktop", "text": "hi again"})
        assert out and out.startswith("Tool error:")
        assert "Edward for Mac didn't answer" in out
        assert "another route" in out
        # Another tool is not refused
        assert t.refusal("look", {"what": "screen"}) is None

    def test_the_refusal_keeps_the_streak(self):
        t = tp.FailureTracker()
        for i in range(2):
            t.record("screen", {"n": i}, is_error=True, text=self.ERR)
        refused = t.refusal("screen", {"n": 9})
        t.record("screen", {"n": 9}, is_error=True, text=refused)
        assert t.refusal("screen", {"n": 10}) is not None

    def test_a_success_or_a_different_error_resets_the_streak(self):
        t = tp.FailureTracker()
        t.record("screen", {"n": 1}, is_error=True, text=self.ERR)
        t.record("screen", {"n": 2}, is_error=False, text="shown")
        t.record("screen", {"n": 3}, is_error=True, text=self.ERR)
        assert t.refusal("screen", {"n": 4}) is None
        t.record("screen", {"n": 4}, is_error=True, text="Tool error: unknown piece kind 'web'")
        assert t.refusal("screen", {"n": 5}) is None
