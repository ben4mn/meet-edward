"""One poll for the kitchen screen."""

import pytest

from services import hub_live_service as live


@pytest.fixture
def parts(monkeypatch):
    """Every source stubbed; each records what it was asked."""
    asked: dict = {}

    class _Content:
        def as_dict(self):
            return {"kind": "text", "body": "Dinner at 7"}

    async def canvas_current():
        asked["canvas"] = True
        return _Content()

    async def pending(after=0):
        asked["after"] = after
        return [{"id": 5, "type": "go", "path": "/hub"}] if after < 5 else []

    async def settings():
        return {"show_pets": asked.get("show_pets", False), "screensaver_minutes": 2}

    async def messages():
        return [{"id": "m1", "body": "Back at 6"}]

    async def window(start=None, days=7):
        asked["calendar"] = (start, days)
        return {"available": True, "days": [{"date": start or "today", "events": []}]}

    async def lists():
        return {"lists": {"Groceries": []}, "names": ["Groceries"]}

    async def board():
        asked["board"] = True
        return {"pets": [], "alerts": [], "window": "am"}

    from services import (
        hub_calendar_service,
        hub_canvas_service,
        hub_command_service,
        hub_messages_service,
        hub_service,
        hub_settings_service,
    )

    monkeypatch.setattr(hub_canvas_service, "current", canvas_current)
    monkeypatch.setattr(hub_command_service, "pending", pending)
    monkeypatch.setattr(hub_settings_service, "get_settings", settings)
    monkeypatch.setattr(hub_messages_service, "current", messages)
    monkeypatch.setattr(hub_calendar_service, "window", window)
    monkeypatch.setattr(hub_service, "get_lists", lists)
    monkeypatch.setattr(hub_service, "get_board", board)
    return asked


@pytest.mark.asyncio
async def test_the_canvas_and_commands_ride_every_poll(parts):
    body = await live.snapshot(after=2)
    assert body["canvas"]["content"] == {"kind": "text", "body": "Dinner at 7"}
    assert body["canvas"]["commands"] == [{"id": 5, "type": "go", "path": "/hub"}]
    assert parts["after"] == 2
    # A bare poll (any page but home and the slideshow) asks nothing else.
    for key in ("settings", "messages", "calendar", "lists", "board"):
        assert key not in body
    assert body["errors"] == {}


@pytest.mark.asyncio
async def test_the_slideshow_glances_at_the_note_and_today(parts):
    body = await live.snapshot(parts="glance", start="2026-12-20")
    assert body["messages"] == [{"id": "m1", "body": "Back at 6"}]
    assert body["calendar"]["available"] is True
    assert parts["calendar"] == ("2026-12-20", 1)
    assert body["settings"]["screensaver_minutes"] == 2
    assert "lists" not in body and "board" not in body


@pytest.mark.asyncio
async def test_home_gets_the_counter_in_one_answer(parts):
    body = await live.snapshot(parts="home", start="2026-12-20", days=3)
    assert body["lists"]["names"] == ["Groceries"]
    assert parts["calendar"] == ("2026-12-20", 3)
    assert body["messages"][0]["id"] == "m1"
    assert body["settings"]["show_pets"] is False
    # Pets are off the counter: the board is not even read.
    assert body["board"] is None and "board" not in parts


@pytest.mark.asyncio
async def test_home_reads_the_board_only_when_pets_are_on(parts):
    parts["show_pets"] = True
    body = await live.snapshot(parts="home", start="2026-12-20")
    assert body["board"] == {"pets": [], "alerts": [], "window": "am"}


@pytest.mark.asyncio
async def test_a_failed_part_is_named_and_never_blanks_the_rest(parts, monkeypatch):
    from services import hub_calendar_service, hub_canvas_service

    async def broken(start=None, days=7):
        raise RuntimeError("calendar locked")

    async def canvas_broken():
        raise RuntimeError("db gone")

    monkeypatch.setattr(hub_calendar_service, "window", broken)
    monkeypatch.setattr(hub_canvas_service, "current", canvas_broken)
    body = await live.snapshot(parts="home", start="2026-12-20")
    assert body["calendar"] is None and "calendar locked" in body["errors"]["calendar"]
    assert body["canvas"] is None and "db gone" in body["errors"]["canvas"]
    assert body["lists"]["names"] == ["Groceries"] and body["messages"][0]["id"] == "m1"


@pytest.mark.asyncio
async def test_an_unknown_part_is_ignored_and_days_are_bounded(parts):
    body = await live.snapshot(parts="home,secrets", start="2026-12-20", days=999)
    assert "secrets" not in body
    assert parts["calendar"] == ("2026-12-20", live.MAX_DAYS)


def test_the_route_answers_one_payload(parts):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routers import hub as hub_router

    app = FastAPI()
    app.include_router(hub_router.router, prefix="/api")
    client = TestClient(app)
    r = client.get("/api/hub/live?after=0&parts=home&start=2026-12-20&days=3")
    assert r.status_code == 200
    body = r.json()
    assert body["canvas"]["commands"][0]["id"] == 5 and body["lists"]["names"] == ["Groceries"]
