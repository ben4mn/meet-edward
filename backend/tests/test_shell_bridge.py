"""His sandboxed shell asks the backend for the few things it may not do itself (services/shell_bridge.py)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys

import pytest

from services import shell_bridge
from tests.edward_home import home  # noqa: F401


async def _shell(home, name, *args, key=None, stdin=None):  # noqa: F811
    """Run ``~/bin/<name>`` as his sandboxed shell would, with the backend's side polling."""
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "EDWARD_ASK_KEY": shell_bridge.key() if key is None else key,
           "EDWARD_CONVERSATION_ID": "c-1"}
    shell_bridge.start()
    try:
        r = await asyncio.to_thread(subprocess.run, [sys.executable, str(home / "bin" / name), *args], env=env, input=stdin,
                                    capture_output=True, text=True, timeout=60, cwd=str(home))
    finally:
        await shell_bridge.stop()
    return r.returncode, (r.stdout + r.stderr).strip()


async def test_an_agents_command_runs_outside_with_no_key_of_the_backends(home, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-real")
    monkeypatch.setenv("AGENTS_CLAUDE_BIN", "/nowhere/claude")
    code, out = await _shell(home, "agents", "list", "--mine")
    assert code == 0 and "sessions" in json.loads(out), out
    env = shell_bridge.agents_env({"conversation": "c-1", "ping": None})
    assert "ANTHROPIC_API_KEY" not in env and "DATABASE_URL" not in env and env["EDWARD_CONVERSATION_ID"] == "c-1"
    assert not list((home / "outbox" / "asks").iterdir()) and not list((home / ".state" / "answers").iterdir())


async def test_files_are_read_by_his_shell_never_by_the_backend(home, monkeypatch):  # noqa: F811
    got = []

    async def agents(ask):
        got.append(ask["argv"])
        return 0, "ok"

    monkeypatch.setattr(shell_bridge, "_agents", agents)
    (home / "brief.md").write_text("do this\nand that")
    await _shell(home, "agents", "evolve", "w1", "--brief", "~/brief.md")
    await _shell(home, "agents", "review", "s1", "--pass", "-", stdin="I read it")
    await _shell(home, "agents", "undo", "--why=brief.md")
    assert got == [["evolve", "w1", "--brief", "do this\nand that"], ["review", "s1", "--pass", "I read it"],
                   ["undo", "--why=do this\nand that"]]


def test_text_from_the_bridge_is_never_opened_as_a_file(monkeypatch, tmp_path):
    from services.agents import evolve

    (tmp_path / "secret").write_text("x")
    monkeypatch.setenv("AGENTS_TEXT_ONLY", "1")
    assert evolve.read_text(str(tmp_path / "secret"), what="brief") == str(tmp_path / "secret")


@pytest.mark.parametrize("argv", [["_ship", "x"], ["_watch", "x"], ["rm"], [], "list", ["start", "--permission-mode", "plan", "x"],
                                  ["start", "--permission-mode=plan", "x"]])
def test_only_his_named_commands(argv):
    assert shell_bridge.agents_problem(argv)


async def test_a_turn_with_somebody_else_behind_it_changes_nothing(home):  # noqa: F811
    for name, args in (("agents", ["list"]), ("edward", ["rules"])):
        code, out = await _shell(home, name, *args, key="")
        assert code == 1 and "somebody else is behind this turn" in out


def test_the_key_goes_only_to_his_own_turns(monkeypatch):
    from services.toolset import policy

    monkeypatch.setattr(policy, "_in_friends_scope", lambda: True)
    assert shell_bridge.shell_env() == {"EDWARD_ASK_KEY": ""}
    monkeypatch.setattr(policy, "_in_friends_scope", lambda: False)
    assert shell_bridge.shell_env() == {"EDWARD_ASK_KEY": shell_bridge.key()}


@pytest.fixture
def backend(monkeypatch):
    """The routes themselves, asked without a port."""
    import httpx

    from main import app

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: real(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 5)), **{
        x: v for x, v in k.items() if x != "trust_env"}))


async def test_his_settings_rules_and_app(clean_db, home, backend, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("EDWARD_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.delenv("EDWARD_QUIET_HOURS", raising=False)
    code, out = await _shell(home, "edward", "settings", "quiet")
    assert code == 0 and "quiet_hours" in out, out
    code, out = await _shell(home, "edward", "set", "quiet_hours", "23-7")
    assert code == 0 and "EDWARD_QUIET_HOURS=23-7" in (tmp_path / ".env").read_text(), out
    code, out = await _shell(home, "edward", "rules")
    assert code == 0 and "job" in out, out
    code, out = await _shell(home, "edward", "app")
    assert code == 0, out


@pytest.mark.parametrize("switch", sorted(shell_bridge.OWNERS))
async def test_what_holds_him_is_the_owners_to_turn(home, switch):  # noqa: F811
    from services.switches_service import BY_ID

    assert switch in BY_ID
    code, out = await _shell(home, "edward", "set", switch, "off")
    assert code == 1 and "in the app, under Settings" in out


@pytest.mark.parametrize("route", ["GET memories", "POST settings", "GET settings/own/../../memories", "DELETE rules/own", ""])
async def test_no_other_route(route):
    assert (await shell_bridge.answer({"key": shell_bridge.key(), "what": "route", "route": route, "body": {}}))["code"] == 2


async def test_a_link_is_never_followed(home, tmp_path):  # noqa: F811
    asks = home / "outbox" / "asks"
    asks.mkdir(parents=True)
    other = tmp_path / "other.json"
    other.write_text("{}")
    (asks / ("a" * 32 + ".json")).symlink_to(other)
    assert await shell_bridge.look() == 0 and other.exists()
