"""Events fire with continuity.

A self-scheduled event used to fire as a stranger in a fresh conversation
("your future self has NO memory of the original context"). Now it fires
in the thread that made it, or in the mind, and the trigger carries its
prior fires and the intention that created it.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "conversation_id,source,expected",
    [
        ("abc", "user", "abc"),
        ("abc", "edward_thought", "abc"),
        ("abc", "scheduled_event", "abc"),
        ("abc", "heartbeat", "edward-mind"),      # never replay into a contact-facing thread
        ("abc", "orchestrator_worker", "edward-mind"),
        ("abc", None, "edward-mind"),             # the thread no longer exists
        (None, None, "edward-mind"),
    ],
)
def test_event_thread_choice(conversation_id, source, expected):
    from services.scheduler_service import event_thread

    assert event_thread(conversation_id, source) == expected


def test_build_event_trigger_carries_previous_fires_and_intention():
    from services.scheduler_service import build_event_trigger

    event = SimpleNamespace(
        id="ev-1", description="Check ACME at the close and tell Ellis if it moved more than 3%",
        scheduled_at=datetime(2026, 9, 18, 21, 30), fire_count=2, last_fired_at=datetime(2026, 9, 17, 21, 30),
        last_result="ACME closed at $142, down 4%; pushed Ellis.", recurrence_pattern="30 16 * * 1-5",
        created_at=datetime(2026, 9, 16, 15, 0),
    )
    text = build_event_trigger(event, conversation_id="edward-mind", now=datetime(2026, 9, 18, 21, 31),
                               intention="Watching ACME because Ellis's bonus depends on it",
                               intention_until=datetime(2026, 10, 18))
    assert text.startswith("[SCHEDULED EVENT]")
    assert "fired 2 time(s)" in text and "ACME closed at $142" in text
    assert "Watching ACME because Ellis's bonus depends on it" in text and "until 2026-10-18" in text
    assert "recurring (30 16 * * 1-5)" in text
    assert "use url='/chat?c=edward-mind'" in text

    first = build_event_trigger(SimpleNamespace(id="ev-2", description="x", scheduled_at=None, fire_count=0,
                                                last_fired_at=None, last_result=None, recurrence_pattern=None,
                                                created_at=None), conversation_id="c", now=datetime(2026, 9, 18))
    assert "first time it fires" in first


def test_a_friends_event_says_who_asked_and_where_to_answer():
    from services.scheduler_service import build_event_trigger

    meta = {"kind": "task", "ping": {"ping_id": 35, "chat_identifier": "+12015550100", "chat_guid": None,
                                     "is_group": False, "conversation_id": "ping-35", "third_party": True}}
    event = SimpleNamespace(id="ev-3", description="Remind Rowan: form tonight", scheduled_at=None,
                            fire_count=0, last_fired_at=None, last_result=None, recurrence_pattern=None,
                            created_at=None, event_metadata=json.dumps(meta))
    text = build_event_trigger(event, conversation_id="edward-mind", now=datetime(2026, 10, 26, 18, 0))
    assert "not Ellis" in text and 'send_message(chat_id="+12015550100"' in text

    mine = SimpleNamespace(**{**vars(event), "event_metadata": json.dumps({"kind": "task"})})
    assert "send_message(chat_id=" not in build_event_trigger(mine, conversation_id="c", now=datetime(2026, 10, 26))


def test_owners_event_from_a_ping_says_where_he_asked():
    from services.scheduler_service import build_event_trigger

    meta = {"kind": "task", "ping": {"ping_id": 129, "chat_identifier": "chat242890", "chat_guid": None,
                                     "is_group": True, "conversation_id": "ping-129", "third_party": False}}
    event = SimpleNamespace(id="ev-4", description="Check if Mom's package arrived", scheduled_at=None,
                            fire_count=0, last_fired_at=None, last_result=None, recurrence_pattern=None,
                            created_at=None, event_metadata=json.dumps(meta))
    text = build_event_trigger(event, conversation_id="edward-mind", now=datetime(2026, 12, 21, 18, 0))
    assert "Ellis asked for this in a ping" in text and 'send_message(chat_id="chat242890"' in text
    assert "not Ellis" not in text and "tell_owner" in text


@pytest.mark.asyncio
async def test_a_friends_event_turn_runs_in_their_scope():
    from services.pings import hooks
    from services.scheduler_service import friend_scope

    meta = {"ping": {"ping_id": 35, "chat_identifier": "+12015550100", "third_party": True}}
    event = SimpleNamespace(event_metadata=json.dumps(meta))
    with friend_scope(event):
        assert hooks.current_scope()["chat_identifier"] == "+12015550100"
    assert hooks.current_scope() is None
    with friend_scope(SimpleNamespace(event_metadata=None)):
        assert hooks.current_scope() is None


async def test_what_a_friends_event_books_is_theirs_too(clean_db):
    """"tell her again in an hour", booked while her event ran, kept nothing of who asked and fired as
    an idea of his own."""
    from services import scheduled_events_service as ses
    from services.scheduler_service import friend_scope

    ping = {"ping_id": 35, "chat_identifier": "+12015550100", "chat_guid": None, "is_group": False,
            "conversation_id": "ping-35", "third_party": True}
    with friend_scope(SimpleNamespace(event_metadata=json.dumps({"ping": ping}))):
        event = await ses.create_event("Tell her again", datetime.utcnow() + timedelta(hours=1))
    assert json.loads(event.event_metadata)["ping"] == ping


@pytest.mark.parametrize(
    "recurrence,scheduled_at,now,expected",
    [
        (None, datetime(2026, 9, 20, 16, 0), datetime(2026, 9, 18), datetime(2026, 9, 21, 16, 0)),   # one-shot: +1 day
        ("0 9 * * *", datetime(2026, 9, 19, 9, 0), datetime(2026, 9, 18), datetime(2026, 10, 18)),      # recurring: 30 days
    ],
)
def test_intention_valid_until(recurrence, scheduled_at, now, expected):
    from services.scheduled_events_service import intention_valid_until

    assert intention_valid_until(recurrence, scheduled_at, now) == expected


async def _stub_turn(monkeypatch, calls):
    import services.graph as graph_pkg
    import services.settings_service as ss

    class _S:
        model = "gpt-6-astra"
        temperature = 0.4
        system_prompt = "be edward"
        provider = "openai"

    async def fake_chat(**kw):
        calls.append(kw)
        return "Checked ACME; nothing moved."

    async def fake_graph():
        return object()

    async def fake_settings():
        return _S()

    monkeypatch.setattr(graph_pkg, "chat_with_memory", fake_chat)
    monkeypatch.setattr(graph_pkg, "get_graph", fake_graph)
    monkeypatch.setattr(ss, "get_settings", fake_settings)


class _FakeGraph:
    """Checkpoints by thread id, enough for ``deliver_event_result``."""

    def __init__(self, threads=None):
        self.threads = {k: list(v) for k, v in (threads or {}).items()}

    async def aget_state(self, config):
        from types import SimpleNamespace

        msgs = self.threads.get(config["configurable"]["thread_id"])
        return SimpleNamespace(values={"messages": msgs} if msgs else {})

    async def aupdate_state(self, config, values, as_node=None):
        self.threads.setdefault(config["configurable"]["thread_id"], []).extend(values.get("messages") or [])


@pytest.mark.integration
async def test_event_runs_in_its_own_thread_and_its_answer_lands_where_it_was_made(clean_db, monkeypatch):
    from langchain_core.messages import AIMessage, HumanMessage

    import services.graph as graph_pkg
    from services import scheduler_service
    from services.conversation_service import create_conversation, get_conversation
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import _utcnow

    calls = []
    await _stub_turn(monkeypatch, calls)
    graph = _FakeGraph({"chat-abc": [HumanMessage(content="watch ACME for me"), AIMessage(content="Will do.")]})

    async def fake_graph():
        return graph

    monkeypatch.setattr(graph_pkg, "get_graph", fake_graph)
    await create_conversation("chat-abc", title="ACME chat", source="user")
    async with async_session() as s:
        s.add(ScheduledEventModel(id="ev-1", description="Check ACME", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  status="processing", conversation_id="chat-abc", fire_count=1,
                                  last_result="ACME closed at $142."))
        await s.commit()
    async with async_session() as s:
        ev = await s.get(ScheduledEventModel, "ev-1")
    await scheduler_service._execute_event(ev)
    kw = calls[0]
    assert kw["conversation_id"] == "event-ev-1" == scheduler_service.event_turn_thread(ev)
    assert kw["max_history_chars"] == scheduler_service.EVENT_MAX_HISTORY_CHARS
    assert "ACME closed at $142." in kw["message"]
    # Links in a push still open the thread where the answer lands.
    assert "/chat?c=chat-abc" in kw["message"]
    assert kw["turn_source"] == "scheduled_event"
    own = await get_conversation("event-ev-1")
    assert own is not None and own.source == "scheduled_event"
    # Ellis's thread got the answer, as Edward's message, with no turn there.
    delivered = graph.threads["chat-abc"][-1]
    assert isinstance(delivered, AIMessage) and delivered.content == "Checked ACME; nothing moved."
    assert delivered.additional_kwargs["scheduled_event"]["id"] == "ev-1"
    assert len(calls) == 1
    async with async_session() as s:
        row = await s.get(ScheduledEventModel, "ev-1")
    assert row.status == "completed" and row.fire_count == 2
    assert "Checked ACME" in (row.last_result or "")


@pytest.mark.integration
async def test_event_without_a_thread_runs_in_its_own_and_delivers_nowhere_else(clean_db, monkeypatch):
    import services.graph as graph_pkg
    from services import scheduler_service
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import _utcnow

    calls = []
    await _stub_turn(monkeypatch, calls)
    graph = _FakeGraph()

    async def fake_graph():
        return graph

    monkeypatch.setattr(graph_pkg, "get_graph", fake_graph)
    async with async_session() as s:
        s.add(ScheduledEventModel(id="ev-2", description="Remind Ellis about the Britta filter", scheduled_at=_utcnow(),
                                  next_fire_at=_utcnow(), status="processing", conversation_id="gone-thread"))
        await s.commit()
    async with async_session() as s:
        ev = await s.get(ScheduledEventModel, "ev-2")
    await scheduler_service._execute_event(ev)
    assert calls[0]["conversation_id"] == "event-ev-2"
    assert "first time it fires" in calls[0]["message"]
    assert "edward-mind" not in graph.threads


@pytest.mark.integration
async def test_a_failed_event_delivers_nothing_to_owner(clean_db, monkeypatch):
    import services.graph as graph_pkg
    from services import scheduler_service
    from services.conversation_service import create_conversation
    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import _utcnow

    calls = []
    await _stub_turn(monkeypatch, calls)
    graph = _FakeGraph({"chat-abc": [object()]})

    async def fake_graph():
        return graph

    async def boom(**kw):
        calls.append(kw)
        raise RuntimeError("model down")

    monkeypatch.setattr(graph_pkg, "get_graph", fake_graph)
    monkeypatch.setattr(graph_pkg, "chat_with_memory", boom)
    await create_conversation("chat-abc", title="ACME chat", source="user")
    async with async_session() as s:
        s.add(ScheduledEventModel(id="ev-4", description="Check ACME", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  status="processing", conversation_id="chat-abc"))
        await s.commit()
    async with async_session() as s:
        ev = await s.get(ScheduledEventModel, "ev-4")
    await scheduler_service._execute_event(ev)
    assert len(graph.threads["chat-abc"]) == 1
    assert {c["conversation_id"] for c in calls} == {"event-ev-4"}


async def test_the_event_takes_its_own_thread_not_owners():
    from types import SimpleNamespace

    from services import scheduler_service

    slot = await scheduler_service._take_event_thread(SimpleNamespace(id="ev-9", conversation_id="chat-abc"))
    try:
        assert slot.conversation_id == "event-ev-9"
    finally:
        slot.release()


def test_the_event_rules_are_the_route_prompt_and_owner_s_prompt_stays_shared():
    from types import SimpleNamespace

    from services.claude_chat_model import ROUTE_PROMPT_SPLIT
    from services.scheduler_service import _build_scheduler_system_prompt

    text = _build_scheduler_system_prompt("be edward", SimpleNamespace(delivery_channel="chat"))
    route, identity = text.split(ROUTE_PROMPT_SPLIT, 1)
    assert identity == "be edward"
    assert "DELIVERY RULES" in route


@pytest.mark.integration
async def test_event_trigger_carries_the_linked_intention(clean_db, monkeypatch):
    from services import scheduler_service
    from services.database import ScheduledEventModel, async_session
    from services.memory_service import Memory, store_memory
    from services.scheduled_events_service import _utcnow

    calls = []
    await _stub_turn(monkeypatch, calls)
    mem = await store_memory(Memory(id=None, content="Watching ACME because Ellis's bonus depends on it",
                                    memory_type="intention", importance=0.7, origin="thought", about="self",
                                    valid_until=datetime(2026, 10, 18)))
    async with async_session() as s:
        s.add(ScheduledEventModel(id="ev-3", description="Check ACME", scheduled_at=_utcnow(), next_fire_at=_utcnow(),
                                  status="processing", event_metadata=json.dumps({"memory_id": mem.id})))
        await s.commit()
    async with async_session() as s:
        ev = await s.get(ScheduledEventModel, "ev-3")
    await scheduler_service._execute_event(ev)
    assert "Watching ACME because Ellis's bonus depends on it" in calls[0]["message"]
    assert "until 2026-10-18" in calls[0]["message"]


def test_the_scheduler_prompt_lets_him_drop_a_stale_event():
    from services.scheduler_service import _build_scheduler_system_prompt

    prompt = _build_scheduler_system_prompt("You are Edward.", SimpleNamespace(description="x", scheduled_at=None,
                                                                              delivery_channel="chat"))
    assert "cancel_scheduled_event" in prompt
    assert "no longer worth doing" in prompt
