"""Goals of his own."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services import mind_service as ms
from services import pursuit_logic as pl

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


def _p(pid, title, *, owner="owner", notes=(), due=False, status="active", result=None, closed_at=None,
       spent=0.0, budget=10.0):
    return pl.Pursuit(id=pid, title=title, goal=f"{title}, done", notes=list(notes), owner=owner,
                      status=status, result=result, closed_at=closed_at, spent_usd=spent, budget_usd=budget,
                      created_by="edward",
                      next_check_at=NOW - timedelta(minutes=5) if due else NOW + timedelta(hours=20),
                      last_check_at=NOW - timedelta(days=1), checks=2)


def _pack(**kw):
    base = dict(now=NOW, reason="free", last_wake_at=NOW - timedelta(hours=4), attention={}, messages=[],
                calendar=[], board="", notes="", pushes="", thoughts=[], actions=[], surfaces={},
                budget={"wake_usd": 10.0, "day_left_usd": 4.2, "day_cap_usd": 6.0})
    base.update(kw)
    return ms.MindPack(**base)


# ---------------------------------------------------------------- the model --

@pytest.mark.unit
def test_a_pursuit_is_owners_unless_it_is_his_own():
    assert pl.Pursuit(id="a", title="t", goal="g").owner == "owner"
    assert pl.is_own(_p("a", "Rive faces", owner="edward")) is True
    assert pl.is_own(_p("b", "Dana's lease answer")) is False


@pytest.mark.unit
def test_his_own_goal_reads_as_his_on_today():
    mine = pl.today_card(_p("a", "Draw the cats for the hub", owner="edward"), NOW)
    assert mine["mine"] is True and mine["goal"] == "For myself: Draw the cats for the hub, done"
    owners = pl.today_card(_p("b", "Dana's lease answer"), NOW)
    assert owners["mine"] is False and owners["goal"] == "Dana's lease answer, done"


# ----------------------------------------------------------------- the pack --

@pytest.mark.unit
def test_the_free_pack_leads_with_his_own_goals_and_what_he_made():
    own = _p("g1", "Learn Rive state machines", owner="edward", notes=["[Dec 19] made a blink"], spent=1.25,
             budget=5.0)
    owners = _p("b1", "Dana's lease answer", notes=["[Dec 18] asked Dana"])
    made = _p("g0", "A cat-feeding chart for the hub", owner="edward", status="done",
              result="hub/pets shows it; Ellis used it twice", closed_at=NOW - timedelta(days=3))
    text = ms.render_pack(_pack(pursuits_open=[own, owners], own_closed=[made],
                                made=["  projects/rive-faces (changed 1d ago)"],
                                wishes=["A weather widget"], thoughts=[]))
    order = ["Your own time:", "Your own goals", "Learn Rive state machines", "made a blink",
             "What you made lately", "A cat-feeding chart for the hub", "Ellis used it twice",
             "projects/rive-faces (changed 1d ago)", "Your loops, open", "Dana's lease answer",
             "Open intentions", "Your wishlist"]
    at = [text.index(s) for s in order]
    assert at == sorted(at), list(zip(order, at))
    # His goal is not listed again among the loops he keeps for Ellis.
    assert text.count("[g1]") == 1
    # The money is a fact.
    assert "$1.25 of $5.00" in text
    assert "budget is a fact, not a stop" in text and "Ellis's reserve" not in text


@pytest.mark.unit
def test_with_no_goal_of_his_own_the_free_pack_has_room_for_one():
    text = ms.render_pack(_pack(pursuits_open=[_p("b1", "Dana's lease answer")]))
    head = text[text.index("Your own goals"):]
    assert "none open" in head
    assert 'pursue(action="start_own"' in head
    for idea in ("learn", "the house", "a skill", "running joke", "~/edward-home/projects"):
        assert idea in head, idea
    assert "its budget is a fact, not a stop" in head and "Ellis's reserve" not in head
    # An invitation, never a quota.
    for word in ("must", "should", "at least"):
        assert word not in head.split("\n\n")[0].lower(), word


@pytest.mark.unit
def test_a_due_goal_of_his_own_says_it_is_his():
    lines = "\n".join(pl.pack_lines([_p("g1", "Learn Rive state machines", owner="edward", due=True)], [], NOW))
    assert "[g1] Learn Rive state machines (your own)" in lines
    owners = "\n".join(pl.pack_lines([_p("b1", "Dana's lease answer", due=True)], [], NOW))
    assert "(your own)" not in owners


@pytest.mark.unit
@pytest.mark.parametrize("reason", ["mention", "speak", "nightly", "pursuit"])
def test_only_free_time_leads_with_his_goals(reason):
    text = ms.render_pack(_pack(reason=reason, pursuits_open=[_p("g1", "Learn Rive", owner="edward")]))
    assert "Your own goals" not in text
    # Every wake still sees the loop, marked as his.
    assert "Learn Rive" in text


@pytest.mark.unit
def test_made_lately_lists_projects_newest_first_with_their_age(tmp_path):
    import os

    projects = tmp_path / "projects"
    (projects / "old-thing").mkdir(parents=True)
    (projects / "rive-faces").mkdir()
    (projects / ".hidden").mkdir()
    old = (NOW - timedelta(days=40)).timestamp()
    os.utime(projects / "old-thing", (old, old))
    new = (NOW - timedelta(hours=26)).timestamp()
    os.utime(projects / "rive-faces", (new, new))
    lines = ms.made_lately_lines(tmp_path, NOW)
    assert lines == ["  projects/rive-faces (changed 1d ago)"]


# ------------------------------------------------------------------- today --

@pytest.mark.unit
def test_a_goal_of_his_finished_today_is_a_what_i_did_row():
    from services import pursuit_service as ps
    from services import today_service as ts

    done = ps.public(_p("g0", "A cat-feeding chart for the hub", owner="edward", status="done",
                        result="hub/pets shows it", closed_at=NOW - timedelta(hours=2)), NOW)
    owners = ps.public(_p("b0", "Dana's lease answer", status="done", result="she said yes",
                        closed_at=NOW - timedelta(hours=2)), NOW)
    feed = ts.compose_today(ts.TodayInputs(pursuits=[done, owners]), now=NOW, tz_name="America/Chicago")
    rows = [d for d in feed["did"] if d["kind"] == "own_goal"]
    assert len(rows) == 1
    assert rows[0]["title"] == "Finished something of my own: A cat-feeding chart for the hub"
    assert rows[0]["detail"] == "hub/pets shows it"
    # A closed one is history, never "working on".
    assert all(w["status"] in ("active", "paused") for w in feed["working_on"])


# ---------------------------------------------------------------- database --

async def test_start_own_makes_a_goal_of_his_and_start_stays_owners(clean_db):
    from services import pursuit_service as ps
    from services.toolset.pursue import pursue_impl

    out = await pursue_impl(action="start_own", title="Learn Rive state machines",
                            goal="a blinking Edward I drew myself on /screen", every_hours=24, budget_usd=5)
    assert "your own" in out.lower()
    mine = [p for p in await ps.list_pursuits() if p.title == "Learn Rive state machines"][0]
    assert mine.owner == "edward" and mine.created_by == "edward" and mine.budget_usd == 5.0
    await pursue_impl(action="start", title="Dana's lease answer", goal="Dana answers", every_hours=6)
    owners = [p for p in await ps.list_pursuits() if p.title == "Dana's lease answer"][0]
    assert owners.owner == "owner"
    listing = await pursue_impl(action="list")
    assert "Learn Rive state machines (yours)" in listing and "Dana's lease answer (yours)" not in listing


async def test_his_own_closed_goals_are_read_back_for_the_pack(clean_db):
    from services import pursuit_service as ps

    p = await ps.start(title="A cat chart", goal="on the hub", owner="edward", created_by="edward")
    await ps.close(p.id, status="done", result="hub/pets shows it", by="edward")
    q = await ps.start(title="Dana", goal="answers", created_by="edward")
    await ps.close(q.id, status="done", result="yes", by="edward")
    got = await ps.recent_own_closed(days=30)
    assert [x.title for x in got] == ["A cat chart"]
    assert got[0].closed_at is not None and got[0].result == "hub/pets shows it"


async def test_init_db_adds_owner_in_place_and_old_rows_are_owners(clean_db):
    from sqlalchemy import text

    from services import database
    from services import pursuit_service as ps

    async with database.engine.begin() as conn:
        await conn.execute(text("ALTER TABLE pursuits DROP COLUMN IF EXISTS owner"))
        await conn.execute(text(
            "INSERT INTO pursuits (id, created_at, created_by, title, goal, status, cadence_seconds, "
            "checks, max_checks, budget_usd, spent_usd, notes_json) VALUES "
            "('old-o', now(), 'edward', 'Dana', 'answers', 'active', 0, 1, 200, 10, 0, '[]')"))
    try:
        await database.init_db()
        got = await ps.get("old-o")
        assert got.owner == "owner"
    finally:
        await database.init_db()


async def test_the_free_pack_collects_his_goals_and_what_he_made(clean_db, monkeypatch, tmp_path):
    from services import pursuit_service as ps

    monkeypatch.setenv("EDWARD_HOME", str(tmp_path))
    (tmp_path / "projects" / "rive-faces").mkdir(parents=True)
    p = await ps.start(title="A cat chart", goal="on the hub", owner="edward", created_by="edward")
    await ps.close(p.id, status="done", result="hub/pets shows it", by="edward")
    closed, made = await ms._own_goals_source(datetime.now(timezone.utc))
    assert [x.title for x in closed] == ["A cat chart"]
    assert any("projects/rive-faces" in m for m in made)
