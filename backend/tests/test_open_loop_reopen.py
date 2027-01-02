"""Undo on an open loop reaches the server."""
import pytest
from fastapi import HTTPException

from routers import proactive
from services import open_loop_service as ols


async def _loop():
    return await ols.create_open_loop("Ask Ian about the trailer")


@pytest.mark.asyncio
async def test_a_resolved_loop_can_be_put_back(clean_db):
    loop = await _loop()
    await proactive.update_open_loop(loop.id, proactive.OpenLoopUpdate(status="resolved"))
    out = await proactive.update_open_loop(loop.id, proactive.OpenLoopUpdate(status="open"))
    assert out.status == "open"
    again = (await ols.get_open_loops(status="open"))
    row = next(l for l in again if l.id == loop.id)
    assert row.resolved_at is None, "an open loop is not also resolved"
    assert loop.id in {l.id for l in await ols.get_active_open_loops()}


@pytest.mark.asyncio
async def test_a_snoozed_loop_can_be_put_back(clean_db):
    loop = await _loop()
    await proactive.update_open_loop(
        loop.id, proactive.OpenLoopUpdate(status="snoozed", snooze_until="2030-01-01T00:00:00Z"))
    out = await proactive.update_open_loop(loop.id, proactive.OpenLoopUpdate(status="open"))
    assert out.status == "open"
    row = next(l for l in await ols.get_open_loops(status="open") if l.id == loop.id)
    assert row.snooze_until is None, "an open loop is not still waiting on a snooze"


@pytest.mark.asyncio
async def test_reopening_what_is_not_there_is_a_404_and_nonsense_is_still_refused(clean_db):
    with pytest.raises(HTTPException) as gone:
        await proactive.update_open_loop("no-such-loop", proactive.OpenLoopUpdate(status="open"))
    assert gone.value.status_code == 404
    loop = await _loop()
    with pytest.raises(HTTPException) as bad:
        await proactive.update_open_loop(loop.id, proactive.OpenLoopUpdate(status="expired"))
    assert bad.value.status_code == 400
