"""Emoji reactions both ways in Ellis's chats."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from services import reactions
from services.graph import streaming, tool_loop
from services.toolset import react as react_tool
from services.toolset.result import ToolFailure
from tests.fixtures.tool_loop import FakeGraph, ai, base_kwargs, call, patch_loop_io, run_stream


@pytest.fixture(autouse=True)
def _own_turn():
    token = reactions._turn.set(None)
    react_tool._pending.clear()
    yield
    reactions._turn.reset(token)


# ------------------------------------------------------------------ pure --

@pytest.mark.parametrize("emoji", ["👍", "❤️", "😂", "👍🏽", "👨‍👩‍👧‍👦", "🇺🇸", "1️⃣", "❤️‍🔥", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "‼️", "✨"])
def test_one_emoji_is_one_emoji(emoji):
    assert reactions.one_emoji(f" {emoji} ") == emoji


@pytest.mark.parametrize("not_one", ["", None, "ok", ":tada:", "👍👍", "👍 yes", "1", "!", "🇺", "\u200d", "\ufe0f", "👍\u200d",
                                     "<b>", "é", "🇺🇸🇺🇸"])
def test_anything_else_is_not(not_one):
    assert reactions.one_emoji(not_one) is None


def test_the_message_is_found_by_a_few_of_its_words():
    a, b = HumanMessage(content="Let's do Joe's at 7"), HumanMessage(content="thanks!")
    assert reactions.holding([a, b], "joes at 7") is a
    assert reactions.holding([a, b], "sushi") is None


def test_a_trigger_is_not_owners_message():
    pack = HumanMessage(content="[WAKE: free] Thu 3:00 pm")
    mine = HumanMessage(content="hey")
    assert reactions.owners_messages([pack, mine, AIMessage(content="hi")]) == [mine]


# ------------------------------------------------------------- his, in a turn --

async def _react_turn(monkeypatch, script, message="we won the quiz!!", graph=None, **kw):
    graph = graph or FakeGraph()
    patch_loop_io(monkeypatch, tools=[react_tool.react], script=script)
    base = base_kwargs(graph)
    events = await run_stream(message=message, **{**base, **kw})
    return graph, events, base["conversation_id"]


@pytest.mark.requires_db
async def test_he_reacts_and_leaves_it_at_that(monkeypatch, clean_db):
    graph, events, cid = await _react_turn(monkeypatch, [ai("", call("react", emoji="🎉")), ai("")])
    kinds = [e["type"] for e in events]
    ids = next(e for e in events if e["type"] == "message_ids")
    mark = next(e for e in events if e["type"] == "reaction")
    assert (mark["emoji"], mark["by"], mark["on"]) == ("🎉", "edward", True)
    assert mark["message_id"] == ids["user_message_id"] == graph.messages[0].id
    assert "content" not in kinds and kinds[-1] == "done"
    assert await reactions.on_messages(cid) == {ids["user_message_id"]: [{"emoji": "🎉", "by": "edward"}]}


@pytest.mark.requires_db
async def test_with_words_the_answer_is_saved_under_the_id_the_app_was_told(monkeypatch, clean_db):
    graph, events, _ = await _react_turn(monkeypatch, [ai("", call("react", emoji="🎉")), ai("Congratulations!")])
    ids = next(e for e in events if e["type"] == "message_ids")
    assert graph.messages[-1].content == "Congratulations!" and graph.messages[-1].id == ids["assistant_message_id"]


@pytest.mark.requires_db
async def test_a_silent_end_after_other_work_still_gets_words(monkeypatch, clean_db):
    """The reaction came first and the last call was a search: that is not an answer."""
    from tests.fixtures.tool_loop import FakeTool

    graph = FakeGraph()
    patch_loop_io(monkeypatch, tools=[react_tool.react, FakeTool("web_search")],
                  script=[ai("", call("react", emoji="👀")), ai("", call("web_search", query="q")), ai(""), ai("Here it is.")])
    events = await run_stream(message="look it up", **base_kwargs(graph))
    assert "Here it is." in "".join(e.get("content") or "" for e in events if e["type"] == "content")


@pytest.mark.requires_db
async def test_the_result_says_he_may_leave_it_at_that_only_where_an_emoji_answers(clean_db):
    """Asked for an emoji and no words, he wrote the same emoji again."""
    early, late = HumanMessage(content="Dinner at Joe's?", id="m1"), HumanMessage(content="just an emoji", id="m2")
    reactions.note_turn("c1", "chat", [early, late])
    assert "no text" in await react_tool.react_impl("🎉")
    assert "no text" not in await react_tool.react_impl("🎉", to="joes")
    assert "no text" not in await react_tool.react_impl("🎉", remove=True)
    reactions.note_turn("c1", "voice", [early, late])
    assert "no text" not in await react_tool.react_impl("🎉")


def test_a_spoken_turn_is_not_answered_by_an_emoji():
    from types import SimpleNamespace as N

    done = [("react", {"emoji": "👍"}, True)]
    assert tool_loop._only_reacted(N(turn_source="chat"), done)
    assert not tool_loop._only_reacted(N(turn_source="voice"), done)
    assert not tool_loop._only_reacted(N(turn_source="chat"), [("react", {}, False)])


@pytest.mark.requires_db
async def test_he_can_reach_an_earlier_message_and_take_it_back(clean_db):
    early, late = HumanMessage(content="Dinner at Joe's?", id="m1"), HumanMessage(content="hm", id="m2")
    reactions.note_turn("c1", "chat", [early, AIMessage(content="Sure"), late])
    await react_tool.react_impl("😋", to="joes")
    await react_tool.react_impl("🤔")
    assert set(await reactions.on_messages("c1")) == {"m1", "m2"}
    assert [e["message_id"] for e in react_tool.take_events("c1")] == ["m1", "m2"]
    await react_tool.react_impl("🤔", remove=True)
    assert set(await reactions.on_messages("c1")) == {"m1"}


@pytest.mark.requires_db
async def test_from_a_wake_he_names_the_message(monkeypatch, clean_db):
    from services.database import TurnLogModel, async_session

    async with async_session() as s:
        s.add(TurnLogModel(id=str(uuid.uuid4()), conversation_id="c9", source="chat",
                           started_at=datetime.now(timezone.utc).replace(tzinfo=None)))
        await s.commit()

    async def saved(cid):
        return [HumanMessage(content="I passed the exam", id="m9")] if cid == "c9" else []

    monkeypatch.setattr(reactions, "saved_messages", saved)
    reactions.note_turn("edward-mind", "mind", [HumanMessage(content="[WAKE: free]", id="p")])
    with pytest.raises(ToolFailure, match="`to`"):
        await react_tool.react_impl("🎉")
    await react_tool.react_impl("🎉", to="passed the exam")
    assert "m9" in await reactions.on_messages("c9")
    assert react_tool.take_events("edward-mind") == []


async def test_words_are_not_an_emoji():
    with pytest.raises(ToolFailure, match="one emoji"):
        await react_tool.react_impl("love it")


# ------------------------------------------------------------------ Ellis's --

@pytest.mark.requires_db
async def test_owners_reaction_is_context_and_starts_no_turn(monkeypatch, clean_db):
    from routers import conversations as r
    from services import look_back
    from services.conversation_service import create_conversation, delete_conversation

    cid = str(uuid.uuid4())
    await create_conversation(cid, title="Dinner plans")
    graph = FakeGraph([HumanMessage(content="Book it?", id="q"), AIMessage(content="Booked Joe's for 7.", id="a")])

    async def get_graph():
        return graph

    monkeypatch.setattr("services.graph.get_graph", get_graph)
    monkeypatch.setattr(r, "get_graph", get_graph)
    out = await r.react_to_message(cid, r.ReactionRequest(message_id="a", emoji="❤️"))
    assert out["reactions"] == [{"emoji": "❤️", "by": "owner"}]
    await r.react_to_message(cid, r.ReactionRequest(message_id="a", emoji="❤️"))  # Twice is once
    assert graph.updates == []

    seen = await r.get_conversation_with_messages(cid)
    assert [(m.message_id, m.reactions and m.reactions[0].emoji) for m in seen.messages] == [("q", None), ("a", "❤️")]
    assert "Ellis put ❤️ on your “Booked Joe's for 7.”" in await reactions.turn_line(cid)
    now = datetime.now(timezone.utc)
    assert 'in "Dinner plans"' in (await reactions.pack_lines(now))[0]
    assert await reactions.pack_lines(now + timedelta(days=2)) == []
    assert "Ellis put ❤️" in await look_back.look(kind="reactions")

    out = await r.react_to_message(cid, r.ReactionRequest(message_id="a", emoji="❤️", on=False))
    assert out["reactions"] == [] and await reactions.turn_line(cid) == ""
    await r.react_to_message(cid, r.ReactionRequest(message_id="q", emoji="👍"))
    await delete_conversation(cid)
    assert await reactions.on_messages(cid) == {}


@pytest.mark.requires_db
async def test_a_message_that_is_not_there_and_a_word_are_refused(monkeypatch, clean_db):
    from fastapi import HTTPException

    from routers import conversations as r

    async def saved(cid):
        return []

    monkeypatch.setattr(reactions, "saved_messages", saved)
    for body, status in (({"message_id": "x", "emoji": "👍"}, 404), ({"message_id": "x", "emoji": "nice"}, 422)):
        with pytest.raises(HTTPException) as e:
            await r.react_to_message(str(uuid.uuid4()), r.ReactionRequest(**body))
        assert e.value.status_code == status


def test_an_entrys_opening_keeps_its_id():
    from routers.conversations import with_opening

    assert with_opening([], "I noticed the rain.", reactions.opening_id("c"))[0].message_id == "opening-c"


async def test_the_line_rides_in_the_turn(monkeypatch):
    async def said(cid):
        return "\nReactions in this chat, oldest first: Ellis put 👍 on your “ok” (Thu 2:05 pm)."

    monkeypatch.setattr(streaming.reactions, "turn_line", said)
    h = patch_loop_io(monkeypatch, tools=[], script=[ai("hi")])
    await run_stream(message="hey", **base_kwargs(FakeGraph()))
    assert "Ellis put 👍 on your" in str(h.calls[0]["messages"][0].content)
