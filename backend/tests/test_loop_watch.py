"""When the whole backend stands still, the log and the ledger say for how long and where."""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta

import pytest

from services import loop_watch

pytestmark = pytest.mark.unit


def hold_everything(seconds: float) -> None:
    time.sleep(seconds)


@pytest.fixture
async def watch():
    heard = []
    w = loop_watch.LoopWatch(asyncio.get_running_loop(), on_stall=heard.append, stuck_s=0.2, ask_every_s=0.02).start()
    w.heard = heard
    yield w
    w.stop()


async def test_a_held_loop_is_noted_once_with_how_long_and_where(watch):
    await asyncio.sleep(0.1)
    hold_everything(0.7)
    await asyncio.sleep(0.2)

    [stall] = watch.stalls
    assert 0.6 <= stall.seconds < 1.5 and stall.cpu_s < 0.5
    assert "hold_everything" in stall.where and "test_loop_watch.py" in stall.where
    assert watch.heard == [stall], "told on the loop, so it can be written down"
    assert "stood still 1 s at tests/test_loop_watch.py" in stall.line()


async def test_a_loop_that_keeps_answering_is_never_noted(watch):
    for _ in range(20):
        time.sleep(0.02)
        await asyncio.sleep(0.01)
    assert not watch.stalls and not watch.heard


async def test_the_place_names_the_call_and_our_code_above_it():
    import json
    import sys

    got = []

    class Peek:
        def __init__(self):
            got.append(loop_watch.where(sys._getframe()))

    json.dumps({"a": 1}, default=lambda o: Peek())
    json.loads('{"a": 1}', object_hook=lambda o: Peek())
    inner, ours = got[0].split(" < ")[0], got[0].split(" < ")[1:]
    assert inner.startswith("tests/test_loop_watch.py:") and inner.endswith(" __init__")
    assert ours and all(o.startswith("tests/test_loop_watch.py:") for o in ours), "the library in between is left out"


async def test_the_backend_keeps_a_row_and_can_say_what_happened_lately(monkeypatch):
    from services import event_ledger

    rows = []
    monkeypatch.setattr(event_ledger, "record_event", lambda **kw: rows.append(kw))
    monkeypatch.setattr(loop_watch, "STUCK_S", 0.2)
    monkeypatch.setattr(loop_watch.LoopWatch.__init__, "__kwdefaults__",
                        {"on_stall": None, "stuck_s": 0.2, "ask_every_s": 0.02})
    assert loop_watch.lately() == []
    loop_watch.start()
    try:
        await asyncio.sleep(0.05)
        hold_everything(0.4)
        await asyncio.sleep(0.2)
        [stall] = loop_watch.lately()
        assert loop_watch.lately(now=stall.at + timedelta(hours=25)) == []
    finally:
        loop_watch.stop()
    [row] = rows
    assert (row["kind"], row["source"], row["outcome"]) == ("stall", "backend", "stood_still")
    assert "hold_everything" in row["reason"] and row["detail"]["seconds"] >= 0.4
