"""A checkpoint that fails to save never replaces a reply that already streamed with an error."""

from __future__ import annotations

import asyncio

import pytest


class _StubGraphAlwaysRaises:
    """Graph stub whose aupdate_state always raises, mimicking the
    image-attachment serialization failure."""

    async def aget_state(self, config):
        class _S:
            values = {}
        return _S()

    async def aupdate_state(self, *args, **kwargs):
        raise RuntimeError("simulated checkpoint serialization failure")


@pytest.mark.asyncio
async def test_safe_update_state_swallows_and_logs(caplog) -> None:
    from services.graph.streaming import _safe_update_state

    stub = _StubGraphAlwaysRaises()
    config = {"configurable": {"thread_id": "test-thread"}}
    state = {"messages": ["x"]}

    # Must not raise
    result = await _safe_update_state(stub, config, state, as_node="extract_memory")
    assert result is False, "expected False to signal failed write"

    # Must log the exception so the operator can debug
    msgs = [r.getMessage() for r in caplog.records]
    assert any("checkpoint" in m.lower() for m in msgs), (
        f"expected a checkpoint-related log line, got: {msgs}"
    )


@pytest.mark.asyncio
async def test_safe_update_state_passes_through_on_success() -> None:
    from services.graph.streaming import _safe_update_state

    seen_kwargs = {}

    class _OK:
        async def aupdate_state(self, config, state, **kwargs):
            seen_kwargs["config"] = config
            seen_kwargs["state"] = state
            seen_kwargs["kwargs"] = kwargs
            return None

    ok = _OK()
    config = {"configurable": {"thread_id": "t"}}
    state = {"messages": []}
    result = await _safe_update_state(ok, config, state, as_node="extract_memory")
    assert result is True
    assert seen_kwargs["config"] == config
    assert seen_kwargs["state"] == state
    assert seen_kwargs["kwargs"] == {"as_node": "extract_memory"}
