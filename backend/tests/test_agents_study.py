"""``agents study``: Edward asks one question about his own code; the strongest Opus the installed Claude
Code has reads the exact commit he runs, changes nothing and answers."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.agents_session import (_hook, _quoted, _reg, _run, _said, _set_state, _start,  # noqa: F401
                                  _wake_events, agents_env)
from tests.test_agents_claude_backend import _calls, _repo, env  # noqa: F401

QUESTION = "How does a wake reach me while I am in a call?"
ANSWER = ("It waits for the call to end.\n\n- services/mind_service.py:4098 takes the lock\n- "
          + ("the rest of it, " * 200).strip() + "\n\nWhat I could not find: who frees it after a crash.")


def _git(*args, cwd):
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, check=True,
                       capture_output=True, text=True)
    return r.stdout.strip()


def _worktrees(env):
    return [ln for ln in _git("worktree", "list", "--porcelain", cwd=env["live"]).splitlines()
            if ln.startswith("worktree ")]


@pytest.fixture
def study_env(agents_env, monkeypatch):  # noqa: F811
    """A live repo whose main is one commit ahead of the commit that runs."""
    live, studies = agents_env["live"], Path(agents_env["registry"]).parents[1] / "studies"
    shutil.rmtree(studies, ignore_errors=True)
    for text in ("what he runs\n", "merged since\n"):
        (live / "thing.py").write_text(text)
        _git("add", "-A", cwd=live)
        _git("commit", "-q", "-m", text.strip(), cwd=live)
    sha = _git("rev-parse", "HEAD~1", cwd=live)
    state = agents_env["tmp"] / "health"
    state.mkdir(exist_ok=True)
    (state / "boot-commit").write_text(sha + "\n")
    monkeypatch.setenv("EDWARD_HEALTH_STATE", str(state))
    yield dict(agents_env, sha=sha, studies=studies)
    shutil.rmtree(studies, ignore_errors=True)


def _study(env, capsys, *extra, question=QUESTION):
    code, out = _run(capsys, "study", question, *extra)
    assert code == 0 and out["ok"] is True, out
    return out


async def _answered(env, out, text=ANSWER):
    return await _hook({"hook_event_name": "Stop", "session_id": out["session_id"], "last_assistant_message": text})


# ----------------------------------------------------------------- start --

def test_a_study_reads_the_exact_commit_he_runs_with_a_strong_mind(study_env, capsys, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-real")
    monkeypatch.setenv("AGENTS_CLAUDE_AUTH", "api")
    out = _study(study_env, capsys)
    wt = Path(out["cwd"])
    assert out["commit"] == study_env["sha"] and (wt / "thing.py").read_text() == "what he runs\n"
    assert wt.parent == (study_env["tmp"] / "evolve").resolve() and wt.name.startswith("study-how-does-a-wake")
    assert _git("branch", "--show-current", cwd=wt) == "" and _git("branch", "--list", cwd=wt).count("\n") == 1

    call = [c for c in _calls(study_env) if "--bg" in c["argv"]][0]
    argv = call["argv"]
    assert Path(call["cwd"]).resolve() == wt and call["api_key"] is False and call["db"] is False
    assert argv[argv.index("--model") + 1] == "opus" and argv[argv.index("--effort") + 1] == "high"
    assert "--settings" in argv and argv[argv.index("--permission-mode") + 1] == "dontAsk"
    prompt = argv[-1]
    for must in (QUESTION, study_env["sha"][:10], str(wt), "Change nothing", "6,000 characters", "file:line"):
        assert must in prompt, must

    row = _reg(study_env)[out["ref"]]
    assert (row["kind"], row["commit"], row["question"]) == ("study", study_env["sha"], QUESTION)
    assert row["budget_usd"] is None and row["branch"] is None and row["worktree"] == str(wt)


def test_with_no_boot_commit_it_reads_the_checkout_he_runs_from(study_env, capsys, monkeypatch):
    monkeypatch.setenv("EDWARD_HEALTH_STATE", str(study_env["tmp"] / "no-state"))
    out = _study(study_env, capsys)
    assert out["commit"] == _git("rev-parse", "HEAD", cwd=study_env["live"])
    assert (Path(out["cwd"]) / "thing.py").read_text() == "merged since\n"


def test_a_study_needs_a_question(study_env, capsys):
    for argv in (("study",), ("study", "  ")):
        code, out = _run(capsys, *argv)
        assert code == 1 and "question" in out["error"], out
    assert len(_worktrees(study_env)) == 1


def test_a_long_question_on_one_line_is_not_taken_for_a_file(study_env, capsys):
    """A file's name holds 255 characters: asking the disk about a longer one is an OSError, not a no."""
    from services.agents import evolve

    question = ("Why did I text twice? " * 19).strip()
    assert 400 < len(question) < 1_000 and "\n" not in question
    out = _study(study_env, capsys, question=question)
    assert _reg(study_env)[out["ref"]]["question"] == question
    assert evolve.read_text("x" * 5_000, what="brief") == "x" * 5_000


def test_a_study_that_cannot_start_leaves_no_worktree(study_env, capsys, monkeypatch):
    monkeypatch.setenv("AGENTS_CLAUDE_BIN", str(study_env["tmp"] / "no-such-claude"))
    code, out = _run(capsys, "study", QUESTION)
    assert code == 1 and out["error"].startswith("Tool error:")
    assert len(_worktrees(study_env)) == 1 and _reg_or_empty(study_env) == {}


def _reg_or_empty(env):
    return _reg(env) if env["registry"].exists() else {}


# ---------------------------------------------------------------- the end --

@pytest.mark.asyncio
async def test_its_answer_is_kept_and_wakes_him_whole(study_env, capsys, clean_db):
    out = _study(study_env, capsys)
    assert (await _answered(study_env, out))["woke"] is True
    (path,) = study_env["studies"].glob("*.md")
    assert re.fullmatch(r"\d{4}-\d\d-\d\d-how-does-a-wake-reach-me-while-i\.md", path.name)
    text = path.read_text()
    assert text.startswith(f"# {QUESTION}\n") and study_env["sha"][:10] in text and ANSWER in text

    ((_, meta),) = await _wake_events()
    why = meta["why"]
    assert _quoted(why) == ANSWER
    assert QUESTION in why and str(path) in why and study_env["sha"][:10] in why
    assert "agents send" not in why  # One question; the next is a new study


@pytest.mark.asyncio
async def test_a_study_only_the_sweep_saw_end_is_kept_too(study_env, capsys, clean_db):
    from services.agents import watch

    out = _study(study_env, capsys)
    _said(study_env, out["session_id"], "I will read the lock first.", ANSWER)
    _set_state(study_env, out["ref"], state="done")
    assert (await watch.check())["woke"] == 1
    (path,) = study_env["studies"].glob("*.md")
    assert ANSWER in path.read_text() and "I will read" not in path.read_text()
    assert not Path(out["cwd"]).exists()


@pytest.mark.asyncio
async def test_nothing_is_left_behind_once_it_answered_even_over_a_restart(study_env, capsys, clean_db):
    from services.agents import watch

    out = _study(study_env, capsys)
    _said(study_env, out["session_id"], ANSWER)
    await _answered(study_env, out)
    _set_state(study_env, out["ref"], state="done")
    assert Path(out["cwd"]).exists()  # Its Stop hook still waits for our answer: not under its feet
    watch.reset_state()  # The backend restarted; no session of his is live now
    await watch.check()
    assert not Path(out["cwd"]).exists() and len(_worktrees(study_env)) == 1
    stops = [c for c in _calls(study_env) if c["argv"][:1] == ["stop"]]
    assert len(stops) == 1 and stops[0]["argv"][1] == out["ref"].partition(":")[2]
    await watch.check()
    assert len([c for c in _calls(study_env) if c["argv"][:1] == ["stop"]]) == 1
    # Its session was stopped by the sweep, not by anyone: he still finds it done, with its answer.
    _, status = _run(capsys, "status", out["ref"])
    assert status["session"]["state"] == "done" and status["answer"] == ANSWER
    assert len(await _wake_events()) == 1


@pytest.mark.asyncio
async def test_a_study_that_waits_for_its_own_helpers_is_not_over(study_env, capsys, clean_db):
    from services.agents import watch

    out = _study(study_env, capsys)
    got = await _hook({"hook_event_name": "Stop", "session_id": out["session_id"], "last_assistant_message": "Wait.",
                       "background_tasks": [{"id": "a1", "type": "subagent", "status": "running"}]})
    assert got["woke"] is False
    await watch.check()
    assert Path(out["cwd"]).exists() and not study_env["studies"].exists()


@pytest.mark.asyncio
async def test_a_failed_study_keeps_its_worktree_a_day(study_env, capsys, clean_db, monkeypatch):
    """Claude Code goes on by itself when Ellis's usage limit resets (its interactive-mode page): the
    worktree has to be there then."""
    from services.agents import watch

    out = _study(study_env, capsys)
    await _hook({"hook_event_name": "StopFailure", "session_id": out["session_id"], "error": "rate_limit",
                 "last_assistant_message": "You've hit your session limit"})
    await watch.check()
    assert Path(out["cwd"]).exists()
    assert (await _answered(study_env, out))["woke"] is True and len(list(study_env["studies"].glob("*.md"))) == 1

    dead = _study(study_env, capsys, question="Another one")
    await _hook({"hook_event_name": "StopFailure", "session_id": dead["session_id"], "error": "rate_limit"})
    monkeypatch.setenv("AGENTS_CLOCK_OFFSET_S", str(25 * 3600))
    await watch.check()
    assert not Path(dead["cwd"]).exists() and len(_worktrees(study_env)) == 1


@pytest.mark.asyncio
async def test_a_study_he_stops_leaves_nothing_behind(study_env, capsys, clean_db):
    from services.agents import watch

    out = _study(study_env, capsys)
    _run(capsys, "stop", out["ref"])
    await watch.check()
    assert not Path(out["cwd"]).exists() and len(_worktrees(study_env)) == 1
    assert await _wake_events() == []  # He stopped it himself: no news


@pytest.mark.asyncio
async def test_the_sweep_takes_only_a_studys_worktree(study_env, capsys, clean_db):
    from services.agents import common, watch

    work = _start(study_env, capsys, "refactor", "9")
    _set_state(study_env, work["ref"], state="done")
    odd = _study(study_env, capsys)
    await _answered(study_env, odd)
    elsewhere = _repo(study_env["tmp"] / "owners-worktrees" / "his")
    with common.registry() as reg:  # Whatever the registry says, never outside ~/edward-evolve
        reg[odd["ref"]]["worktree"] = str(elsewhere)
    await watch.check()
    assert Path(work["cwd"]).exists() and elsewhere.exists()


# ------------------------------------------------------------- afterwards --

@pytest.mark.asyncio
async def test_a_study_is_one_question(study_env, capsys, clean_db):
    out = _study(study_env, capsys)
    await _answered(study_env, out)
    (path,) = study_env["studies"].glob("*.md")
    code, sent = _run(capsys, "send", out["ref"], "and in a video call?")
    assert code == 1 and "agents study" in sent["error"] and str(path) in sent["error"], sent
    assert not [c for c in _calls(study_env) if "--resume" in c["argv"]]


@pytest.mark.asyncio
async def test_steering_one_that_still_reads_keeps_its_worktree(study_env, capsys, clean_db, monkeypatch):
    """A message to a session that still runs goes on as a copy in the same worktree: the first one's
    end does not take it away."""
    from services.agents import watch

    out = _study(study_env, capsys)
    monkeypatch.setenv("FAKE_CLAUDE_COPY", "1")
    _, sent = _run(capsys, "send", out["ref"], "look at the voice path too")
    assert sent["changed"] is True
    await _answered(study_env, out)
    await watch.check()
    assert Path(out["cwd"]).exists()
    await _answered(study_env, sent, "Both paths.")
    await watch.check()
    assert not Path(out["cwd"]).exists()


@pytest.mark.asyncio
async def test_the_list_shows_what_he_kept_and_what_still_reads(study_env, capsys, clean_db):
    assert _run(capsys, "study", "--list")[1] == {"ok": True, "studies": [], "reading": []}
    first = _study(study_env, capsys)
    await _answered(study_env, first)
    second = _study(study_env, capsys, question="Why did I text twice?\nLook at the send path.")
    _, out = _run(capsys, "study", "--list")
    (kept,), (reading,) = out["studies"], out["reading"]
    assert kept["question"] == QUESTION and re.fullmatch(r"\d{4}-\d\d-\d\d", kept["date"])
    assert Path(kept["path"]).is_file() and kept["chars"] > len(ANSWER)
    assert reading["ref"] == second["ref"] and reading["question"].startswith("Why did I text twice?")


@pytest.mark.asyncio
async def test_a_second_answer_never_replaces_the_first(study_env, capsys, clean_db):
    out = _study(study_env, capsys)
    await _answered(study_env, out)
    await _answered(study_env, out, "One correction: line 4102.")
    (path,) = study_env["studies"].glob("*.md")
    assert ANSWER in path.read_text() and path.read_text().rstrip().endswith("One correction: line 4102.")
    again = _study(study_env, capsys)  # The same question another time: its own file
    await _answered(study_env, again, "Still so.")
    assert len(list(study_env["studies"].glob("*.md"))) == 2


@pytest.mark.unit
def test_a_pursuits_log_says_where_the_study_is_kept():
    from services.agents import watch

    item = {"ref": "mini:ab12cd34", "cls": "done", "cost_usd": 1.2, "answer": ANSWER, "saved": "/h/studies/x.md",
            "row": {"kind": "study", "name": "study-x", "question": QUESTION, "commit": "b74a53d99da0", "loop": "l1"}}
    line = watch.pursuit_line(item, watch._now())
    assert QUESTION in line and "/h/studies/x.md" in line and "who frees it after a crash" in line


# --------------------------------------------------------- what he is told --

@pytest.mark.unit
def test_he_reads_of_it_wherever_he_reads_of_coding_sessions():
    from services import loops_seed
    from services.agents import cli
    from services.computer import home
    from services.self_knowledge import render_self_map
    from services.toolset.manual import TOOL_MANUAL

    texts = {"skill": loops_seed.AGENTS_SKILL_TEXT, "bin/agents": loops_seed.agents_text(), "cli": cli.__doc__,
             "SELF.md": render_self_map(), "README": home._README, "manual": TOOL_MANUAL}
    for where, text in texts.items():
        assert "agents study" in text, where
