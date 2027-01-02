"""``GET /api/health/spend?days=7``: what Edward spent (``claude``) and what it bought, counted from the
tables that record it."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from services import spend_report_service as sr


@pytest.mark.integration
async def test_build_spend_report_reads_the_tables(clean_db):
    from services.database import (
        async_session, TurnLogModel, LedgerEventModel, PushLogModel, DocumentModel, UserSignalModel,
    )

    now = datetime.utcnow()
    async with async_session() as s:
        s.add(TurnLogModel(id="t1", source="chat", started_at=now - timedelta(hours=1), outcome="completed",
                           memories_extracted=3, memories_used=2))
        s.add(LedgerEventModel(kind="mind", source="morning", outcome="acted"))
        s.add(LedgerEventModel(kind="mind", source="self", outcome="left_alone"))
        s.add(PushLogModel(source="mind", title="t", body="b", sent=1, opened_at=now))
        s.add(PushLogModel(source="mind", title="t", body="b", sent=1))
        s.add(DocumentModel(title="Edward: state", content="x"))
        s.add(UserSignalModel(kind="today_action"))
        await s.commit()

    report = await sr.build_spend_report(days=7)
    assert report["claude"]["provider"] == "anthropic" and report["claude"]["credit_out_episodes"] == []
    bought = report["bought"]
    assert bought["memories_extracted"] == 3 and bought["memories_used"] == 2
    assert bought["mind_wakes"] == {"acted": 1, "left_alone": 1}
    assert bought["pushes_sent"] == 2 and bought["pushes_opened"] == 1
    assert bought["documents_created"] == 1
    assert bought["signals"] == {"today_action": 1}


@pytest.mark.integration
async def test_the_route_answers(clean_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import spend

    app = FastAPI()
    app.include_router(spend.router, prefix="/api")
    with TestClient(app) as client:
        res = client.get("/api/health/spend?days=3")
    assert res.status_code == 200
    body = res.json()
    assert body["window_days"] == 3
    assert body["claude"]["credits"] and "bought" in body


def test_main_registers_the_spend_router_behind_auth():
    import inspect
    import main
    from middleware.auth import PUBLIC_ROUTES, PUBLIC_PREFIXES

    src = inspect.getsource(main)
    assert "spend.router" in src
    assert "/api/health/spend" not in PUBLIC_ROUTES
    assert not any("/api/health/spend".startswith(p) for p in PUBLIC_PREFIXES)
