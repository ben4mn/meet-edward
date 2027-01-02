"""``schedule(action="add", why=…)`` writes an intention memory and links it; cancelling the event retires
the intention."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest


@pytest.mark.integration
async def test_schedule_event_with_why_writes_an_intention_and_links_it(clean_db):
    from services.toolset.schedule import schedule
    from services.memory_service import get_memory_by_id
    from services.scheduled_events_service import list_events

    when = (datetime.now() + timedelta(days=1)).replace(microsecond=0).isoformat()
    out = await schedule.ainvoke({
        "action": "add",
        "what": "Check ACME at the close and tell Ellis if it moved more than 3%",
        "when": when,
        "repeat": "30 16 * * 1-5",
        "why": "Ellis asked to hear when Acme moves",
    })
    assert out.startswith("Event scheduled"), out
    events = await list_events(status="pending")
    assert len(events) == 1
    meta = json.loads(events[0].event_metadata)
    memory = await get_memory_by_id(meta["memory_id"])
    assert memory is not None
    assert (memory.memory_type, memory.origin, memory.about) == ("intention", "thought", "self")
    assert "Acme moves" in memory.content and "Check ACME" in memory.content
    assert memory.valid_until is not None and memory.valid_until > datetime.utcnow() + timedelta(days=29)


@pytest.mark.integration
async def test_schedule_event_without_why_writes_no_memory(clean_db):
    from sqlalchemy import func, select

    from services.database import MemoryModel, async_session
    from services.toolset.schedule import schedule

    when = (datetime.now() + timedelta(hours=2)).replace(microsecond=0).isoformat()
    out = await schedule.ainvoke({"action": "add", "what": "Remind Ellis to drink water", "when": when})
    assert out.startswith("Event scheduled")
    async with async_session() as s:
        assert (await s.execute(select(func.count(MemoryModel.id)))).scalar() == 0


@pytest.mark.integration
async def test_cancel_retires_the_intention(clean_db):
    from services.toolset.schedule import schedule
    from services.memory_service import get_memory_by_id, retrieve_memories
    from services.scheduled_events_service import list_events

    when = (datetime.now() + timedelta(days=1)).replace(microsecond=0).isoformat()
    await schedule.ainvoke({"action": "add", "what": "Check ACME at the close", "when": when,
                            "why": "Ellis asked to hear when Acme moves"})
    ev = (await list_events(status="pending"))[0]
    memory_id = json.loads(ev.event_metadata)["memory_id"]
    assert memory_id in {m.id for m in await retrieve_memories("Acme", limit=5, min_confidence=0.0, min_score=0.0)}

    out = await schedule.ainvoke({"action": "cancel", "id": ev.id})
    assert "cancelled" in out
    memory = await get_memory_by_id(memory_id)
    assert memory.valid_until is not None and memory.valid_until <= datetime.utcnow() + timedelta(seconds=5)
    assert memory_id not in {m.id for m in await retrieve_memories("Acme", limit=5, min_confidence=0.0, min_score=0.0)}
