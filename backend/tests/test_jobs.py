"""``~/bin/jobs``: long work that outlives his shell."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "edward-home"
    (home / "jobs").mkdir(parents=True)
    monkeypatch.setenv("EDWARD_HOME", str(home))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / "computer"))
    for name in ("EDWARD_CONVERSATION_ID", "EDWARD_PING", "AGENTS_CLOCK_OFFSET_S"):
        monkeypatch.delenv(name, raising=False)
    yield {"tmp": tmp_path, "home": home, "registry": home / ".state" / "jobs.json"}
    from services import job_runner

    for folder in (home / "jobs").iterdir():
        if (folder / "job.json").exists():
            job_runner.stop(str(folder), grace=0.2)  # No test leaves a job behind


def _run(capsys, *argv):
    from services import jobs

    capsys.readouterr()
    code = jobs.main(list(argv))
    return code, json.loads(capsys.readouterr().out)


def _start(capsys, *argv):
    code, out = _run(capsys, "run", *argv)
    assert code == 0 and out["ok"], out
    return out


def _end(folder, within=15.0):
    """What the wrapper wrote when the job ended."""
    path, deadline = Path(folder) / "end.json", time.monotonic() + within
    while not path.exists():
        assert time.monotonic() < deadline, f"{folder} has not ended: {(Path(folder) / 'log').read_text()!r}"
        time.sleep(0.05)
    return json.loads(path.read_text())


def _log(folder):
    return (Path(folder) / "log").read_text()


def _rows(env):
    return json.loads(env["registry"].read_text()) if env["registry"].exists() else {}


# ------------------------------------------------------------- on this Mac --

def test_a_job_leaves_its_log_its_exit_code_and_its_end_beside_it(env, capsys, monkeypatch):
    monkeypatch.chdir(env["tmp"])
    before = time.time()
    out = _start(capsys, "--name", "Count Files", "--", "pwd; echo oops >&2; exit 3")
    assert out["name"] == "count-files"
    folder = env["home"].resolve() / "jobs" / "count-files"
    end = _end(folder)
    assert end["exit_code"] == 3 and before <= end["ended_at"] <= time.time()
    assert _log(folder).splitlines() == [str(env["tmp"].resolve()), "oops"]  # Where he stood; both streams
    assert out["log"] == str(folder / "log")


def test_in_says_where_it_runs(env, capsys):
    (env["tmp"] / "site").mkdir()
    out = _start(capsys, "--in", str(env["tmp"] / "site"), "--", "pwd")
    _end(Path(out["log"]).parent)
    assert _log(Path(out["log"]).parent).strip() == str((env["tmp"] / "site").resolve())
    code, out = _run(capsys, "run", "--in", str(env["tmp"] / "nowhere"), "--", "pwd")
    assert code == 1 and "nowhere" in out["error"] and len(_rows(env)) == 1


@pytest.mark.parametrize("argv,printed", [
    (["--", "echo", "a  b", "$HOME"], "a  b $HOME"),            # Words: passed on as they are
    (["--", 'echo "a  b" | tr a c'], "c  b"),                    # One string: a shell line
    (['echo "a  b" | tr a c'], "c  b"),                          # The -- can go
    (["echo", "x", "--", "--name"], "x -- --name"),              # A -- of the command's own stays
])
def test_a_command_is_words_or_one_shell_line(env, capsys, argv, printed):
    out = _start(capsys, "--name", "said", *argv)
    folder = Path(out["log"]).parent
    assert _end(folder)["exit_code"] == 0
    assert _log(folder).strip() == printed


def test_a_taken_name_gets_a_number_and_no_old_folder_is_touched(env, capsys):
    (env["home"] / "jobs" / "wifi").mkdir()  # ~/jobs is older than this command
    said = [_start(capsys, *argv) for argv in (("--name", "build", "--", "echo one"), ("--name", "build", "--", "echo 2"),
                                               ("--", "echo", "three"), ("--name", "wifi", "--", "echo"))]
    assert [out["name"] for out in said] == ["build", "build-2", "echo-three", "wifi-2"]
    for out in said:
        _end(Path(out["log"]).parent)
    assert _log(env["home"] / "jobs" / "build").strip() == "one"
    assert not list((env["home"] / "jobs" / "wifi").iterdir())


def test_a_command_that_is_not_there_is_an_error_at_once(env, capsys, monkeypatch):
    """Not a job whose end he hears of five minutes later."""
    from services import job_runner

    wait = job_runner._wait
    monkeypatch.setattr(job_runner, "_wait", lambda done, seconds: wait(done, 10 * seconds))  # A busy machine
    code, out = _run(capsys, "run", "--name", "typo", "--", "nmp run build")
    assert code == 1 and out["error"].startswith("Tool error:")
    assert "127" in out["error"] and "nmp" in out["error"]
    assert _rows(env)["typo"]["told_at"]
    assert _run(capsys, "list")[1]["jobs"][0]["exit_code"] == 127


def test_run_and_list_show_the_machine(env, capsys):
    out = _start(capsys, "--name", "one", "--", "sleep 30")
    for facts in (out["machine"], _run(capsys, "list")[1]["machine"]):
        assert facts["cores"] >= 1 and facts["load"] >= 0
        assert 0 < facts["memory_free_gb"] < facts["memory_gb"] and facts["disk_free_gb"] > 0


def test_list_is_json_with_each_jobs_state(env, capsys):
    from services import jobs

    _start(capsys, "--name", "long", "--for", "p-1", "--", "sleep 30")
    out = _start(capsys, "--name", "short", "--", "exit 4")
    _end(Path(out["log"]).parent)
    code, out = _run(capsys, "list")
    assert code == 0 and out["ok"]
    long, short = (next(j for j in out["jobs"] if j["name"] == n) for n in ("long", "short"))
    assert long["state"] == "running" and long["command"] == "sleep 30" and long["for"] == "p-1" and long["since"]
    assert short["state"] == "ended" and short["exit_code"] == 4
    # For the "You right now" line: what still runs.
    assert [(j["name"], j["for"], j["since"]) for j in jobs.running()] == [
        ("long", "p-1", long["since"])]


def test_log_is_the_end_of_what_it_printed_as_a_screen_would_show_it(env, capsys):
    from services import jobs

    out = _start(capsys, "--name", "noisy", "--",
                 r"for i in 1 2 3 4 5; do echo line $i; done; printf '10%%\r55%%\r\033[32m100%%\033[0m\r\n'")
    _end(Path(out["log"]).parent)
    capsys.readouterr()
    assert jobs.main(["log", "noisy", "3"]) == 0
    said = capsys.readouterr()
    assert said.out == "line 4\nline 5\n100%\n"
    assert "exit code 0" in said.err and out["log"] in said.err  # Beside the log, not in it
    assert jobs.main(["log", "nope"]) == 1
    assert "nope" in json.loads(capsys.readouterr().out)["error"]


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def _gone(pid, within=5.0):
    deadline = time.monotonic() + within
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not _alive(pid)


def test_stop_ends_all_of_it_also_what_will_not_listen(env, capsys):
    deaf = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('deaf', flush=True); time.sleep(60)"
    out = _start(capsys, "--name", "deaf", "--", f"{sys.executable} -c \"{deaf}\" & echo $!; wait")
    folder = Path(out["log"]).parent
    deadline = time.monotonic() + 10
    while "deaf" not in _log(folder) and time.monotonic() < deadline:
        time.sleep(0.05)
    child = int(_log(folder).splitlines()[0])
    assert _alive(child)
    code, out = _run(capsys, "stop", "deaf")
    assert code == 0 and out["state"] == "stopped", out
    assert _gone(child)
    assert next(j for j in _run(capsys, "list")[1]["jobs"] if j["name"] == "deaf")["state"] == "stopped"
    code, out = _run(capsys, "stop", "deaf")
    assert code == 0 and out["state"] == "stopped"  # Once more says the same


def _pid_it_printed(out):
    log, deadline = Path(out["log"]), time.monotonic() + 10
    while not log.read_text().strip() and time.monotonic() < deadline:
        time.sleep(0.05)
    return int(log.read_text().split()[0])


def _python(code):
    return f'{sys.executable} -c "{code}"'


STAYS_UP = "print(os.getpid(), flush=True); time.sleep(120)"
LEAVES = {  # What a signal to the command's own process group does not reach
    "a group of its own": _python(f"import os, time; os.setpgrp(); {STAYS_UP}") + "; echo done",  # `timeout 600 X`
    "a session of its own": _python("import subprocess as s; p = s.Popen(['sleep', '120'], start_new_session=True); "
                                    "print(p.pid, flush=True); p.wait()") + "; echo done",
    "a daemon": f"({_python(f'import os, time; os.setsid(); {STAYS_UP}')} &); sleep 120",
}


@pytest.mark.parametrize("how", LEAVES)
def test_stop_ends_what_left_the_commands_group(env, capsys, how):
    """Stopping ends the children too."""
    out = _start(capsys, "--name", "far", "--", LEAVES[how])
    child = _pid_it_printed(out)
    code, said = _run(capsys, "stop", "far")
    assert code == 0 and said["state"] == "stopped" and said["exit_code"] == 143, said
    assert _gone(child) and _log(Path(out["log"]).parent) == f"{child}\n"  # The shell did not go on to its next command


def test_stop_ends_what_a_job_that_is_over_left_behind(env, capsys):
    from services import jobs

    out = _start(capsys, "--name", "server", "--", "sleep 120 & echo $!")
    child = _pid_it_printed(out)
    assert _end(Path(out["log"]).parent)["exit_code"] == 0
    jobs._note("server", state="ended", told_at="2026-12-21T12:00:00Z")  # He knows of its end
    assert _alive(child)
    code, out = _run(capsys, "stop", "server")
    assert code == 0 and out["state"] == "ended" and _gone(child)


def test_stop_of_a_job_that_has_yet_to_begin_its_command(env, capsys, monkeypatch):
    """A Mac that swaps: the wrapper's Python takes seconds to come up."""
    from services import job_runner, jobs

    source = jobs._runner()
    slow = source.replace("    supervise(sys.argv[1])", "    time.sleep(60)\n    supervise(sys.argv[1])")
    assert slow != source
    monkeypatch.setattr(jobs, "_runner", lambda: slow)
    folder = Path(_start(capsys, "--name", "slow", "--", "echo began; sleep 120")["log"]).parent
    code, out = _run(capsys, "stop", "slow")
    assert code == 0 and out["state"] == "stopped" and _log(folder) == ""
    assert not job_runner._living(str(folder))  # Nobody is left who could begin it


# ----------------------------------------------- what used to end his jobs --

@pytest.fixture
def his_shell(env, monkeypatch):
    """The shell he types in, unfenced as in production, with ``~/bin/jobs`` seeded."""
    from services import loops_seed
    from services.computer import shell

    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")
    monkeypatch.setenv("EDWARD_COMPUTER_SANDBOX", "off")
    stub = env["home"] / ".venv" / "bin" / "python"  # Init makes no venv
    stub.parent.mkdir(parents=True)
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    loops_seed.seed_files()
    monkeypatch.setattr(shell, "_pool", shell.SessionPool())
    return shell


@pytest.mark.parametrize("how", ["a timeout", "a fifth thread", "a restart", "a crash and a restart"])
async def test_a_job_outlives_the_shell_it_was_started_in(his_shell, env, how, monkeypatch):
    r = await his_shell.run("t-1", command="~/bin/jobs run --name long -- 'sleep 2; echo survived'")
    assert json.loads(r.text)["ok"], r.text
    kept = await his_shell.run("t-1", command="sleep 60 > /dev/null 2>&1 & echo $!")  # The old way, to compare
    if how == "a timeout":
        assert (await his_shell.run("t-1", command="sleep 30", timeout_s=0.3)).timed_out
    elif how == "a fifth thread":
        monkeypatch.setattr(his_shell, "MAX_SESSIONS", 1)
        await his_shell.run("t-2", command="true")
    elif how == "a restart":
        await his_shell.shutdown_all()
    else:
        his_shell.sweep_stale_sessions()  # Nobody closed the shells: the next start finds them
    if sys.platform != "darwin" or how != "a crash and a restart":  # MacOS does not show an unfenced shell's marker
        # Off the loop: the shell ends what it left behind in a task of its own.
        assert await asyncio.to_thread(_gone, int(kept.text.strip()))
    folder = env["home"] / "jobs" / "long"
    assert not (folder / "end.json").exists()  # It ran on
    assert _end(folder)["exit_code"] == 0 and _log(folder) == "survived\n"


async def test_a_plain_jobs_is_still_bashs_own(his_shell, env):
    """``jobs`` is a bash builtin, and ``while [ $(jobs -r | wc -l) -ge 4 ]`` is how a loop keeps to
    four at a time: a function of that name would answer 0 through a pipe."""
    r = await his_shell.run("t-1", command="sleep 5 & jobs -r | wc -l; ~/bin/jobs --help | head -3")
    assert r.text.split()[0] == "1" and "~/bin/jobs run" in r.text


# ---------------------------------------------------- where he meets it --

def test_the_command_is_in_his_home_and_runs_from_the_release(env, tmp_path):
    from services import loops_seed

    loops_seed.seed_files()
    cli = env["home"] / "bin" / "jobs"
    assert os.access(cli, os.X_OK)
    r = subprocess.run([sys.executable, "-S", str(cli), "list"], capture_output=True, text=True, cwd=tmp_path)
    assert json.loads(r.stdout)["ok"], r.stderr  # -S: nothing but the standard library
    cli.unlink()
    assert loops_seed.seed_files().get("bin/jobs") == "written"  # Plumbing: put back


def test_what_he_reads_about_long_work_says_jobs_not_nohup():
    from services import loops_seed
    from services.computer import home, shell
    from services.toolset import computer_tools, manual

    late = shell.format_for_model(shell.ShellResult(text="", exit_code=-1, cwd="~", timed_out=True))
    said = {"manual": manual.TOOL_MANUAL, "loops": loops_seed.SKILL_TEXT, "readme": home._README, "timeout": late,
            "bash": computer_tools.bash.description}
    for where, text in said.items():
        assert "bin/jobs run" in text and "nohup" not in text, where
    assert "Background jobs end when Edward restarts" not in manual.TOOL_MANUAL


def test_starting_a_job_is_a_commitment():
    """As ``nohup`` is: an unattended wake that starts one writes it down, and an eval never runs it."""
    from services.toolset import names

    assert names.tier("bash", {"command": "~/bin/jobs run -- make"}) == "commitment"
    assert names.tier("bash", {"command": "~/bin/jobs list"}) != "commitment"
