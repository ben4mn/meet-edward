"""Spoken turns skip the slow pre-LLM extras, and no turn waits on deep retrieval."""

import asyncio
import time

from services.graph import streaming
from services.graph.streaming import _context_plan


def test_default_plan_keeps_everything():
    plan = _context_plan(fast_context=False)
    assert plan["deep_retrieval"] is True
    assert plan["include_session_briefing"] is True


def test_fast_plan_skips_deep_retrieval_and_the_briefing():
    plan = _context_plan(fast_context=True)
    assert plan["deep_retrieval"] is False
    assert plan["include_session_briefing"] is False


def test_there_is_no_speculative_wait_left():
    assert not hasattr(streaming, "SPECULATIVE_RETRIEVAL_TIMEOUT_S")


async def _turn_with_slow_deep_retrieval(monkeypatch, **over):
    from tests.fixtures.tool_loop import FakeGraph, ai, base_kwargs, patch_loop_io

    patch_loop_io(monkeypatch, tools=[], script=[ai("hello")])
    launched = []

    async def _slow_deep(message, recent_msgs, conversation_id, already_retrieved_ids=None):
        launched.append(message)
        await asyncio.sleep(3)

    monkeypatch.setattr(streaming, "_run_deep_retrieval_safe", _slow_deep)
    start = time.monotonic()
    first_answer = None
    events = []
    async for e in streaming.stream_with_memory_events(message="what did Parker say",
                                                       **base_kwargs(FakeGraph(), **over)):
        events.append(e)
        if e["type"] == "content" and first_answer is None:
            first_answer = time.monotonic() - start
    return launched, first_answer, events


async def test_a_typed_turn_launches_deep_retrieval_and_never_waits_for_it(monkeypatch):
    launched, first_answer, events = await _turn_with_slow_deep_retrieval(monkeypatch)
    assert launched == ["what did Parker say"]
    assert first_answer < 1.0, f"the answer waited on deep retrieval ({first_answer:.2f}s)"
    assert events[-1]["type"] == "done"


async def test_a_spoken_turn_runs_no_deep_retrieval(monkeypatch):
    launched, _elapsed, _events = await _turn_with_slow_deep_retrieval(monkeypatch, fast_context=True)
    assert launched == []
