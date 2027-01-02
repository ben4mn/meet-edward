"""The pack teaches by what came of things."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.test_mind_service import NOW, _pack


def _pairs():
    from services.outcomes import Act, Signals

    return [(Act(kind="push", at=NOW - timedelta(hours=3), what="Beach dinners", source="free"),
             Signals(push_opened_at=NOW - timedelta(hours=2)))]


@pytest.mark.unit
def test_outcomes_lead_what_you_did_lately():
    from services.mind_service import render_pack

    text = render_pack(_pack(outcomes=_pairs(), week={}))
    assert "verdict" not in text.lower()
    section = text[text.index("What you did lately and what came of it:"):]
    assert "\"Beach dinners\" — they opened it" in section


@pytest.mark.unit
def test_the_playbook_follows_the_state_document():
    from services.mind_service import PLAYBOOK_DOC_TITLE, render_pack

    assert PLAYBOOK_DOC_TITLE == "Edward: playbook"
    text = render_pack(_pack(state_document="I am Edward.", playbook_document="Ellis reads notes after 9 pm."))
    state_at = text.index("I am Edward.")
    head = text.index("What you've learned about helping Ellis (your playbook):")
    assert state_at < head < text.index("Ellis reads notes after 9 pm.")


@pytest.mark.unit
def test_a_missing_playbook_is_one_line_inviting_one():
    from services.mind_service import render_pack

    text = render_pack(_pack(playbook_document=None))
    lines = [ln for ln in text.splitlines() if "Edward: playbook" in ln]
    assert len(lines) == 1 and "no playbook yet" in lines[0]


@pytest.mark.unit
def test_a_long_playbook_is_clipped():
    from services.mind_service import PLAYBOOK_DOC_MAX_CHARS, render_pack

    text = render_pack(_pack(playbook_document="lesson " * 2000))
    body = text[text.index("(your playbook):"):]
    # Room for what he learns — 8,000 (was 3,000).
    assert "clipped" in body and PLAYBOOK_DOC_MAX_CHARS == 8000
    assert "lesson " * 1000 in text, "a 7,000-char playbook rides whole"


@pytest.mark.unit
def test_skills_are_listed_by_name_and_heading(tmp_path):
    from services.mind_service import MAX_SKILLS_IN_PACK, render_pack, skill_lines

    d = tmp_path / "skills"
    d.mkdir()
    (d / "flight-prices.md").write_text("# How I check flight prices\n\nGoogle Flights, then…")
    (d / "school-portal.md").write_text("\nNo heading here, just a first line\nmore")
    (d / "notes.txt").write_text("not a skill")
    import os

    for i in range(20):
        (d / f"extra-{i:02d}.md").write_text(f"## Extra {i}")
        os.utime(d / f"extra-{i:02d}.md", (1_700_000_000 + i, 1_700_000_000 + i))   # Older: newest first wins
    lines = skill_lines(tmp_path)
    assert len(lines) == MAX_SKILLS_IN_PACK == 15
    assert "flight-prices — How I check flight prices" in lines
    assert "school-portal — No heading here, just a first line" in lines
    assert not any("notes" == ln.split(" ")[0] for ln in lines)
    text = render_pack(_pack(skills=lines))
    assert "Your skills" in text and "flight-prices — How I check flight prices" in text


@pytest.mark.unit
def test_a_skill_folder_is_listed_by_its_name(tmp_path):
    """The seeded loops skill is ``skills/loops/SKILL.md``, and the pack said "Your skills: none yet"
    over it."""
    from services.mind_service import skill_lines

    (tmp_path / "skills" / "loops").mkdir(parents=True)
    (tmp_path / "skills" / "loops" / "SKILL.md").write_text("# Keeping your own loops\n\nWhen you read…")
    (tmp_path / "skills" / "flights.md").write_text("# Flights")
    lines = skill_lines(tmp_path)
    assert "loops — Keeping your own loops" in lines
    assert "flights — Flights" in lines


@pytest.mark.unit
def test_no_skills_dir_is_tolerated(tmp_path):
    from services.mind_service import render_pack, skill_lines

    assert skill_lines(tmp_path / "missing") == []
    text = render_pack(_pack(skills=[]))
    assert "Your skills: none yet" in text


@pytest.mark.unit
def test_the_nightly_rewrites_the_playbook_from_what_came_of_his_work():
    from services.mind_service import PLAYBOOK_DOC_TITLE, nightly_lines

    for day in (NOW, datetime(2026, 9, 20, 9, 0, tzinfo=timezone.utc)):   # A weeknight and a Sunday
        text = "\n".join(nightly_lines(_pack(reason="nightly", now=day)))
        assert PLAYBOOK_DOC_TITLE in text and "lessons, not rules" in text
        assert "verdicts say" not in text


@pytest.mark.unit
def test_nothing_in_the_mind_prompts_asks_owner_to_grade():
    import re

    from services.mind_service import MIND_SYSTEM_PROMPT, nightly_lines, render_pack

    text = MIND_SYSTEM_PROMPT + render_pack(_pack()) + "\n".join(nightly_lines(_pack(reason="nightly")))
    assert not re.search(r"ask (owner|him) (whether|if|for (a )?(verdict|feedback))", text, re.I)
    assert "Right call?" not in text


@pytest.mark.unit
def test_no_route_takes_a_grade_and_no_push_offers_one():
    """He never asks for a verdict."""
    from main import app
    from services import push_apns, push_service
    from services.user_signals_service import SIGNAL_KINDS

    paths = {r.path for r in app.routes if hasattr(r, "path")}
    assert not [p for p in paths if p.endswith("/verdict") or "/feedback" in p]
    assert "mind_verdict" not in SIGNAL_KINDS and "feedback" not in SIGNAL_KINDS
    push = push_service.build_payload(title="t", body="b", url="/chat?c=1", tag=None, icon=None, delivery_id="d",
                                      ledger_id="l", source="reach:self")
    assert [a["action"] for a in push["actions"]] == ["open", "done", "snooze"]
    assert push_apns.category_for("reach:self", "/chat?c=1") == push_apns.CATEGORY_REPLY


@pytest.mark.integration
async def test_collect_pack_loads_the_playbook_and_skills(clean_db, tmp_path, monkeypatch):
    import services.mind_service as ms
    from services.document_service import Document, save_document

    monkeypatch.setenv("EDWARD_HOME", str(tmp_path))
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "kayak.md").write_text("# Searching Kayak")
    await save_document(Document(id=None, title=ms.PLAYBOOK_DOC_TITLE, content="Ellis opens pushes about travel.",
                                 tags="playbook,self"))
    p = await ms.collect_pack("manual", now=NOW)
    assert p.playbook_document == "Ellis opens pushes about travel."
    assert p.skills == ["kayak — Searching Kayak"]
    assert isinstance(p.outcomes, list)
