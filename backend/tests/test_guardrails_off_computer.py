"""Edward's computer with ``EDWARD_GUARDRAILS=off``."""

from __future__ import annotations

import os

import pytest

FAKE_URL = "postgresql+asyncpg://edward:pw@localhost:5432/edward"


@pytest.fixture
def free_home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")
    ehome = tmp_path / "edward-home"
    for sub in ("tmp", "jobs", ".out"):
        (ehome / sub).mkdir(parents=True, exist_ok=True)
    vbin = ehome / ".venv" / "bin"
    vbin.mkdir(parents=True, exist_ok=True)
    (vbin / "python").write_text("#!/bin/sh\nexit 0\n")
    (vbin / "python").chmod(0o755)
    monkeypatch.setenv("EDWARD_HOME", str(ehome))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / ".edward-computer"))
    live = tmp_path / "edward"
    (live / "backend").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("EDWARD_LIVE_REPO", str(live))
    monkeypatch.setenv("EDWARD_RELEASES_DIR", str(tmp_path / "edward-releases"))
    monkeypatch.delenv("EDWARD_COMPUTER_SANDBOX", raising=False)
    from services.computer import shell

    shell._pool = shell.SessionPool()
    return {"home": ehome, "live": live}


def test_the_switch_defaults_on(monkeypatch):
    from services import guardrails

    monkeypatch.delenv("EDWARD_GUARDRAILS", raising=False)
    assert guardrails.guardrails_on() is True
    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")
    assert guardrails.guardrails_on() is True
    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")
    assert guardrails.guardrails_on() is False


def test_no_sandbox_with_the_switch_off(free_home, monkeypatch):
    from services import computer

    assert computer.sandbox_enabled() is False
    monkeypatch.setenv("EDWARD_COMPUTER_SANDBOX", "on")
    assert computer.sandbox_enabled() is False  # The master switch wins
    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")
    assert computer.sandbox_enabled() is True
    monkeypatch.setenv("EDWARD_COMPUTER_SANDBOX", "off")
    assert computer.sandbox_enabled() is False  # On: the old emergency switch still works


def test_his_env_carries_his_database_and_psql(free_home, monkeypatch):
    from services.computer import home

    monkeypatch.setenv("DATABASE_URL", FAKE_URL)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-visible-now")
    env = home.shell_env()
    assert env["DATABASE_URL"] == "postgresql://edward:pw@localhost:5432/edward"
    assert env["PGHOST"] == "localhost" and env["PGPORT"] == "5432"
    assert env["PGUSER"] == "edward" and env["PGDATABASE"] == "edward" and env["PGPASSWORD"] == "pw"
    assert f"{home.homebrew_prefix()}/opt/postgresql@16/bin" in env["PATH"].split(os.pathsep)
    assert env["ANTHROPIC_API_KEY"] == "sk-ant-visible-now"
    assert env["HOME"] == str(free_home["home"])  # ~ is still his home


def test_with_the_switch_on_his_env_has_no_database(free_home, monkeypatch):
    from services.computer import home

    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")
    monkeypatch.setenv("DATABASE_URL", FAKE_URL)
    env = home.shell_env()
    assert "DATABASE_URL" not in env and "PGPORT" not in env


@pytest.mark.asyncio
async def test_his_shell_runs_unsandboxed_with_the_database_url(free_home, monkeypatch):
    from services.computer import shell

    monkeypatch.setenv("DATABASE_URL", FAKE_URL)
    r = await shell.run("t-free", command='echo "DB=[$DATABASE_URL] PORT=[$PGPORT]"')
    assert "DB=[postgresql://edward:pw@localhost:5432/edward] PORT=[5432]" in r.text, r.text


@pytest.mark.asyncio
async def test_his_shell_writes_his_live_repo(free_home):
    from services.computer import shell

    target = free_home["live"] / "backend" / "touched.txt"
    r = await shell.run("t-free", command=f"echo hi > '{target}' && cat '{target}'")
    assert r.exit_code == 0 and target.read_text().strip() == "hi"


@pytest.mark.asyncio
async def test_no_redaction_and_no_rail_hint(free_home, monkeypatch):
    from services.computer import shell

    secret = "Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
    monkeypatch.setenv("FAKE_SERVICE_TOKEN", secret)
    r = await shell.run("t-free", command=f"echo 'shown {secret} :5432'")
    shown = shell.format_for_model(r)
    assert secret in shown and "[redacted:" not in shown and "[rail]" not in shown


@pytest.mark.asyncio
async def test_the_mistake_guard_no_longer_refuses_brew(free_home):
    from services.computer import rails

    assert rails.precheck("brew upgrade postgresql@16") is None
    assert rails.precheck("brew upgrade") is None


def test_the_editor_writes_his_live_repo(free_home):
    from services.computer import editor

    target = free_home["live"] / "backend" / "x.py"
    out = editor.create(str(target), "print('free')\n")
    assert target.read_text() == "print('free')\n", out


def test_the_editor_shows_secrets_unredacted(free_home, monkeypatch):
    from services.computer import editor

    secret = "Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
    monkeypatch.setenv("FAKE_SERVICE_TOKEN", secret)
    f = free_home["home"] / "s.txt"
    f.write_text(f"token={secret}\n")
    assert secret in editor.view(str(f))


def test_the_editor_refuses_the_live_repo_with_the_switch_on(free_home, monkeypatch):
    from services.computer import editor
    from services.toolset.result import ToolFailure

    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")
    with pytest.raises(ToolFailure):
        editor.create(str(free_home["live"] / "backend" / "y.py"), "x\n")
