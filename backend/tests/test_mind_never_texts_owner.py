"""The mind never texts Ellis."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from services.graph import tools as graph_tools

REFUSAL = ("Tool error: Ellis is reached by send_push_notification (if it can't wait) or leave_note — not by text. "
           "If you meant someone else named Ellis, use their full name or number.")
OWNER_PHONE = "+12015550100"
OWNER_EMAIL = "owner@example.com"
HANDLES = [OWNER_PHONE, OWNER_EMAIL]
OWNER_ALIASES = ["Ellis", "owner", " Ellis Reed ", "ELLIS REED", "me", "Me", "myself"]
OWNER_HANDLES = ["+1 (201) 555-0100", "2015550100", "201-555-0100", "iMessage;-;+12015550100", "Owner@Example.com",
               "tel:+12015550100", "whatsapp:+12015550100", "Ellis (+12015550100)", "sms:2015550100",
               "imessage:+12015550100", "iMessage:owner@example.com", "Ellis Reed <+1 201 555 0100>"]
NOT_OWNER = ["Ellison", "Ellis Moore", "Ellis Franklin Jr", "Ellis Franklin", "Parker", "+12015550199",
           "parker@example.com", "whatsapp:+12015550199", "Parker (555-0100)", "tel:555-0100", "chat2015550100",
           "iMessage;+;chat2015550100", "Room 0100"]


# ---------------------------------------------------------------------------
# Pure
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("target", OWNER_ALIASES + OWNER_HANDLES)
def test_names_owner_by_name_or_by_his_own_handle(target):
    assert graph_tools.names_owner(target, HANDLES) is True


@pytest.mark.unit
@pytest.mark.parametrize("target", NOT_OWNER + ["", None])
def test_whole_names_only_and_other_numbers_are_other_people(target):
    assert graph_tools.names_owner(target, HANDLES) is False


@pytest.mark.unit
def test_without_known_handles_his_names_still_count():
    assert graph_tools.names_owner("Ellis", []) is True
    assert graph_tools.names_owner(OWNER_PHONE, []) is False


@pytest.mark.unit
def test_the_prompt_says_owner_is_reached_by_push_or_note_never_by_text():
    from services.mind_service import MIND_SYSTEM_PROMPT

    act = next(line for line in MIND_SYSTEM_PROMPT.splitlines() if line.startswith("**Reaching Ellis.**"))
    assert "Ellis is reached by `tell_owner`, never by a text from their own number" in act


@pytest.mark.unit
def test_the_prompt_keeps_answering_owner_in_his_own_chat():
    """Ellis messaging Edward in their own self-chat (``owner_direct``) is a
    mention wake with required_tools=["send_imessage"] that must be
    answered, and the guard lets that reply through. The line that forbids
    texting Ellis must say so, or the prompt and the wake contradict."""
    from services.mind_service import MIND_SYSTEM_PROMPT

    act = next(line for line in MIND_SYSTEM_PROMPT.splitlines() if line.startswith("**Reaching Ellis.**"))
    never = act.split("never by a text", 1)[1]
    assert "except to answer them in their own chat when they have just messaged you there" in never


# ---------------------------------------------------------------------------
# The tools
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Against the database: where Ellis's handles and pings really come from
# ---------------------------------------------------------------------------


async def _configure_handles(handles):
    from services.database import HeartbeatConfigModel, async_session

    async with async_session() as s:
        row = await s.get(HeartbeatConfigModel, "default")
        if row is None:
            row = HeartbeatConfigModel(id="default")
            s.add(row)
        row.imessage_owner_handles = json.dumps(handles)
        await s.commit()


async def _owner_pinged(chat: str):
    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        s.add(HeartbeatEventModel(
            id="ping-1", source="imessage", event_type="message_received", sender=chat, chat_identifier=chat,
            summary="@edward did Biscuit get her pill?", is_from_user=True, triage_status="escalated",
            raw_data=json.dumps({"owner_direct": True, "text": "@edward did Biscuit get her pill?"})))
        await s.commit()


@pytest.mark.integration
async def test_owners_handles_come_from_the_heartbeat_config(clean_db):
    assert await graph_tools._owner_handles() == []
    await _configure_handles(HANDLES)
    assert await graph_tools._owner_handles() == HANDLES


@pytest.mark.integration
async def test_a_pending_ping_from_owner_lets_the_reply_through_an_answered_one_does_not(clean_db):
    await _owner_pinged(OWNER_PHONE)
    assert await graph_tools._chats_where_owner_is_waiting() == [OWNER_PHONE]
    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        row = await s.get(HeartbeatEventModel, "ping-1")
        row.notified_at = datetime.utcnow()
        await s.commit()
    assert await graph_tools._chats_where_owner_is_waiting() == []


@pytest.mark.integration
async def test_someone_elses_message_is_not_a_ping_from_owner(clean_db):
    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        s.add(HeartbeatEventModel(
            id="parker-1", source="imessage", event_type="message_received", sender="+12015550199",
            chat_identifier="+12015550199", summary="@edward hi", is_from_user=False, triage_status="escalated",
            raw_data=json.dumps({"text": "@edward hi"})))
        s.add(HeartbeatEventModel(
            id="owner-group", source="imessage", event_type="message_received", sender=None,
            chat_identifier="chat-family", summary="see you soon", is_from_user=True, triage_status="escalated",
            raw_data=json.dumps({"owner_direct": False})))
        await s.commit()
    assert await graph_tools._chats_where_owner_is_waiting() == []


@pytest.mark.integration
async def test_the_ping_window_is_the_databases_clock(clean_db, monkeypatch):
    """24 hours by the database's clock (created_at is its now()), not the
    process's: a skewed process clock neither hides a fresh ping nor
    revives a stale one."""
    from sqlalchemy import text

    from services.database import async_session

    class _SkewedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=2)

    monkeypatch.setattr(graph_tools, "_dt", _SkewedClock)
    await _owner_pinged(OWNER_PHONE)
    assert await graph_tools._chats_where_owner_is_waiting() == [OWNER_PHONE]

    async def age(hours: int):
        async with async_session() as s:
            await s.execute(text("UPDATE heartbeat_events SET created_at = timezone('UTC', now()) "
                                 "- make_interval(hours => :h) WHERE id = 'ping-1'"), {"h": hours})
            await s.commit()

    await age(23)
    assert await graph_tools._chats_where_owner_is_waiting() == [OWNER_PHONE]
    await age(25)
    assert await graph_tools._chats_where_owner_is_waiting() == []


# ---------------------------------------------------------------------------
# The executor: refused before the taint gate, counted as a failure
# ---------------------------------------------------------------------------
