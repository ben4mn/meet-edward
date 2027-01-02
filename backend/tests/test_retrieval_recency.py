"""Tests for ``retrieval recency``."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest


NOW = datetime.now(timezone.utc)


@pytest.mark.parametrize("nature", ["temporary", "evolving", "timeless"])
def test_a_row_written_today_and_never_accessed_is_fresh(nature):
    from services.memory_service import compute_temporal_boost

    fresh = compute_temporal_boost(nature, None, 0, created_at=NOW - timedelta(hours=1))
    accessed_today = compute_temporal_boost(nature, NOW - timedelta(hours=1), 0)
    assert fresh == pytest.approx(accessed_today)


def test_a_never_accessed_row_with_no_creation_time_is_still_old():
    from services.memory_service import compute_temporal_boost

    assert compute_temporal_boost("temporary", None, 0) == pytest.approx(
        compute_temporal_boost("temporary", NOW - timedelta(days=365), 0), abs=1e-3)


def test_a_naive_utc_creation_time_reads_as_utc():
    from services.memory_service import compute_temporal_boost

    naive = (NOW - timedelta(hours=1)).replace(tzinfo=None)
    assert compute_temporal_boost("temporary", None, 0, created_at=naive) > 1.25


async def test_a_new_row_outranks_its_twin_last_retrieved_ten_months_ago(clean_db):
    """Two identical rows: one created today and never retrieved, one created 400 days ago and last
    retrieved 300 days ago."""
    from services import database, memory_service
    from services.database import MemoryModel

    content = "Ellis's dentist appointment moved to Thursday afternoon"
    embedding = memory_service.get_embedding(content)
    naive_now = datetime.utcnow()
    new_id, old_id = str(uuid.uuid4()), str(uuid.uuid4())
    async with database.async_session() as session:
        session.add(MemoryModel(
            id=new_id, content=content, embedding=embedding, memory_type="context", importance=0.5,
            temporal_nature="temporary", source_type="inferred", confidence=0.8, origin="read",
            created_at=naive_now, last_accessed=None, access_count=0))
        session.add(MemoryModel(
            id=old_id, content=content, embedding=embedding, memory_type="context", importance=0.5,
            temporal_nature="temporary", source_type="inferred", confidence=0.8, origin="read",
            created_at=naive_now - timedelta(days=400), last_accessed=naive_now - timedelta(days=300),
            access_count=1))
        await session.commit()

    got = await memory_service.retrieve_memories(content, limit=2, min_score=0.0, update_access=False)
    assert [m.id for m in got] == [new_id, old_id]
