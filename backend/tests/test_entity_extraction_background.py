"""Entity extraction off the critical path."""

from __future__ import annotations

import asyncio
import time

import pytest


async def test_outcomes_are_logged_with_elapsed(monkeypatch, capsys):
    from services import entity_service

    class _Ok:
        async def ainvoke(self, messages):
            class R:
                content = '[{"name": "Jordan", "entity_type": "person", "aliases": []}]'
            return R()

    monkeypatch.setattr(entity_service, "build_background_llm", lambda **kw: _Ok())
    await entity_service.extract_entities([{"role": "user", "content": "Jordan texted"}])

    class _Slow:
        async def ainvoke(self, messages):
            await asyncio.sleep(5)

    monkeypatch.setattr(entity_service, "build_background_llm", lambda **kw: _Slow())
    monkeypatch.setattr(entity_service, "ENTITY_TIMEOUT_SECONDS", 0.05)
    await entity_service.extract_entities([{"role": "user", "content": "Jordan texted"}])

    out = capsys.readouterr().out
    assert "[ENTITY] ok 1 entities in " in out
    assert "[ENTITY] timed out after 0.05s" in out


async def test_entity_linking_does_not_block_extraction(monkeypatch):
    from services import memory_service, entity_service

    payload = ('[{"content": "Ellis is allergic to shellfish", "memory_type": "fact", "importance": 0.9, '
               '"temporal_nature": "timeless", "source_type": "user_stated", "confidence": 0.95, "about_owner": true}]')

    class _L:
        async def ainvoke(self, messages):
            class R:
                content = payload
            return R()

    async def _store(memories):
        for m in memories:
            m.id = "mem-1"
        return memories

    async def _noop(*a, **k):
        return []

    linked = []

    async def _slow_entities(messages):
        await asyncio.sleep(1.0)
        return [{"name": "Ellis", "entity_type": "person", "aliases": []}]

    class _E:
        id = "ent-1"

    async def _upsert(**kw):
        linked.append(kw["name"])
        return _E()

    async def _link(**kw):
        return None

    monkeypatch.setattr(memory_service, "build_background_llm", lambda **kw: _L())
    monkeypatch.setattr(memory_service, "store_memories_with_conflict_detection", _store)
    monkeypatch.setattr(entity_service, "extract_entities", _slow_entities)
    monkeypatch.setattr(entity_service, "upsert_entity", _upsert)
    monkeypatch.setattr(entity_service, "link_entity_to_memory", _link)

    t0 = time.monotonic()
    stored = await memory_service.extract_and_store_memories(
        messages=[{"role": "user", "content": "I'm allergic to shellfish"}],
        conversation_id="c-bg",
    )
    elapsed = time.monotonic() - t0

    assert len(stored) == 1
    assert elapsed < 0.6, f"extraction waited on entity linking ({elapsed:.2f}s)"
    assert linked == []
    await asyncio.sleep(1.3)
    assert linked == ["Ellis"], "the background task must still link entities"
