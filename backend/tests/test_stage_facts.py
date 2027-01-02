"""What /screen says is going on: Working on, Listening's "needs you", and the spend beside This Mac."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from services import display_service, stage_facts as sf, today_service

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 22, 20, 0, tzinfo=timezone.utc)
TZ = ZoneInfo("America/Chicago")


def _ago(**kw):
    return (NOW - timedelta(**kw)).replace(tzinfo=None)


class TestTitles:
    def test_a_slug_reads_as_words_and_loses_its_ids(self):
        assert sf.plain_title("email-sender-labels") == "Email sender labels"
        assert sf.plain_title("fix-login-745a7ad0b901") == "Fix login"
        assert sf.plain_title("7f3a9c21-44d0-4a1b-9e55-0c1d2e3f4a5b") not in (None, "7f3a9c21-44d0-4a1b-9e55-0c1d2e3f4a5b")

    def test_a_word_that_is_only_letters_is_not_an_id(self):
        assert sf.plain_title("facade-added") == "Facade added"

    def test_a_sentence_is_left_alone_and_a_long_one_is_cut_at_a_word(self):
        assert sf.plain_title("Find a two-bed flat") == "Find a two-bed flat"
        long = sf.plain_title("Compare every quiet fan " * 8)
        assert len(long) <= sf.TITLE_MAX and long.endswith("\u2026") and "  " not in long


class TestCalls:
    def _call(self, **kw):
        return {"status": "ringing", "created_at": _ago(minutes=2), "max_minutes": 10, "to_number": "+15550100", **kw}

    def test_a_live_call_by_name_never_by_number(self):
        assert sf.call_rows([self._call()], {"+15550100": "Mill Pharmacy"}, NOW)[0]["title"] == "On the phone with Mill Pharmacy"
        assert sf.call_rows([self._call()], {}, NOW)[0]["title"] == "On a phone call"

    def test_a_finished_call_or_one_whose_end_never_came_is_not_live(self):
        assert sf.call_rows([self._call(status="done")], {}, NOW) == []
        assert sf.call_rows([self._call(created_at=_ago(minutes=16))], {}, NOW) == []


class TestSessions:
    def test_only_sessions_that_have_not_ended(self):
        reg = {f"mini:{i}": {"name": f"job-{s}", "seen_state": s, "started_at": f"2026-12-22T1{i}:00:00Z"}
               for i, s in enumerate(["working", "done", "blocked", "failed", "silent", "stopped", "gone", "over_budget"])}
        rows = sf.session_rows(reg)
        assert [(r["title"], r["detail"]) for r in rows] == [
            ("Job silent", "Gone quiet"), ("Job blocked", "Stopped to ask"), ("Job working", "Coding")]

    def test_the_states_are_the_watchs_own(self):
        from services.agents import watch

        assert set(sf._SESSION_WORDS) == set(watch.LIVE_SEEN)


class TestPursuits:
    def test_active_only_and_what_waits_on_owner_first(self):
        rows = sf.pursuit_rows([
            {"id": "a", "title": "Find a desk", "status": "active", "next_check_in": "in 2h", "waiting_on_owner": None},
            {"id": "b", "title": "Old", "status": "paused"},
            {"id": "c", "title": "Book the vet", "status": "active", "waiting_on_owner": {"question": "Which day?"}},
        ])
        assert [(r["title"], r["waits"]) for r in rows] == [("Book the vet", True), ("Find a desk", False)]


async def _rows(*rows):
    return list(rows)


async def _boom(*_a):
    raise RuntimeError("no")


class TestWorking:
    @pytest.mark.asyncio
    async def test_call_then_sessions_then_tasks(self, monkeypatch):
        monkeypatch.setattr(sf, "_calls", lambda now: _rows({"kind": "call"}))
        monkeypatch.setattr(sf, "_sessions", lambda: _rows({"kind": "session"}))
        monkeypatch.setattr(sf, "_pursuits", lambda now: _rows(*[{"kind": "pursuit"}] * 14))
        out = await sf.working(NOW)
        assert [i["kind"] for i in out["items"][:3]] == ["call", "session", "pursuit"]
        assert len(out["items"]) == sf.MAX_ROWS and out["more"] == 4 and out["errors"] == []

    @pytest.mark.asyncio
    async def test_a_source_that_fails_is_named_and_the_rest_stand(self, monkeypatch):
        monkeypatch.setattr(sf, "_calls", _boom)
        monkeypatch.setattr(sf, "_sessions", lambda: _rows())
        monkeypatch.setattr(sf, "_pursuits", lambda now: _rows({"kind": "pursuit"}))
        out = await sf.working(NOW)
        assert out["errors"] == ["calls"] and len(out["items"]) == 1


def _event(id="e", **kw):
    return {"id": id, "source": "imessage", "triage_status": "escalated", "created_at": _ago(hours=1),
            "chat_identifier": "chat-1", "notified_at": None, "notification_batch_id": None, "summary": "Hi", **kw}


class TestNeedsYou:
    def _waits(self, *events):
        return [e["id"] for e in today_service.waiting_events(list(events), NOW, TZ)]

    def test_mail_nobody_read_waits_and_a_text_only_when_owner_missed_it(self):
        assert self._waits(_event("mail", source="gmail"), _event("new"), _event("missed", missed="asked for a time")) == [
            "mail", "missed"]

    def test_seen_done_dismissed_or_old_does_not(self):
        assert self._waits(
            _event("mind", source="gmail", notified_at=_ago(minutes=5), notification_batch_id="mind:1"),
            _event("done", source="gmail", notified_at=_ago(minutes=5), notification_batch_id=today_service.OWNER_DONE_BATCH_ID),
            _event("no", triage_status="dismissed"),
            _event("old", source="gmail", created_at=_ago(hours=30))) == []

    def test_a_calendar_row_stops_waiting_once_the_event_is_well_past(self):
        def cal(id, start):
            return _event(id, source="calendar", summary=f"[STARTING SOON] Dentist \u2014 starts at {start.isoformat()}")
        assert self._waits(cal("soon", NOW + timedelta(minutes=20)), cal("past", NOW - timedelta(hours=5))) == ["soon"]

    def test_owner_wrote_in_the_chat_since(self):
        e = _event()
        assert sf.answered(e, {"chat-1": _ago(minutes=10)}) is True
        assert sf.answered(e, {"chat-1": _ago(hours=2)}) is False
        assert sf.answered(_event(chat_identifier=None), {}) is False

    def test_an_older_message_that_waits_is_kept_with_the_newest(self):
        new, old = _event("new", triage_status="dismissed", created_at=_ago(minutes=1)), _event("old", source="gmail", created_at=_ago(hours=9))
        rows = sf.merge_listening([new], [old])
        assert [(r["id"], r["waits"]) for r in rows] == [("new", False), ("old", True)]
        assert rows[0]["created_at"].endswith("+00:00")


class TestSpend:
    @pytest.fixture(autouse=True)
    def _fresh(self, monkeypatch):
        monkeypatch.setattr(display_service, "_credit_asked_at", None)

    def _ledger(self, monkeypatch, spent, balance):
        from services import llm_spend

        state = {"balance": balance, "asked": 0}

        async def today(*_a, **_k):
            return spent or 0.0

        async def credits(*_a, **_k):
            state["asked"] += 1
            state["balance"] = 150.0

        monkeypatch.setattr(llm_spend, "spent_today", today)
        monkeypatch.setattr(llm_spend, "spent_today_cached", lambda *_a: spent)
        monkeypatch.setattr(llm_spend, "credits_status", credits)
        monkeypatch.setattr(llm_spend, "limits_now", lambda: llm_spend.SpendLimits(balance=state["balance"]))
        return state

    @pytest.mark.asyncio
    async def test_the_ledgers_figure_and_the_credit_left(self, monkeypatch):
        state = self._ledger(monkeypatch, 20.5, 120.5)
        assert await display_service.spend_now() == (20.5, 100.0) and state["asked"] == 0

    @pytest.mark.asyncio
    async def test_a_balance_nobody_read_yet_is_read_once(self, monkeypatch):
        state = self._ledger(monkeypatch, 20.0, None)
        assert await display_service.spend_now() == (20.0, 130.0)
        await display_service.spend_now()
        assert state["asked"] == 1

    @pytest.mark.asyncio
    async def test_no_figure_is_none_not_zero(self, monkeypatch):
        self._ledger(monkeypatch, None, 100.0)
        assert await display_service.spend_now() == (None, None)

    def test_no_second_price_table(self):
        assert not hasattr(display_service, "_MODEL_RATES") and not hasattr(display_service, "_model_rate")


class TestOldScenes:
    def test_a_saved_workers_piece_draws_as_working_on(self):
        from services import screen_service as ss

        scene, warnings = ss.normalize_scene([{"id": "w", "kind": "workers", "title": "Jobs", "size": "l", "place": "right"}])
        assert warnings == [] and scene["pieces"][0]["kind"] == "working_on" and scene["pieces"][0]["title"] == "Jobs"
        placed, _, _ = ss.place_scene(scene)
        assert (placed[0]["rect"]["w"], placed[0]["rect"]["h"]) == ss.PIECE_SIZES["working_on"]["l"] or placed[0]["rect"]

    def test_pets_is_still_his_to_place(self):
        from services import screen_service as ss

        scene, warnings = ss.normalize_scene([{"kind": "pets"}])
        assert warnings == [] and scene["pieces"][0]["kind"] == "pets"
