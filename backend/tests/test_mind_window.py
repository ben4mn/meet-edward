"""Ellis's window on the mind."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest


def _utc_naive(iso: str) -> datetime:
    """The API emits Z-suffixed UTC; compare against naive-UTC columns."""
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


async def _client():
    from httpx import ASGITransport, AsyncClient
    from main import app
    from services.auth_service import create_access_token

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t",
                       cookies={"edward_token": create_access_token()})


@pytest.mark.integration
async def test_a_tap_that_failed_since_the_last_wake_reaches_the_next_pack(clean_db):
    """What is left of the signals the verdicts rode in on: a button of Ellis's on Today that did not
    work, in words."""
    import services.mind_service as ms
    from services.database import UserSignalModel, async_session

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        for kind, ago in (("today_action_failed", 5), ("today_action_failed", 300), ("today_action", 5)):
            s.add(UserSignalModel(kind=kind, ref_id="approval:7", created_at=now - timedelta(minutes=ago),
                                  detail_json='{"need_kind": "approval", "action": "approve", "error": "HTTP 502"}'))
        await s.commit()
    lines = await ms._failed_taps_source(datetime.now(timezone.utc) - timedelta(hours=1))
    assert len(lines) == 1 and "Ellis tapped \"approve\" on Today (approval) and it failed: HTTP 502" in lines[0]
    ms.reset_state()
    text = ms.render_pack(await ms.collect_pack("manual"))
    assert lines[0] in text[text.index("What you did lately and what came of it:"):]


@pytest.mark.integration
async def test_mind_log_joins_pushes(clean_db):
    import services.mind_service as ms
    from services.database import PushLogModel, async_session

    lid = await ms._record_now(source="evening", outcome="acted", note="Pushed Ellis about ACME.",
                               tools=[{"n": "send_push_notification", "ok": True}], turn_id="turn-1")
    quiet = await ms._record_now(source="morning", outcome="left_alone", note="Nothing needed me.", tools=[])
    async with async_session() as s:
        s.add(PushLogModel(id="p1", source="tool", title="ACME", body="down 8%", conversation_id="edward-mind",
                           url="/chat?c=expe",
                           sent=1, opened_at=datetime.utcnow()))
        s.add(PushLogModel(id="p-old", source="tool", title="old", body="x", conversation_id="edward-mind", sent=1,
                           sent_at=datetime.utcnow() - timedelta(hours=3)))
        await s.commit()
    async with await _client() as c:
        r = await c.get("/api/mind/log?days=7")
        assert r.status_code == 200, r.text
        body = r.json()
    rows = {row["id"]: row for row in body["wakes"]}
    assert set(rows) == {lid, quiet}
    assert [p["url"] for w in body["wakes"] for p in w["pushes"] if p["id"] == "p1"] == ["/chat?c=expe"]
    acted = rows[lid]
    assert acted["tools"] == ["send_push_notification"] and acted["turn_id"] == "turn-1"
    assert [p["title"] for p in acted["pushes"]] == ["ACME"] and acted["pushes"][0]["opened"] is True
    assert rows[quiet]["pushes"] == [] and "verdict" not in rows[quiet]
    assert body["days"] == 7


@pytest.mark.integration
async def test_mind_intentions_carry_their_next_fire(clean_db):
    from services.memory_service import Memory, store_memory
    from services.scheduled_events_service import create_event

    held = (await store_memory(Memory(id=None, content="Watching the gym's hours for Ellis", memory_type="intention",
                                      importance=0.5, origin="thought", about="self",
                                      valid_until=datetime(2026, 10, 18)))).id
    loose = (await store_memory(Memory(id=None, content="Keep an eye on the vet bill", memory_type="intention",
                                       importance=0.5, origin="thought", about="self"))).id
    await store_memory(Memory(id=None, content="Closed: the old one", memory_type="intention", importance=0.5,
                              origin="thought", about="self", valid_until=datetime(2020, 1, 1)))
    ev = await create_event(description="look at ACME", scheduled_at=datetime.now(timezone.utc) + timedelta(days=2),
                            conversation_id="edward-mind", memory_id=held,
                            event_metadata={"type": "mind_wake", "why": "see whether ACME recovered"})

    async with await _client() as c:
        r = await c.get("/api/mind/intentions")
        assert r.status_code == 200, r.text
        rows = {row["id"]: row for row in r.json()["intentions"]}
    assert set(rows) == {held, loose}, "a closed intention is not open"
    assert rows[held]["next_fire_at"] and rows[held]["next_fire_why"] == "see whether ACME recovered"
    assert rows[held]["event_id"] == ev.id
    held_until = _utc_naive(rows[held]["valid_until"])
    fires = ev.scheduled_at.replace(tzinfo=None) if ev.scheduled_at.tzinfo else ev.scheduled_at
    assert held_until > fires, (
        "a linked intention must outlive the event that serves it: "
        f"horizon {held_until}, event fires {fires}")
    assert rows[loose]["next_fire_at"] is None
