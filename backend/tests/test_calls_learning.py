"""Learning from his calls."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from services import call_service as cs

TO = "+12015550100"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "xi_test_key")
    monkeypatch.setenv("ELEVENLABS_AGENT_ID", "agent_test_1")
    monkeypatch.setenv("ELEVENLABS_PHONE_NUMBER_ID", "phnum_test_1")
    sent = []

    async def fake_request(method, path, body=None):
        sent.append((method, path, body))
        return {"success": True, "conversation_id": f"conv_el_{len(sent)}", "callSid": f"CA{len(sent)}"}

    monkeypatch.setattr(cs, "_request", fake_request)
    return {"sent": sent}


async def _row(call_id):
    from sqlalchemy import select

    from services.database import CallModel, async_session

    async with async_session() as s:
        return (await s.execute(select(CallModel).where(CallModel.id == call_id))).scalars().first()


async def _call(created_at: datetime, **fields):
    from services.database import CallModel, async_session

    async with async_session() as s:
        row = CallModel(status=fields.pop("status", "done"), to_number=fields.pop("to_number", TO),
                        goal=fields.pop("goal", "ask if they are open till 11"), created_at=created_at, **fields)
        s.add(row)
        await s.commit()
        return row.id


# ------------------------------------------------- the result names it --

async def test_a_placed_call_names_its_full_id_on_the_first_line(clean_db, configured):
    from services.toolset import call as call_tool
    from services.toolset import policy as P

    with P.policy_scope(P.default_policy("chat")):
        out = await call_tool.call_impl(to=TO, goal="ask if they are open till 11")
    first, rest = out.split("\n", 1)
    call_id = cs.call_id_from_result(out)
    assert first == f"call #{call_id}"
    assert (await _row(call_id)) is not None
    assert rest.startswith(f"Calling {TO}")
    assert cs.call_id_from_result("Calling someone") is None


# ------------------------------------------------------- his --

async def test_review_stores_his_judgement_and_places_nothing(clean_db, configured):
    from services.toolset import call as call_tool
    from services.toolset import policy as P

    started = await cs.start_call(TO, "book a table for 4 on Saturday")
    configured["sent"].clear()
    with P.policy_scope(P.default_policy("mind")):
        out = await call_tool.call_impl(action="review", call_id=started["call_id"][:8], goal_met=False,
                                        lesson="I spoke over the host twice; wait for them to finish.")
    assert configured["sent"] == []
    row = await _row(started["call_id"])
    assert row.goal_met is False
    assert row.lesson == "I spoke over the host twice; wait for them to finish."
    assert row.reviewed_at is not None
    assert "skills/calls/SKILL.md" in out


async def test_review_accepts_strings_and_an_unknown_call_is_a_tool_error(clean_db, configured):
    from services.toolset import call as call_tool
    from services.toolset.result import ToolFailure

    started = await cs.start_call(TO, "g")
    await call_tool.call_impl(action="review", call_id=started["call_id"], goal_met="true", lesson="")
    assert (await _row(started["call_id"])).goal_met is True
    with pytest.raises(ToolFailure):
        await call_tool.call_impl(action="review", call_id="nope-nope", goal_met=True)
    with pytest.raises(ToolFailure):
        await call_tool.call_impl(action="dance")


async def test_review_works_under_guardrails_even_where_calling_would_not(clean_db, configured, monkeypatch):
    from services.toolset import call as call_tool
    from services.toolset import policy as P

    started = await cs.start_call(TO, "g")
    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")
    with P.policy_scope(P.TurnPolicy(source="ping", third_party=True)):
        await call_tool.call_impl(action="review", call_id=started["call_id"], goal_met=True)
    assert (await _row(started["call_id"])).goal_met is True


def test_a_review_is_internal_not_a_reach():
    from services import thought_journal as tj
    from services.toolset import names

    args = {"action": "review", "call_id": "abcd1234", "goal_met": True}
    assert names.tier("call", args) == "internal"
    assert not names.reaches_people("call", args)
    assert names.tier("call", {"to": TO, "goal": "g"}) == "outward"
    assert names.reaches_people("call", {"to": TO, "goal": "g"})
    a = {"name": "call", "args": args, "ok": True, "result": "Noted on call abcd1234."}
    assert not tj.reached_someone([a])
    assert tj.describe_action(a).startswith("Reviewed call abcd1234")


def test_the_follow_up_asks_him_to_judge_it_with_the_full_id():
    row = {"id": "0123abcd-0000-4000-8000-000000000000", "status": "done", "call_result": "answered",
           "to_number": TO, "goal": "book a table", "duration_s": 90, "summary": "Booked for 7 pm."}
    text = cs.followup_text(row)
    assert 'call(action="review", call_id="0123abcd-0000-4000-8000-000000000000"' in text
    assert "skills/calls/SKILL.md" in text
    assert "goal" in text
    assert "ask owner" not in text.lower() and "grade" not in text.lower()
    failed = cs.followup_text({**row, "status": "failed", "call_result": "no_answer"})
    assert 'action="review"' not in failed  # Nothing to judge on a call that never connected


def test_the_manual_line_for_call_mentions_review_and_stays_one_line():
    from services.toolset import manual

    for text in (manual.TOOL_MANUAL, manual.FREE_TOOL_MANUAL):
        [line] = [ln for ln in text.splitlines() if ln.startswith("- call")]
        assert "review" in line and len(line) < 220


# ------------------------------------------------------- the --

@pytest.fixture
def api():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from routers import calls

    app = FastAPI()
    app.include_router(calls.router, prefix="/api")

    async def _req(method, path, **kw):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost:8000") as c:
            return await c.request(method, path, **kw)

    return _req


async def test_the_list_and_detail_carry_the_review(clean_db, configured, api):
    from services.toolset import call as call_tool

    started = await cs.start_call(TO, "g")
    cid = started["call_id"]
    await call_tool.call_impl(action="review", call_id=cid, goal_met=True, lesson="Confirm the time back.")
    [item] = (await api("GET", "/api/calls")).json()["calls"]
    assert item["goal_met"] is True and "verdict" not in item
    body = (await api("GET", f"/api/calls/{cid}")).json()
    assert body["goal_met"] is True and body["lesson"] == "Confirm the time back."
    assert body["reviewed_at"].endswith("Z")


# ------------------------------------------------- the Sunday --

NOW = datetime(2026, 12, 20, 9, 0)  # A Sunday


def test_the_week_block_counts_and_names_what_went_badly():
    rows = [
        {"id": "a" * 36, "created_at": NOW - timedelta(days=1), "status": "done", "call_result": "answered",
         "to_number": TO, "goal": "book a table", "duration_s": 120, "cost_usd": 0.2, "goal_met": True,
         "summary": "Booked.", "lesson": None},
        {"id": "b" * 36, "created_at": NOW - timedelta(days=2), "status": "done", "call_result": "answered",
         "to_number": TO, "goal": "confirm the dentist", "duration_s": 60, "cost_usd": 0.1, "goal_met": False,
         "summary": "They could not find Ellis.", "lesson": "Give his date of birth."},
        {"id": "c" * 36, "created_at": NOW - timedelta(days=3), "status": "done", "call_result": "voicemail",
         "to_number": TO, "goal": "ask hours", "duration_s": 30, "cost_usd": 0.05, "goal_met": None,
         "summary": "Left a message.", "lesson": None},
        {"id": "d" * 36, "created_at": NOW - timedelta(days=3), "status": "failed", "call_result": "no_answer",
         "to_number": TO, "goal": "g", "duration_s": None, "cost_usd": None, "goal_met": None},
        {"id": "e" * 36, "created_at": NOW - timedelta(days=4), "status": "failed", "call_result": "error",
         "to_number": TO, "goal": "g", "duration_s": None, "cost_usd": None, "goal_met": None},
    ]
    text = "\n".join(cs.week_review_lines(rows))
    assert "5 placed" in text and "2 answered" in text and "1 voicemail" in text
    assert "1 no answer" in text and "1 failed" in text
    assert "goal met 1" in text and "not met 1" in text and "unreviewed 1" in text
    assert "They could not find Ellis." in text and "Give his date of birth." in text  # Not met
    assert "Left a message." not in text and "Booked." not in text  # Nothing said they went badly
    assert "skills/calls/SKILL.md" in text
    assert cs.week_review_lines([]) == []


def test_the_week_block_is_capped():
    rows = [{"id": f"{i:036d}", "created_at": NOW - timedelta(hours=i), "status": "done", "call_result": "answered",
             "to_number": TO, "goal": "g " * 200, "duration_s": 60, "cost_usd": 0.1, "goal_met": False,
             "summary": "s " * 400, "lesson": "l " * 300} for i in range(40)]
    assert len("\n".join(cs.week_review_lines(rows))) <= cs.WEEK_REVIEW_MAX_CHARS


def test_only_sundays_nightly_carries_the_calls_block():
    from services import mind_service as ms

    block = ["Your calls this week (counted by your code):", "  3 placed"]
    for now, reason, shown in ((NOW, "nightly", True), (NOW - timedelta(days=1), "nightly", False),
                               (NOW, "free", False)):
        base = dict(now=now, last_wake_at=now - timedelta(hours=4), attention={}, messages=[], calendar=[],
                    board="", notes="", pushes="", thoughts=[], actions=[], surfaces={},
                    calls_week=block)
        assert ("Your calls this week" in ms.render_pack(ms.MindPack(reason=reason, **base))) is shown


async def test_the_week_source_reads_the_last_seven_days(clean_db):
    await _call(NOW - timedelta(days=1), call_result="answered", duration_s=60, goal_met=True)
    await _call(NOW - timedelta(days=9), call_result="answered", duration_s=60)
    lines = await cs.week_review_source(NOW)
    assert "1 placed" in "\n".join(lines)


# ---------------------------------------------------- the calls skill --

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDWARD_HOME", str(tmp_path / "edward-home"))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / "computer"))
    from services.computer import home as home_mod

    home_mod.ensure_home()
    return tmp_path / "edward-home"


def test_the_calls_skill_is_seeded_once_and_then_his(home):
    from services import loops_seed

    loops_seed.seed_files()
    skill = home / "skills" / "calls" / "SKILL.md"
    text = skill.read_text()
    assert text == loops_seed.CALLS_SKILL_TEXT
    for fact in ("AI assistant", "card", "voicemail", "Resy", "Lessons"):
        assert fact in text
    assert (home / "SKILLS.md").read_text().count("skills/calls/SKILL.md") == 1
    skill.write_text(text + "\n- Wait a beat after they stop.\n")
    loops_seed.seed_files()
    assert "Wait a beat" in skill.read_text()
    assert (home / "SKILLS.md").read_text().count("skills/calls/SKILL.md") == 1


# ----------------------------------------------------- Today's did row --

def test_a_finished_call_today_is_a_what_i_did_row_linking_to_it():
    from datetime import timezone

    from services import today_service as ts

    now = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)
    calls = [{"id": "c1", "status": "done", "call_result": "answered", "to_number": TO, "goal": "ask hours",
              "summary": "Open till midnight.", "ended_at": "2026-12-20T19:00:00Z"},
             {"id": "c2", "status": "ringing", "to_number": TO, "goal": "g", "ended_at": None},
             {"id": "c3", "status": "done", "to_number": TO, "goal": "old", "ended_at": "2026-12-18T19:00:00Z"}]
    feed = ts.compose_today(ts.TodayInputs(calls=calls), now=now, tz_name="UTC")
    rows = [d for d in feed["did"] if d.get("kind") == "call"]
    assert [r["id"] for r in rows] == ["call:c1"]
    assert rows[0]["href"] == "/settings/calls?call=c1"
    assert "Open till midnight." in rows[0]["detail"]
    assert TO in rows[0]["title"]
