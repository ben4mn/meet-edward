"""Evolution v2: Edward commissions a Claude Code session."""

from __future__ import annotations

import json
import os
import re
import subprocess
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.test_agents_claude_backend import FAKE_CLAUDE, _repo

FAKE_GH = textwrap.dedent(r'''
    #!/usr/bin/env python3
    import json, os, sys
    argv = sys.argv[1:]
    body = None
    if "--body-file" in argv:
        body = open(argv[argv.index("--body-file") + 1]).read()
    with open(os.environ["FAKE_GH_LOG"], "a") as f:
        f.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "home": os.environ.get("HOME"),
                            "body": body}) + "\n")
    if argv[:2] == ["pr", "create"]:
        print("https://github.com/example/edward/pull/4242"); sys.exit(0)
    if argv[:2] == ["repo", "view"]:
        print(json.dumps({"nameWithOwner": argv[2], "visibility": os.environ.get("FAKE_GH_VISIBILITY", "PRIVATE"),
                          "viewerPermission": "WRITE"})); sys.exit(0)
    if argv[:2] == ["api", "user"]:
        print(os.environ.get("FAKE_GH_USER", "example")); sys.exit(0)
    print("unexpected", argv, file=sys.stderr); sys.exit(3)
''').lstrip()

TRIPWIRE = textwrap.dedent('''
    #!/bin/sh
    echo "$0 $*" >> "{log}"
    exit 99
''').lstrip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(0o755)
    gh = bindir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    # A tripwire: a `claude` or `gh` found on PATH is the real one reached.
    trip_dir = tmp_path / "tripwire"
    trip_dir.mkdir()
    trip_log = tmp_path / "tripwire.log"
    for name in ("claude", "gh"):
        t = trip_dir / name
        t.write_text(TRIPWIRE.format(log=trip_log))
        t.chmod(0o755)
    monkeypatch.setenv("PATH", f"{trip_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    home = Path(os.environ["EDWARD_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / ".state").mkdir(exist_ok=True)
    for stale in (home / ".state" / "agents.json", home / ".state" / "wishes.json"):
        if stale.exists():
            stale.unlink()
    outbox = home / "outbox"
    if outbox.exists():
        for f in outbox.glob("*.json"):
            f.unlink()
    host_home = tmp_path / "hosthome"
    host_home.mkdir()
    remote = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    live = _repo(tmp_path / "srv" / "edward")
    (live / "backend" / "tests").mkdir(parents=True)
    (live / "backend" / "tests" / "conftest.py").write_text("# conftest\n")
    (live / "backend" / "services").mkdir()
    (live / "backend" / "services" / "thing.py").write_text("X = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=live, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "code"], cwd=live,
                   check=True)
    subprocess.run(["git", "remote", "add", "origin", str(remote)], cwd=live, check=True)
    subprocess.run(["git", "push", "-q", "origin", "main"], cwd=live, check=True, capture_output=True)

    monkeypatch.setenv("AGENTS_CLAUDE_BIN", str(fake))
    monkeypatch.setenv("AGENTS_GH_BIN", str(gh))
    monkeypatch.setenv("AGENTS_CLAUDE_HOME", str(host_home))
    monkeypatch.setenv("AGENTS_WORKTREE_ROOT", str(tmp_path / "wt"))
    monkeypatch.setenv("AGENTS_WATCH", "off")
    monkeypatch.setenv("EDWARD_LIVE_REPO", str(live))
    monkeypatch.setenv("EDWARD_RELEASES_DIR", str(tmp_path / "releases"))
    monkeypatch.setenv("EDWARD_COMPUTER_WORKTREE_ROOTS", str(tmp_path / "evolve"))
    monkeypatch.setenv("EDWARD_HUMAN_WORKTREE_ROOTS", str(tmp_path / "owners-worktrees"))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.jsonl"))
    monkeypatch.setenv("FAKE_CLAUDE_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("FAKE_GH_LOG", str(tmp_path / "gh.jsonl"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-real")
    monkeypatch.setenv("DATABASE_URL", "postgresql://edward@localhost:5432/edward")
    for name in ("AGENTS_PERMISSION_MODE", "EDWARD_CONVERSATION_ID", "EDWARD_PING", "AGENTS_EVENT_URL",
                 "FAKE_CLAUDE_COPY"):
        monkeypatch.delenv(name, raising=False)

    wish = {"id": "7f3c2a10-0000-4000-8000-000000000001", "title": "Fetch a URL I found myself",
            "why": "web_fetch refused a public link 4 times this week", "status": "open", "times_wanted": 3,
            "evidence": ["obs:o-web", "ledger:991"], "roadmap_id": None}
    (home / ".state" / "wishes.json").write_text(json.dumps([wish]))

    brief = tmp_path / "brief.md"
    brief.write_text("web_fetch refuses links that redirect once. Make it follow one same-site redirect; "
                     "test with a stubbed transport.\n")
    # A hosted origin, pushed to the local bare repo.
    from services.agents import evolve
    named = evolve.origin_repo
    monkeypatch.setattr(evolve, "origin_repo", lambda url: "example/edward" if url == str(remote) else named(url))
    data = {"tmp": tmp_path, "home": home, "host_home": host_home, "live": live, "remote": remote, "wish": wish,
            "brief": brief, "outbox": outbox, "registry": home / ".state" / "agents.json",
            "calls": tmp_path / "calls.jsonl", "gh": tmp_path / "gh.jsonl", "trip": trip_log, "fake": fake}
    yield data
    # Leave EDWARD_HOME as found: a spooled line for this fake wish would fail a later test's sweep ("no
    # wish 7f3c2a10…").
    for stale in (home / ".state" / "agents.json", home / ".state" / "wishes.json"):
        if stale.exists():
            stale.unlink()
    if outbox.exists():
        for f in list(outbox.glob("*.json")) + list(outbox.glob(".*.tmp")):
            f.unlink()
    assert not trip_log.exists(), f"a real binary was reached: {trip_log.read_text()}"


def _run(capsys, *argv):
    from services.agents import cli

    code = cli.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out)


def _lines(path: Path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def _spooled(env):
    return [json.loads(f.read_text()) for f in sorted(env["outbox"].glob("*.json"))] if env["outbox"].exists() else []


def _evolve(env, capsys, *extra):
    return _run(capsys, "evolve", env["wish"]["id"][:8], "--budget", "6", "--brief", str(env["brief"]), *extra)


# ----------------------------------------------------------------- start --

def test_an_evolve_start_lands_in_edward_evolve_never_the_live_repo(env, capsys):
    from services.agents.claude_backend import ClaudeBackend

    # The binary is the stub by absolute path in a temp dir, never the real one.
    assert ClaudeBackend().binary() == str(env["fake"]) and str(env["tmp"]) in ClaudeBackend().binary()

    code, out = _evolve(env, capsys)
    assert code == 0 and out["ok"] is True, out
    wt = Path(out["cwd"]).resolve()
    evolve = (env["tmp"] / "evolve").resolve()
    live = env["live"].resolve()
    assert wt.parent == evolve
    assert live != wt and live not in wt.parents and wt not in live.parents
    assert out["branch"].startswith("evolve/")
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=wt, capture_output=True, text=True).stdout
    assert branch.strip() == out["branch"]
    # The live checkout did not move.
    head = subprocess.run(["git", "branch", "--show-current"], cwd=live, capture_output=True, text=True).stdout
    assert head.strip() == "main"

    bg = [c for c in _lines(env["calls"]) if "--bg" in c["argv"]]
    assert len(bg) == 1
    assert Path(bg[0]["cwd"]).resolve() == wt
    assert bg[0]["api_key"] is False and bg[0]["db"] is False
    argv = bg[0]["argv"]
    assert argv[argv.index("--model") + 1] == "opus"
    prompt = argv[-1]
    # His brief, the wish and its evidence, and the rules of the work.
    assert "follow one same-site redirect" in prompt
    assert "Fetch a URL I found myself" in prompt and "obs:o-web" in prompt and "ledger:991" in prompt
    assert env["wish"]["id"] in prompt
    for must in ("red/red/green", "fail twice", "with-test-db-lock.sh", ":5433", str(wt), out["report"],
                 "push it anywhere, merge it or open a PR"):
        assert must in prompt, must
    assert str(live) in prompt  # Named, as the place never to touch

    # The brief and the report path live in his home.
    assert Path(out["brief"]).read_text().startswith("web_fetch refuses")
    assert Path(out["report"]).parent == Path(out["brief"]).parent
    assert str(env["home"]) in out["brief"]

    reg = json.loads(env["registry"].read_text())[out["ref"]]
    assert reg["kind"] == "evolve" and reg["wish_id"] == env["wish"]["id"]
    assert reg["wish_title"] == "Fetch a URL I found myself"
    assert reg["base_sha"] and reg["base_branch"] == "main"
    assert reg["report"] == out["report"] and reg["brief"] == out["brief"]

    # The wish hears it: building, with what was started.
    spool = [s for s in _spooled(env) if s.get("cmd") == "wish"]
    assert len(spool) == 1
    assert spool[0]["id"] == env["wish"]["id"] and spool[0]["status"] == "building"
    assert out["ref"] in spool[0]["why"] and out["branch"] in spool[0]["why"]


def test_a_commission_runs_at_high_effort_unless_he_says(env, capsys):
    """A change to his own code gets the strong model thinking hard."""
    def effort():
        argv = [c for c in _lines(env["calls"]) if "--bg" in c["argv"]][-1]["argv"]
        return argv[argv.index("--effort") + 1]

    _, out = _evolve(env, capsys)
    assert effort() == "high"
    assert json.loads(env["registry"].read_text())[out["ref"]]["effort"] == "high"
    _, out = _evolve(env, capsys, "--name", "typo", "--effort", "low")
    assert effort() == "low"
    assert json.loads(env["registry"].read_text())[out["ref"]]["effort"] == "low"


def test_evolve_says_what_else_is_in_flight(env, capsys):
    _evolve(env, capsys, "--name", "first")
    code, out = _evolve(env, capsys, "--name", "second")
    assert code == 0, out
    assert any("first" in s for s in out.get("in_flight", [])), out


def test_an_unknown_wish_still_starts_and_says_so(env, capsys):
    code, out = _run(capsys, "evolve", "deadbeef-not-a-wish", "--budget", "3", "--brief", str(env["brief"]))
    assert code == 0, out
    assert "deadbeef-not-a-wish" in out["note"]


@pytest.mark.parametrize("brief", ["", "   \n"])
def test_a_commission_needs_his_brief(env, capsys, brief):
    env["brief"].write_text(brief)
    code, out = _evolve(env, capsys)
    assert code != 0 and out["ok"] is False and "brief" in out["error"]
    assert not [c for c in _lines(env["calls"]) if "--bg" in c["argv"]]


def test_the_brief_can_come_on_stdin(env, capsys, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("Make the hub's slideshow skip blurred photos.\n"))
    code, out = _run(capsys, "evolve", env["wish"]["id"], "--budget", "4", "--brief", "-")
    assert code == 0, out
    bg = [c for c in _lines(env["calls"]) if "--bg" in c["argv"]][0]
    assert "skip blurred photos" in bg["argv"][-1]


@pytest.mark.parametrize("root", ["live_sub", "above_live", "owners"])
def test_the_evolve_root_is_never_in_or_above_the_live_repo_or_owners_worktrees(env, capsys, monkeypatch, root):
    tmp = env["tmp"]
    where = {"live_sub": env["live"] / "wt", "above_live": tmp / "srv", "owners": tmp / "owners-worktrees" / "evo"}[root]
    monkeypatch.setenv("EDWARD_COMPUTER_WORKTREE_ROOTS", str(where))
    code, out = _evolve(env, capsys)
    assert code != 0 and out["ok"] is False, out
    assert out["error"].startswith("Tool error:") and "never" in out["error"]
    assert not [c for c in _lines(env["calls"]) if "--bg" in c["argv"]], "claude must not be called"
    listed = subprocess.run(["git", "worktree", "list"], cwd=env["live"], capture_output=True, text=True).stdout
    assert len(listed.strip().splitlines()) == 1, listed


# ---------------------------------------------------------------- --

def _commit_work(wt: Path, *, protected: bool = False) -> None:
    (wt / "backend" / "tests" / "test_redirects.py").write_text("def test_one_redirect():\n    assert True\n")
    (wt / "backend" / "services" / "thing.py").write_text("X = 2\n")
    if protected:
        (wt / "backend" / "tests" / "conftest.py").write_text("# conftest, changed\n")
    subprocess.run(["git", "add", "-A"], cwd=wt, check=True)
    subprocess.run(["git", "-c", "user.email=s@s", "-c", "user.name=session", "commit", "-q", "-m",
                    "web_fetch follows one same-site redirect"], cwd=wt, check=True)


REPORT = ("## Red/red/green\n- test_one_redirect: FAILED (AssertionError: no redirect followed) twice\n"
          "- then green: 1 passed\n")


def test_review_gives_him_the_branch_facts(env, capsys):
    _, out = _evolve(env, capsys)
    wt = Path(out["cwd"])
    _commit_work(wt, protected=True)
    (wt / "scratch.txt").write_text("left behind")
    Path(out["report"]).write_text(REPORT)

    code, rv = _run(capsys, "review", out["ref"])
    assert code == 0 and rv["ok"] is True, rv
    assert rv["branch"] == out["branch"] and rv["base_branch"] == "main"
    assert [c["subject"] for c in rv["commits"]] == ["web_fetch follows one same-site redirect"]
    assert set(rv["files"]) == {"backend/tests/test_redirects.py", "backend/services/thing.py",
                                "backend/tests/conftest.py"}
    assert "backend/tests/test_redirects.py" in rv["tests_touched"]
    assert "backend/tests/conftest.py" in rv["protected_touched"]
    assert "scratch.txt" in rv["uncommitted"]
    assert "twice" in rv["report"]
    assert rv["wish"]["id"] == env["wish"]["id"]
    assert "--pass" in rv["next"]


def test_review_with_no_report_says_so(env, capsys):
    _, out = _evolve(env, capsys)
    _commit_work(Path(out["cwd"]))
    code, rv = _run(capsys, "review", out["ref"])
    assert code == 0, rv
    assert rv["report"] is None and "no report" in " ".join(rv.get("notes", []))


# -------------------------------------------------------------------- pr --

def test_pr_pushes_the_branch_and_opens_one_with_the_brief_report_review_and_evidence(env, capsys):
    _, out = _evolve(env, capsys)
    wt = Path(out["cwd"])
    _commit_work(wt)
    Path(out["report"]).write_text(REPORT)
    review = env["tmp"] / "review.md"
    review.write_text("Read the diff: one helper, one test; the test fails without it. Good to go.")

    code, pr = _run(capsys, "pr", out["ref"], "--review", str(review))
    assert code == 0 and pr["ok"] is True, pr
    assert pr["url"] == "https://github.com/example/edward/pull/4242"

    # Pushed to origin, the branch as the session left it.
    heads = subprocess.run(["git", "ls-remote", "--heads", str(env["remote"])], capture_output=True,
                           text=True).stdout
    assert f"refs/heads/{out['branch']}" in heads

    calls = [c for c in _lines(env["gh"]) if c["argv"][0] == "pr"]
    assert len(calls) == 1
    argv = calls[0]["argv"]
    assert argv[:2] == ["pr", "create"]
    assert argv[argv.index("--base") + 1] == "main" and argv[argv.index("--head") + 1] == out["branch"]
    assert "merge" not in argv and not any(c["argv"][:2] == ["pr", "merge"] for c in calls)
    assert Path(calls[0]["cwd"]).resolve() == wt.resolve()
    assert calls[0]["home"] == str(env["host_home"])  # Ellis's gh login, not $HOME=~/edward-home
    body = calls[0]["body"]
    for must in ("follow one same-site redirect",  # The brief
                 "FAILED (AssertionError: no redirect followed) twice",  # red/red/green
                 "Good to go",  # His review
                 "Fetch a URL I found myself", "obs:o-web", "ledger:991", env["wish"]["id"]):
        assert must in body, must
    title = argv[argv.index("--title") + 1]
    assert title

    reg = json.loads(env["registry"].read_text())[out["ref"]]
    assert reg["pr_url"] == pr["url"]
    spool = [s for s in _spooled(env) if s.get("cmd") == "wish"]
    assert spool[-1]["id"] == env["wish"]["id"] and pr["url"] in spool[-1]["why"]
    assert spool[-1]["status"] == "building"


def test_pr_needs_his_review_and_a_commit(env, capsys):
    _, out = _evolve(env, capsys)
    review = env["tmp"] / "review.md"
    review.write_text("")
    code, pr = _run(capsys, "pr", out["ref"], "--review", str(review))
    assert code != 0 and "review" in pr["error"]
    review.write_text("Looks fine.")
    code, pr = _run(capsys, "pr", out["ref"], "--review", str(review))
    assert code != 0 and "no commits" in pr["error"]
    assert not _lines(env["gh"])


def test_pr_without_a_report_says_so_in_the_body(env, capsys):
    _, out = _evolve(env, capsys)
    _commit_work(Path(out["cwd"]))
    review = env["tmp"] / "review.md"
    review.write_text("I ran the test myself: green.")
    code, pr = _run(capsys, "pr", out["ref"], "--review", str(review))
    assert code == 0, pr
    assert "wrote no report" in _lines(env["gh"])[-1]["body"]


# ----------------------------------------------------------------- watch --

def _item(env, cls="done"):
    row = {"name": "fetch-redirect", "kind": "evolve", "wish_id": env["wish"]["id"],
           "wish_title": "Fetch a URL I found myself", "repo": str(env["live"]),
           "worktree": "/x/evolve/fetch-redirect", "cwd": "/x/evolve/fetch-redirect",
           "branch": "evolve/fetch-redirect", "budget_usd": 6.0, "started_at": "2026-12-20T15:00:00Z",
           "report": "/h/evolve/fetch-redirect/report.md"}
    return {"ref": "mac:abc12345", "cls": cls, "row": row, "cost_usd": 2.5}


@pytest.mark.unit
def test_a_finished_evolve_session_wakes_him_with_the_wish_and_the_next_step(env):
    from services.agents import watch

    now = datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc)
    text = watch.render([_item(env)], [], now)
    assert "Fetch a URL I found myself" in text and env["wish"]["id"] in text
    assert "agents review mac:abc12345" in text and "agents review mac:abc12345 --pass" in text
    assert "/h/evolve/fetch-redirect/report.md" in text
    assert "puts it live" in text


@pytest.mark.integration
async def test_the_wish_hears_how_its_session_ended(clean_db, env):
    from services import wishlist_service as ws
    from services.agents import watch

    w = await ws.add_wish(title="Fetch a URL I found myself", why="refused 4 times")
    await ws.update_wish(w["id"], status="building")
    item = _item(env, cls="failed")
    item["row"]["wish_id"] = w["id"]
    item["error"] = "Login expired"
    await watch.note_wishes([item], datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc))
    got = (await ws.list_wishes())[0]
    assert "mac:abc12345" in got["detail"] and "failed" in got["detail"]
    assert got["status"] == "building" and got["times_wanted"] == 1


# ------------------------------------------------------- what he can read --

@pytest.mark.integration
async def test_the_snapshot_gives_his_scripts_the_wishes_with_evidence(clean_db):
    from services import spool_service, wishlist_service as ws
    from services.computer import home

    w = await ws.add_wish(title="Read PDF attachments", why="a vet invoice", evidence=["obs:o-pdf"])
    old = await ws.add_wish(title="Old thing", why="")
    await ws.update_wish(old["id"], status="done")
    await spool_service.write_snapshot()
    rows = json.loads((home.edward_home() / ".state" / "wishes.json").read_text())
    assert [r["id"] for r in rows] == [w["id"]]
    assert rows[0]["evidence"] == ["obs:o-pdf"] and rows[0]["why"] == "a vet invoice"


@pytest.mark.integration
async def test_the_free_pack_shows_wish_ids_and_evidence(clean_db):
    from services import mind_service as ms, wishlist_service as ws

    w = await ws.add_wish(title="Read PDF attachments", why="a vet invoice", evidence=["obs:o-pdf", "note:n1"])
    lines = await ms._wishes_source()
    assert lines and lines[0].startswith(f"[{w['id'][:8]}] Read PDF attachments")
    assert "2 evidence" in lines[0]


@pytest.mark.unit
def test_the_free_pack_points_a_wish_at_a_commission():
    from services import mind_service as ms

    def _pack(**kw):
        now = datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc)
        return ms.MindPack(now=now, last_wake_at=now, attention={}, messages=[], calendar=[], board="", notes="",
                           pushes="", thoughts=[], actions=[], surfaces={}, **kw)

    text = ms.render_pack(_pack(reason="free", wishes=["[7f3c2a10] Fetch a URL I found myself — refused"]))
    assert "agents evolve" in text and "skills/evolve/SKILL.md" in text
    empty = ms.render_pack(_pack(reason="free", wishes=[]))
    assert "agents evolve" not in empty


@pytest.mark.unit
def test_the_nightly_wishlist_lines_point_at_a_commission():
    from services import failure_facts as ff

    lines = ff.wish_lines([{"id": "w-1", "title": "Fetch a URL", "status": "open", "times_wanted": 2,
                            "evidence": ["obs:1"]}])
    text = "\n".join(lines)
    assert "agents evolve" in text and "skills/evolve/SKILL.md" in text


@pytest.mark.unit
def test_no_text_of_his_says_a_session_needs_a_budget():
    from services import failure_facts as ff, loops_seed
    from services.agents import cli, evolve
    from services.mind_service import EVOLVE_LINE

    texts = {"agents skill": loops_seed.AGENTS_SKILL_TEXT, "evolve skill": loops_seed.EVOLVE_SKILL_TEXT,
             "bin/agents": loops_seed.agents_text(), "free pack": EVOLVE_LINE,
             "nightly": "\n".join(ff.wish_lines([{"id": "w-1", "title": "Fetch a URL", "status": "open"}])),
             "agents --help": cli.__doc__, "evolve.py": evolve.__doc__}
    for where, text in texts.items():
        for usage in re.findall(r"agents (?:start|evolve)\b[^`]*?--budget", text):
            assert usage.endswith("[--budget"), f"{where}: {usage}"
        for old in ("Every `start` takes", "every start\nhas one", "$3–5"):
            assert old not in text, f"{where}: {old}"
    assert "Nothing caps" in loops_seed.AGENTS_SKILL_TEXT


def test_the_evolve_skill_is_seeded_and_indexed():
    from services import loops_seed
    from services.computer import home

    loops_seed.seed_files()
    root = home.edward_home()
    skill = (root / "skills" / "evolve" / "SKILL.md").read_text()
    for must in ("agents evolve", "--brief", "--budget", "agents review", "--pass", "agents undo", "agents ship", "red/red/green",
                 "~/edward-evolve", "evidence", "edward wish", "one at a time", "back by itself if it breaks"):
        assert must in skill, must
    assert "skills/evolve/SKILL.md" in (root / "SKILLS.md").read_text()
    launcher = (root / "bin" / "agents").read_text()
    assert "agents evolve" in launcher and "agents ship" in launcher


# ------------------------------------------- B15 the plumbing holds --

@pytest.mark.parametrize("how", ["symlink_into_live", "symlink_to_owners", "dotdot_into_live"])
def test_the_root_check_resolves_symlinks_and_dotdot(env, capsys, monkeypatch, how):
    tmp = env["tmp"]
    (tmp / "owners-worktrees").mkdir(exist_ok=True)
    if how == "symlink_into_live":
        (tmp / "innocent").symlink_to(env["live"])
        where = tmp / "innocent" / "evo"
    elif how == "symlink_to_owners":
        (tmp / "innocent").symlink_to(tmp / "owners-worktrees")
        where = tmp / "innocent"
    else:
        where = tmp / "evolve" / ".." / "srv" / "edward" / "evo"
    monkeypatch.setenv("EDWARD_COMPUTER_WORKTREE_ROOTS", str(where))
    code, out = _evolve(env, capsys)
    assert code != 0 and "never" in out["error"], out
    assert not [c for c in _lines(env["calls"]) if "--bg" in c["argv"]]


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def test_the_clone_starts_from_what_runs_knows_no_remote_and_the_live_checkout_never_moves(env, capsys):
    live, tmp = env["live"], env["tmp"]
    other = tmp / "other"
    subprocess.run(["git", "clone", "-q", str(env["remote"]), str(other)], check=True)
    (other / "pushed.txt").write_text("merged on GitHub, not yet pulled on the host Mac\n")
    _git(other, "add", "-A")
    _git(other, "-c", "user.email=o@o", "-c", "user.name=o", "commit", "-q", "-m", "elsewhere")
    _git(other, "push", "-q", "origin", "main")
    (live / "scratch-in-live.txt").write_text("Ellis's uncommitted work\n")
    before = (_git(live, "rev-parse", "HEAD"), _git(live, "branch", "--show-current"),
              _git(live, "status", "--porcelain"), _git(live, "diff", "--cached", "--stat"))

    code, out = _evolve(env, capsys)
    assert code == 0, out
    assert _git(Path(out["cwd"]), "rev-parse", "HEAD") == before[0]  # what runs, not what origin has
    assert _git(Path(out["cwd"]), "remote") == ""
    after = (_git(live, "rev-parse", "HEAD"), _git(live, "branch", "--show-current"),
             _git(live, "status", "--porcelain"), _git(live, "diff", "--cached", "--stat"))
    assert after == before


@pytest.mark.parametrize("base", ["--force", "-b"])
def test_a_base_that_looks_like_an_option_is_refused(env, capsys, base):
    code, out = _evolve(env, capsys, f"--base={base}")
    assert code != 0 and "base" in out["error"], out
    assert not [c for c in _lines(env["calls"]) if "--bg" in c["argv"]]


def test_the_session_env_has_no_api_key_no_pg_and_tests_on_5433(env, capsys, monkeypatch):
    monkeypatch.setenv("AGENTS_CLAUDE_AUTH", "api")
    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.setenv("PGOPTIONS", "-c search_path=x")
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://edward:edward@localhost:5432/edward")
    code, out = _evolve(env, capsys)
    assert code == 0, out
    calls = [c for c in _lines(env["calls"]) if Path(c["cwd"]).resolve() == Path(out["cwd"]).resolve()]
    assert calls
    for c in calls:
        e = c["env"]
        assert not [k for k in e if k.startswith("PG")], e
        assert "ANTHROPIC_API_KEY" not in e and "ANTHROPIC_AUTH_TOKEN" not in e and "DATABASE_URL" not in e, e
        url = e.get("TEST_DATABASE_URL", "")
        assert ":5433/" in url and url.endswith("_test"), e


def _tamper(env, ref, **fields):
    reg = json.loads(env["registry"].read_text())
    reg[ref].update(fields)
    env["registry"].write_text(json.dumps(reg))


@pytest.mark.parametrize("branch", ["main", "evolve/x:main", "+evolve/x", "agents/other"])
def test_pr_pushes_only_the_sessions_own_evolve_branch(env, capsys, branch):
    _, out = _evolve(env, capsys)
    _commit_work(Path(out["cwd"]))
    live = env["live"]
    (live / "unrelated.txt").write_text("x\n")
    _git(live, "add", "-A")
    _git(live, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "local only")
    remote_before = _git(live, "ls-remote", "--heads", str(env["remote"]))
    _tamper(env, out["ref"], branch=branch)
    code, pr = _run(capsys, "pr", out["ref"], "--review", "I read it.")
    assert code != 0 and pr["ok"] is False, pr
    assert _git(live, "ls-remote", "--heads", str(env["remote"])) == remote_before
    assert not _lines(env["gh"])


def test_pr_refuses_a_session_that_is_not_a_commission(env, capsys):
    _, out = _evolve(env, capsys)
    _commit_work(Path(out["cwd"]))
    _tamper(env, out["ref"], kind=None)
    code, pr = _run(capsys, "pr", out["ref"], "--review", "I read it.")
    assert code != 0 and "evolve" in pr["error"], pr
    assert not _lines(env["gh"])


def test_pr_never_forces_over_a_diverged_remote_branch(env, capsys):
    _, out = _evolve(env, capsys)
    wt = Path(out["cwd"])
    _commit_work(wt)
    other = env["tmp"] / "other"
    subprocess.run(["git", "clone", "-q", str(env["remote"]), str(other)], check=True)
    _git(other, "checkout", "-q", "-b", out["branch"])
    (other / "theirs.txt").write_text("someone else's\n")
    _git(other, "add", "-A")
    _git(other, "-c", "user.email=o@o", "-c", "user.name=o", "commit", "-q", "-m", "theirs")
    _git(other, "push", "-q", "origin", out["branch"])
    theirs = _git(other, "rev-parse", "HEAD")
    code, pr = _run(capsys, "pr", out["ref"], "--review", "I read it.")
    assert code != 0 and "push" in pr["error"], pr
    assert theirs in _git(env["live"], "ls-remote", "--heads", str(env["remote"]), out["branch"])
    assert not [c for c in _lines(env["gh"]) if c["argv"][0] == "pr"]


# ------------------------------------------------- big changes --

def test_the_session_is_told_the_version_before_must_still_run(env, capsys):
    _, out = _evolve(env, capsys)
    prompts = json.dumps([json.loads(x) for x in env["calls"].read_text().splitlines()])
    assert "The database: the version that runs now must still work" in prompts
