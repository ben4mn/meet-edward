"""The session briefing is what he did lately, for Ellis and nobody else."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from services import session_briefing_service as sb

NOW = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)   # 5 pm in Ellis's zone, a Monday
MOM = "+12015550111"
SECRET = "ZEBRA"


def ago(**kw) -> datetime:
    return (NOW - timedelta(**kw)).replace(tzinfo=None)


@pytest.fixture
def clock(monkeypatch, tmp_path):
    from services import call_service, timezone_utils

    async def names(handles):
        return {MOM: "Mom"} if MOM in set(handles) else {}

    monkeypatch.setenv("EDWARD_HOME", str(tmp_path))
    monkeypatch.setattr(timezone_utils, "now_utc", lambda: NOW)
    monkeypatch.setattr(call_service, "names_for", names)
    monkeypatch.setattr(sb.recent_self, "SOURCE_S", 20)     # A busy test machine is not a source that hangs
    sb._made.clear()


async def _rows(*rows):
    from services.database import async_session

    async with async_session() as s:
        s.add_all(rows)
        await s.commit()


def _thread(cid, *, at, source="user", turn="chat", title="Dinner plans"):
    """A thread and, for ``turn``, the turn that was its last."""
    from services.database import ConversationModel, TurnLogModel

    rows = [ConversationModel(id=cid, title=title, source=source, updated_at=at)]
    return rows + ([TurnLogModel(id=f"turn-{cid}", conversation_id=cid, source=turn, started_at=at)] if turn else [])


def _call(at, cid="c1"):
    from services.database import CallModel

    return CallModel(id=cid, created_at=at, status="done", call_result="answered", to_number=MOM, duration_s=190,
                     goal="wish her a happy birthday", source="mind", wake_reason="free", goal_met=True)


@pytest.mark.integration
async def test_it_names_the_call_and_counts_from_owners_last_conversation(clean_db, clock):
    await _rows(*_thread("edward-1", at=ago(minutes=2), source="edward_thought", turn="mind"),
                *_thread("owner-1", at=ago(hours=5)), _call(ago(hours=1)), *_thread("now", at=ago(minutes=0)))
    assert await sb.generate_briefing("now") == (
        "## Since Your Last Conversation (5h ago):\n"
        '- Mon 4:00 pm · call to Mom (free): "wish her a happy birthday" — answered, 3 min 10 s; goal met\n'
        "Before that:\n"
        '- Mon 12:00 pm · talked with Ellis in the app: "Dinner plans"')


@pytest.mark.integration
async def test_what_could_not_be_read_is_said_and_never_nothing_new(clean_db, clock, monkeypatch):
    """The first read after a restart, on a busy machine, left out the call of an hour ago and said
    "nothing new"."""
    async def breaks(*a, **k):
        raise RuntimeError("database is down")

    await _rows(*_thread("owner-1", at=ago(hours=5)), _call(ago(hours=1)))
    monkeypatch.setattr(sb.recent_self, "_acts", breaks)
    missed = "Could not be read just now: your calls, texts and notes."
    assert await sb.generate_briefing("now") == (
        f"## Since Your Last Conversation (5h ago):\n{missed}\nBefore that:\n"
        '- Mon 12:00 pm · talked with Ellis in the app: "Dinner plans"')
    assert await sb.generate_briefing("owner-1") == f"## Since Your Last Conversation (5h ago):\n{missed}"


@pytest.mark.integration
async def test_only_owner_in_his_own_threads_is_a_conversation_with_owner(clean_db, clock):
    from services.database import TurnLogModel

    await _rows(*_thread("owner-1", at=ago(hours=7)), _call(ago(hours=9)),
                TurnLogModel(id="reminder", conversation_id="owner-1", source="scheduled_event", started_at=ago(hours=1)),
                *_thread("panel", at=ago(hours=2), turn="hub_voice"), *_thread("ping-9", at=ago(hours=3), turn="ping"),
                *_thread("ping-8", at=ago(hours=4), turn="ping_owner"))
    text = await sb.generate_briefing("now")
    assert text.startswith("## Since Your Last Conversation (7h ago):\n- nothing new\nBefore that:\n")


@pytest.mark.integration
async def test_a_thread_picked_up_again_counts_from_its_own_last_sitting(clean_db, clock):
    from services.database import TurnLogModel

    await _rows(*_thread("owner-1", at=ago(days=3)), *_thread("now", at=ago(hours=20)), _call(ago(hours=1)),
                TurnLogModel(id="just-now", conversation_id="now", source="chat", started_at=ago(minutes=1)))
    assert (await sb.generate_briefing("now")).startswith(
        "## Since Your Last Conversation (20h ago):\n- Mon 4:00 pm · call to Mom")
    await _rows(*_thread("owner-2", at=ago(hours=2)))
    assert (await sb.generate_briefing("now")).startswith("## Since Your Last Conversation (2h ago):\n"), \
        "they have talked elsewhere since"


@pytest.mark.integration
async def test_a_long_sitting_is_one_conversation_not_a_new_one_every_three_hours(clean_db, clock, monkeypatch):
    """Five turns in one thread, none three hours after the one before."""
    from services import timezone_utils
    from services.database import TurnLogModel

    def at(hour, minute, day=24):
        return datetime(2026, 11, day, hour, minute)

    monkeypatch.setattr(timezone_utils, "now_utc", lambda: at(19, 42).replace(tzinfo=timezone.utc))
    await _rows(*_thread("owner-1", at=at(14, 0, day=23)), *_thread("now", at=at(15, 12)), _call(at(16, 0)),
                *(TurnLogModel(id=f"now-{n}", conversation_id="now", source="chat", started_at=at(*t))
                  for n, t in enumerate(((15, 26), (18, 21), (18, 22), (19, 42)))))
    assert (await sb.generate_briefing("now")).startswith(
        "## Since Your Last Conversation (1d ago):\n- Tue 10:00 am · call to Mom")


@pytest.mark.integration
async def test_a_thread_whose_turns_left_the_log_still_counts(clean_db, clock):
    """The turn log keeps a month; a longer silence is read off the thread itself."""
    await _rows(*_thread("owner-1", at=ago(days=40), turn=None), _call(ago(hours=1)),
                *_thread("edward-1", at=ago(minutes=2), source="edward_thought", turn=None))
    text = await sb.generate_briefing("now")
    assert text.startswith("## Since Your Last Conversation (40d ago):\n- Mon 4:00 pm")
    assert text.endswith("\n(Only the last two days are listed.)"), "forty days are not one call long"
    await _rows(*(_call(ago(hours=2, minutes=n), cid=f"more-{n}") for n in range(14)))
    assert (await sb.generate_briefing("now")).endswith(
        "\nNot listed: 3 more calls (memory history has them).\n(Only the last two days are listed.)")


@pytest.mark.integration
async def test_nothing_to_say_is_nothing_and_a_lost_date_costs_only_the_date(clean_db, clock, monkeypatch):
    assert await sb.generate_briefing("now") is None

    async def broken(conversation_id):
        raise RuntimeError("no database")

    await _rows(_call(ago(hours=1)))
    monkeypatch.setattr(sb, "get_last_conversation_end", broken)
    assert (await sb.generate_briefing("now")).startswith("## Since Your Last Conversation:\n- Mon 4:00 pm · call to")


# ------------------------------------------------------- who reads it --

def _shown(h, n=0) -> str:
    return json.dumps([str(m.content) for m in h.calls[n]["messages"]])


@pytest.fixture
def loop(monkeypatch):
    """The two real tool loops with every other read stubbed, and a briefing that says SECRET."""
    from services import memory_service
    from services.graph import streaming
    from services.heartbeat import heartbeat_service
    from tests.fixtures.tool_loop import ai, patch_loop_io

    real, came_in = streaming._collect_llm_context, heartbeat_service.get_pending_briefing
    h = patch_loop_io(monkeypatch, tools=[], script=[ai("one"), ai("two")])
    h.made, h.came_in = [], came_in

    async def briefing(conversation_id):
        h.made.append(conversation_id)
        return f"## Since Your Last Conversation (5h ago):\n- called Mom {SECRET}"

    async def none(*a, **k):
        return []

    monkeypatch.setattr(streaming, "_collect_llm_context", real)
    monkeypatch.setattr(memory_service, "retrieve_entity_memories", none)
    monkeypatch.setattr(sb, "generate_briefing", briefing)
    sb._made.clear()
    return h


async def _turn(graph, source, stream, **kw):
    from services.graph import streaming
    from tests.fixtures.tool_loop import base_kwargs, run_stream

    if stream:
        await run_stream(message="hi", **base_kwargs(graph, turn_source=source, **kw))
    else:
        await streaming.chat_with_memory(message="hi", **base_kwargs(graph, turn_source=source, **kw))


@pytest.mark.parametrize("source, stream", [("chat", True), ("chat", False), ("widget", False)])
async def test_every_turn_of_owners_has_it_not_only_the_first(loop, source, stream):
    from tests.fixtures.tool_loop import FakeGraph

    graph = FakeGraph()
    await _turn(graph, source, stream)
    await _turn(graph, source, stream)
    assert SECRET in _shown(loop, 0) and SECRET in _shown(loop, 1)
    assert SECRET not in json.dumps([str(m.content) for m in graph.messages]), "never kept in the thread"


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("source", ["ping", "ping_owner", "twilio", "alexa", "hub_voice", "hub", "worker",
                                    "phone", "scheduled_event", "heartbeat", "mind", "pulse", "background",
                                    "anything new"])
async def test_nobody_elses_turn_ever_has_it(loop, source, stream):
    """A friend's ping, the household's panel and speaker and other agents run the same two loops, and
    until today a first turn there was handed the same briefing as Ellis's."""
    from tests.fixtures.tool_loop import FakeGraph

    sb._made["conv-test"] = (time.monotonic(), f"left over {SECRET}")
    for fast in ({"fast_context": True}, {}) if stream else ({},):
        await _turn(FakeGraph(), source, stream, **fast)
    assert loop.made == [] and not any(SECRET in _shown(loop, n) for n in range(len(loop.calls)))


@pytest.mark.integration
@pytest.mark.parametrize("stream", [True, False])
async def test_what_came_in_for_owner_is_handed_to_nobody_else(clean_db, loop, monkeypatch, stream):
    """His waiting mail and other people's texts ("## Recent Awareness"), by the real read: both loops
    gave them to a friend's ping and the household's speaker, and then marked them as told to Ellis."""
    from sqlalchemy import update

    from services.database import HeartbeatEventModel, async_session
    from services.heartbeat import heartbeat_service
    from tests.fixtures.tool_loop import FakeGraph

    monkeypatch.setattr(heartbeat_service, "get_pending_briefing", loop.came_in)
    # The read counts its day back from the real clock, not from NOW.
    an_hour_ago = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
    await _rows(HeartbeatEventModel(id="mail", source="gmail", event_type="message_received", sender="b@example.com",
                                    summary="OKAPI statement", triage_status="noted", created_at=an_hour_ago),
                HeartbeatEventModel(id="text", source="imessage", event_type="message_received", sender=MOM,
                                    contact_name="Mom", summary="OKAPI cake", triage_status="escalated",
                                    created_at=an_hour_ago))

    async def hears(source):
        """How many of the two this turn was shown, and how many now count as told."""
        await _turn(FakeGraph(), source, stream)
        async with async_session() as s:
            told = await s.execute(update(HeartbeatEventModel).where(HeartbeatEventModel.briefed).values(briefed=False))
            await s.commit()
        return _shown(loop, -1).count("OKAPI"), told.rowcount

    for source in ("ping", "twilio", "phone", "hub_voice", "hub", "worker", "scheduled_event", "background",
                   "new"):
        assert await hears(source) == (0, 0), source
    for source, told in (("chat", 0), ("voice", 0), ("widget", 0), ("ping_owner", 0), ("mind", 2), ("pulse", 2)):
        assert await hears(source) == (2, told), source


# --------------------------------------------- what came in for Ellis --

INBOX = "the school wrote about the form"


@pytest.fixture
def came_in(loop, monkeypatch):
    """The lines about Ellis's mail and messages, and a note for the chat that is open; ``asked`` keeps
    who read them."""
    from services.heartbeat import heartbeat_service as hb

    loop.asked = []

    async def briefing(**kw):
        loop.asked.append(kw)
        return f"- [EMAIL] Dr. Novak: {INBOX} (1h ago)"

    monkeypatch.setattr(hb, "get_pending_briefing", briefing)
    monkeypatch.setattr(hb, "consume_ambient_notes", lambda conversation_id: [f"just now: {INBOX}"])
    return loop


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("source", ["ping", "twilio", "alexa", "hub_voice", "hub", "worker",
                                    "phone", "scheduled_event", "heartbeat", "anything new", None])
async def test_nobody_elses_turn_is_told_what_came_in_for_owner(came_in, source, stream):
    """What came in for Ellis is never given to a friend's turn, nor marked as told there."""
    from tests.fixtures.tool_loop import FakeGraph

    await _turn(FakeGraph(), source, stream)
    assert came_in.asked == [] and not any(INBOX in _shown(came_in, n) for n in range(len(came_in.calls)))


@pytest.mark.parametrize("source, stream, drains", [("chat", True, False), ("chat", False, False), ("widget", False, False),
                                                     ("ping_owner", False, False),
                                                    ("mind", False, True), ("pulse", False, True)])
async def test_owner_reads_todays_and_only_his_own_wakes_use_them_up(came_in, source, stream, drains):
    from tests.fixtures.tool_loop import FakeGraph

    await _turn(FakeGraph(), source, stream)
    assert INBOX in _shown(came_in) and came_in.asked == [{"drain": drains}]


@pytest.mark.integration
async def test_a_wake_that_read_them_first_does_not_hide_them_from_owner(clean_db):
    from services.database import HeartbeatEventModel, async_session
    from services.heartbeat import heartbeat_service as hb

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        for n, (hours, status) in enumerate([(30, "noted"), (3, "noted"), (2, "ignored"), (1, "escalated")]):
            s.add(HeartbeatEventModel(id=f"e{n}", source="email", event_type="received", sender=f"sender{n}",
                                      summary=f"subject {n}", triage_status=status, created_at=now - timedelta(hours=hours)))
        await s.commit()

    wake = await hb.get_pending_briefing()
    assert "subject 0" in wake and "subject 3" in wake and await hb.get_pending_briefing() is None, "a wake's are used up"
    for _ in range(2):
        lines = (await hb.get_pending_briefing(drain=False)).splitlines()
        assert [x.split(": ")[1].split(" (")[0] for x in lines] == ["subject 1", "subject 3"], "the last day's, in order"


@pytest.mark.unit
async def test_the_cached_prefix_is_the_same_bytes_with_and_without_it(loop, monkeypatch):
    from services.claude_chat_model import to_anthropic_messages
    from tests.fixtures.tool_loop import FakeGraph

    await _turn(FakeGraph(), "chat", True)
    await _turn(FakeGraph(), "ping", True)
    (with_it, says), (without, silent) = (to_anthropic_messages(c["messages"], model="claude-sonnet-5-5")
                                          for c in loop.calls)
    assert SECRET in json.dumps(says) and SECRET not in json.dumps(with_it) and SECRET not in json.dumps(silent)
    assert json.dumps(with_it, sort_keys=True) == json.dumps(without, sort_keys=True)
    assert says[-1]["role"] == "system" and SECRET in says[-1]["content"], "after Ellis's message, never before it"
    assert says[:-1] == silent[:-1]


# ------------------------------------------------------------ by voice --

async def test_a_spoken_turn_takes_the_one_made_while_owner_talked_and_never_waits(loop, monkeypatch):
    from services.graph import streaming

    async def slow(conversation_id):
        await asyncio.sleep(3)

    monkeypatch.setattr(sb, "generate_briefing", slow)
    started = time.monotonic()
    assert await streaming._session_briefing("v1", "voice", make=False) == "", "none yet: he answers without it"
    assert time.monotonic() - started < 0.1

    async def quick(conversation_id):
        return f"## Since Your Last Conversation (5h ago):\n- called Mom {SECRET}"

    monkeypatch.setattr(sb, "generate_briefing", quick)
    sb.warm("v1")
    await asyncio.sleep(0.05)
    from tests.fixtures.tool_loop import FakeGraph

    await _turn(FakeGraph(), "voice", True, fast_context=True, conversation_id="v1")
    assert SECRET in _shown(loop)


async def test_warming_is_once_at_a_time_and_not_again_within_seconds(monkeypatch):
    made = []

    async def slow(conversation_id):
        made.append(conversation_id)
        await asyncio.sleep(0.02)
        return f"v{len(made)}"

    monkeypatch.setattr(sb, "generate_briefing", slow)
    sb._made.clear()
    for _ in range(3):      # Every partial transcript asks
        sb.warm("v1")
    await asyncio.sleep(0.05)
    sb.warm("v1")
    await asyncio.sleep(0.05)
    assert made == ["v1"] and sb.ready("v1") == "v1"

    sb._made["v1"] = (time.monotonic() - sb.REMAKE_S - 1, "v1")
    sb.warm("v1")
    assert sb.ready("v1") == "v1", "the last one serves while the next is made"
    await asyncio.sleep(0.05)
    assert sb.ready("v1") == "v2"

    sb._made["v1"] = (time.monotonic() - sb.KEEP_S - 1, "old")
    assert sb.ready("v1") == "", "a quarter of an hour old is not what he just did"


async def test_a_briefing_that_fails_to_be_made_is_simply_not_there(monkeypatch):
    async def broken(conversation_id):
        raise RuntimeError("no database")

    monkeypatch.setattr(sb, "generate_briefing", broken)
    sb._made.clear()
    sb.warm("v1")
    await asyncio.sleep(0.02)
    assert sb.ready("v1") == "" and not sb._making


# ---------------------------------------------- what he learns from it --

def test_his_own_acts_do_not_come_back_as_something_owner_said():
    """The post-turn learners read a ping's trigger as Ellis's words (``ping_owner``)."""
    from langchain_core.messages import AIMessage, HumanMessage

    from services.graph.streaming import _extraction_view

    trigger = f"The message, whole:\nhow did it go?\n\nWhat you did lately, newest first:\n- called Mom {SECRET}"
    view = _extraction_view([HumanMessage(content=trigger),
                             HumanMessage(content=[{"type": "text", "text": trigger}, {"type": "image", "id": "i"}]),
                             AIMessage(content=f"What you did lately, newest first:\n- {SECRET}")])
    assert [v["content"] for v in view[:2]] == [
        "The message, whole:\nhow did it go?",
        [{"type": "text", "text": "The message, whole:\nhow did it go?"}, {"type": "image", "id": "i"}]]
    assert SECRET in view[2]["content"], "what he said himself stays"
