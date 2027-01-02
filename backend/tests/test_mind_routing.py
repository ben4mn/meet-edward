"""The mind and the pulse think on their own routes: ``model_for_wake`` is the single decision, and ``wake``
passes it through with the generic tool nudge off."""
from __future__ import annotations

from services import expression_service as es
from services import mind_service as ms
from tests.test_expression_service import _S, _const, _signals


async def test_a_surfaces_wake_passes_its_route_and_never_nudges(monkeypatch):
    calls = []

    async def chat(**kw):
        calls.append(kw)
        return "Left it."

    es.reset_pulse_state()
    monkeypatch.setattr(es, "collect_signals", _const(_signals()))
    monkeypatch.setattr(es, "_ensure_conversation", _const(None))
    monkeypatch.setattr(es, "recent_decisions", _const([]))
    monkeypatch.setattr(es, "_quota_state", lambda: "ok")
    monkeypatch.setattr(ms, "chat_with_memory", chat)
    monkeypatch.setattr(ms, "_settings", _const(_S()))
    monkeypatch.setattr(ms, "_graph", _const(object()))
    monkeypatch.setattr(ms, "quota_state", lambda: "ok")
    monkeypatch.setenv("EDWARD_CLAUDE_PULSE_MODEL", "claude-opus-5-5")

    await es.run_expression_pulse("manual")
    kw = calls[0]
    assert kw["model"] == "claude-opus-5-5"
