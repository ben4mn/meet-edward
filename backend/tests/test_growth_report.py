"""Measure growth, not compliance."""

from __future__ import annotations

import json
import types
from datetime import datetime, timedelta, timezone

import pytest

NOW = datetime(2026, 10, 25, 18, 0, tzinfo=timezone.utc)


@pytest.mark.unit
def test_compose_growth_splits_this_week_from_last():
    from services.outcomes import Act, Signals, compose_growth

    d = lambda days: NOW - timedelta(days=days)  # noqa: E731
    wakes = [
        {"at": d(1), "outcome": "acted", "tools": ["web_search", "browser"]},
        {"at": d(2), "outcome": "left_alone", "tools": ["memory"]},
        {"at": d(3), "outcome": "acted", "tools": ["web_search", "tell_owner"]},
        {"at": d(9), "outcome": "acted", "tools": ["memory"]},
        {"at": d(10), "outcome": "left_alone", "tools": []},
    ]
    sends = [d(1), d(8), d(12)]
    pairs = [(Act(kind="push", at=d(1), what="a"), Signals(push_opened_at=d(1))),
             (Act(kind="note", at=d(4), what="b"), Signals()),
             (Act(kind="note", at=d(9), what="c"), Signals())]
    g = compose_growth(wakes=wakes, sends=sends, pairs=pairs, skills_count=3, skills_new=1,
                       playbook_updated_at=datetime(2026, 10, 24, 3, 10), now=NOW)
    assert g["this_week"] == {"own_wakes": 3, "acted": 2, "distinct_tools": 4, "purposeful_sends": 1,
                              "acts": 2, "used": 1, "passed": 1, "seen": 0, "waiting": 0}
    assert g["last_week"] == {"own_wakes": 2, "acted": 1, "distinct_tools": 1, "purposeful_sends": 2,
                              "acts": 1, "used": 0, "passed": 1, "seen": 0, "waiting": 0}
    assert g["skills"] == {"count": 3, "new_this_week": 1}
    assert g["playbook_updated_at"] == "2026-10-24T03:10:00Z"
    assert "verdict" not in g and "alarm" not in json.dumps(g)


@pytest.mark.unit
def test_compose_growth_with_nothing_is_zeros_not_an_alarm():
    from services.outcomes import compose_growth

    g = compose_growth(wakes=[], sends=[], pairs=[], skills_count=0, skills_new=0, playbook_updated_at=None, now=NOW)
    assert g["this_week"]["acted"] == 0 and g["playbook_updated_at"] is None


@pytest.mark.unit
async def test_proactivity_section_carries_growth_and_survives_it_failing(monkeypatch):
    from services import health_report_service as hr, outcomes
    from tests.policy_fakes import fake_module

    async def proactivity_report(days=7):
        return {"mode": "notice", "verdict": "ok"}

    fake = types.ModuleType("services.noticing_service")
    fake.proactivity_report = proactivity_report
    fake_module(monkeypatch, "services.noticing_service", fake)

    async def growth(now=None):
        return {"this_week": {"acted": 2}}

    monkeypatch.setattr(outcomes, "growth", growth)
    assert (await hr.proactivity_section(7))["growth"] == {"this_week": {"acted": 2}}

    async def broken(now=None):
        raise RuntimeError("ledger down")

    monkeypatch.setattr(outcomes, "growth", broken)
    out = await hr.proactivity_section(7)
    assert out["verdict"] == "ok" and "ledger down" in out["growth"]["error"]


@pytest.mark.integration
async def test_growth_reads_the_ledger_skills_and_playbook(clean_db, tmp_path, monkeypatch):
    from services import outcomes
    from services.database import LedgerEventModel, async_session
    from services.document_service import Document, save_document
    from services.mind_service import wake_ledger_detail

    monkeypatch.setenv("EDWARD_HOME", str(tmp_path))
    (tmp_path / "skills" / "loops").mkdir(parents=True)
    (tmp_path / "skills" / "kayak.md").write_text("# Kayak")
    (tmp_path / "skills" / "loops" / "SKILL.md").write_text("# Loops")
    (tmp_path / "skills" / "loops" / "notes.md").write_text("not a skill of its own")
    now = datetime.now(timezone.utc)
    naive = now.replace(tzinfo=None)
    async with async_session() as s:
        s.add(LedgerEventModel(kind="mind", source="free", outcome="acted", created_at=naive - timedelta(days=1),
                               detail_json=json.dumps(wake_ledger_detail([{"n": "web_search", "ok": True},
                                                                          {"n": "browser"}, {"n": "browser"}]))))
        s.add(LedgerEventModel(kind="mind", source="speak", outcome="acted", created_at=naive - timedelta(days=1),
                               detail_json=json.dumps(wake_ledger_detail([{"n": "tell_owner"}]))))
        s.add(LedgerEventModel(kind="reach", source="purpose", outcome="sent", ref_id="+1555",
                               created_at=naive - timedelta(days=2), detail_json="{}"))
        await s.commit()
    await save_document(Document(id=None, title="Edward: playbook", content="lessons", tags="playbook,self"))
    g = await outcomes.growth(now)
    assert g["this_week"]["own_wakes"] == 1 and g["this_week"]["acted"] == 1
    assert g["this_week"]["distinct_tools"] == 2 and g["this_week"]["purposeful_sends"] == 1
    assert g["skills"] == {"count": 2, "new_this_week": 2}, "a folder with a SKILL.md is a skill too"
    assert g["playbook_updated_at"] is not None
