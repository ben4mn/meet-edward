"""A memory extraction the spend gate defers is one log line, not a stack trace."""

import pytest


async def test_a_deferred_extraction_logs_one_line_without_a_traceback(monkeypatch, capsys):
    from services import memory_service
    from services.llm_rate_gate import LLMRateLimitDeferred

    class Deferred:
        async def ainvoke(self, *_a, **_k):
            raise LLMRateLimitDeferred("Claude spend gate: background LLM call deferred — the line")

    monkeypatch.setattr(memory_service, "build_background_llm", lambda **_k: Deferred())
    out = await memory_service.extract_and_store_memories(
        [{"role": "user", "content": "remember the kitchen light is on a timer"},
         {"role": "assistant", "content": "Noted."}],
        conversation_id="alexa-kitchen-test", existing_memories=[], extraction_profile="chat",
        source_ref='{"kind": "test"}')
    assert out == []
    printed = capsys.readouterr().out
    assert "Traceback" not in printed
    assert "deferred" in printed.lower()
