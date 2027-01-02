"""``GET /api/widget`` carries ``mood``."""

import pytest

from services import wake_state
from services import widget_service as ws


@pytest.fixture(autouse=True)
def _no_wakes():
    wake_state.reset()
    yield
    wake_state.reset()


@pytest.mark.unit
class TestWidgetMood:
    def test_nothing_running_is_no_mood(self):
        assert ws.widget_mood() is None

    def test_a_wake_running_is_think(self):
        token = wake_state.begin("self", "edward-mind")
        try:
            assert ws.widget_mood() == "think"
        finally:
            wake_state.end(token)
        assert ws.widget_mood() is None

    def test_the_surfaces_pulse_running_is_think(self):
        token = wake_state.begin("surfaces", "edward-surfaces")
        try:
            assert ws.widget_mood() == "think"
        finally:
            wake_state.end(token)

    def test_a_broken_live_state_is_no_mood_never_an_error(self, monkeypatch):
        def boom():
            raise RuntimeError("no state")

        monkeypatch.setattr(wake_state, "current", boom)
        assert ws.widget_mood() is None

    def test_the_value_is_one_the_phone_decodes(self):
        phone = {"idle", "think", "work", "listen", "speak", "attention", "sleepy", "resting", "offline"}
        token = wake_state.begin("nightly", "edward-mind")
        try:
            assert ws.widget_mood() in phone
        finally:
            wake_state.end(token)


@pytest.mark.integration
class TestWidgetRoute:
    async def _get(self):
        from httpx import ASGITransport, AsyncClient
        from main import app

        token = await ws.get_or_create_token()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            return await client.get(f"/api/widget?token={token}")

    async def test_the_payload_says_think_while_a_wake_runs(self, clean_db):
        token = wake_state.begin("speak", "edward-mind")
        try:
            r = await self._get()
        finally:
            wake_state.end(token)
        assert r.status_code == 200, r.text
        assert r.json()["mood"] == "think"

    async def test_the_payload_has_a_null_mood_when_nothing_runs(self, clean_db):
        r = await self._get()
        assert r.status_code == 200, r.text
        body = r.json()
        assert "mood" in body and body["mood"] is None

    async def test_a_failing_mood_never_fails_the_route(self, clean_db, monkeypatch):
        def boom():
            raise RuntimeError("no state")

        monkeypatch.setattr(wake_state, "current", boom)
        r = await self._get()
        assert r.status_code == 200, r.text
        assert r.json()["mood"] is None
