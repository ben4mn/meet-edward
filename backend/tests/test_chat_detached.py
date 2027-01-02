"""Turns that outlive the app."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    from services import chat_detached, event_ledger, turn_ledger

    monkeypatch.setattr(turn_ledger, "_schedule", lambda coro: coro.close())
    monkeypatch.setattr(event_ledger, "record_event", lambda **kw: None)
    chat_detached.reset_for_tests()
    yield
    chat_detached.reset_for_tests()


@pytest.fixture
def pushes(monkeypatch):
    from services import push_service

    sent = []

    async def fake_push(**kw):
        sent.append(kw)
        return {"sent": 1}

    monkeypatch.setattr(push_service, "can_deliver", lambda: True)
    monkeypatch.setattr(push_service, "send_push_notification", fake_push)
    return sent


def _events(*items):
    """A stand-in turn: yields ``items``; a float sleeps that long."""
    seen = {"cancelled": False, "finished": False}

    async def stream():
        try:
            for item in items:
                if isinstance(item, float):
                    await asyncio.sleep(item)
                else:
                    yield dict(item)
            seen["finished"] = True
        except asyncio.CancelledError:
            seen["cancelled"] = True
            raise

    return stream, seen


def _content(text):
    return {"type": "content", "content": text, "conversation_id": "c"}


DONE = {"type": "done", "conversation_id": "c"}


# ------------------------------------------------------------ the runner ----

async def test_a_turn_outlives_the_follower_that_leaves(pushes):
    from services import chat_detached

    progress = {"type": "progress", "step": "memory_search", "status": "started", "conversation_id": "c"}
    stream, seen = _events(progress, 0.2, _content("Found it: 7:40 pm.\nMore below."), DONE)
    run = chat_detached.start_run("c1", stream)
    follower = run.follow(after=0, heartbeat_s=5)
    first = await follower.__anext__()
    assert first["type"] == "progress" and first["seq"] == 1
    await follower.aclose()  # Ellis left the app
    await asyncio.wait_for(run.task, timeout=2)
    assert seen == {"cancelled": False, "finished": True}
    assert run.outcome == "done"
    assert len(pushes) == 1, "nobody saw the end: one push"
    push = pushes[0]
    assert push["url"] == "/chat?c=c1"
    assert push["source"] == chat_detached.PUSH_SOURCE
    assert push["conversation_id"] == "c1"
    assert push["body"] == "Found it: 7:40 pm."
    assert push["respect_quiet_hours"] is False, "Ellis asked for it: delivered in quiet hours too"


async def test_a_follower_attached_at_the_end_gets_done_and_no_push(pushes):
    from services import chat_detached

    stream, _ = _events(_content("hi"), 0.05, DONE)
    run = chat_detached.start_run("c2", stream)
    got = [e async for e in run.follow(after=0, heartbeat_s=5)]
    assert [e["type"] for e in got] == ["content", "done"]
    await asyncio.wait_for(run.task, timeout=2)
    assert pushes == []


async def test_stop_cancels_at_once_and_never_pushes(pushes):
    from services import chat_detached

    stream, seen = _events(_content("hi"), 5.0, DONE)
    run = chat_detached.start_run("c3", stream)
    await asyncio.sleep(0.05)
    assert await chat_detached.stop("c3") is True
    assert run.task.done()
    assert seen["cancelled"] is True
    assert run.outcome == "stopped"
    assert pushes == []
    assert await chat_detached.stop("c3") is False, "nothing left to stop"


async def test_stop_leaves_an_answer_still_waiting_its_turn(pushes):
    """Ellis taps a card while Edward talks, then stops what he is saying: the tap is not what he
    stopped."""
    from services import chat_detached

    talking, stopped = _events(_content("hi"), 5.0, DONE)
    typed, _ = _events(5.0, DONE)
    answer, seen = _events(0.05, _content("Booked."), DONE)
    chat_detached.start_run("c3", talking)
    again = chat_detached.start_run("c3", typed)
    run = chat_detached.start_run("c3", answer, origin="detached")
    await asyncio.sleep(0.01)
    assert await chat_detached.stop("c3") is True
    assert stopped["cancelled"] and again.outcome == "stopped", "what he typed there still stops with it"
    await asyncio.wait_for(run.task, timeout=2)
    assert seen["finished"] and run.outcome == "done" and len(pushes) == 1


@pytest.mark.parametrize("said_something", [False, True])
async def test_stop_ends_an_answers_turn_that_has_the_thread(pushes, said_something):
    from services import chat_detached

    stream, seen = _events(*([_content("hi")] if said_something else []), 5.0, DONE)
    run = chat_detached.start_run("c3", stream, origin="detached")
    await asyncio.sleep(0.01)
    assert await chat_detached.stop("c3") is True and seen["cancelled"] and run.outcome == "stopped"


async def test_a_returning_client_replays_what_it_missed_then_follows_live(pushes):
    from services import chat_detached

    stream, _ = _events(_content("a"), _content("b"), 0.1, _content("c"), DONE)
    run = chat_detached.start_run("c4", stream)
    await asyncio.sleep(0.02)
    got = [e async for e in chat_detached.current("c4").follow(after=1, heartbeat_s=5)]
    assert [e.get("content") for e in got if e["type"] == "content"] == ["b", "c"]
    assert [e["seq"] for e in got] == [2, 3, 4]
    await asyncio.wait_for(run.task, timeout=2)


async def test_a_quiet_stretch_gives_the_follower_a_heartbeat():
    from services import chat_detached

    stream, _ = _events(0.15, DONE)
    run = chat_detached.start_run("c5", stream)
    got = [e async for e in run.follow(after=0, heartbeat_s=0.05)]
    assert got[0] is None, "None is a heartbeat"
    assert got[-1]["type"] == "done"


async def test_processing_is_true_while_the_turn_runs_and_false_after():
    from services import chat_detached
    from services.heartbeat.heartbeat_service import _active_chats

    stream, _ = _events(0.1, DONE)
    run = chat_detached.start_run("c6", stream)
    assert "c6" in _active_chats and chat_detached.is_running("c6")
    await asyncio.wait_for(run.task, timeout=2)
    await asyncio.sleep(0)
    assert "c6" not in _active_chats and not chat_detached.is_running("c6")


async def test_a_message_sent_twice_runs_once():
    from services import chat_detached

    stream, _ = _events(0.1, DONE)
    run = chat_detached.start_run("c7", stream, client_message_id="m-1")
    assert chat_detached.find_by_client_id("m-1") is run
    assert chat_detached.find_by_client_id("m-2") is None
    await asyncio.wait_for(run.task, timeout=2)
    assert chat_detached.find_by_client_id("m-1") is run, "still known a while after it finished"


def test_push_text_is_the_first_line_and_never_a_secret():
    from services.chat_detached import PUSH_TITLE, push_text_for

    assert push_text_for("**Booked.** Table for two at 7:40 pm.\n\nDetails…") == (
        PUSH_TITLE, "Booked. Table for two at 7:40 pm.")
    assert push_text_for("")[1] == "Done. The answer is in our chat."
    title, body = push_text_for("Your key is sk-ant-api03-" + "A1b2C3d4E5f6G7h8" * 4)
    assert "sk-ant" not in body and "A1b2C3d4" not in body
    assert len(push_text_for("word " * 200)[1]) <= 200


async def test_the_answer_is_what_came_after_the_last_tool(pushes):
    from services import chat_detached

    stream, _ = _events(_content("Let me look."), {"type": "tool_start", "tool_name": "web_search"},
                        {"type": "tool_end", "tool_name": "web_search"}, _content("It opens at 9."), DONE)
    run = chat_detached.start_run("c8", stream)
    await asyncio.wait_for(run.task, timeout=2)
    assert pushes[0]["body"] == "It opens at 9."


# ------------------------------------------------------------ the router ----

class _Stubs:
    def __init__(self, monkeypatch, step=0.3):
        from routers import chat as chat_router
        from services import push_engagement
        from services.graph import streaming

        self.cancelled, self.finished, self.explained, self.created = [], [], [], []

        async def impl(*, message, conversation_id, **kw):
            yield {"type": "progress", "step": "memory_search", "status": "started",
                   "conversation_id": conversation_id}
            try:
                await asyncio.sleep(step)  # A tool or an LLM call in flight when Ellis leaves
            except asyncio.CancelledError:
                self.cancelled.append(message)
                raise
            yield {"type": "content", "content": f"re: {message}", "conversation_id": conversation_id}
            self.finished.append(message)
            yield {"type": "done", "conversation_id": conversation_id}

        async def explainer(**kw):
            self.explained.append(kw)
            return "explained"

        async def settings():
            return SimpleNamespace(system_prompt="p", model="gpt-6-astra", temperature=0.4, provider="openai",
                                   debug_streaming=False)

        async def graph():
            return object()

        async def exists(cid):
            return False

        async def create(cid, title, **kw):
            self.created.append((cid, title))

        async def nothing(*a, **kw):
            return None

        monkeypatch.setattr(streaming, "_stream_with_memory_events_impl", impl)
        monkeypatch.setattr(chat_router, "_format_chat_error_explanation", explainer)
        monkeypatch.setattr(chat_router, "get_settings", settings)
        monkeypatch.setattr(chat_router, "get_graph", graph)
        monkeypatch.setattr(chat_router, "conversation_exists", exists)
        monkeypatch.setattr(chat_router, "create_conversation", create)
        monkeypatch.setattr(chat_router, "increment_message_count", nothing)
        monkeypatch.setattr(chat_router, "owner_said", nothing)
        monkeypatch.setattr(push_engagement, "mark_recent_pushes_acted", nothing)


def _app():
    from fastapi import FastAPI

    from routers import chat as chat_router

    app = FastAPI()
    app.include_router(chat_router.router, prefix="/api")
    return app


async def _call(app, method, path, body=None, *, query=b"", disconnect_after=None, headers=None):
    """One ASGI request."""
    raw = json.dumps(body).encode() if body is not None else b""
    incoming = [{"type": "http.request", "body": raw, "more_body": False}]
    gone = asyncio.Event()
    out = {"status": None, "body": b""}

    async def receive():
        if incoming:
            return incoming.pop(0)
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
        elif message["type"] == "http.response.body":
            out["body"] += message.get("body", b"")
            if not message.get("more_body"):
                gone.set()

    hdrs = [(b"content-type", b"application/json")] + list(headers or [])
    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(), "root_path": "",
             "query_string": query, "headers": hdrs, "scheme": "http", "server": ("test", 80),
             "client": ("owner", 1), "http_version": "1.1", "asgi": {"version": "3.0"}}
    request = asyncio.create_task(app(scope, receive, send))
    if disconnect_after is not None:
        await asyncio.sleep(disconnect_after)
        gone.set()
    await asyncio.wait_for(request, timeout=5)
    return out["status"], out["body"].decode()


def _sse(text):
    return [json.loads(line[6:]) for line in text.split("\n") if line.startswith("data: ")]


async def test_a_detachable_stream_owner_leaves_finishes_and_pushes(monkeypatch, pushes):
    from services import chat_detached
    from services.mind_service import thread_lock

    stubs = _Stubs(monkeypatch)
    cid = "chat-detach-1"
    await _call(_app(), "POST", "/api/chat", {"message": "first", "conversation_id": cid, "detachable": True},
                disconnect_after=0.1)
    run = chat_detached.current(cid)
    assert run is not None and not run.task.done(), "the turn is still working after Ellis left"
    await asyncio.wait_for(run.task, timeout=2)
    assert stubs.cancelled == [] and stubs.finished == ["first"]
    assert not thread_lock(cid).locked(), "the thread is free once the turn ends"
    assert stubs.explained == []
    assert [p["url"] for p in pushes] == [f"/chat?c={cid}"]


async def test_a_stream_that_is_not_detachable_still_stops_when_owner_leaves(monkeypatch, pushes):
    from services import chat_detached

    stubs = _Stubs(monkeypatch)
    await _call(_app(), "POST", "/api/chat", {"message": "first", "conversation_id": "chat-pwa"},
                disconnect_after=0.1)
    await asyncio.sleep(0)
    assert stubs.cancelled == ["first"]
    assert chat_detached.current("chat-pwa") is None
    assert pushes == []


async def test_the_detachable_header_works_too(monkeypatch, pushes):
    from services import chat_detached

    _Stubs(monkeypatch, step=0.05)
    status, text = await _call(_app(), "POST", "/api/chat", {"message": "hi", "conversation_id": "chat-h"},
                               headers=[(b"x-edward-detachable", b"1")])
    assert status == 200
    events = _sse(text)
    assert events[-1]["type"] == "done" and all("seq" in e for e in events)
    assert chat_detached.current("chat-h") is not None
    assert pushes == [], "Ellis read it to the end"


async def test_an_attached_stream_reads_like_before(monkeypatch, pushes):
    _Stubs(monkeypatch, step=0.05)
    _status, text = await _call(_app(), "POST", "/api/chat",
                                {"message": "hi", "conversation_id": "chat-a", "detachable": True})
    events = _sse(text)
    assert [e["type"] for e in events] == ["progress", "content", "done"]
    assert events[1]["content"] == "re: hi" and events[1]["conversation_id"] == "chat-a"


async def test_stop_route_cancels_a_running_turn(monkeypatch, pushes):
    from services import chat_detached

    stubs = _Stubs(monkeypatch, step=5.0)
    cid = "chat-stop"
    app = _app()
    await _call(app, "POST", "/api/chat", {"message": "first", "conversation_id": cid, "detachable": True},
                disconnect_after=0.05)
    status, text = await _call(app, "POST", f"/api/chat/{cid}/stop")
    assert status == 200 and json.loads(text) == {"stopped": True}
    assert stubs.cancelled == ["first"]
    assert stubs.explained == [], "Stop is not a crash to explain"
    assert chat_detached.current(cid).outcome == "stopped"
    assert pushes == []
    status, text = await _call(app, "POST", f"/api/chat/{cid}/stop")
    assert json.loads(text) == {"stopped": False}


async def test_detached_route_answers_202_and_the_turn_runs_on_its_own(monkeypatch, pushes):
    from services import chat_detached

    stubs = _Stubs(monkeypatch, step=0.1)
    app = _app()
    status, text = await _call(app, "POST", "/api/chat/detached",
                               {"message": "check the flight", "client_message_id": "n-1"})
    assert status == 202
    body = json.loads(text)
    cid = body["conversation_id"]
    assert body["status"] == "running" and body["client_message_id"] == "n-1"
    assert body["stream"] == f"/api/chat/{cid}/stream"
    assert stubs.created == [(cid, "check the flight")]
    _s, text = await _call(app, "GET", f"/api/chat/{cid}/processing")
    assert json.loads(text)["processing"] is True and json.loads(text)["detached"] is True
    await asyncio.wait_for(chat_detached.current(cid).task, timeout=2)
    _s, text = await _call(app, "GET", f"/api/chat/{cid}/processing")
    assert json.loads(text)["processing"] is False
    assert stubs.finished == ["check the flight"]
    assert [p["url"] for p in pushes] == [f"/chat?c={cid}"]


async def test_detached_route_runs_a_retried_message_once(monkeypatch, pushes):
    stubs = _Stubs(monkeypatch, step=0.2)
    app = _app()
    _s, first = await _call(app, "POST", "/api/chat/detached",
                            {"message": "hi", "conversation_id": "chat-r", "client_message_id": "n-2"})
    status, second = await _call(app, "POST", "/api/chat/detached",
                                 {"message": "hi", "conversation_id": "chat-r", "client_message_id": "n-2"})
    assert status == 202 and json.loads(second)["status"] == "already_running"
    assert stubs.created == [("chat-r", "hi")], "the retry starts nothing"


async def test_detached_route_needs_a_message(monkeypatch):
    _Stubs(monkeypatch)
    status, _ = await _call(_app(), "POST", "/api/chat/detached", {"message": ""})
    assert status == 400


async def test_a_returning_client_reattaches_to_the_live_turn(monkeypatch, pushes):
    _Stubs(monkeypatch, step=0.2)
    app = _app()
    cid = "chat-back"
    await _call(app, "POST", "/api/chat", {"message": "first", "conversation_id": cid, "detachable": True},
                disconnect_after=0.05)
    status, text = await _call(app, "GET", f"/api/chat/{cid}/stream", query=b"after=1")
    assert status == 200
    events = _sse(text)
    assert [e["type"] for e in events] == ["content", "done"]
    assert events[0]["seq"] == 2
    assert pushes == [], "Ellis came back in time to read the end"


async def test_a_resume_with_nothing_running_is_404(monkeypatch):
    _Stubs(monkeypatch)
    status, _ = await _call(_app(), "GET", "/api/chat/nothing-here/stream")
    assert status == 404


async def test_stop_reaches_a_new_chat_by_its_message_id(monkeypatch, pushes):
    """Ellis presses Stop before the first event has named a new chat: the phone knows only its
    message's id (``X-Edward-Client-Message-Id``)."""
    from services import chat_detached

    stubs = _Stubs(monkeypatch, step=5.0)
    app = _app()
    await _call(app, "POST", "/api/chat", {"message": "first", "detachable": True},
                headers=[(b"x-edward-client-message-id", b"line-7")], disconnect_after=0.05)
    run = chat_detached.find_by_client_id("line-7")
    assert run is not None and run.running
    _s, text = await _call(app, "POST", "/api/chat/line-7/stop")
    assert json.loads(text) == {"stopped": True}
    assert stubs.cancelled == ["first"] and pushes == []


async def test_a_resent_streamed_message_follows_the_turn_already_running(monkeypatch, pushes):
    """The composer's queue sends again after a drop: the server follows the turn that is already
    running instead of starting a second one."""
    stubs = _Stubs(monkeypatch, step=0.2)
    app = _app()
    cid = "chat-dup"
    body = {"message": "first", "conversation_id": cid, "detachable": True, "client_message_id": "q-1"}
    await _call(app, "POST", "/api/chat", body, disconnect_after=0.05)
    _s, text = await _call(app, "POST", "/api/chat", body)
    assert _sse(text)[-1]["type"] == "done"
    assert stubs.created == [(cid, "first")], "one conversation row, one turn"
    assert stubs.finished == ["first"]


# ------------------------------------------------- ----

async def test_two_sends_of_one_message_at_once_run_one_turn(monkeypatch, pushes):
    """A retry that lands while the first request is still opening its turn (the conversation row, the
    settings) must follow that turn, not start a second: the dedupe used to look only before the awaits."""
    from routers import chat as chat_router

    stubs = _Stubs(monkeypatch, step=0.1)

    async def slow_create(cid, title, **kw):
        await asyncio.sleep(0.1)
        stubs.created.append((cid, title))

    monkeypatch.setattr(chat_router, "create_conversation", slow_create)
    app = _app()
    body = {"message": "once", "detachable": True, "client_message_id": "dup-1"}
    (_s1, first), (_s2, second) = await asyncio.gather(
        _call(app, "POST", "/api/chat", body), _call(app, "POST", "/api/chat", body))
    assert stubs.finished == ["once"], "one turn"
    assert len(stubs.created) == 1, "one conversation row"
    assert _sse(first)[-1]["type"] == "done" and _sse(second)[-1]["type"] == "done"
    assert {e["conversation_id"] for e in _sse(first) + _sse(second)} == {stubs.created[0][0]}


async def test_two_detached_posts_of_one_message_at_once_run_one_turn(monkeypatch, pushes):
    from routers import chat as chat_router

    stubs = _Stubs(monkeypatch, step=0.1)

    async def slow_create(cid, title, **kw):
        await asyncio.sleep(0.1)
        stubs.created.append((cid, title))

    monkeypatch.setattr(chat_router, "create_conversation", slow_create)
    app = _app()
    body = {"message": "once", "client_message_id": "dup-2"}
    results = await asyncio.gather(_call(app, "POST", "/api/chat/detached", body),
                                   _call(app, "POST", "/api/chat/detached", body))
    statuses = sorted(json.loads(text)["status"] for _s, text in results)
    assert statuses == ["already_running", "running"]
    assert len(stubs.created) == 1


async def test_a_follower_keeps_up_with_a_long_turn_cheaply():
    """Each event woke every follower to rescan the whole log (quadratic in a turn's events: thousands
    of token deltas)."""
    import time as _time

    from services import chat_detached

    run = chat_detached.TurnRun("c-long")
    got = []

    async def follow():
        async for e in run.follow(after=0, heartbeat_s=5):
            if e is not None:
                got.append(e["seq"])

    follower = asyncio.create_task(follow())
    await asyncio.sleep(0)
    # This process's CPU time, not the wall: under a loaded box (a full suite beside other work) the wall
    # flaked past the bound while the work was linear (~0.08 s CPU).
    started = _time.process_time()
    for i in range(8000):
        run.publish({"type": "content", "content": "x"})
        await asyncio.sleep(0)
    run._finish("done")
    await asyncio.wait_for(follower, timeout=30)
    assert got == list(range(1, 8001))
    assert _time.process_time() - started < 1.5


def test_a_runs_log_is_bounded_by_size_not_only_count():
    from services import chat_detached

    run = chat_detached.TurnRun("c-big")
    for _ in range(400):
        run.publish({"type": "tool_end", "tool_name": "bash", "result": "y" * 50_000})
    assert run.kept_chars <= chat_detached.MAX_EVENT_CHARS
    assert run.events[-1]["seq"] == 400
    assert run.first_seq > 1


async def test_a_resume_from_before_what_is_kept_is_gone(monkeypatch):
    """The client's cursor is older than the log's oldest event: replaying the rest would draw a turn
    with its start missing. 410 says reload."""
    from services import chat_detached

    _Stubs(monkeypatch)
    run = chat_detached.TurnRun("chat-trim")
    chat_detached._runs["chat-trim"] = [run]
    for _ in range(400):
        run.publish({"type": "tool_end", "tool_name": "bash", "result": "y" * 50_000})
    status, _ = await _call(_app(), "GET", "/api/chat/chat-trim/stream", query=b"after=1")
    assert status == 410
    run._finish("done")


async def test_the_push_never_carries_a_tool_call_written_as_text(pushes):
    from services import chat_detached

    text = '<function_calls><invoke name="bash"><parameter name="command">ls</parameter></invoke></function_calls>'
    stream, _ = _events(_content(text), DONE)
    run = chat_detached.start_run("c-markup", stream)
    await asyncio.wait_for(run.task, timeout=2)
    assert "invoke" not in pushes[0]["body"] and "function_calls" not in pushes[0]["body"]
    assert pushes[0]["body"] == chat_detached.PUSH_EMPTY_BODY


async def test_a_failed_turn_does_not_push_done(pushes):
    from services import chat_detached

    async def broken():
        yield _content("Let me look")
        raise RuntimeError("boom")

    run = chat_detached.start_run("c-fail", broken)
    await asyncio.wait_for(run.task, timeout=2)
    assert run.outcome == "failed"
    assert len(pushes) == 1
    assert pushes[0]["title"] != chat_detached.PUSH_TITLE
    assert pushes[0]["body"] == chat_detached.PUSH_FAILED_BODY
    assert pushes[0]["url"] == "/chat?c=c-fail"


async def test_another_stream_ending_in_the_thread_keeps_the_detached_turns_mark():
    """The active-chat mark was a set: an attached stream (or voice) ending in the same thread cleared
    the mark of a detached turn still running."""
    from services import chat_detached
    from services.heartbeat import heartbeat_service as hb

    stream, _ = _events(0.2, DONE)
    run = chat_detached.start_run("c-two", stream)
    hb.register_active_chat("c-two")      # The PWA's stream in the same thread
    hb.unregister_active_chat("c-two")    # ... ends
    assert "c-two" in hb._active_chats, "the detached turn is still running"
    await asyncio.wait_for(run.task, timeout=2)
    await asyncio.sleep(0)
    assert "c-two" not in hb._active_chats
