"""The heartbeat thinks in the mind.

A triage cycle applies only identity filters (who wrote it, was it already
answered, is it a duplicate mention) and hands the rest to the mind as raw
escalations with a wake request. The legacy engine (the rule chain and the
Layer 2 classifier) is gone, so the mind path is the only path whatever
``heartbeat_config.mind_enabled`` says (the column stays for the API and the
Listening panel; ``test_public_heartbeat_slim`` covers the flag-off cycle).
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

MENTION = re.compile(r"@edward\b", re.IGNORECASE)


def _ev(id, *, text="hi", from_user=False, chat="c1", raw=None, source="imessage"):
    return SimpleNamespace(id=id, source=source, summary=text, is_from_user=from_user, chat_identifier=chat,
                           raw_data=json.dumps(raw) if raw else None, triage_status="pending", acted_at=None)


def test_identity_filter_drops_from_me_and_dupes_only():
    from services.heartbeat.mind_path import identity_filter

    events = [
        _ev("owner", text="on my way", from_user=True, chat="c-rowan"),          # Ellis wrote it
        _ev("m1", text="@edward what time is dinner", chat="c-group"),            # first mention in the chat
        _ev("m2", text="@edward hello?", chat="c-group"),                         # duplicate mention
        _ev("answered", text="can you grab milk", chat="c-rowan"),              # Ellis already replied there
        _ev("parker", text="the trivia night moved to Friday", chat="c-parker"),     # genuine
        _ev("sam", text="I'm at the gym", chat="c-sam"),                          # genuine, boring — not our call
        _ev("ping", text="edward remind me", from_user=True, chat="c-self", raw={"owner_direct": True}),
    ]
    v = identity_filter(events, mention_re=MENTION)
    assert [e.id for e in v.keep] == ["parker", "sam"], "nothing about the text is judged"
    assert [e.id for e in v.mentions] == ["m1", "ping"]
    assert {e.id for e in v.dismissed} == {"owner", "m2", "answered"}


def test_mind_prompt_carries_the_interjection_rules():
    from services.mind_service import MIND_SYSTEM_PROMPT

    low = MIND_SYSTEM_PROMPT.lower()
    for phrase in ("whose message", "you are edward, never ellis", "shoulder test", "pings are not yours here",
                   "must reply"):
        assert phrase in low, phrase


def test_render_pack_shows_each_escalation_thread():
    from services.mind_service import render_pack
    from tests.test_mind_service import _pack

    text = render_pack(_pack(escalations=[{
        "id": "ev-1", "sender": "Rowan", "chat": "c9", "text": "did Biscuit get her pill?", "at": "2026-09-18T14:10:00",
        "thread": ["Ellis: leaving now", "Rowan: ok", "Rowan: did Biscuit get her pill?"],
    }]))
    assert "did Biscuit get her pill?" in text
    assert "      Ellis: leaving now" in text and "      Rowan: ok" in text


async def _seed(session, config_kw):
    from services.database import HeartbeatConfigModel, HeartbeatEventModel

    session.add(HeartbeatConfigModel(id="default", enabled=True, **config_kw))
    session.add(HeartbeatEventModel(id="parker", source="imessage", event_type="message_received", sender="Parker",
                                    chat_identifier="c-parker", summary="the trivia night moved to Friday",
                                    triage_status="pending"))
    session.add(HeartbeatEventModel(id="owner", source="imessage", event_type="message_sent", sender="me",
                                    chat_identifier="c-rowan", summary="on my way", is_from_user=True,
                                    triage_status="pending"))
    await session.commit()


@pytest.mark.integration
async def test_config_flag_round_trips_over_the_api(clean_db):
    from httpx import ASGITransport, AsyncClient
    from main import app
    from services.auth_service import create_access_token

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t",
                           cookies={"edward_token": create_access_token()}) as c:
        r = await c.patch("/api/heartbeat/config", json={"mind_enabled": True})
        assert r.status_code == 200, r.text
        r = await c.get("/api/heartbeat/status")
        assert r.status_code == 200
        assert r.json()["mind_enabled"] is True
