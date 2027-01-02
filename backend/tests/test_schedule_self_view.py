"""He must be able to find and cancel his own scheduled events."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from services import scheduled_events_service as ses
from services.graph import tools as legacy

pytestmark = pytest.mark.integration


async def _done(description: str, at: datetime) -> str:
    ev = await ses.create_event(description, at)
    await ses.mark_event_completed(ev.id, "done")
    return ev.id


async def test_list_shows_pending_events_past_a_crowd_of_old_finished_ones(clean_db):
    old = datetime.utcnow() - timedelta(days=60)
    for i in range(25):
        await _done(f"old chore {i}", old + timedelta(minutes=i))
    runaway = await ses.create_event("poll the flight price every minute", datetime.utcnow() + timedelta(hours=1),
                                     recurrence_pattern="* * * * *")
    out = await legacy.list_scheduled_events.ainvoke({})
    assert runaway.id in out, out
    assert "old chore" not in out  # The default is what is still to come


async def test_list_filters_by_query_and_status(clean_db):
    await ses.create_event("water the plants", datetime.utcnow() + timedelta(hours=2))
    keep = await ses.create_event("check the XY123 fare", datetime.utcnow() + timedelta(hours=3))
    out = await legacy.list_scheduled_events.ainvoke({"query": "XY123"})
    assert keep.id in out and "water the plants" not in out
    done = await _done("an old fare check", datetime.utcnow() - timedelta(days=1))
    assert done in await legacy.list_scheduled_events.ainvoke({"status": "all", "query": "fare"})
    assert done in await legacy.list_scheduled_events.ainvoke({"status": "completed"})


async def test_the_schedule_tool_passes_its_query_and_status(clean_db):
    from services.toolset import policy as P
    from services.toolset import schedule as S

    keep = await ses.create_event("check the XY123 fare", datetime.utcnow() + timedelta(hours=3))
    await ses.create_event("water the plants", datetime.utcnow() + timedelta(hours=2))
    with P.policy_scope(P.TurnPolicy(source="mind", may_reach_people=True)):
        out = await S.schedule_impl(action="list", query="XY123")
    assert keep.id in out and "water the plants" not in out


def test_a_fired_events_trigger_names_its_own_id():
    from services.scheduler_service import build_event_trigger

    class Ev:
        id = "ev-123"
        description = "poll the fare"
        scheduled_at = None
        recurrence_pattern = "*/5 * * * *"
        created_at = None
        fire_count = 3
        last_fired_at = None
        last_result = ""
        event_metadata = None

    text = build_event_trigger(Ev(), conversation_id="c1", now=datetime(2026, 11, 23, 9, 0))
    assert "ev-123" in text
    assert "schedule(action=\"cancel\", id=\"ev-123\")" in text
