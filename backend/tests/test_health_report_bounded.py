"""``GET /api/health/report`` is what the watchdog and the deploy canary read (``scripts/release.py``: 60
s): no one section may block it."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from services import health_report_service as hr

pytestmark = pytest.mark.integration


async def _forever(*_a, **_k):
    await asyncio.Event().wait()


@pytest.fixture
def short_sections(monkeypatch):
    monkeypatch.setenv("EDWARD_HEALTH_SECTION_TIMEOUT_S", "0.5")


async def _bounded_build(days=1, limit=8.0):
    t0 = time.monotonic()
    rep = await asyncio.wait_for(hr.build_report(days=days), limit)
    return rep, time.monotonic() - t0


async def test_a_hung_async_section_is_reported_unavailable(clean_db, short_sections, monkeypatch):
    from services import llm_spend

    monkeypatch.setattr(hr, "proactivity_section", _forever)
    monkeypatch.setattr(hr, "email_section", _forever)
    monkeypatch.setattr(llm_spend, "claude_block", _forever)
    rep, took = await _bounded_build()
    assert took < 5.0
    assert "timed out" in rep["proactivity"]["error"] and rep["proactivity"]["verdict"] == "unknown"
    assert "timed out" in rep["email"]["error"] and rep["email"]["verdict"] == "unknown"
    assert "timed out" in rep["spend"]["claude"]["error"]
    assert set(rep["unavailable"]) >= {"proactivity", "email", "spend"}
    # The rest of the report is still there.
    assert "turns" in rep and "storage" in rep and "config" in rep and "pings" in rep


async def test_a_hung_calendar_helper_never_holds_the_report(clean_db, short_sections, monkeypatch):
    release = threading.Event()

    def _stuck():
        release.wait(10)
        return {"source": "late"}

    monkeypatch.setattr(hr, "calendar_section", _stuck)
    try:
        rep, took = await _bounded_build()
    finally:
        release.set()
    assert took < 5.0
    assert "timed out" in rep["calendar"]["error"]
    assert "calendar" in rep["unavailable"]


async def test_hung_ledgers_still_answer_with_the_rest(clean_db, short_sections, monkeypatch):
    from services import user_signals_service as us

    monkeypatch.setattr(hr, "ledger_rows", _forever)
    monkeypatch.setattr(us, "recent_signals", _forever)
    rep, took = await _bounded_build()
    assert took < 5.0
    assert {"ledgers", "signals"} <= set(rep["unavailable"])
    assert "timed out" in rep["ledgers"]["error"]
    # A dead ledger must not look like a quiet week: the report says so, and the sections that could answer
    # did.
    assert "config" in rep and "pings" in rep and "spend" in rep


async def test_a_healthy_report_has_nothing_unavailable(clean_db):
    rep, _took = await _bounded_build(limit=60.0)
    assert rep["unavailable"] == []
    assert "turns" in rep and "storage" in rep and "llm_calls" in rep["storage"]


async def test_sections_run_side_by_side_not_one_after_another(clean_db, short_sections, monkeypatch):
    """Ten slow sections must cost one timeout, not ten: the canary's curl gives the whole report 60 s."""
    from services import llm_spend
    from services.pings import hooks as pings_hooks

    for name in ("proactivity_section", "email_section"):
        monkeypatch.setattr(hr, name, _forever)
    monkeypatch.setattr(llm_spend, "claude_block", _forever)
    monkeypatch.setattr(pings_hooks, "report", _forever)
    monkeypatch.setattr(hr, "ledger_rows", _forever)
    rep, took = await _bounded_build()
    assert took < 2.0, f"sections ran one after another ({took:.1f} s)"
    assert {"proactivity", "email", "spend", "pings", "ledgers"} <= set(rep["unavailable"])


def test_the_section_timeout_is_short_and_overridable(monkeypatch):
    monkeypatch.delenv("EDWARD_HEALTH_SECTION_TIMEOUT_S", raising=False)
    assert 1.0 <= hr.section_timeout_s() <= 20.0
    monkeypatch.setenv("EDWARD_HEALTH_SECTION_TIMEOUT_S", "3")
    assert hr.section_timeout_s() == 3.0
    monkeypatch.setenv("EDWARD_HEALTH_SECTION_TIMEOUT_S", "junk")
    assert 1.0 <= hr.section_timeout_s() <= 20.0


async def test_a_slow_database_size_keeps_the_ledgers_sizes(clean_db, monkeypatch):
    """A slow database size never holds the report."""
    monkeypatch.setattr(hr, "DATABASE_SIZE_SQL", "SELECT (pg_sleep(20) IS NULL)::int")
    monkeypatch.setattr(hr, "DATABASE_SIZE_TIMEOUT_MS", 300)
    t0 = time.monotonic()
    storage = await asyncio.wait_for(hr.storage_section(), 10)
    assert time.monotonic() - t0 < 5.0
    assert "llm_calls" in storage and "turn_log" in storage
    assert "database" not in storage and "statement timeout" in storage["database_error"]
    assert "error" not in storage
