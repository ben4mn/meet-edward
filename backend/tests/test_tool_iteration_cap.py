"""A turn's tool-round cap is a parameter; a research wake gets 50."""

from __future__ import annotations

import pytest

from services.graph import streaming
from services.graph import tool_loop
from tests.fixtures.tool_loop import FakeGraph, FakeTool, ai, base_kwargs, call, patch_loop_io, run_stream


def _endless_search(monkeypatch):
    """A model that asks for one more distinct search every round."""
    tool = FakeTool("web_search", lambda a: f"results for {a.get('query')}")
    script = [ai("", call("web_search", query=f"q{i}")) for i in range(200)]
    h = patch_loop_io(monkeypatch, tools=[tool], script=script)
    return h, tool


async def test_a_turn_stops_at_60_rounds_by_default(monkeypatch):
    monkeypatch.delenv("EDWARD_MAX_TOOL_ROUNDS", raising=False)
    monkeypatch.setattr(tool_loop, "DEFAULT_MAX_ROUNDS", 7)
    _, tool = _endless_search(monkeypatch)
    out = await streaming.chat_with_memory(message="look it up", turn_source="mind", skip_extraction=True,
                                           **base_kwargs(FakeGraph()))
    assert len(tool.calls) == 7
    assert "7" in out


async def test_chat_with_memory_takes_a_higher_cap(monkeypatch):
    _, tool = _endless_search(monkeypatch)
    await streaming.chat_with_memory(message="look it up", turn_source="mind", skip_extraction=True,
                                     max_tool_iterations=50, **base_kwargs(FakeGraph()))
    assert len(tool.calls) == 50


async def test_the_streaming_loop_takes_it_too(monkeypatch):
    _, tool = _endless_search(monkeypatch)
    events = await run_stream(message="look it up", max_tool_iterations=50, **base_kwargs(FakeGraph()))
    assert any(e.get("type") == "done" for e in events)
    assert len(tool.calls) == 50


async def test_the_streaming_default_is_the_same(monkeypatch):
    monkeypatch.delenv("EDWARD_MAX_TOOL_ROUNDS", raising=False)
    monkeypatch.setattr(tool_loop, "DEFAULT_MAX_ROUNDS", 7)
    _, tool = _endless_search(monkeypatch)
    await run_stream(message="look it up", **base_kwargs(FakeGraph()))
    assert len(tool.calls) == 7


@pytest.mark.parametrize("reason", ["self", "mention", "nightly", "manual"])
async def test_no_wake_asks_for_more_rounds_since_research_went(monkeypatch, reason):
    """The research wake (50 rounds) went with the surplus queue:
    every wake takes the turn's default."""
    import services.mind_service as ms
    from tests.test_mind_service import _const, _stub

    seen = []

    async def chat(**kw):
        seen.append(kw.get("max_tool_iterations"))
        return "Looked into it."

    _stub(monkeypatch, ms, chat)
    monkeypatch.setattr(ms, "chat_with_memory", chat)
    monkeypatch.setattr(ms, "nightly_has_material", _const(True))
    monkeypatch.setattr(ms, "_after_nightly", _const({}))
    ms.reset_state()
    await ms.wake(reason)
    assert seen == [None]
    assert not hasattr(ms, "tool_iterations_for")
