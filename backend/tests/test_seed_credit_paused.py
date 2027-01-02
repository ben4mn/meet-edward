"""Tests for ``seed credit paused``."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from services import scheduled_events_service as ses
from services import scheduler_service as ss

pytestmark = pytest.mark.integration

NIGHTLY = {"type": "wakeup_tick", "kind": "nightly"}
SWEEP = {"type": "proactive_sweep"}
OLD = datetime(2026, 12, 1, 9, 0)


async def _add(event_id, meta, cron, *, status="pending", created_at=OLD, description="seed"):
    from services.database import ScheduledEventModel, async_session

    due = datetime.utcnow() + timedelta(hours=1)
    async with async_session() as s:
        s.add(ScheduledEventModel(id=event_id, description=description, scheduled_at=due, next_fire_at=due,
                                  recurrence_pattern=cron, status=status, created_by="edward",
                                  created_at=created_at, event_metadata=json.dumps(meta) if meta else None))
        await s.commit()


async def _statuses(**match):
    """{id: status} of the rows whose metadata has these values."""
    from services.database import ScheduledEventModel, async_session

    async with async_session() as s:
        rows = (await s.execute(select(ScheduledEventModel))).scalars().all()
    metas = {r.id: json.loads(r.event_metadata or "{}") for r in rows}
    return {r.id: r.status for r in rows if all(metas[r.id].get(k) == v for k, v in match.items())}


async def test_a_restart_does_not_seed_beside_a_paused_nightly(clean_db):
    await _add("n1", NIGHTLY, "0 3 * * *")
    await ses.pause_for_credit(["n1"])
    await ss._ensure_wakeup_events()
    assert await _statuses(**NIGHTLY) == {"n1": "paused"}
    await ses.resume_credit_paused()
    assert await _statuses(**NIGHTLY) == {"n1": "pending"}


async def test_a_restart_does_not_seed_beside_a_paused_cron_seed(clean_db):
    await _add("s1", SWEEP, ss.SWEEP_CRON, status="paused")
    await ss._ensure_wakeup_events()
    assert await _statuses(**SWEEP) == {"s1": "paused"}


async def test_a_paused_row_of_a_retired_kind_is_retired(clean_db):
    await _add("tick", {"type": "wakeup_tick", "kind": "morning"}, "0 7 * * *", status="paused")
    await _add("surplus", {"type": "surplus_tick"}, "*/10 * * * *", status="paused")
    await _add("old-pulse", {"type": "expression_pulse"}, "*/30 * * * *", status="paused")
    await ss._ensure_wakeup_events()
    got = await _statuses()
    assert {k: got[k] for k in ("tick", "surplus", "old-pulse")} == dict.fromkeys(
        ("tick", "surplus", "old-pulse"), "cancelled")


@pytest.mark.parametrize("meta,cron", [(NIGHTLY, "0 3 * * *"), (SWEEP, ss.SWEEP_CRON)])
@pytest.mark.parametrize("older_status", ["pending", "paused"])
async def test_two_copies_of_a_seed_fold_into_the_older(clean_db, meta, cron, older_status):
    await _add("a-newer", meta, cron, created_at=OLD + timedelta(days=9))
    await _add("b-older", meta, cron, status=older_status)
    await _add("c-newest", meta, cron, status="paused", created_at=OLD + timedelta(days=10))
    await ss._ensure_wakeup_events()
    await ss._ensure_wakeup_events()
    assert await _statuses(**meta) == {"a-newer": "cancelled", "b-older": older_status, "c-newest": "cancelled"}


async def test_only_copies_of_a_seed_are_folded(clean_db):
    """Two events of Ellis's on the nightly's cron are theirs, not copies; nor is metadata that is not an
    object a reason to stop."""
    await _add("owner-1", None, "0 3 * * *", description="lock the back door")
    await _add("owner-2", None, "0 3 * * *", description="lock the back door")
    await _add("odd", ["not", "an", "object"], ss.SWEEP_CRON)
    from services.database import ScheduledEventModel, async_session

    await ss._ensure_wakeup_events()
    async with async_session() as s:
        rows = (await s.execute(select(ScheduledEventModel))).scalars().all()
    got = {r.id: r.status for r in rows}
    assert got["owner-1"] == got["owner-2"] == got["odd"] == "pending"
    kinds = sorted(m["type"] for m in (json.loads(r.event_metadata or "{}") for r in rows)
                   if isinstance(m, dict) and m)
    assert kinds == ["expression_pulse", "proactive_sweep", "wakeup_tick"]
