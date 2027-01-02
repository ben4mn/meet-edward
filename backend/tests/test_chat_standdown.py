"""Binding chat stand-down: a chat told "I'll stay out of this one" stays quiet until Edward is
addressed there again."""

import inspect
from datetime import datetime, timedelta, timezone

import pytest

from services.heartbeat import standdown


# ---------------------------------------------------------------------------
# storage: record / get-active / release / expiry
# ---------------------------------------------------------------------------


def test_standdown_model_exists():
    from services.database import ChatStanddownModel

    cols = set(ChatStanddownModel.__table__.columns.keys())
    for required in ("chat_identifier", "requested_by", "requested_at", "expires_at", "released_at"):
        assert required in cols, f"missing column {required}"


@pytest.mark.integration
async def test_record_then_get_active(clean_db):
    await standdown.record_standdown("+15550001111", requested_by="Rowan")

    active = await standdown.get_active_standdown("+15550001111")
    assert active is not None
    assert active.requested_by == "Rowan"

    assert await standdown.get_active_standdown("+15559990000") is None


@pytest.mark.integration
async def test_expired_standdown_is_inactive(clean_db):
    from services.database import ChatStanddownModel, async_session

    async with async_session() as session:
        session.add(ChatStanddownModel(
            chat_identifier="+15550001111",
            requested_by="Rowan",
            requested_at=datetime.now(timezone.utc) - timedelta(hours=30),
            expires_at=datetime.now(timezone.utc) - timedelta(hours=6),
        ))
        await session.commit()

    assert await standdown.get_active_standdown("+15550001111") is None


@pytest.mark.integration
async def test_release_standdown(clean_db):
    await standdown.record_standdown("+15550001111", requested_by="Rowan")
    await standdown.release_standdown("+15550001111")

    assert await standdown.get_active_standdown("+15550001111") is None


@pytest.mark.integration
async def test_re_recording_refreshes(clean_db):
    await standdown.record_standdown("+15550001111", requested_by="Rowan")
    # A second stand-down in the same chat must not crash (upsert/refresh).
    await standdown.record_standdown("+15550001111", requested_by="Rowan")

    assert await standdown.get_active_standdown("+15550001111") is not None


async def test_get_active_fails_open_to_none(monkeypatch):
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(standdown, "async_session", boom)
    assert await standdown.get_active_standdown("+15550001111") is None


# ---------------------------------------------------------------------------
# the stand_down tool (Edward records his own commitment)
# ---------------------------------------------------------------------------


@pytest.mark.integration
async def test_stand_down_tool_records(clean_db):
    from services.graph import tools as graph_tools

    result = await graph_tools.stand_down.ainvoke(
        {"chat_id": "+15550001111", "requested_by": "Rowan"}
    )

    assert "stood down" in result.lower() or "stand-down" in result.lower()
    assert await standdown.get_active_standdown("+15550001111") is not None
