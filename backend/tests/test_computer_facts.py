"""No command of Edward's is refused for the words in it."""

from __future__ import annotations

import pytest

from services.computer import facts, rails, shell

GB = 1024 ** 3


@pytest.fixture
def free_home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")
    home = tmp_path / "edward-home"
    (home / "tmp").mkdir(parents=True)
    vbin = home / ".venv" / "bin"
    vbin.mkdir(parents=True)
    (vbin / "python").write_text("#!/bin/sh\nexit 0\n")
    (vbin / "python").chmod(0o755)
    monkeypatch.setenv("EDWARD_HOME", str(home))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / ".edward-computer"))
    monkeypatch.setattr(shell, "_pool", shell.SessionPool())
    monkeypatch.setattr(facts, "_seen", frozenset())
    _chromes(monkeypatch, {1})
    _disk(monkeypatch, 80)
    return home


def _chromes(monkeypatch, pids):
    async def fake():
        return None if pids is None else frozenset(pids)

    monkeypatch.setattr(facts, "chrome_pids", fake)


def _disk(monkeypatch, *free):
    """Free GB at each reading; the last one stands."""
    left = list(free)
    monkeypatch.setattr(rails, "free_gb", lambda: left.pop(0) if len(left) > 1 else left[0])


@pytest.mark.parametrize("switch", ["off", "on"])
@pytest.mark.parametrize("command", [
    "cd ~/skills && printf 'Note: after chrome open, the address bar holds focus.' >> flights/SKILL.md",
    "python3 - <<'E'\nn = 'in `browser` or `chrome`, type {password:ID}'\ns = open('SKILL.md').read()\nE",
    "grep -rn 'Google Chrome' . ; open -a Notes",
    "open -a 'Google Chrome' https://example.com",
    "osascript -e 'tell application \"Google Chrome\" to get URL of active tab of window 1'",
])
def test_naming_chrome_refuses_nothing(command, switch, monkeypatch):
    monkeypatch.setenv("EDWARD_GUARDRAILS", switch)
    assert rails.precheck(command) is None


def test_a_low_disk_refuses_nothing(monkeypatch):
    _disk(monkeypatch, 1)
    for command in ("cd ~/tmp && rm -rf big", "find . -size +1G", "pip install torch"):
        assert rails.precheck(command) is None, command


def test_the_chrome_line():
    one, two = frozenset({1}), frozenset({1, 2})
    said = facts.chrome_line(one, two)
    assert "2 Google Chromes" in said and "new: 2" in said
    assert "new:" not in facts.chrome_line(frozenset(), two)  # Which came first is not known
    assert "now isn't" in facts.chrome_line(one, frozenset())
    for before, now in ((one, one), (two, two), (two, one), (frozenset(), one), (one, frozenset({3})),
                        (frozenset(), frozenset())):
        assert facts.chrome_line(before, now) is None, (before, now)


@pytest.mark.asyncio
async def test_a_note_about_chrome_is_saved(free_home):
    r = await shell.run("t-facts", command="echo 'after chrome open, click the page' > note.md && cat note.md")
    assert r.exit_code == 0 and (free_home / "note.md").exists()
    assert "[note:" not in shell.format_for_model(r)


@pytest.mark.asyncio
async def test_a_second_chrome_is_told_once(free_home, monkeypatch):
    await shell.run("t-facts", command="true")
    _chromes(monkeypatch, {1, 2})
    r = await shell.run("t-facts", command="echo hi")
    shown = shell.format_for_model(r)
    assert shown.startswith("hi") and "new: 2" in shown and r.exit_code == 0
    assert "[note:" not in shell.format_for_model(await shell.run("t-facts", command="echo again"))


@pytest.mark.asyncio
async def test_chrome_that_cannot_be_read_is_no_news(free_home, monkeypatch):
    await shell.run("t-facts", command="true")
    _chromes(monkeypatch, None)
    assert (await shell.run("t-facts", command="true")).notes == []


@pytest.mark.asyncio
async def test_a_low_disk_is_told_and_a_cleanup_runs_on(free_home, monkeypatch):
    monkeypatch.setattr(shell, "_WATCH_SLICE_S", 0.2)
    _disk(monkeypatch, 3)
    r = await shell.run("t-facts", command="sleep 1; echo cleaned")
    assert not r.killed and "cleaned" in r.text
    assert "3.0 GB free" in shell.format_for_model(r)


@pytest.mark.asyncio
async def test_the_command_filling_the_disk_is_ended(free_home, monkeypatch):
    monkeypatch.setattr(shell, "_WATCH_SLICE_S", 0.2)
    _disk(monkeypatch, 6, 4)
    r = await shell.run("t-facts", command="sleep 20; echo filled")
    assert r.killed and "filling it" in shell.format_for_model(r)
