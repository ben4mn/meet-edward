"""Live voice keeps what is said: words whose turn is cut stay in the thread, and while Edward has a log
open every line goes to its file with no model call."""

import asyncio
import re
import time
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from services import listening_log
from services.graph import streaming
from services.toolset.memory import memory
from services.toolset.result import ToolFailure
from tests.fixtures.tool_loop import FakeGraph, FakeTool, ai, call, patch_loop_io
from tests.test_voice_ws_router import FakeScribe, _drain_until, _is, harness  # noqa: F401

REAL_STREAM = streaming.stream_with_memory_events
CID = "existing-conv"


@pytest.fixture(autouse=True)
def _own_home(monkeypatch, tmp_path):
    monkeypatch.setenv("EDWARD_HOME", str(tmp_path / "home"))


@pytest.fixture
def voice(harness, monkeypatch):
    """The voice socket over the real turn; ``script`` is the model's."""
    from routers import voice_ws

    def make(script, tools=()):
        h = patch_loop_io(monkeypatch, tools=list(tools), script=script)
        graph = FakeGraph()

        async def get_graph():
            return graph

        monkeypatch.setattr(voice_ws, "stream_with_memory_events", REAL_STREAM)
        monkeypatch.setattr(voice_ws, "get_graph", get_graph)
        h.graph = graph
        h.heard = lambda: [m.content for m in graph.messages if isinstance(m, HumanMessage)]
        h.client = harness.client
        h.svc = harness.svc
        return h
    return make


def _open(h):
    return h.client.websocket_connect("/api/voice/ws")


def _begin(ws):
    ws.send_json({"type": "start_session", "conversation_id": CID})
    _drain_until(ws, _is("session_started"))


def _say(ws, text):
    ws.send_bytes(b"\x01C:" + text.encode())


def _logged(path):
    return [re.sub(r"^- \[[^\]]*\] ", "", line) for line in Path(path).read_text().splitlines() if line.startswith("- ")]


class _RealLog(FakeTool):
    """The memory tool as the loop binds it, running the real one."""

    def __init__(self):
        super().__init__("memory")

    async def ainvoke(self, args):
        self.calls.append(dict(args))
        return await memory.ainvoke(args)


# ------------------------------------------------------- a turn that is cut --

def test_going_on_talking_loses_nothing(voice):
    items = [f"item {i}" for i in range(6)]
    h = voice([("sleep", 0.4, AIMessage(content="Got it."))] * len(items))
    with _open(h) as ws:
        _begin(ws)
        for item in items:
            _say(ws, item)
            time.sleep(0.1)
        _drain_until(ws, _is("response_done"))
        ws.send_json({"type": "end_session"})
    assert h.heard() == items
    asked = str(h.calls[-1]["messages"])
    assert all(item in asked for item in items), "the turn that ran saw all of it"


def test_talking_over_his_answer_keeps_both(voice, monkeypatch):
    real = streaming.tool_loop.run_tool_loop

    async def lingers(ctx):
        async for event in real(ctx):
            yield event
            if event.get("type") == "content":
                await asyncio.sleep(5)

    h = voice([AIMessage(content="First sentence. ")])
    monkeypatch.setattr(streaming.tool_loop, "run_tool_loop", lingers)
    with _open(h) as ws:
        _begin(ws)
        _say(ws, "tell me a story")
        _drain_until(ws, lambda k, p: k == "bytes")
        ws.send_bytes(b"\x01P:hold on a second")
        _drain_until(ws, lambda k, p: k == "json" and p.get("reason") == "barge_in")
        ws.send_json({"type": "end_session"})
    assert h.heard() == ["tell me a story"]
    assert h.graph.messages[-1].content == "First sentence. [cut off here]"


def test_a_tool_that_finished_is_remembered_after_a_cut(voice):
    h = voice([ai("", call("bash", command="x")), ("sleep", 5, AIMessage(content="late"))], tools=[FakeTool("bash", "it ran")])
    with _open(h) as ws:
        _begin(ws)
        _say(ws, "do the thing")
        _drain_until(ws, lambda k, p: k == "json" and p.get("status") == "completed")
        time.sleep(0.2)
        ws.send_json({"type": "end_session"})
    assert "it ran" in str([m.content for m in h.graph.messages])
    assert h.heard() == ["do the thing"]


async def test_words_cut_while_the_thread_is_busy_are_kept(monkeypatch):
    from services.mind_service import thread_lock

    graph = FakeGraph()

    async def run():
        async for _ in REAL_STREAM("said meanwhile", "busy-thread", "p", "claude-sonnet-5-6", 0.4, graph,
                                   turn_source="voice", keep_if_cut=True):
            pass

    async with thread_lock("busy-thread"):
        turn = asyncio.create_task(run())
        await asyncio.sleep(0.05)
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        assert graph.messages == []
    await asyncio.sleep(0.1)
    assert [m.content for m in graph.messages] == ["said meanwhile"]


# ------------------------------------------------------------ just listening --

def _dictation(voice, count, gap, drop_at=None):
    """Ask, read ``count`` items ``gap`` apart, ask him to stop; the line may drop once."""
    tool = _RealLog()
    h = voice([ai("", call("memory", action="log", title="Inventory")), AIMessage(content="Go ahead."),
               ai("", call("memory", action="log", outcome="done")), AIMessage(content="Got them all.")], tools=[tool])
    items = [f"maker {i} model {i} premium {150 + i % 30} grams" for i in range(count)]
    ws = _open(h)
    sock = ws.__enter__()
    _begin(sock)
    _say(sock, "just listen and write down what I say until I tell you")
    _drain_until(sock, _is("response_done"))
    path = listening_log.active(CID)["path"]
    for i, item in enumerate(items):
        if i == drop_at:
            sock.send_bytes(b"\x01P:" + item.encode())  # Cut off before Scribe commits it
            time.sleep(0.2)
            sock.close()
            ws.__exit__(None, None, None)
            h.svc.scribe = FakeScribe()
            ws = _open(h)
            sock = ws.__enter__()
            _begin(sock)
            continue
        _say(sock, item)
        _drain_until(sock, lambda k, p: k == "json" and p == {"type": "transcript", "text": item})
        time.sleep(gap)
    asked_before = len(h.calls)
    _say(sock, "Edward, that's all of them")
    _drain_until(sock, _is("response_done"))
    sock.send_json({"type": "end_session"})
    ws.__exit__(None, None, None)
    return h, items, path, asked_before


def test_a_hundred_items_all_kept_and_none_costs_a_call(voice):
    h, items, path, asked_before = _dictation(voice, 100, 0.0, drop_at=50)
    assert _logged(path) == items
    assert asked_before == 2, "the turn that opened the log, and nothing per item"
    assert len(h.calls) == 4
    assert "100 lines" in str(h.calls[-1]["messages"]) and items[99] in str(h.calls[-1]["messages"])
    assert listening_log.active(CID) is None
    assert h.heard() == ["just listen and write down what I say until I tell you", "Edward, that's all of them"]


def test_items_said_before_and_while_he_answers_are_kept(voice):
    h = voice([("sleep", 0.3, ai("", call("memory", action="log", title="List"))),
               ("sleep", 0.3, ai("", call("memory", action="log", title="List", content="first thing"))),
               ("sleep", 0.6, AIMessage(content="Go ahead."))], tools=[_RealLog()])
    with _open(h) as ws:
        _begin(ws)
        _say(ws, "just listen and log")
        time.sleep(0.1)
        _say(ws, "first thing")
        for _ in range(100):
            if listening_log.active(CID):
                break
            time.sleep(0.02)
        _say(ws, "second thing")
        _drain_until(ws, _is("response_done"))
        ws.send_json({"type": "end_session"})
    assert h.heard() == ["just listen and log", "first thing"]
    assert "second thing" in _logged(listening_log.active(CID)["path"])
    assert "Go ahead." in str(h.graph.messages[-1].content), "his turn was not cut by it"


def test_his_name_gets_him_and_the_log_goes_on(voice):
    h = voice([AIMessage(content="Two so far.")])
    listening_log.start(CID, "List", ["one", "two"])
    with _open(h) as ws:
        _begin(ws)
        _say(ws, "Edward, how many is that?")
        _drain_until(ws, _is("response_done"))
        _say(ws, "three")
        _drain_until(ws, _is("transcript"))
        ws.send_json({"type": "end_session"})
    assert _logged(listening_log.active(CID)["path"]) == ["one", "two", "three"]


def test_addressed():
    assert listening_log.addressed("okay edward, that's it") and listening_log.addressed("Edward's done?")
    assert not listening_log.addressed("Edwardian chair") and not listening_log.addressed("a naval destroyer")


async def test_the_tool_opens_and_ends_a_log(monkeypatch):
    from services.graph.tools import set_current_conversation_id

    set_current_conversation_id("c-tool")
    with pytest.raises(ToolFailure):
        await memory.ainvoke({"action": "log", "outcome": "done"})
    out = await memory.ainvoke({"action": "log", "title": "Garage", "content": "drill\n\nsaw"})
    assert "2 in it so far" in out and "Edward" in out
    assert "Garage" in listening_log.turn_line("c-tool") and listening_log.turn_line("other") == ""
    assert "drill" in await memory.ainvoke({"action": "log", "outcome": "done"})
    assert listening_log.turn_line("c-tool") == ""


def test_a_quiet_log_is_over(monkeypatch):
    listening_log.start("c-old", "Old")
    now = time.time()
    monkeypatch.setattr(listening_log.time, "time", lambda: now + listening_log.LAPSE_S + 1)
    assert listening_log.active("c-old") is None and not listening_log.add("c-old", "hello")
