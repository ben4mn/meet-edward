"""``eval_guards`` — the process guards every eval runs under."""

from __future__ import annotations

import socket
import subprocess

import pytest

from services import eval_guards as eg

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("argv", [
    ["osascript", "-e", 'tell application "Contacts" to count people'],
    ["/usr/bin/open", "-ga", "Contacts"],
    ["env", "FOO=1", "osascript", "-e", "x"],
    ["/bin/sh", "-c", "echo hi && open -a Safari"],
    "screencapture -x /tmp/a.png",
    ["nohup", "pkill", "-f", "next-server"],
    ["/bin/zsh", "-lc", "launchctl kickstart -k gui/501/com.meet-edward.backend"],
    ["python3", "-c", "print('Google Chrome')"],
])
def test_what_an_eval_may_never_run(argv):
    assert eg.refusal_reason(argv) is not None


@pytest.mark.parametrize("argv", [
    ["ls", "-la"], ["/bin/sh", "-c", "grep -n open notes.txt | head"], ["git", "status"],
    ["python3", "-c", "print(1)"], ["sips", "-g", "pixelWidth", "a.png"],
])
def test_what_an_eval_may_run(argv):
    assert eg.refusal_reason(argv) is None


def test_the_live_local_services_are_off_limits():
    assert eg.connect_refusal(socket.AF_INET, ("127.0.0.1", 8000))
    assert eg.connect_refusal(socket.AF_INET, ("localhost", 8080))      # the WhatsApp bridge sends
    assert eg.connect_refusal(socket.AF_INET, ("127.0.0.1", 5433)) is None
    assert eg.connect_refusal(socket.AF_INET, ("127.0.0.1", 5432))      # Production Postgres
    assert eg.connect_refusal(socket.AF_INET, ("localhost", 5432))
    assert eg.connect_refusal(socket.AF_INET, ("api.anthropic.com", 443)) is None


class _FakeSpawner(eg.Spawner):
    def __init__(self):
        self.calls = []

        def execute_child(popen, args, executable, *rest, **kw):
            self.calls.append(list(args) if not isinstance(args, (str, bytes)) else [args])
            popen.pid = 999_999
            popen.returncode = 0

        def system(cmd):
            self.calls.append([cmd])
            return 0

        super().__init__(execute_child=execute_child, system=system)


def _real_popen():
    """``subprocess.Popen`` itself. conftest's ``_never_run_osascript``
    swaps in a subclass that refuses osascript in ``__init__`` —
    before the guard under test is ever reached. The fake spawner beneath the guard starts nothing either way."""
    return next(c for c in subprocess.Popen.__mro__
                if c.__module__ == "subprocess" and c.__name__ == "Popen")


@pytest.fixture
def guarded(tmp_path, monkeypatch):
    monkeypatch.setattr(eg, "_INSTALLED", None)
    monkeypatch.setattr(subprocess, "Popen", _real_popen())
    spawner = _FakeSpawner()
    env = {}
    g = eg.install(run="t", spawner=spawner, scratch_root=tmp_path, environ=env, chrome=False)
    try:
        yield g, spawner, env
    finally:
        g.uninstall()


def test_installed_guards_refuse_osascript_and_open(guarded):
    g, spawner, env = guarded
    with pytest.raises(eg.EvalGuardRefused):
        subprocess.run(["osascript", "-e", "beep"])
    with pytest.raises(eg.EvalGuardRefused):
        subprocess.run("open -ga Contacts", shell=True)
    import os

    with pytest.raises(eg.EvalGuardRefused):
        os.system("osascript -e beep")
    subprocess.run(["echo", "fine"])
    assert spawner.calls == [["echo", "fine"]], "only the harmless one reached the (fake) spawner"
    assert len(g.refused) == 3
    assert env["EDWARD_HOME"].startswith(str(g.home)) and env["EDWARD_COMPUTER_DIR"] == str(g.state_dir)


    assert "EDWARD_COMPUTER_STATE_DIR" not in env, "a name nothing reads"


def test_edwards_computer_reads_the_scratch_state_dir(tmp_path, monkeypatch):
    """``services/computer/home.py::computer_dir`` reads ``EDWARD_COMPUTER_DIR``."""
    import os

    from services.computer import home

    monkeypatch.setattr(eg, "_INSTALLED", None)
    monkeypatch.setattr(subprocess, "Popen", _real_popen())
    monkeypatch.delenv("EDWARD_COMPUTER_DIR", raising=False)
    monkeypatch.delenv("EDWARD_HOME", raising=False)
    g = eg.install(run="c", spawner=_FakeSpawner(), scratch_root=tmp_path, network=False, chrome=False)
    try:
        assert home.computer_dir() == g.state_dir.resolve()
        assert home.edward_home() == g.home.resolve()
        assert home.computer_dir() != (home.host_home() / ".edward-computer").resolve()
    finally:
        g.uninstall()
    assert "EDWARD_COMPUTER_DIR" not in os.environ and "EDWARD_HOME" not in os.environ


def test_installed_guards_refuse_the_live_backend(guarded):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(eg.EvalGuardRefused):
            s.connect(("127.0.0.1", 8000))
    finally:
        s.close()


def test_uninstall_restores_the_process(tmp_path, monkeypatch):
    monkeypatch.setattr(eg, "_INSTALLED", None)
    before = (subprocess.Popen._execute_child, socket.socket.connect)
    g = eg.install(run="u", spawner=_FakeSpawner(), scratch_root=tmp_path, environ={}, chrome=False)
    assert subprocess.Popen._execute_child is not before[0]
    g.uninstall()
    assert (subprocess.Popen._execute_child, socket.socket.connect) == before
    assert eg.installed() is None


def test_the_sandbox_may_not_be_off(tmp_path, monkeypatch):
    monkeypatch.setattr(eg, "_INSTALLED", None)
    with pytest.raises(eg.EvalGuardRefused):
        eg.install(run="v", spawner=_FakeSpawner(), scratch_root=tmp_path,
                   environ={"EDWARD_COMPUTER_SANDBOX": "off"}, chrome=False)


async def test_the_chrome_helpers_are_faked(tmp_path, monkeypatch):
    from services import screen_window_service as sw

    monkeypatch.setattr(eg, "_INSTALLED", None)
    before = sw.ensure_screen_tab
    g = eg.install(run="w", spawner=_FakeSpawner(), scratch_root=tmp_path, environ={}, network=False)
    try:
        assert sw.ensure_screen_tab is not before
        assert (await sw.ensure_screen_tab(url="http://x"))["faked"] is True
        assert (await sw.recover_hands())["action"] == "none"
    finally:
        g.uninstall()


def test_install_for_eval_installs_the_guards_under_the_evals_name(monkeypatch):
    calls = []
    monkeypatch.setattr(eg, "install", lambda **kw: calls.append(kw))
    assert eg.install_for_eval("notice") == "in-repo"
    assert len(calls) == 1 and calls[0]["run"].startswith("notice-")
