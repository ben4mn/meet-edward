"""The outgoing-send ledger must record sends made from worker threads."""

import asyncio

import pytest
from sqlalchemy import select

from services import imessage_service as imsg


@pytest.fixture(autouse=True)
def _reset_main_loop():
    imsg._MAIN_LOOP = None
    yield
    imsg._MAIN_LOOP = None


@pytest.mark.integration
async def test_ledger_records_send_from_worker_thread(clean_db):
    from services.database import ImessageOutgoingSendModel, async_session

    imsg.note_main_loop(asyncio.get_running_loop())

    await asyncio.to_thread(imsg._record_outgoing_send, "Ellis", "hello from a thread")
    # the insert is scheduled onto the main loop — give it a beat
    for _ in range(50):
        await asyncio.sleep(0.02)
        async with async_session() as session:
            rows = (await session.execute(
                select(ImessageOutgoingSendModel)
            )).scalars().all()
        if rows:
            break

    assert len(rows) == 1
    assert rows[0].chat_identifier == "Ellis"


@pytest.mark.integration
async def test_ledger_still_records_on_loop_callers(clean_db):
    from services.database import ImessageOutgoingSendModel, async_session

    imsg._record_outgoing_send("Ellis", "hello from the loop")
    for _ in range(50):
        await asyncio.sleep(0.02)
        async with async_session() as session:
            rows = (await session.execute(
                select(ImessageOutgoingSendModel)
            )).scalars().all()
        if rows:
            break

    assert len(rows) == 1
