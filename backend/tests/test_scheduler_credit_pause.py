"""Jobs and the pulse pause while the Claude credit is out."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from services import llm_spend as ls
from services import scheduler_service as ss

NOW = datetime(2026, 12, 3, 15, 0)   # Naive UTC, as the table stores it


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    ss._reset_for_tests()
    ls.reset_credit_state(process=True)
    monkeypatch.setattr(ls, "_now_utc", lambda: datetime.now(timezone.utc))
    yield
    ss._reset_for_tests()
    ls.reset_credit_state(process=True)


def _credit_out(monkeypatch):
    async def _none():
        return None

    async def _tell(*a, **k):
        return None

    monkeypatch.setattr(ls, "_open_told_episode", _none)
    monkeypatch.setattr(ls, "_tell_credit_out", _tell)
    ls.note_credit_exhausted()
    assert ls.credit_out()


async def _add(**kw):
    from services.database import ScheduledEventModel, async_session

    due = datetime.utcnow() - timedelta(minutes=1)
    row = ScheduledEventModel(description=kw.pop("description", "check the lamp listings"),
                              scheduled_at=due, next_fire_at=due, status="pending",
                              created_by=kw.pop("created_by", "edward"), fire_count=kw.pop("fire_count", 3),
                              last_result=kw.pop("last_result", "nothing new"), **kw)
    async with async_session() as s:
        s.add(row)
        await s.commit()
        await s.refresh(row)
        return row.id


async def _row(event_id):
    from services.database import ScheduledEventModel, async_session

    async with async_session() as s:
        return (await s.execute(select(ScheduledEventModel).where(ScheduledEventModel.id == event_id))).scalar_one()


@pytest.fixture
def dispatched(monkeypatch):
    out = []
    monkeypatch.setattr(ss, "_dispatch", lambda event: out.append(event.id))
    return out


@pytest.mark.integration
async def test_a_due_event_during_credit_out_is_not_fired_and_reads_paused(clean_db, monkeypatch, dispatched):
    eid = await _add(recurrence_pattern="0 * * * *")
    _credit_out(monkeypatch)
    await ss._process_due_events()
    await ss._process_due_events()
    assert dispatched == []
    row = await _row(eid)
    assert row.status == "paused"
    assert row.last_result.startswith("paused: credit")
    assert row.fire_count == 3


@pytest.mark.integration
async def test_on_recovery_a_paused_event_fires_once(clean_db, monkeypatch, dispatched):
    eid = await _add(recurrence_pattern="0 * * * *")
    _credit_out(monkeypatch)
    await ss._process_due_events()
    ls.clear_credit_out()
    await ss._process_due_events()
    await ss._process_due_events()
    assert dispatched == [eid]
    assert (await _row(eid)).status == "processing"


@pytest.mark.integration
async def test_a_restart_with_paused_rows_resumes_them(clean_db, monkeypatch, dispatched):
    eid = await _add()
    _credit_out(monkeypatch)
    await ss._process_due_events()
    ls.reset_credit_state(process=True)
    ss._reset_for_tests()                      # A fresh backend: nothing in memory says credit is out
    assert await ss._boot()
    await ss._process_due_events()
    assert dispatched == [eid]


@pytest.mark.integration
async def test_code_only_events_still_run_and_every_model_event_waits(clean_db, monkeypatch, dispatched):
    sweep = await _add(event_metadata=json.dumps({"type": "proactive_sweep"}), description="sweep")
    script = await _add(event_metadata=json.dumps({"type": "script_job", "command": "true"}), description="job")
    pulse = await _add(event_metadata=json.dumps({"type": "expression_pulse"}), description="pulse")
    owners = await _add(created_by="user", description="remind Ellis to call the vet")
    wake = await _add(event_metadata=json.dumps({"type": "mind_wake", "why": "follow up"}), description="wake")
    _credit_out(monkeypatch)
    await ss._process_due_events()
    assert sorted(dispatched) == sorted([sweep, script, pulse])
    assert (await _row(wake)).status == "paused"
    assert (await _row(owners)).status == "paused"     # The mirror hunt was Ellis's ask


def test_the_trigger_of_a_resumed_event_says_it_was_paused():
    event = SimpleNamespace(id="e1", description="hourly lamp check until Dec 6", scheduled_at=None,
                            recurrence_pattern="0 * * * *", created_at=None, fire_count=40,
                            last_fired_at=None, event_metadata=None,
                            last_result="paused: credit since 2026-11-28T09:00Z; before: nothing new; "
                                        "credit back 2026-12-12T20:20Z")
    text = ss.build_event_trigger(event, conversation_id="c1", now=NOW)
    assert "paused" in text and "credit" in text
    assert "end date" in text
    assert "nothing new" in text


# ------------------------------------------------------------ the pulse --

async def test_the_pulse_writes_at_most_one_row_an_hour_while_out(monkeypatch):
    from services import event_ledger, expression_service as es

    rows = []
    monkeypatch.setattr(event_ledger, "record_event", lambda **kw: rows.append(kw))

    async def _fallback(*a, **k):
        return None

    async def _no_signals():
        raise AssertionError("no signals are collected while credit is out")

    monkeypatch.setattr(es, "refresh_widget_expression", _fallback)
    monkeypatch.setattr(es, "collect_signals", _no_signals)
    clock = {"now": datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr(es, "_now_utc", lambda: clock["now"], raising=False)
    es._reset_credit_pause()
    _credit_out(monkeypatch)
    for _ in range(4):                          # An hour of */15 ticks
        out = await es.run_expression_pulse("cron")
        assert out["ok"] and out.get("skipped")
        clock["now"] += timedelta(minutes=15)
    assert len(rows) == 1
    assert rows[0]["kind"] == "decision" and rows[0]["outcome"] == "paused"
    clock["now"] += timedelta(minutes=1)
    await es.run_expression_pulse("cron")
    assert len(rows) == 2
    assert not [r for r in rows if r.get("outcome") == "failed"]
