"""Tests for services/widget_expression_service.py — the iPhone widget as Edward's expression space."""

from datetime import datetime, timedelta, timezone

import pytest

from services.widget_expression_service import (
    CUSTOM_HOLD_HOURS,
    compose_widget_sections,
    should_auto_refresh,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 9, 2, 18, 30, tzinfo=timezone.utc)


def _board(biscuit_meds=None, feedings=None, alerts=None):
    return {
        "care_day": "2026-09-02",
        "window": "pm",
        "pets": [
            {
                "id": "biscuit", "name": "Biscuit", "species": "dog",
                "feedings": feedings or {"am": {"done": True, "by": "Ellis", "at_local": "6:05a", "overdue": False},
                                         "pm": {"done": False, "by": None, "at_local": None, "overdue": False}},
                "meds": biscuit_meds if biscuit_meds is not None else [],
            },
            {"id": "maple", "name": "Maple", "species": "cat",
             "feedings": {"am": {"done": True, "overdue": False}, "pm": {"done": False, "overdue": False}},
             "meds": []},
        ],
        "alerts": alerts or [],
    }


def _med(name="Carprofen", status="due", at_time="18:00", minutes_late=None, needs_review=False, by=None):
    return {"id": name.lower(), "name": name, "dose": "100mg", "kind": "med", "window": "pm", "at_time": at_time,
            "status": status, "by": by, "at_local": None, "needs_review": needs_review, "minutes_late": minutes_late}


def _find(sections, type_, **match):
    for s in sections:
        if s.get("type") == type_ and all(s.get(k) == v for k, v in match.items()):
            return s
    return None


class TestCompose:

    def test_a_late_dose_never_reaches_the_widgets_fallback_card(self):
        out = compose_widget_sections(attention=None, now=NOW)
        text = str(out).lower()
        for word in ("dose", "late", "bowl", "Carprofen", "biscuit", "am ✓"):
            assert word not in text
        assert _find(out["sections"], "list", role="doses") is None
        assert _find(out["sections"], "header", role="doses-header") is None
        assert _find(out["sections"], "stats_row", role="bowls") is None
        assert out["theme"]["accentColor"] != "#f5a524"   # Nothing on it can be late
        assert "late" not in out["subtitle"].lower()

    def test_the_composer_takes_no_board(self):
        import inspect

        assert "board" not in inspect.signature(compose_widget_sections).parameters

    def test_compose_prefers_edwards_line_when_present(self):
        out = compose_widget_sections(attention=None, now=NOW, edwards_line="Storm rolling in at 9; walk Biscuit early.",
                                      upcoming=[{"label": "Dentist", "detail": "Sep 3, 9:00 am", "icon": "calendar"}])
        text = _find(out["sections"], "text", role="edward")
        assert text is not None and "walk Biscuit early" in text["content"]
        assert out["sections"].index(text) < out["sections"].index(_find(out["sections"], "list", role="upcoming"))

    def test_no_edwards_line_gives_a_quiet_default(self):
        out = compose_widget_sections(attention=None, now=NOW)
        assert _find(out["sections"], "text", role="edward") is None
        assert out["subtitle"]

    def test_with_nothing_else_it_shows_owners_upcoming_events(self):
        """What the no-state default card shows is the floor here too."""
        items = [{"label": "Dentist", "detail": "Sep 3, 9:00 am", "icon": "calendar"},
                 {"label": "Call Mom", "detail": "Sep 3, 6:00 pm", "icon": "calendar"}]
        out = compose_widget_sections(attention=None, now=NOW, upcoming=items)
        assert _find(out["sections"], "header", title="Upcoming") is not None
        assert _find(out["sections"], "list", role="upcoming")["items"] == items

    def test_no_upcoming_means_no_empty_header(self):
        out = compose_widget_sections(attention=None, now=NOW, upcoming=[])
        assert _find(out["sections"], "header", title="Upcoming") is None

    def test_sections_fit_the_large_widget(self):
        items = [{"label": f"E{i}", "detail": "soon", "icon": "calendar"} for i in range(8)]
        out = compose_widget_sections(attention=None, now=NOW, edwards_line="x", upcoming=items,
                                      calendar_lines=["a", "b", "c"])
        assert len(_find(out["sections"], "list", role="upcoming")["items"]) <= 3
        assert len(out["sections"]) <= 7


class TestShouldAutoRefresh:
    def test_refreshes_when_state_is_auto(self):
        assert should_auto_refresh(updated_by="system", updated_at=NOW - timedelta(hours=1), now=NOW) is True

    def test_holds_off_while_edward_custom_content_is_fresh(self):
        assert should_auto_refresh(updated_by="edward", updated_at=NOW - timedelta(minutes=30), now=NOW) is False

    def test_resumes_after_the_custom_hold(self):
        assert should_auto_refresh(updated_by="edward", updated_at=NOW - timedelta(hours=CUSTOM_HOLD_HOURS + 1), now=NOW) is True

    def test_refreshes_when_never_set(self):
        assert should_auto_refresh(updated_by=None, updated_at=None, now=NOW) is True

    def test_forced_refresh_ignores_the_hold(self):
        assert should_auto_refresh(updated_by="edward", updated_at=NOW, now=NOW, force=True) is True


@pytest.mark.integration
class TestStaleScript:

    async def _seed(self, updated_at, script="// old"):
        from sqlalchemy import update
        from services import database
        from services.database import WidgetStateModel
        async with database.async_session() as session:
            session.add(WidgetStateModel(id="default", title="Edward", subtitle="old", script=script,
                                         sections="[]", updated_by="edward"))
            await session.commit()
            await session.execute(update(WidgetStateModel).values(updated_at=updated_at))
            await session.commit()

    async def test_old_script_is_cleared_and_replaced(self, clean_db, monkeypatch):
        from sqlalchemy import select
        from services import database, hub_service, widget_expression_service as wes
        from services.database import WidgetStateModel

        async def fake_board():
            return _board()

        monkeypatch.setattr(hub_service, "get_board", fake_board)
        await self._seed(datetime.utcnow() - timedelta(days=12))
        out = await wes.refresh_widget_expression("cron")
        assert out is not None
        async with database.async_session() as session:
            row = (await session.execute(select(WidgetStateModel))).scalar_one()
        assert row.script is None and row.updated_by == "system"
        assert "bowls" not in (row.sections or "") and "dose" not in (row.sections or "").lower()

    async def test_fresh_script_is_left_alone(self, clean_db, monkeypatch):
        from services import hub_service, widget_expression_service as wes

        async def fake_board():
            return _board()

        monkeypatch.setattr(hub_service, "get_board", fake_board)
        await self._seed(datetime.utcnow() - timedelta(minutes=10))
        assert await wes.refresh_widget_expression("cron") is None

    async def test_refresh_endpoint_forces_a_recompose(self, clean_db, monkeypatch):
        from httpx import ASGITransport, AsyncClient
        from main import app
        from services import hub_service
        from services.auth_service import create_access_token

        async def fake_board():
            return _board()

        monkeypatch.setattr(hub_service, "get_board", fake_board)
        await self._seed(datetime.utcnow() - timedelta(minutes=10))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t",
                               cookies={"edward_token": create_access_token()}) as client:
            r = await client.post("/api/widget/refresh")
            assert r.status_code == 200, r.text
            assert r.json()["refreshed"] is True
            w = await client.get("/api/widget/token")
            token = w.json()["token"]
            r = await client.get(f"/api/widget?token={token}")
        body = r.json()
        assert body.get("script") in (None, "") and body["updated_by"] == "system"
        assert not any(s.get("role") in ("bowls", "doses", "doses-header") for s in body["sections"])

    async def test_a_late_dose_on_the_hub_never_reaches_the_stored_widget(self, clean_db, monkeypatch):
        """The hub keeps its board and its alert; the widget's fallback card does not repeat it."""
        import json
        from sqlalchemy import select
        from services import database, hub_service, widget_expression_service as wes
        from services.database import WidgetStateModel

        async def fake_board():
            return _board(biscuit_meds=[_med(status="overdue", minutes_late=25)],
                          alerts=[{"pet": "Biscuit", "item": "Carprofen", "minutes_late": 25}])

        monkeypatch.setattr(hub_service, "get_board", fake_board)
        out = await wes.refresh_widget_expression("manual", force=True)
        assert out is not None
        async with database.async_session() as session:
            row = (await session.execute(select(WidgetStateModel))).scalar_one()
        stored = (row.sections or "") + (row.subtitle or "") + (row.theme or "")
        for word in ("Carprofen", "late", "bowls", "doses", "AM ✓"):
            assert word not in stored
        assert json.loads(row.theme)["accentColor"] != "#f5a524"
