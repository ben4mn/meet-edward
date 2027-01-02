"""Tests for non-blocking post-turn work."""

import asyncio
import time

import pytest

from services.graph import streaming


@pytest.fixture(autouse=True)
def _quiet_other_learners(monkeypatch):
    """These tests are about extraction."""
    import services.reflection_service as reflection_service
    import services.search_tag_service as search_tag_service

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(search_tag_service, "generate_search_tags_safe", _noop)
    monkeypatch.setattr(reflection_service, "run_reflection_safe", _noop)


async def test_spawn_post_turn_work_returns_before_extraction_completes(monkeypatch):
    """The post-turn helper must schedule extraction, not await it.

    RED: the helper `_spawn_post_turn_work` doesn't exist yet, and the
    inline block in `stream_with_memory_events` awaits extraction (with a
    30s timeout) before yielding DONE.
    """
    extraction_started = asyncio.Event()
    extraction_finished = asyncio.Event()

    async def slow_extract(**kwargs):
        extraction_started.set()
        await asyncio.sleep(1.5)
        extraction_finished.set()
        return []

    # Patch the import the helper uses.
    import services.memory_service as memory_service
    monkeypatch.setattr(memory_service, "extract_and_store_memories", slow_extract)

    assert hasattr(streaming, "_spawn_post_turn_work"), (
        "streaming.py must expose _spawn_post_turn_work() — a helper that "
        "schedules the post-turn bundle without blocking on extraction"
    )

    start = time.monotonic()
    await streaming._spawn_post_turn_work(
        messages_for_extraction=[{"role": "user", "content": "hi"}],
        conversation_id="test-conv",
        retrieved_memories=[],
        turn_count=1,
    )
    elapsed = time.monotonic() - start

    assert elapsed < 0.2, (
        f"_spawn_post_turn_work must return promptly (scheduling, not awaiting); "
        f"took {elapsed:.3f}s"
    )
    assert not extraction_finished.is_set(), (
        "Extraction must still be running in the background after the helper returns"
    )

    # Give the background task a chance to complete so pytest doesn't warn
    # about a pending task on event-loop teardown.
    try:
        await asyncio.wait_for(extraction_finished.wait(), timeout=3.0)
    except asyncio.TimeoutError:
        pass
