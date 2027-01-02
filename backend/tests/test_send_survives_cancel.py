"""A send that has begun is finished and recorded, even when the turn is cancelled under it."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from services.graph import tools as graph_tools
from tests.test_send_message_policy import OWNER, send, world  # noqa: F401

SAM = "+15551230000"


@pytest.fixture(autouse=True)
def _chat_turn(monkeypatch):
    """Sends are remembered only inside a turn."""
    from services import turn_ledger

    monkeypatch.setattr(turn_ledger, "current_turn", lambda: SimpleNamespace(source="chat", id="t1"))


async def _cancel_mid_send(coro, after_s=0.1):
    task = asyncio.ensure_future(coro)
    await asyncio.sleep(after_s)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_an_imessage_cancelled_mid_send_is_still_recorded(world, monkeypatch):  # noqa: F811
    import services.imessage_service as imsg

    def slow_dm(contact, message):
        time.sleep(0.3)  # osascript, in its worker thread
        return world.to_handle(contact, message)

    monkeypatch.setattr(imsg, "send_imessage", slow_dm)
    await _cancel_mid_send(send(OWNER, to=SAM, message="Landing at 6:40"))
    assert len(world.sent) == 1, "the text went out; the cancel waited for it"
    again = await send(OWNER, to=SAM, message="Landing at 6:40")
    assert again.startswith("Already sent to "), again
    assert len(world.sent) == 1


async def test_a_request_cancelled_on_the_wire_is_finished_and_recorded(world):  # noqa: F811
    sent = []

    async def slow_request():
        await asyncio.sleep(0.3)
        sent.append(SAM)
        return {"status": "queued"}

    before = len(graph_tools._SEND_HISTORY)
    await _cancel_mid_send(graph_tools._send_and_note(SAM, "Gate B12", slow_request()))
    assert sent == [SAM]
    assert len(graph_tools._SEND_HISTORY) == before + 1
