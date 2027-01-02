"""The `agents` CLI over Claude Code."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

FAKE_CLAUDE = textwrap.dedent(r'''
    #!/usr/bin/env python3
    import json, os, sys, uuid
    log = os.environ["FAKE_CLAUDE_LOG"]; state_path = os.environ["FAKE_CLAUDE_STATE"]
    argv = sys.argv[1:]
    with open(log, "a") as f:
        f.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "home": os.environ.get("HOME"),
                            "api_key": "ANTHROPIC_API_KEY" in os.environ,
                            "db": "DATABASE_URL" in os.environ or "PGPORT" in os.environ,
                            "env": {k: v for k, v in os.environ.items()
                                    if k.startswith(("PG", "ANTHROPIC_", "DATABASE_URL", "TEST_DATABASE_URL"))}})
                + "\n")
    try:
        state = json.load(open(state_path))
    except Exception:
        state = []
    def save():
        json.dump(state, open(state_path, "w"))
    if argv[:1] == ["agents"]:
        rows = state if "--all" in argv else [s for s in state if s["state"] not in ("done", "stopped", "failed")]
        print(json.dumps(rows)); sys.exit(0)
    if argv[:1] == ["logs"] and os.environ.get("FAKE_CLAUDE_LOGS_FAIL") == "1":
        print("Couldn't read logs for x — connect ENOENT /tmp/cc-daemon-501/x/control.sock", file=sys.stderr)
        sys.exit(1)
    if argv[:1] == ["logs"]:
        if os.environ.get("FAKE_CLAUDE_ANSI") == "1":  # what 2.1.322 really prints: a TUI screen
            sys.stdout.write("\x1b[180C\x1b[1B\x1b[38;2;153;153;153m\u25d0 medium \u00b7 /effort\n"
                             "\x1b[1B\x1b[38;2;136;136;136m" + "\u2500" * 40 + " smoke \u2500\n"
                             "\x1b[8B\x1b[38;2;255;193;7m\u23fa\x1b[3GLogin reached its time limit \u00b7 Please run /login"
                             "\x1b[39m\x1b[50;1H\x1b[47;3H\x1b[H\n\x1b[43B\x1b[38;2;215;119;87m\u2722\x1b[39m\x1b[K\n")
            sys.exit(0)
        print("\n".join(f"line {i}" for i in range(1, 101))); sys.exit(0)
    if argv[:1] in (["stop"], ["kill"]):
        for s in state:
            if argv[1] in (s["id"], s["sessionId"]):
                s["state"] = "stopped"
        save(); print(f"stopped {argv[1]}"); sys.exit(0)
    if "--bg" in argv:
        name = argv[argv.index("--name") + 1] if "--name" in argv else ""
        if "--resume" in argv:
            old = argv[argv.index("--resume") + 1]
            copy = os.environ.get("FAKE_CLAUDE_COPY")
            flags = [a for a in argv if a in ("--settings", "--permission-mode", "--model", "--effort", "--name")]
            row = next((s for s in state if s["sessionId"] == old), {})
            why = ""
            if row.get("pid"):
                why = f"session {old[:8]} is already running in the background, so this started a copy as "
            elif flags:
                why = (f"background session {old[:8]} keeps its own saved options, so the flags you passed "
                       "started a copy as ")
            if copy and why:  # what 2.1.322 does and says: short ids only, the reason on stderr
                new = str(uuid.uuid4())
                state.append({"id": new[:8], "sessionId": new, "name": "a name it made up", "cwd": os.getcwd(),
                              "kind": "background", "state": "working", "status": "busy", "pid": 2,
                              "startedAt": 1797727509999})
                save()
                if copy != "silent":
                    print(f"note: {why}{new[:8]}.", file=sys.stderr)
                    print(f"backgrounded \u00b7 {new[:8]}\n  claude logs {new[:8]}    show recent output")
                sys.exit(0)
            for s in state:
                if s["sessionId"] == old:
                    s["state"] = "working"
            save(); print(f"backgrounded \u00b7 {old[:8]}"); sys.exit(0)
        sid = str(uuid.uuid4())
        state.append({"id": sid[:8], "sessionId": sid, "name": name, "cwd": os.getcwd(), "kind": "background",
                      "state": "working", "status": "busy", "waitingFor": None, "pid": 1,
                      "startedAt": 1797727505692, "secretish": "x" * 50})
        save(); print(f"Started background session {sid[:8]}"); sys.exit(0)
    print("unexpected", argv, file=sys.stderr); sys.exit(3)
''').lstrip()


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git("init", "-q", "-b", "main", cwd=path)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init", cwd=path)
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(0o755)
    home = Path(os.environ["EDWARD_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / ".state").mkdir(exist_ok=True)
    reg = home / ".state" / "agents.json"
    if reg.exists():
        reg.unlink()
    host_home = tmp_path / "hosthome"
    host_home.mkdir()
    live = _repo(tmp_path / "live")
    monkeypatch.setenv("AGENTS_CLAUDE_BIN", str(fake))
    monkeypatch.setenv("AGENTS_CLAUDE_HOME", str(host_home))
    monkeypatch.setenv("AGENTS_WORKTREE_ROOT", str(tmp_path / "wt"))
    monkeypatch.setenv("AGENTS_WATCH", "off")
    monkeypatch.setenv("EDWARD_LIVE_REPO", str(live))
    monkeypatch.setenv("EDWARD_RELEASES_DIR", str(tmp_path / "releases"))
    monkeypatch.setenv("EDWARD_COMPUTER_WORKTREE_ROOTS", str(tmp_path / "evolve"))
    monkeypatch.setenv("EDWARD_HUMAN_WORKTREE_ROOTS", str(tmp_path / "owners-worktrees"))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.jsonl"))
    monkeypatch.setenv("FAKE_CLAUDE_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-real")
    monkeypatch.setenv("DATABASE_URL", "postgresql://edward@localhost:5432/edward")
    monkeypatch.delenv("FAKE_CLAUDE_COPY", raising=False)
    for name in ("AGENTS_PERMISSION_MODE", "EDWARD_CONVERSATION_ID", "EDWARD_PING", "AGENTS_EVENT_URL"):
        monkeypatch.delenv(name, raising=False)
    return {"tmp": tmp_path, "home": home, "host_home": host_home, "live": live, "registry": reg,
            "calls": tmp_path / "calls.jsonl", "state": tmp_path / "state.json"}


def _run(capsys, *argv):
    from services.agents import cli

    code = cli.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out)


def _calls(env):
    if not env["calls"].exists():
        return []
    return [json.loads(line) for line in env["calls"].read_text().splitlines()]


def test_start_builds_the_claude_argv_in_a_fresh_worktree(env, capsys):
    repo = _repo(env["tmp"] / "scratch-repo")
    code, out = _run(capsys, "start", "--repo", str(repo), "--name", "hello", "--budget", "1",
                     "--for", "chat 1234", "print hello")
    assert code == 0 and out["ok"] is True, out
    wt = Path(out["cwd"])
    assert wt.parent == (env["tmp"] / "wt").resolve() and wt.name == "hello"
    assert (wt / ".git").is_file(), "a linked git worktree, not a copy"
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=wt, capture_output=True, text=True).stdout
    assert branch.strip() == "agents/hello"

    bg = [c for c in _calls(env) if "--bg" in c["argv"]]
    assert len(bg) == 1
    argv = bg[0]["argv"]
    assert argv[-1] == "print hello"
    assert argv[argv.index("--name") + 1] == "hello"
    # Nobody answers a background session's prompts.
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    # --max-budget-usd is print-only in Claude Code 2.1.3xx and a --bg session is interactive, so the budget
    # is the CLI's to keep (the registry and the watchdog), never a dead flag.
    assert "--max-budget-usd" not in argv
    assert Path(bg[0]["cwd"]).resolve() == wt
    # Ellis's Claude Code login, never Edward's API key; never production's database.
    assert bg[0]["home"] == str(env["host_home"])
    assert bg[0]["api_key"] is False and bg[0]["db"] is False

    assert out["ref"].startswith("mac:") and out["session_id"]
    reg = json.loads(env["registry"].read_text())
    row = reg[out["ref"]]
    assert row["budget_usd"] == 1.0 and row["asked_by"] == "chat 1234"
    assert row["session_id"] == out["session_id"] and row["worktree"] == str(wt)


def test_start_on_edwards_own_code_goes_to_the_evolve_root(env, capsys):
    code, out = _run(capsys, "start", "--repo", str(env["live"]), "--name", "gate", "--budget", "2", "fix it")
    assert code == 0, out
    assert Path(out["cwd"]).parent == (env["tmp"] / "evolve").resolve()
    assert (env["live"] / ".git").is_dir()
    bg = [c for c in _calls(env) if "--bg" in c["argv"]][0]
    assert Path(bg["cwd"]).resolve() != env["live"].resolve()


@pytest.mark.parametrize("where", ["live", "live_sub", "main_checkout", "owners_worktree"])
def test_a_session_never_runs_in_place_where_the_rule_forbids(env, capsys, where):
    tmp = env["tmp"]
    target = {
        "live": env["live"],
        "live_sub": env["live"] / "backend",
        "main_checkout": _repo(tmp / "someones-repo") if where == "main_checkout" else None,
        "owners_worktree": tmp / "owners-worktrees" / "W9",
    }[where]
    target.mkdir(parents=True, exist_ok=True)
    code, out = _run(capsys, "start", "--cwd", str(target), "--budget", "1", "do a thing")
    assert code != 0 and out["ok"] is False
    assert out["error"].startswith("Tool error:")
    assert "never runs" in out["error"]
    assert not [c for c in _calls(env) if "--bg" in c["argv"]], "claude must not be called"


def test_start_in_place_in_a_plain_scratch_dir_is_fine(env, capsys):
    d = env["tmp"] / "scratch" / "survey"
    d.mkdir(parents=True)
    code, out = _run(capsys, "start", "--cwd", str(d), "--budget", "0.5", "read only survey")
    assert code == 0, out
    assert Path(out["cwd"]) == d.resolve()


def test_start_needs_no_budget(env, capsys):
    """``--budget`` is optional; with none there is no budget stop and the cost is still shown."""
    repo = _repo(env["tmp"] / "r")
    code, out = _run(capsys, "start", "--repo", str(repo), "--name", "free", "x")
    assert code == 0 and out["ok"] is True and out["budget_usd"] is None
    assert json.loads(env["registry"].read_text())[out["ref"]]["budget_usd"] is None
    code, out = _run(capsys, "start", "--repo", str(repo), "--name", "zero", "--budget", "0", "x")
    assert code != 0 and "leave it out" in json.dumps(out)


def _transcript(env, sid, *, model="claude-sonnet-5-5", out_tokens=1_000_000):
    p = env["host_home"] / ".claude" / "projects" / "-some-proj" / f"{sid}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    msg = {"id": "msg_1", "model": model,
           "usage": {"input_tokens": 10, "output_tokens": out_tokens, "cache_read_input_tokens": 0,
                     "cache_creation_input_tokens": 0}}
    lines = [json.dumps({"type": "assistant", "sessionId": sid, "message": msg})] * 2  # Streamed twice: one message
    p.write_text("\n".join(lines) + "\n")


def test_list_trims_the_json_and_marks_edwards_own(env, capsys):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "mine", "--budget", "100", "x")
    state = json.loads(env["state"].read_text())
    state.append({"id": "otherid1", "sessionId": "owners-uuid", "name": "Ellis's", "cwd": "/Users/x",
                  "kind": "interactive", "status": "busy", "pid": 9, "startedAt": 1797727505692, "junk": 1})
    env["state"].write_text(json.dumps(state))
    _transcript(env, started["session_id"])

    code, out = _run(capsys, "list")
    assert code == 0
    rows = {r["ref"]: r for r in out["sessions"]}
    mine, owners = rows[started["ref"]], rows["mac:otherid1"]
    allowed = {"ref", "id", "session_id", "name", "cwd", "kind", "state", "waiting_for", "started_at",
               "cost_usd", "budget_usd", "mine", "owner", "asked_by", "backend", "host"}
    assert set(mine) <= allowed and set(owners) <= allowed
    assert mine["mine"] is True and owners["mine"] is False
    assert mine["owner"] == "Edward's" and owners["owner"] == "Ellis's"
    assert mine["state"] == "working" and owners["state"] == "working"  # Status busy → working
    assert mine["budget_usd"] == 100.0
    assert mine["cost_usd"] > 1.0  # A million output tokens on Sonnet, counted once
    assert mine["started_at"].endswith("Z")
    assert any("--all" in c["argv"] for c in _calls(env) if c["argv"][:1] == ["agents"])


def test_status_and_logs(env, capsys):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "--budget", "1", "x")
    code, out = _run(capsys, "status", started["ref"])
    assert code == 0 and out["session"]["ref"] == started["ref"]
    code, out = _run(capsys, "logs", "s", "--tail", "5")  # A name works too
    assert code == 0 and out["log"].splitlines() == [f"line {i}" for i in range(96, 101)]
    code, out = _run(capsys, "status", "mini:nope")
    assert code != 0 and out["error"].startswith("Tool error:")


def test_send_resumes_in_the_sessions_cwd_and_surfaces_a_changed_id(env, capsys, monkeypatch):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "--budget", "1", "x")
    monkeypatch.setenv("FAKE_CLAUDE_COPY", "1")
    code, out = _run(capsys, "send", started["ref"], "rebase onto main")
    assert code == 0, out
    call = [c for c in _calls(env) if "--resume" in c["argv"]][0]
    assert call["argv"][call["argv"].index("--resume") + 1] == started["session_id"]
    assert call["argv"][-1] == "rebase onto main" and "--bg" in call["argv"]
    assert Path(call["cwd"]).resolve() == Path(started["cwd"])
    # Its process still runs, so this is a copy.
    assert out["changed"] is True and out["note"].startswith("note:")
    assert out["session_id"] != started["session_id"] and out["session_id"].startswith(out["ref"].split(":")[1])
    reg = json.loads(env["registry"].read_text())
    assert out["ref"] in reg and reg[out["ref"]]["budget_usd"] == 1.0
    assert reg[out["ref"]]["previous"] == [started["session_id"]]
    assert reg[out["ref"]]["name"] == "s"  # The copy's own name is one Claude Code made up


def test_a_copy_gets_what_its_session_was_started_with(env, capsys, monkeypatch):
    """A resume brings the model back, not the effort (Claude Code's sessions page, "What a resumed
    session restores"): without the flag a commission's follow-up thinks at the model's default, medium,
    while its row says high."""
    from services.agents import common

    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "--effort", "high", "x")
    monkeypatch.setenv("FAKE_CLAUDE_COPY", "1")
    _, out = _run(capsys, "send", started["ref"], "and the docs")
    assert out["changed"] is True
    argv = [c for c in _calls(env) if "--resume" in c["argv"]][0]["argv"]
    assert argv == ["--resume", started["session_id"], "--bg", "--settings", str(common.write_hook_settings()),
                    "--permission-mode", "dontAsk", "--effort", "high", "--", "and the docs"]


def test_send_finds_a_copy_nobody_told_of(env, capsys, monkeypatch):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "x")
    _, other = _run(capsys, "start", "--repo", str(repo), "--name", "other", "x")
    monkeypatch.setenv("FAKE_CLAUDE_COPY", "silent")
    code, out = _run(capsys, "send", started["ref"], "and the docs")
    assert code == 0 and out["changed"] is True, out
    assert out["ref"] not in (started["ref"], other["ref"])
    row = json.loads(env["registry"].read_text())[out["ref"]]
    assert row["session_id"] == out["session_id"] and row["worktree"] == started["cwd"]


def test_send_that_keeps_the_id(env, capsys):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "--budget", "1", "x")
    code, out = _run(capsys, "send", started["ref"], "go on")
    assert code == 0 and out["changed"] is False and out["session_id"] == started["session_id"]


def test_a_session_whose_process_ended_goes_on_under_its_own_id(env, capsys, monkeypatch):
    """Claude Code's sessions page: do not repeat launch flags when resuming a background session by its
    full id after it stops."""
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "x")
    state = json.loads(env["state"].read_text())
    for row in state:  # Finished, and its process ended an hour later: no pid in `claude agents`
        row.update(state="done", pid=None)
    env["state"].write_text(json.dumps(state))
    monkeypatch.setenv("FAKE_CLAUDE_COPY", "1")
    code, out = _run(capsys, "send", started["ref"], "one more thing")
    assert code == 0 and out["changed"] is False and out["ref"] == started["ref"], out
    argv = [c for c in _calls(env) if "--resume" in c["argv"]][0]["argv"]
    assert argv == ["--resume", started["session_id"], "--bg", "--", "one more thing"]


def test_stop(env, capsys):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "--budget", "1", "x")
    code, out = _run(capsys, "stop", started["ref"])
    assert code == 0 and out["ok"] is True
    assert any(c["argv"][:1] == ["stop"] for c in _calls(env))
    _, listed = _run(capsys, "list")
    assert {r["ref"]: r for r in listed["sessions"]}[started["ref"]]["state"] == "stopped"


def test_a_session_over_its_budget_is_stopped_and_says_so(env, capsys):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "pricey", "--budget", "1", "x")
    _transcript(env, started["session_id"])
    code, out = _run(capsys, "list")
    row = {r["ref"]: r for r in out["sessions"]}[started["ref"]]
    assert any(c["argv"][:1] == ["stop"] for c in _calls(env))
    assert row["state"] == "stopped"
    assert any("over its $1.00 budget" in n for n in out.get("notes", []))
    reg = json.loads(env["registry"].read_text())
    assert reg[started["ref"]]["over_budget"] is True


def test_owners_sessions_are_never_stopped_for_budget(env, capsys):
    env["state"].write_text(json.dumps([{"id": "otherid1", "sessionId": "owners-uuid", "name": "Ellis's",
                                         "cwd": "/x", "kind": "background", "state": "working"}]))
    _transcript(env, "owners-uuid")
    _run(capsys, "list")
    assert not any(c["argv"][:1] == ["stop"] for c in _calls(env))


def test_the_seed_puts_agents_on_his_path(env):
    from services import loops_seed

    done = loops_seed.seed_files()
    path = env["home"] / "bin" / "agents"
    assert done.get("bin/agents") in ("written", "upgraded") or path.exists()
    assert os.access(path, os.X_OK)
    text = path.read_text()
    backend = Path(__file__).resolve().parents[1]
    assert str(backend) in text and "services.agents.cli" in text
    r = subprocess.run([sys.executable, str(path), "--help"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "start" in r.stdout and "send" in r.stdout


def test_the_manual_names_agents():
    from services.toolset.manual import TOOL_MANUAL

    # The one sentence points at the seeded skill, where the verbs live (tests/test_agents_eval.py).
    assert "~/bin/agents" in TOOL_MANUAL and "skills/agents/SKILL.md" in TOOL_MANUAL


def test_start_trusts_only_the_directory_it_runs_in(env, capsys):
    # Claude Code 2.1.322 refuses a --bg session in an untrusted workspace ("Workspace not trusted.
    cfg = env["host_home"] / ".claude.json"
    cfg.write_text(json.dumps({"numStartups": 7, "projects": {"/elsewhere": {"hasTrustDialogAccepted": False,
                                                                             "allowedTools": ["X"]}}}))
    repo = _repo(env["tmp"] / "r")
    code, out = _run(capsys, "start", "--repo", str(repo), "--name", "t", "--budget", "1", "x")
    assert code == 0, out
    data = json.loads(cfg.read_text())
    assert data["numStartups"] == 7
    assert data["projects"]["/elsewhere"] == {"hasTrustDialogAccepted": False, "allowedTools": ["X"]}
    assert data["projects"][str(Path(out["cwd"]).resolve())]["hasTrustDialogAccepted"] is True
    assert set(data["projects"]) == {"/elsewhere", str(Path(out["cwd"]).resolve())}
    assert oct(cfg.stat().st_mode & 0o777) == "0o600"
    assert not (env["host_home"] / ".claude.json.lock").exists()


def test_trust_can_be_left_to_owner(env, capsys, monkeypatch):
    monkeypatch.setenv("AGENTS_TRUST_WORKTREE", "off")
    cfg = env["host_home"] / ".claude.json"
    cfg.write_text(json.dumps({"projects": {}}))
    repo = _repo(env["tmp"] / "r")
    code, out = _run(capsys, "start", "--repo", str(repo), "--name", "t", "--budget", "1", "x")
    assert code == 0 and json.loads(cfg.read_text()) == {"projects": {}}


def test_logs_are_plain_text_not_a_terminal_screen(env, capsys, monkeypatch):
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "--budget", "1", "x")
    monkeypatch.setenv("FAKE_CLAUDE_ANSI", "1")
    code, out = _run(capsys, "logs", started["ref"])
    assert code == 0
    assert "\x1b" not in out["log"]
    assert "Login reached its time limit · Please run /login" in out["log"]
    assert "\u2500" * 10 not in out["log"], "rules drawn across the screen are dropped"


def test_a_stopped_sessions_logs_come_from_its_transcript(env, capsys, monkeypatch):
    # 2.1.322: once a --bg session has stopped, `claude logs` fails (its daemon socket is gone).
    repo = _repo(env["tmp"] / "r")
    _, started = _run(capsys, "start", "--repo", str(repo), "--name", "s", "--budget", "1", "x")
    p = env["host_home"] / ".claude" / "projects" / "-p" / f"{started['session_id']}.jsonl"
    p.parent.mkdir(parents=True)
    p.write_text("\n".join(json.dumps(e) for e in [
        {"type": "user", "message": {"role": "user", "content": "print hello"}},
        {"type": "assistant", "message": {"id": "m1", "role": "assistant", "content": [
            {"type": "thinking", "thinking": "secret-ish"}, {"type": "text", "text": "hello"}]}},
    ]) + "\n")
    monkeypatch.setenv("FAKE_CLAUDE_LOGS_FAIL", "1")
    code, out = _run(capsys, "logs", started["ref"])
    assert code == 0, out
    assert out["log"].splitlines()[-2:] == ["user: print hello", "assistant: hello"]
    assert out["source"] == "transcript"
