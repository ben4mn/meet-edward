"""The nudge toward his own loops: the job and speak prompts make a self-set loop the natural move without
making it a rule, and the seed puts a worked example in his home and one line in his playbook."""

import asyncio
import json

import pytest

from services import loops_seed, mind_service, noticing_service


def test_the_job_prompt_closes_on_a_loop_of_his_own_not_on_wake_me():
    p = mind_service.MIND_SYSTEM_PROMPT
    tail = p[p.index("**Before you stop**"):]
    assert "loop of your own" in tail
    assert "Your choice" in tail
    # The old close made every wake end in a wake_me.
    assert "(`schedule` → `wake_me`)" not in p


def test_the_speak_prompt_lets_the_moment_of_noticing_start_a_loop():
    p = noticing_service.SPEAK_SYSTEM_PROMPT
    assert "loop" in p and "pursue" in p
    assert '"LOOP:' not in p or "LOOP:" in p.splitlines()[-1]


def test_his_own_time_says_where_loops_live():
    assert "loop" in mind_service.OWN_TIME_PROMPT


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDWARD_HOME", str(tmp_path / "edward-home"))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / "computer"))
    from services.computer import home as home_mod

    home_mod.ensure_home()
    return tmp_path / "edward-home"


def test_the_seed_writes_the_loops_skill_and_indexes_it_once(home):
    loops_seed.seed_files()
    skill = home / "skills" / "loops" / "SKILL.md"
    assert skill.exists() and "loop" in skill.read_text()
    index = (home / "SKILLS.md").read_text()
    assert index.count("skills/loops/SKILL.md") == 1
    loops_seed.seed_files()
    assert (home / "SKILLS.md").read_text().count("skills/loops/SKILL.md") == 1


def test_the_seed_never_overwrites_what_he_changed(home):
    loops_seed.seed_files()
    skill = home / "skills" / "loops" / "SKILL.md"
    skill.write_text("my own version")
    loops_seed.seed_files()
    assert skill.read_text() == "my own version"


def test_the_seed_does_not_bring_back_a_skill_he_deleted(home):
    loops_seed.seed_files()
    skill = home / "skills" / "loops" / "SKILL.md"
    skill.unlink()
    loops_seed.seed_files()
    assert not skill.exists()


def test_an_unchanged_seed_is_upgraded_to_the_new_text(home, monkeypatch):
    monkeypatch.setattr(loops_seed, "SKILL_TEXT", "version one\n")
    loops_seed.seed_files()
    monkeypatch.setattr(loops_seed, "SKILL_TEXT", "version two\n")
    loops_seed.seed_files()
    assert (home / "skills" / "loops" / "SKILL.md").read_text() == "version two\n"


def test_the_playbook_line_is_added_once_and_never_again(home):
    doc = "# Edward: playbook\nLessons, not rules.\n"
    once = loops_seed.with_playbook_line(doc, seeded=False)
    assert loops_seed.PLAYBOOK_LINE in once
    assert loops_seed.with_playbook_line(once, seeded=False) == once
    # He took it out after it was seeded: it stays out.
    assert loops_seed.with_playbook_line(doc, seeded=True) == doc
