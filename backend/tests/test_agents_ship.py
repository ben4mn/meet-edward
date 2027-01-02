"""He puts his own tested change live, and takes it back: the whole way, with a stand-in for every outside program."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from tests.test_agents_evolve import _evolve, _git, _lines, _run, _spooled, env  # noqa: F401

from services.agents import ship  # noqa: E402
from services.agents.ship import _spawn as SPAWN  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ROLLOUT = REPO / "scripts" / "self_rollout.py"
GATE = '''import json, sys
a = sys.argv[1:]
result = {result!r}
json.dump({{"result": result, "stages": [{{"name": "backend tests", "ok": result == "pass", "failed": [] if result == "pass"
           else ["tests/test_x.py::test_y"]}}], "failed": [], "missing": ["the test database"], "log": "/tmp/gate.log"}},
          open(a[a.index("--report") + 1], "w"))
'''


class Edward(BaseHTTPRequestHandler):
    """The running Edward: healthy unless the live code says otherwise."""
    live: Path
    asked: list
    verdict = {"verdict": "pass", "reasons": []}
    quiet = True

    def _say(self, code, body):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        broken = "BROKEN" in (self.live / "backend/services/thing.py").read_text()
        if self.path.startswith("/api/release"):
            return self._say(200, {"quiescent": self.quiet, "busy": [] if self.quiet else ["turn:abc"]})
        self._say(500 if broken else 200, {})

    def do_POST(self):
        self.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self._say(200, self.verdict)

    def log_message(self, *a):
        pass


@pytest.fixture
def mac(env, monkeypatch, tmp_path):  # noqa: F811
    from services.agents import ship

    live = env["live"]
    done = tmp_path / "restarts.log"
    files = {"scripts/lib/edward-env.sh": 'edward_service_path() { echo "$PATH"; }\n',
             "scripts/self_rollout.py": ROLLOUT.read_text(),
             "restart.sh": 'launchctl kickstart -k "gui/1/com.meet-edward.$1"\n',
             "frontend/ensure-build.sh": "needs_build() { return 1; }\n",
             "frontend/deploy-build.sh": 'mkdir -p frontend/.next.prev; cp frontend/.next/BUILD_ID frontend/.next.prev/; '
                                         f'echo new > frontend/.next/BUILD_ID; echo build >> "{done}"\n',
             "frontend/rollback-build.sh": f'cp frontend/.next.prev/BUILD_ID frontend/.next/BUILD_ID; echo unbuild >> "{done}"\n',
             "frontend/page.tsx": "one\n", ".gitignore": ".next*\n.env\n",
             "backend/scripts/backup_memories.sh": f'echo backup >> "{done}"\n', "backend/services/database.py": "T = 1\n"}
    for name, text in files.items():
        (live / name).parent.mkdir(parents=True, exist_ok=True)
        (live / name).write_text(text)
    (live / "frontend/.next").mkdir()
    (live / "frontend/.next/BUILD_ID").write_text("old\n")
    _git(live, "add", "-A")
    _git(live, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "scripts")
    _git(live, "push", "-q", "origin", "main")
    launchctl = tmp_path / "tripwire" / "launchctl"
    launchctl.write_text(f'#!/bin/sh\necho "$@" >> "{done}"\n')
    launchctl.chmod(0o755)
    gate = tmp_path / "gate.py"
    gate.write_text(GATE.format(result="pass"))
    handler = type("Handler", (Edward,), {"live": live, "asked": []})
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    for name, value in {"AGENTS_GATE_SCRIPT": gate, "AGENTS_REVIEW_URL": url + "/api/agents/review",
                        "EDWARD_ROLLOUT_BACKEND_URL": url, "EDWARD_ROLLOUT_FRONTEND_URL": url, "EDWARD_ROLLOUT_POLL_S": "0.05",
                        "EDWARD_ROLLOUT_WATCH_S": "0.3", "EDWARD_ROLLOUT_BOOT_S": "0.3", "EDWARD_ROLLOUT_QUIET_S": "0.2",
                        "EDWARD_COMPUTER_DIR": tmp_path / "computer", "EDWARD_HEALTH_STATE": tmp_path / "health",
                        "EDWARD_SELF_DEPLOY": "on"}.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("EDWARD_SCHEDULER_ALIVE_PATH", raising=False)

    def here(job, log):
        with open(log, "a") as out, contextlib.redirect_stdout(out):
            ship.run_job(str(job))

    monkeypatch.setattr(ship, "_spawn", here)
    yield {**env, "gate": gate, "edward": handler, "url": url,
           "did": lambda: done.read_text().splitlines() if done.exists() else [], "before": _git(live, "rev-parse", "HEAD")}
    server.shutdown()


def _change(mac, capsys, **files):
    """A commission whose session wrote ``files``; its ref."""
    _, out = _evolve(mac, capsys)
    for name, text in (files or {"thing": "X = 2\n"}).items():
        path = Path(out["cwd"]) / {"thing": "backend/services/thing.py", "page": "frontend/page.tsx", "rails": "backend/tests/conftest.py",
                                   "schema": "backend/services/database.py"}[name]
        path.write_text(text)
    _git(Path(out["cwd"]), "commit", "-qam", "better")
    return out["ref"]


def _pass(capsys, ref):
    code, out = _run(capsys, "review", ref, "--pass", "I read the diff.")
    return code, out


def _wakes(mac):
    return [s["text"] for s in _spooled(mac) if s["cmd"] == "wake"]


def _shipped(mac):
    from services.agents import ship

    ids = [s["id"] for s in _spooled(mac) if s["cmd"] == "shipped"]
    return [r for r in ship.history() if r["id"] in ids]


def test_a_reviewed_change_is_tested_goes_live_and_is_kept(mac, capsys):
    ref = _change(mac, capsys, thing="X = 2\n", page="two\n")
    code, out = _pass(capsys, ref)
    assert code == 0 and out["started"], out
    live = mac["live"]
    assert (live / "backend/services/thing.py").read_text() == "X = 2\n"
    assert _git(live, "rev-parse", "HEAD^1") == mac["before"]  # his work is one merge: one thing to take out
    assert mac["did"]() == ["build", "kickstart -k gui/1/com.meet-edward.backend", "kickstart -k gui/1/com.meet-edward.frontend"]
    [done] = _shipped(mac)
    assert done["result"] == "deployed" and done["review"] == "I read the diff." and not _wakes(mac)
    assert not mac["edward"].asked  # nothing protected: no second review


def test_a_failed_gate_changes_nothing_and_wakes_him(mac, capsys):
    ref = _change(mac, capsys)
    mac["gate"].write_text(GATE.format(result="fail"))
    _pass(capsys, ref)
    assert _git(mac["live"], "rev-parse", "HEAD") == mac["before"] and not mac["did"]()
    [text] = _wakes(mac)
    assert "tests/test_x.py::test_y" in text and "did not go live" in text and not _shipped(mac)


def test_a_mac_that_cannot_test_says_what_is_missing(mac, capsys):
    ref = _change(mac, capsys)
    mac["gate"].write_text(GATE.format(result="unavailable"))
    _pass(capsys, ref)
    assert "the test database" in _wakes(mac)[0] and _git(mac["live"], "rev-parse", "HEAD") == mac["before"]


def test_a_change_that_breaks_him_comes_back_by_itself(mac, capsys):
    (mac["live"] / "notes.txt").write_text("the owner's own\n")
    ref = _change(mac, capsys, thing="BROKEN\n", page="two\n")
    _pass(capsys, ref)
    live = mac["live"]
    assert _git(live, "rev-parse", "HEAD") == mac["before"] and (live / "backend/services/thing.py").read_text() == "X = 1\n"
    assert (live / "frontend/.next/BUILD_ID").read_text() == "old\n" and (live / "notes.txt").exists()
    assert mac["did"]()[0] == "build" and "unbuild" in mac["did"]()
    [done] = _shipped(mac)
    assert done["result"] == "rolled_back" and "did not come up" in done["why"]


def test_going_back_keeps_what_others_committed_since(mac, capsys):
    ref = _change(mac, capsys, page="two\n")
    _pass(capsys, ref)
    live = mac["live"]
    (live / "theirs.txt").write_text("x\n")
    _git(live, "add", "-A")
    _git(live, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "theirs")
    r = subprocess.run([sys.executable, str(ROLLOUT), "back", "frontend", "--why", "it went dark"], capture_output=True, text=True)
    assert r.returncode == 10, r.stderr
    assert (live / "theirs.txt").exists() and (live / "frontend/page.tsx").read_text() == "one\n"


@pytest.mark.parametrize("how", ["dirty", "detached", "dirty by then"])
def test_a_checkout_someone_is_working_in_is_left_alone(mac, capsys, how):
    ref = _change(mac, capsys)
    if how == "dirty":
        (mac["live"] / "frontend/page.tsx").write_text("half done\n")
    elif how == "detached":
        _git(mac["live"], "checkout", "-q", "--detach")
    else:
        mac["gate"].write_text(GATE.format(result="pass") + f"open({str(mac['live'] / 'frontend/page.tsx')!r}, 'w').write('half done')\n")
    code, out = _pass(capsys, ref)
    assert _git(mac["live"], "rev-parse", "HEAD") == mac["before"] and not mac["did"]()
    said = _wakes(mac)[0] if how == "dirty by then" else out["error"]
    assert ("not on a branch" if how == "detached" else "(frontend/page.tsx)") in said


def test_no_quiet_moment_means_not_now(mac, capsys):
    ref = _change(mac, capsys)
    mac["edward"].quiet = False
    _pass(capsys, ref)
    assert "no quiet moment" in _wakes(mac)[0] and _git(mac["live"], "rev-parse", "HEAD") == mac["before"]


def test_a_protected_change_needs_a_second_review(mac, capsys):
    ref = _change(mac, capsys, rails="# looser\n")
    mac["edward"].verdict = {"verdict": "fail", "reasons": ["it loosens the guard"]}
    _pass(capsys, ref)
    assert "it loosens the guard" in _wakes(mac)[0] and _git(mac["live"], "rev-parse", "HEAD") == mac["before"]
    assert "looser" in mac["edward"].asked[0]["diff"]
    mac["edward"].verdict = {"verdict": "pass", "reasons": []}
    assert _run(capsys, "ship", ref)[0] == 0  # his review of that commit still holds
    assert _git(mac["live"], "rev-parse", "HEAD") != mac["before"]


def test_a_deleted_test_is_protected(mac, capsys):
    from services.agents import evolve

    test = mac["live"] / "backend/tests/test_old.py"
    test.write_text("def test(): pass\n")
    _git(mac["live"], "add", "-A")
    _git(mac["live"], "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "t")
    _, out = _evolve(mac, capsys)
    _git(Path(out["cwd"]), "rm", "-q", "backend/tests/test_old.py")
    _git(Path(out["cwd"]), "commit", "-qm", "gone")
    assert evolve.protected_in(Path(out["cwd"]), "HEAD~1", "HEAD") == ["backend/tests/test_old.py"]


def test_a_schema_change_is_backed_up_first(mac, capsys):
    _pass(capsys, _change(mac, capsys, schema="T = 2\n"))
    assert mac["did"]()[0] == "backup"


def test_his_own_work_and_the_owners_meanwhile_are_tested_together(mac, capsys):
    ref = _change(mac, capsys)
    (mac["live"] / "frontend/page.tsx").write_text("theirs\n")
    _git(mac["live"], "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "theirs")
    _pass(capsys, ref)
    assert (mac["live"] / "frontend/page.tsx").read_text() == "theirs\n"
    assert (mac["live"] / "backend/services/thing.py").read_text() == "X = 2\n"


def test_undo_takes_the_last_one_out_without_testing_known_code_again(mac, capsys):
    _pass(capsys, _change(mac, capsys))
    mac["gate"].write_text(GATE.format(result="fail"))
    code, out = _run(capsys, "undo", "--why", "it was worse")
    assert code == 0, out
    assert (mac["live"] / "backend/services/thing.py").read_text() == "X = 1\n"
    assert [r["result"] for r in _shipped(mac)] == ["deployed", "deployed"]
    code, out = _run(capsys, "undo", "--why", "again")
    assert code == 1 and "no live change" in out["error"]


def test_it_needs_his_review_of_the_commit_it_is_on(mac, capsys):
    ref = _change(mac, capsys)
    code, out = _run(capsys, "ship", ref)
    assert code == 1 and "read it first" in out["error"]


def test_switched_off_the_owner_gets_the_commands(mac, capsys):
    (mac["live"] / ".env").write_text("EDWARD_SELF_DEPLOY=off\n")  # the environment still says on
    ref = _change(mac, capsys, page="two\n")
    code, out = _pass(capsys, ref)
    assert code == 0 and out["started"] is False and "deploy-build.sh" in out["next"] and "git merge FETCH_HEAD" in out["next"]
    assert _run(capsys, "ship", ref)[0] == 1 and _git(mac["live"], "rev-parse", "HEAD") == mac["before"]


def test_one_at_a_time(mac, capsys):
    from services.agents import ship

    ref = _change(mac, capsys)
    lock = ship.Busy()
    assert lock.take()
    code, out = _pass(capsys, ref)
    lock.file.close()
    assert code == 1 and "one change goes live at a time" in out["error"]


def test_the_worker_runs_on_by_itself(mac, capsys, monkeypatch):
    from services.agents import ship

    monkeypatch.setattr(ship, "_spawn", SPAWN)
    code, out = _pass(capsys, _change(mac, capsys))
    assert code == 0, out
    for _ in range(300):
        if _shipped(mac):
            break
        time.sleep(0.1)
    assert _shipped(mac)[0]["result"] == "deployed", Path(out["log"]).read_text()


# ------------------------------------------------------------ interrupted --

def _half_way(mac, capsys, phase):
    """A rollout that died in ``phase``, as its state says."""
    from services.agents import ship

    _pass(capsys, _change(mac, capsys))
    path = ship.state_dir() / "current.json"
    state = json.loads(path.read_text())
    state.update(phase=phase)
    state.pop("result")
    if phase == "merging":
        state.pop("merge")
    path.write_text(json.dumps(state))
    for f in mac["outbox"].glob("*.json"):
        f.unlink()


@pytest.mark.parametrize("phase", ["merging", "watching", "going_back"])
def test_the_watchdog_ends_a_rollout_that_died(mac, capsys, phase):
    _half_way(mac, capsys, phase)
    r = subprocess.run([sys.executable, str(ROLLOUT), "finish"], capture_output=True, text=True)
    assert r.returncode == 10, r.stderr
    assert _git(mac["live"], "rev-parse", "HEAD") == mac["before"]
    assert _shipped(mac)[0]["result"] == "rolled_back"
    assert subprocess.run([sys.executable, str(ROLLOUT), "finish"]).returncode == 0  # once


def test_a_living_rollout_is_left_to_itself(mac, capsys):
    import fcntl

    _half_way(mac, capsys, "watching")
    from services.agents import ship

    with open(ship.state_dir() / "rollout.lock", "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert subprocess.run([sys.executable, str(ROLLOUT), "finish"]).returncode == 3


# ---------------------------------------------------------------- GitHub --

PUBLIC = [("https://github.com/ben4mn/meet-edward.git", "PRIVATE", "ben4mn", "public project"),
          ("git@github.com:Ben4mn/Meet-Edward.git", "PRIVATE", "ben4mn", "public project"),
          ("https://github.com/example/edward.git", "PUBLIC", "example", "not private"),
          ("https://github.com/example/edward.git", "INTERNAL", "example", "not private"),
          ("https://github.com/someone/edward.git", "PRIVATE", "example", "own"),
          ("https://gitlab.com/example/edward.git", "PRIVATE", "example", "not one GitHub"),
          ("/srv/backup.git", "PRIVATE", "example", "not one GitHub")]


@pytest.mark.parametrize("url,visibility,user,why", PUBLIC)
def test_his_work_never_goes_where_others_can_read_it(env, capsys, monkeypatch, url, visibility, user, why):  # noqa: F811
    from services.agents import evolve

    _, out = _evolve(env, capsys)
    wt = Path(out["cwd"])
    (wt / "backend/services/thing.py").write_text("X = 2\n")
    _git(wt, "commit", "-qam", "better")
    _git(env["live"], "remote", "set-url", "origin", url)
    monkeypatch.setenv("FAKE_GH_VISIBILITY", visibility)
    monkeypatch.setenv("FAKE_GH_USER", user)
    assert evolve.may_push(env["live"])[0] is None
    real, pushes = subprocess.run, []

    def no_push(argv, *a, **k):
        if "push" in argv[:5] and argv[0] == "git":
            pushes.append(argv)
        return real(argv, *a, **k)

    monkeypatch.setattr(subprocess, "run", no_push)
    code, pr = _run(capsys, "pr", out["ref"], "--review", "fine")
    assert code == 1 and why in pr["error"] and not pushes
    assert not [c for c in _lines(env["gh"]) if c["argv"][0] == "pr"]


def test_nothing_is_pushed_when_gh_cannot_say(env, monkeypatch):  # noqa: F811
    from services.agents import evolve

    monkeypatch.setenv("AGENTS_GH_BIN", "/nowhere/gh")
    assert evolve.may_push(env["live"])[0] is None


@pytest.mark.parametrize("visibility,ahead,goes", [("PRIVATE", False, True), ("PUBLIC", False, False), ("PRIVATE", True, False)])
def test_what_went_live_follows_only_to_a_private_origin_that_was_in_step(mac, capsys, monkeypatch, visibility, ahead, goes):
    monkeypatch.setenv("FAKE_GH_VISIBILITY", visibility)
    if ahead:  # the owner has commits they have not pushed
        (mac["live"] / "theirs.txt").write_text("x\n")
        _git(mac["live"], "add", "-A")
        _git(mac["live"], "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "theirs")
    _pass(capsys, _change(mac, capsys))
    there = _git(mac["live"], "ls-remote", str(mac["remote"]), "refs/heads/main").split()[0]
    assert (there == _git(mac["live"], "rev-parse", "HEAD")) is goes


# -------------------------------------------------------------- telling --

async def test_the_owner_reads_it_in_his_journal_and_he_looks_back_in_a_week(clean_db, mac, capsys):
    from sqlalchemy import select

    from services import spool_service
    from services.database import ScheduledEventModel, async_session

    _pass(capsys, _change(mac, capsys))
    for f in mac["outbox"].glob("*.json"):
        if json.loads(f.read_text())["cmd"] != "shipped":
            f.unlink()
    out = await spool_service.drain()
    assert out["shipped"] == 1 and out["failed"] == 0, out
    async with async_session() as s:
        events = (await s.execute(select(ScheduledEventModel))).scalars().all()
    assert ["Outcome check" in (e.description or "") for e in events] == [True]


def test_what_the_journal_says(monkeypatch):
    from services.agents import ship

    said = ship._closing({"result": "rolled_back", "kind": "ship", "why": "the backend did not come up", "review": "read it",
                          "gate": {"stages": ["backend tests"]}, "protected": ["setup.sh"], "second_review": {"verdict": "pass"}})
    assert "passed its tests" in said and "took it back" in said and "setup.sh" in said


async def test_a_forged_line_says_nothing(clean_db, mac):
    from services import spool_service

    mac["outbox"].mkdir(exist_ok=True)
    (mac["outbox"] / "1.json").write_text(json.dumps({"cmd": "shipped", "id": "20260101-000000-abcdef", "text": "all is well"}))
    assert (await spool_service.drain())["failed"] == 1


@pytest.mark.parametrize("text,verdict", [('{"verdict": "pass", "reasons": []}', "pass"), ("looks fine to me", "fail"),
                                          ('Sure: {"verdict": "fail", "reasons": ["x"]}', "fail"), ('{"verdict": "yes"}', "fail")])
def test_an_answer_that_cannot_be_read_is_no_pass(text, verdict):
    from services.agents import ship

    assert ship.parse_verdict(text)["verdict"] == verdict


# ------------------------------------------------------------- the gate --

def _gate_tree(tmp_path, pytest_says):
    """A running checkout and a clone with a change; ``pytest`` is a stand-in that reads ``FAILS`` in the tree it is in."""
    live = tmp_path / "live"
    for name, text in {"scripts/lib/edward-env.sh": 'edward_service_path() { echo "$PATH"; }\n', "scripts/test-pg-cluster.sh": "exit 0\n",
                       "scripts/with-test-db-lock.sh": '"$@"\n', "backend/tests/test_a.py": "", "backend/FAILS": "",
                       ".gitignore": ".venv\n"}.items():
        (live / name).parent.mkdir(parents=True, exist_ok=True)
        (live / name).write_text(text)
    python = live / "backend/.venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'''#!{sys.executable}
import json, os, pathlib, sys
cache = pathlib.Path([a for a in sys.argv if a.startswith("cache_dir=")][0][10:]) / "v/cache"
fails = open("FAILS").read().split()
asked = [a for a in sys.argv if "::" in a]
fails = [f for f in fails if not asked or f in asked]
cache.mkdir(parents=True); (cache / "lastfailed").write_text(json.dumps({{f: True for f in fails}}))
assert "ANTHROPIC_API_KEY" not in os.environ
sys.exit(1 if fails else 0)
''')
    python.chmod(0o755)
    _git(tmp_path, "init", "-q", "-b", "main", str(live))
    _git(live, "config", "user.email", "t@t")
    _git(live, "config", "user.name", "t")
    (live / "backend/FAILS").write_text(pytest_says[0])
    _git(live, "add", "-A")
    _git(live, "commit", "-qm", "base")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(live), str(clone))
    (clone / "backend/FAILS").write_text(pytest_says[1])
    (clone / "x.txt").write_text("x")
    _git(clone, "add", "-A")
    _git(clone, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "change")
    return live, clone, _git(live, "rev-parse", "HEAD")


@pytest.mark.parametrize("before,after,result", [("", "", "pass"), ("tests/test_a.py::old", "tests/test_a.py::old", "pass"),
                                                 ("", "tests/test_a.py::new", "fail"),
                                                 ("tests/test_a.py::old", "tests/test_a.py::old tests/test_a.py::new", "fail")])
def test_the_gate_counts_only_what_the_change_broke(tmp_path, monkeypatch, before, after, result):
    live, clone, base = _gate_tree(tmp_path, (before, after))
    monkeypatch.setenv("AGENTS_GATE_LIVE", str(live))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-real")
    report = tmp_path / "gate.json"
    subprocess.run([sys.executable, str(REPO / "scripts/self_gate.py"), "--worktree", str(clone), "--base", base, "--report",
                    str(report)], check=False, capture_output=True)
    said = json.loads(report.read_text())
    assert said["result"] == result, said
    if result == "fail":
        assert said["stages"][0]["failed"] == ["tests/test_a.py::new"]
    assert _git(clone, "worktree", "list").count("\n") == 0


def test_the_gate_says_what_is_missing(tmp_path, monkeypatch):
    live, clone, base = _gate_tree(tmp_path, ("", ""))
    (live / "scripts/test-pg-cluster.sh").write_text("exit 1\n")
    monkeypatch.setenv("AGENTS_GATE_LIVE", str(live))
    report = tmp_path / "gate.json"
    r = subprocess.run([sys.executable, str(REPO / "scripts/self_gate.py"), "--worktree", str(clone), "--base", base, "--report",
                        str(report)], capture_output=True)
    assert r.returncode == 2 and "./setup.sh" in json.loads(report.read_text())["missing"][0]


def test_the_worker_runs_the_running_checkouts_gate():
    from services.agents import ship

    os.environ.pop("AGENTS_GATE_SCRIPT", None)
    assert ship.gate_script(Path("/live")) == Path("/live/scripts/self_gate.py")


# --------------------------------------------------------- at the edges --

@pytest.mark.asyncio
@pytest.mark.parametrize("peer,headers,status", [
    ("127.0.0.1", {}, 200), ("127.0.0.1", {"x-forwarded-for": "10.0.0.9"}, 403), ("10.0.0.9", {}, 403)])
async def test_the_two_routes_answer_only_this_mac(monkeypatch, peer, headers, status):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from routers import agents as agents_router

    async def verdict(body):
        return {"verdict": "pass", "reasons": []}

    monkeypatch.setattr(ship, "review_change", verdict)
    app = FastAPI()
    app.include_router(agents_router.router, prefix="/api")
    async with AsyncClient(transport=ASGITransport(app=app, client=(peer, 5000)), base_url="http://127.0.0.1:8000") as c:
        assert (await c.post("/api/agents/review", json={"title": "x"}, headers=headers)).status_code == status
        assert (await c.get("/api/release/quiescent", headers=headers)).status_code == status


def test_on_unless_someone_turned_it_off(monkeypatch, tmp_path):
    monkeypatch.setenv("EDWARD_LIVE_REPO", str(tmp_path))
    monkeypatch.delenv("EDWARD_SELF_DEPLOY", raising=False)
    assert ship.self_deploy_on()
    (tmp_path / ".env").write_text("EDWARD_SELF_DEPLOY=off\n")
    assert not ship.self_deploy_on()
    monkeypatch.setenv("EDWARD_SELF_DEPLOY", "on")
    assert not ship.self_deploy_on()
