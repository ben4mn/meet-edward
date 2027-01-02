"""``turn_log.memories_used`` counts the memories the answer cited."""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest


def _m(content, mid):
    from services.memory_service import Memory

    return Memory(id=mid, content=content, memory_type="fact", importance=0.5)


@pytest.mark.asyncio
async def test_cited_count_lands_on_the_turn(monkeypatch):
    from services import memory_service as ms
    from services import turn_ledger as tl

    rec = tl.TurnRecord(id=str(uuid.uuid4()), conversation_id="c", source="chat", model=None,
                        provider=None, started_at=datetime.utcnow())
    token = tl._current.set(rec)
    written = []

    async def fake_credit(ids):
        return len(ids)

    async def fake_write(turn_id, count):
        written.append((turn_id, count))

    monkeypatch.setattr(ms, "_credit_use", fake_credit)
    monkeypatch.setattr(tl, "_write_memories_used", fake_write)
    try:
        food = _m("Cricket eats grain-free salmon kibble twice a day", "m-food")
        vet = _m("Cricket's vet is Dr. Alvarez at Riverside Animal Clinic", "m-vet")
        ms._note_shown(rec.id, ["m-food", "m-vet"])
        msgs = [{"role": "user", "content": "what does the dog eat?"},
                {"role": "assistant", "content": "Cricket gets grain-free salmon kibble, twice a day."}]
        cited = await ms.credit_cited_memories(msgs, [food, vet])
    finally:
        tl._current.reset(token)
    assert cited == ["m-food"]
    assert rec.memories_used == 1
    assert written == [(rec.id, 1)]


def test_the_context_builder_does_not_count_display_as_use():
    import inspect
    from services.graph import streaming

    src = inspect.getsource(streaming)
    assert "used=len(_used_ids)" not in src
