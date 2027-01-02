"""``GET /api/health/spend`` → ``claude.period``: where this grant period's money went, by label."""

from __future__ import annotations

from datetime import datetime

import pytest


def test_period_start_is_local_midnight_as_naive_utc():
    from routers import spend

    assert spend.local_midnight_utc("2026-12-11", "America/Chicago") == datetime(2026, 12, 11, 6, 0)
    # A bad zone falls back to UTC rather than raising.
    assert spend.local_midnight_utc("2026-12-11", "Not/AZone") == datetime(2026, 12, 11, 0, 0)


def test_attach_period_skips_a_block_without_a_period_start():
    from routers import spend

    report = {"claude": {"error": "boom", "credits": {"note": "x"}}}
    out = spend.period_plan(report)
    assert out is None


def test_period_plan_reads_the_grant_start_and_zone():
    from routers import spend

    report = {"claude": {"timezone": "America/Chicago", "credits": {"period_start": "2026-12-11"}}}
    assert spend.period_plan(report) == ("2026-12-11", "America/Chicago", datetime(2026, 12, 11, 6, 0))


@pytest.mark.integration
async def test_period_by_purpose_counts_from_local_midnight(clean_db):
    from routers import spend
    from services.database import async_session, LLMCallModel

    async with async_session() as s:
        s.add(LLMCallModel(created_at=datetime(2026, 12, 11, 5, 30), purpose="mind:free", cost_usd=5))
        s.add(LLMCallModel(created_at=datetime(2026, 12, 11, 6, 30), purpose="mind:free", cost_usd=1.25))
        s.add(LLMCallModel(created_at=datetime(2026, 12, 15, 18, 0), purpose="pulse", cost_usd=0.5))
        s.add(LLMCallModel(created_at=datetime(2026, 12, 15, 18, 5), purpose="pulse", cost_usd=2))
        s.add(LLMCallModel(created_at=datetime(2026, 12, 15, 18, 6), purpose=None, cost_usd=0.1))
        await s.commit()

    got = await spend.period_by_purpose(datetime(2026, 12, 11, 6, 0))
    assert list(got) == ["pulse", "mind:free", "unknown"]          # Dearest first
    assert got["pulse"] == {"calls": 2, "cost_usd": 2.5}
    assert got["mind:free"] == {"calls": 1, "cost_usd": 1.25}


@pytest.mark.integration
async def test_the_route_carries_the_period(clean_db, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from routers import spend
    from services.database import async_session, LLMCallModel

    async with async_session() as s:
        s.add(LLMCallModel(created_at=datetime(2026, 12, 12, 12, 0), purpose="turn:chat", cost_usd=0.75))
        await s.commit()

    async def fake_report(days):
        return {"window_days": days,
                "claude": {"timezone": "America/Chicago", "credits": {"period_start": "2026-12-11"}}}

    monkeypatch.setattr(spend, "build_spend_report", fake_report)
    app = FastAPI()
    app.include_router(spend.router, prefix="/api")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        body = (await client.get("/api/health/spend?days=30")).json()
    period = body["claude"]["period"]
    assert period["start"] == "2026-12-11"
    assert period["timezone"] == "America/Chicago"
    assert period["by_purpose"]["turn:chat"] == {"calls": 1, "cost_usd": 0.75}


@pytest.mark.integration
async def test_the_route_stands_when_the_period_cannot_be_read(clean_db, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from routers import spend

    async def fake_report(days):
        return {"window_days": days,
                "claude": {"timezone": "America/Chicago", "credits": {"period_start": "2026-12-11"}}}

    async def broken(_start):
        raise RuntimeError("db gone")

    monkeypatch.setattr(spend, "build_spend_report", fake_report)
    monkeypatch.setattr(spend, "period_by_purpose", broken)
    app = FastAPI()
    app.include_router(spend.router, prefix="/api")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        res = await client.get("/api/health/spend?days=7")
    assert res.status_code == 200
    claude = res.json()["claude"]
    assert "period" not in claude
    assert "db gone" in claude["period_error"]
