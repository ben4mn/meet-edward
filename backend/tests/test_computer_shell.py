"""The persistent sandboxed shell. These run real ``bash`` under the
rendered Seatbelt profile against scratch paths only — never :5432, never a
live path, never osascript or Chrome."""

from __future__ import annotations

import os
import shutil
import time

import pytest

sandbox_missing = not os.path.exists("/usr/bin/sandbox-exec")
pytestmark = pytest.mark.skipif(sandbox_missing, reason="sandbox-exec not present")


@pytest.fixture
def home_env(tmp_path, monkeypatch):
    ehome = tmp_path / "edward-home"
    (ehome / "tmp").mkdir(parents=True, exist_ok=True)
    (ehome / "jobs").mkdir(parents=True, exist_ok=True)
    (ehome / ".out").mkdir(parents=True, exist_ok=True)
    # A stub venv python so init skips the slow `python -m venv`.
    vbin = ehome / ".venv" / "bin"
    vbin.mkdir(parents=True, exist_ok=True)
    stub = vbin / "python"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    monkeypatch.setenv("EDWARD_HOME", str(ehome))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / ".edward-computer"))
    monkeypatch.setenv("EDWARD_LIVE_REPO", str(tmp_path / "edward"))
    monkeypatch.setenv("EDWARD_RELEASES_DIR", str(tmp_path / "edward-releases"))
    monkeypatch.setenv("EDWARD_COMPUTER_SANDBOX", "on")
    (tmp_path / "edward").mkdir(parents=True, exist_ok=True)
    # Fresh pool per test.
    from services.computer import shell
    shell._pool = shell.SessionPool()
    return {"home": ehome}


async def _run(cmd=None, cid="t-shell", **kw):
    from services.computer import shell
    return await shell.run(cid, command=cmd, **kw)


@pytest.mark.asyncio
async def test_persistent_cwd_and_env(home_env):
    await _run("mkdir -p sub && cd sub")
    r = await _run("pwd")
    assert r.text.strip().endswith("/sub")
    assert r.exit_code == 0


@pytest.mark.asyncio
async def test_nonzero_exit_is_normal(home_env):
    r = await _run("grep nothere /dev/null; echo done")
    assert r.exit_code == 0  # last command (echo) succeeded
    r2 = await _run("false")
    assert r2.exit_code == 1 and not r2.timed_out and not r2.killed


@pytest.mark.asyncio
async def test_stdin_cannot_eat_the_sentinel(home_env):
    # `cat` with no redirect would read the shell's stdin; the harness feeds
    # it /dev/null, so it returns instead of swallowing the sentinel.
    r = await _run("echo hi | cat")
    assert "hi" in r.text and r.exit_code == 0


@pytest.mark.asyncio
async def test_his_shell_is_pointed_at_no_database(home_env, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://edward:edward@localhost:5432/edward")
    monkeypatch.setenv("PGPORT", "5433")
    monkeypatch.setenv("PGPASSWORD", "hunter2")
    r = await _run('echo "DBURL=[$DATABASE_URL] TEST=[$TEST_DATABASE_URL] PG=[$PGHOST$PGPORT$PGUSER$PGDATABASE$PGPASSWORD]"')
    assert "DBURL=[] TEST=[] PG=[]" in r.text, r.text


@pytest.mark.asyncio
async def test_no_secrets_in_env(home_env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-not-leak-xxxxxxxxxxxx")
    r = await _run('echo "val=[$ANTHROPIC_API_KEY]"')
    assert "val=[]" in r.text


@pytest.mark.asyncio
async def test_output_redaction(home_env, monkeypatch):
    secret = "Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
    monkeypatch.setenv("FAKE_SERVICE_TOKEN", secret)
    from services.computer import shell
    r = await _run(f"echo 'leaked {secret}'")
    shown = shell.format_for_model(r)
    assert secret not in shown
    assert "[redacted:" in shown


@pytest.mark.asyncio
async def test_restart_resets(home_env):
    await _run("cd tmp")
    from services.computer import shell
    r = await shell.run("t-shell", command=None, restart=True)
    assert "restarted" in r.text
    r2 = await _run("pwd")
    # Back at edward-home root, not tmp.
    assert r2.text.strip().rstrip("/").endswith("edward-home")


@pytest.mark.asyncio
async def test_precheck_refuses_protected_brew(home_env):
    from services.toolset.result import ToolFailure
    with pytest.raises(ToolFailure):
        await _run("brew upgrade postgresql@16")


@pytest.mark.asyncio
async def test_syntax_error_is_quick(home_env):
    from services.toolset.result import ToolFailure
    start = time.time()
    with pytest.raises(ToolFailure) as exc:
        await _run("echo 'unbalanced")
    assert time.time() - start < 10
    assert "syntax" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_timeout_kills_the_group(home_env):
    r = await _run("sleep 20 & echo PID=$!; sleep 20", timeout_s=2)
    assert r.timed_out
    pid = None
    for line in r.text.splitlines():
        if line.startswith("PID="):
            pid = int(line.split("=", 1)[1])
    assert pid is not None
    # Give the group kill a moment, then the background sleep must be gone.
    time.sleep(0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.asyncio
async def test_output_cap_and_spill(home_env):
    from services.computer import shell
    r = await _run("for i in $(seq 1 40000); do echo 'xxxxxxxxxxxxxxxx'; done", timeout_s=30)
    shown = shell.format_for_model(r)
    assert "full output:" in shown
    assert len(shown) < shell.OUTPUT_CAP + 2000


def test_startup_sweep_spares_unrelated_process(home_env, tmp_path):
    import subprocess
    from services.computer import shell, home
    proc = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        pgid = os.getpgid(proc.pid)
        sdir = home.computer_dir() / "sessions"
        sdir.mkdir(parents=True, exist_ok=True)
        pf = sdir / "stale.pid"
        pf.write_text(f"{pgid}\nsome-other-session\n{time.time()}\n")
        shell.sweep_stale_sessions()
        # The unrelated process is still alive, and the pidfile is gone.
        assert proc.poll() is None
        assert not pf.exists()
    finally:
        proc.kill()
        proc.wait()


class TestEviction:
    """A full pool never kills a command that is running in another thread
   ."""

    @pytest.mark.asyncio
    async def test_a_busy_session_is_never_evicted(self, home_env, monkeypatch):
        import asyncio

        from services.computer import shell
        from services.toolset.result import ToolFailure

        monkeypatch.setattr(shell, "MAX_SESSIONS", 1)
        long = asyncio.create_task(shell.run("t-long", command="echo started; sleep 3; echo finished"))
        await asyncio.sleep(1.0)
        with pytest.raises(ToolFailure, match="busy"):
            await shell.run("t-other", command="echo other")
        r = await long
        assert r.exit_code == 0 and not r.killed and not r.exited
        assert "finished" in r.text

    @pytest.mark.asyncio
    async def test_an_idle_session_makes_room(self, home_env, monkeypatch):
        from services.computer import shell

        monkeypatch.setattr(shell, "MAX_SESSIONS", 1)
        await shell.run("t-a", command="echo a")
        r = await shell.run("t-b", command="echo b")
        assert r.exit_code == 0 and "b" in r.text
        assert [s["conversation_id"] for s in shell._pool.snapshot()] == ["t-b"]

    @pytest.mark.asyncio
    async def test_a_harness_kill_mid_command_is_a_tool_error(self, home_env):
        import asyncio

        from services.computer import shell

        session = shell.ShellSession("t-kill")
        await session.start()
        running = asyncio.create_task(session.run("echo started; sleep 5; echo finished"))
        await asyncio.sleep(1.0)
        await session.kill(reason="evicted for another thread")
        r = await running
        assert r.killed and not r.exited and r.kill_reason == "evicted for another thread"
        assert shell.format_for_model(r).startswith("Tool error: the command was killed — evicted")


def test_a_long_output_is_never_spilled_through_a_planted_link(home_env, tmp_path, monkeypatch):
    """The backend writes the spill file outside the sandbox, into a directory the shell can change: a
    ``.out`` turned into a link to the live repo gets nothing."""
    from services.computer import shell
    repo = tmp_path / "edward"
    shutil.rmtree(home_env["home"] / ".out")
    os.symlink(repo, home_env["home"] / ".out")
    where = shell._spill("x" * 100)
    assert where == "(unavailable)"
    assert list(repo.iterdir()) == []


def test_startup_sweep_kills_the_shells_group_but_not_a_process_that_left_it(home_env, tmp_path, monkeypatch):
    import subprocess
    import sys
    from services.computer import shell, home
    left = tmp_path / "left.pid"
    sid = "sweep-test-session"
    script = (
        "sleep 60 & echo $! > \"$0.stay\"; "
        f"{sys.executable} -c 'import subprocess,sys; p=subprocess.Popen([\"sleep\",\"60\"], start_new_session=True); "
        "open(sys.argv[1],\"w\").write(str(p.pid))' \"$0\"; "
        "wait"
    )
    leader = subprocess.Popen(["/bin/bash", "-c", script, str(left)], start_new_session=True,
                              env={**os.environ, "__EDWARD_SHELL_SESSION": sid})
    detached = stay = None
    try:
        for _ in range(100):
            if left.exists() and left.read_text() and (tmp_path / "left.pid.stay").exists():
                break
            time.sleep(0.05)
        detached = int(left.read_text())
        stay = int((tmp_path / "left.pid.stay").read_text())
        # Which group is Edward's is _is_edward_shell's job (pinned above); here only what a kill of that
        # group reaches.
        monkeypatch.setattr(shell, "_is_edward_shell", lambda pgid, s: pgid == leader.pid and s == sid)
        sdir = home.computer_dir() / "sessions"
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / f"{sid}.pid").write_text(f"{leader.pid}\n{sid}\n{time.time()}\n")
        shell.sweep_stale_sessions()
        leader.wait(timeout=5)
        for _ in range(50):  # The group's own child dies with it
            try:
                os.kill(stay, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        with pytest.raises(ProcessLookupError):
            os.kill(stay, 0)
        os.kill(detached, 0)  # The one that left the group lives on
    finally:
        for pid in (detached, stay):
            if pid:
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass
        if leader.poll() is None:
            leader.kill()


# A test's shells die with the test.
_LEFT_BEHIND = {}


@pytest.mark.asyncio
async def test_a_shell_is_started_here(home_env):
    from services.computer import shell
    await _run("true", cid="t-left-behind")
    _LEFT_BEHIND["pgid"] = shell._pool._sessions["t-left-behind"].pgid
    assert _LEFT_BEHIND["pgid"]


def test_and_is_gone_by_the_next_test():
    pgid = _LEFT_BEHIND.get("pgid")
    if pgid is None:
        pytest.skip("the shell test above did not run")
    for _ in range(40):  # SIGKILL is asynchronous; give the kernel a moment
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    pytest.fail(f"the shell's process group {pgid} outlived its test")
