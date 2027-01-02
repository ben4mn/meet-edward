"""The heartbeat without the legacy triage engine: every cycle goes to the mind path."""

from __future__ import annotations

import json

import pytest


def test_the_sub_engines_are_gone():
    import importlib

    for name in ("act_queue", "settle_logic", "travel_push_triage", "group_coordination_tracker",
                 "reply_expectation_model", "triage_rules", "triage_service"):
        with pytest.raises(ImportError):
            importlib.import_module(f"services.heartbeat.{name}")


def test_an_sms_compliance_footer_is_stripped_before_the_mind_reads_it():
    from types import SimpleNamespace

    from services.heartbeat import mind_path
    from services.heartbeat.inbound_text import normalize_inbound_message

    event = SimpleNamespace(
        id="e1", source="imessage", is_from_user=False, sender="12345", chat_identifier="12345",
        summary="Your table is ready.\nReply STOP to cancel",
        raw_data=json.dumps({"full_text": "Your table is ready.\nReply STOP to cancel"}),
    )
    assert normalize_inbound_message(event) is not None
    assert event.summary == "Your table is ready."
    assert mind_path._text(event) == "Your table is ready."


async def _seed(session, *, mind_enabled):
    from services.database import HeartbeatConfigModel, HeartbeatEventModel

    session.add(HeartbeatConfigModel(id="default", enabled=True, mind_enabled=mind_enabled))
    session.add(HeartbeatEventModel(id="parker", source="imessage", event_type="message_received", sender="Parker",
                                    chat_identifier="c-parker", summary="ACME got downgraded", triage_status="pending"))
    session.add(HeartbeatEventModel(id="owner", source="imessage", event_type="message_sent", sender="me",
                                    chat_identifier="c-rowan", summary="on my way", is_from_user=True,
                                    triage_status="pending"))
    await session.commit()


@pytest.mark.integration
@pytest.mark.parametrize("mind_enabled", [True, False])
async def test_every_cycle_goes_to_the_mind_whatever_the_old_flag_says(clean_db, monkeypatch, mind_enabled):
    from sqlalchemy import select

    from services.database import HeartbeatEventModel, async_session
    from services.heartbeat import heartbeat_service

    wakes = []
    monkeypatch.setattr("services.mind_service.request_wake", lambda reason, **kw: wakes.append((reason, kw)))
    async with async_session() as s:
        await _seed(s, mind_enabled=mind_enabled)
    await heartbeat_service.run_heartbeat_cycle(1)

    async with async_session() as s:
        rows = {r.id: r for r in (await s.execute(select(HeartbeatEventModel))).scalars().all()}
    assert rows["parker"].triage_status == "escalated"
    assert rows["owner"].triage_status == "dismissed"
    assert wakes == [("messages", {"delay_s": 60.0})]


@pytest.mark.integration
async def test_a_cycle_with_nothing_pending_does_nothing(clean_db, monkeypatch):
    from services.heartbeat import heartbeat_service

    monkeypatch.setattr("services.mind_service.request_wake",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no wake without events")))
    await heartbeat_service.run_heartbeat_cycle(1)
