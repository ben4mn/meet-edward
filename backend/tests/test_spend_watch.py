"""Money warnings' plumbing: switched off, off Claude, a healthy balance, an unreadable one, and a bug that
must not pass for a transient."""

from __future__ import annotations

import pytest

from services import spend_watch

pytestmark = pytest.mark.unit


class _Reach:
    def __init__(self):
        self.calls = []

    async def tell_owner(self, message, title=None, urgent=False, link=None, *, origin=None, dedupe_key=None, **kw):
        self.calls.append({"message": message, "dedupe_key": dedupe_key})
        return "pushed"

    async def delivered_within(self, key, hours=24):
        return False


def _wire(monkeypatch, spent=1.0, remaining=120.0):
    from services import llm_spend, reach_service

    monkeypatch.setenv("EDWARD_SPEND_ALERTS", "on")

    async def _spent(now=None, *, fresh=False):
        return spent

    async def _status(now=None):
        return {"remaining_usd": remaining, "days_left": 30.0, "period_start": "2026-12-11"}

    async def _top(now=None, limit=3):
        return []

    monkeypatch.setattr(llm_spend, "spent_today", _spent)
    monkeypatch.setattr(llm_spend, "credits_status", _status)
    monkeypatch.setattr(spend_watch, "top_spenders", _top)
    r = _Reach()
    monkeypatch.setattr(reach_service, "tell_owner", r.tell_owner)
    monkeypatch.setattr(reach_service, "delivered_within", r.delivered_within)
    return r


async def test_disabled_skips(monkeypatch):
    r = _wire(monkeypatch, spent=100.0, remaining=1.0)
    monkeypatch.setenv("EDWARD_SPEND_ALERTS", "off")
    out = await spend_watch.check()
    assert out.get("skipped") == "disabled" and r.calls == []


async def test_a_healthy_balance_reports_no_error_and_says_nothing(monkeypatch):
    r = _wire(monkeypatch)
    out = await spend_watch.check()
    assert "error" not in out.get("credits", {}), out
    assert out["credits"]["remaining_usd"] == 120.0 and out["credits"]["alerted"] is None
    assert out["pace"]["alerted"] is None and r.calls == []


async def test_an_unreadable_balance_still_runs_the_pace_warning(monkeypatch):
    from services import llm_spend

    async def _boom(now=None):
        raise RuntimeError("asyncpg: connection refused")

    r = _wire(monkeypatch, spent=50.0)
    monkeypatch.setattr(llm_spend, "credits_status", _boom)
    out = await spend_watch.check()
    assert out["credits"] == {"error": "RuntimeError"}
    assert out["pace"]["alerted"] is True and len(r.calls) == 1


async def test_a_bug_in_the_floor_check_is_not_disguised_as_a_transient(monkeypatch):
    from services import llm_spend

    async def _wrong_shape(now=None):
        return "not a dict"               # .get() -> AttributeError

    _wire(monkeypatch)
    monkeypatch.setattr(llm_spend, "credits_status", _wrong_shape)
    out = await spend_watch.check()
    assert out == {"error": "AttributeError", "bug": True}


async def test_a_transient_is_not_marked_as_a_bug(monkeypatch):
    from services import llm_spend

    _wire(monkeypatch)

    async def _boom(now=None, *, fresh=False):
        raise RuntimeError("asyncpg: connection refused")

    monkeypatch.setattr(llm_spend, "spent_today", _boom)
    out = await spend_watch.check()
    assert out == {"error": "RuntimeError"}
