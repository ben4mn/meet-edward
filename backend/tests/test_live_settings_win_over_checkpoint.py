"""Live settings must win over what a thread checkpointed on an earlier turn."""

from __future__ import annotations

from pathlib import Path


def test_resolve_turn_settings_prefers_live_values():
    from services.graph.streaming import _resolve_turn_settings

    checkpointed = {"system_prompt": "old prompt", "model": "gpt-5.4", "temperature": 0.1}
    system_prompt, model, temperature = _resolve_turn_settings(
        checkpointed, system_prompt="new prompt", model="gpt-6-astra", temperature=0.7
    )
    assert (system_prompt, model, temperature) == ("new prompt", "gpt-6-astra", 0.7)


def test_resolve_turn_settings_handles_fresh_thread():
    from services.graph.streaming import _resolve_turn_settings

    assert _resolve_turn_settings({}, "p", "gpt-6-astra", 0.5) == ("p", "gpt-6-astra", 0.5)
    assert _resolve_turn_settings(None, "p", "gpt-6-astra", 0.5) == ("p", "gpt-6-astra", 0.5)


def test_streaming_no_longer_reads_model_from_checkpoint():
    """Both call sites (stream + chat_with_memory) used the same override."""
    text = (Path(__file__).resolve().parents[1] / "services/graph/streaming.py").read_text()
    assert 'existing.values.get("model"' not in text
    assert 'existing.values.get("system_prompt"' not in text
    assert 'existing.values.get("temperature"' not in text
