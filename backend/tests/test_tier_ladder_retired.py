"""The tier ladder is gone. observation → belief → knowledge was promoted by restatement and "use", and use
was mostly retrieval: the rows retrieval favoured climbed to the tier nothing retired."""

from __future__ import annotations

import json
import uuid
from datetime import datetime

import pytest

TEXT = "Ellis keeps his climbing shoes in the blue duffel by the front door"


def test_the_ladder_helpers_are_gone():
    from services import memory_service

    for name in ("_compute_tier", "_higher_tier", "_TIER_RANK", "names_past_date", "BELIEF_USES",
                 "KNOWLEDGE_USES", "backfill_memory_tiers"):
        assert not hasattr(memory_service, name), name


def test_the_backfill_tiers_route_is_gone():
    from main import app

    assert "/api/memories/backfill-tiers" not in [getattr(r, "path", "") for r in app.routes]


@pytest.mark.unit
def test_origin_and_pins_weigh_not_tier():
    from types import SimpleNamespace as R

    from services.memory_service import rank_weight

    read = R(origin="read", source_ref=None, tier="knowledge")
    read_obs = R(origin="read", source_ref=None, tier="observation")
    heard = R(origin="heard", source_ref=None, tier="observation")
    pinned = R(origin="read", source_ref=json.dumps({"kind": "owner_confirmed"}), tier="observation")
    assert rank_weight(read) == rank_weight(read_obs) == 1.0, "tier earns nothing"
    assert rank_weight(heard) > rank_weight(read)
    assert rank_weight(pinned) > rank_weight(heard)


async def _insert(content, **kw):
    from services import database, memory_service
    from services.database import MemoryModel

    mid = str(uuid.uuid4())
    fields = dict(memory_type="fact", importance=0.6, temporal_nature="timeless", source_type="inferred",
                  confidence=0.9, origin="read", about="owner", last_accessed=datetime.utcnow())
    fields.update(kw)
    async with database.async_session() as session:
        session.add(MemoryModel(id=mid, content=content, embedding=memory_service.get_embedding(content), **fields))
        await session.commit()
    return mid


@pytest.mark.integration
async def test_retrieval_ranks_owner_above_a_knowledge_tier_record(clean_db):
    from services.memory_service import retrieve_memories

    knowledge = await _insert(TEXT, tier="knowledge")
    heard = await _insert(TEXT, origin="heard", tier="observation")
    got = await retrieve_memories(TEXT, limit=5, update_access=False)
    order = [m.id for m in got]
    assert order.index(heard) < order.index(knowledge)


@pytest.mark.integration
async def test_reinforcement_leaves_the_tier_alone(clean_db):
    from services.memory_service import Memory, get_memory_by_id, store_memories_with_conflict_detection

    def _m():
        return Memory(id=None, content=TEXT, memory_type="fact", importance=0.6)

    first = (await store_memories_with_conflict_detection([_m()]))[0]
    for _ in range(6):
        await store_memories_with_conflict_detection([_m()])
    row = await get_memory_by_id(first.id)
    assert (row.reinforcement_count or 0) >= 5
    assert row.tier == "observation"
