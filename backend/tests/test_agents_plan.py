"""``agents plan``: what is left of Ellis's Claude plan."""

from __future__ import annotations

import json

import pytest

from services.agents import cli, plan
from services.agents.common import AgentError

USAGE = """You are currently using your subscription to power your Claude Code usage

Current week (all models): 13% used · day 4 of 7 · resets Jan 2, 2027 at 5am (America/Chicago)
Current week (Fable): 0% used · resets Jan 2, 2027 at 5am (America/Chicago)
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    seen = tmp_path / "seen.json"
    out = tmp_path / "out.txt"
    exe = tmp_path / "claude"
    exe.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                   f"json.dump({{'argv': sys.argv[1:], 'keys': [k for k in os.environ if 'ANTHROPIC' in k or 'OAUTH' in k]}}, open({str(seen)!r}, 'w'))\n"
                   f"print(open({str(out)!r}).read())\n")
    exe.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("AGENTS_CLAUDE_BIN", str(exe))
    monkeypatch.setenv("AGENTS_CLAUDE_HOME", str(tmp_path))
    monkeypatch.setenv("EDWARD_HOME", str(home))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-real")
    out.write_text(json.dumps({"result": USAGE}))
    return seen, out


def test_parse_reads_each_window():
    week, fable = plan.parse(USAGE)
    assert (week["window"], week["used_pct"], week["left_pct"]) == ("Current week (all models)", 13.0, 87.0)
    assert week["note"].startswith("day 4 of 7") and fable["left_pct"] == 100.0
    assert plan.parse("Current session: 100% used")[0]["left_pct"] == 0


def test_agents_plan_asks_usage_on_the_sign_in_and_says_what_is_left(fake, capsys):
    seen, _ = fake
    assert cli.main(["plan"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["windows"][0]["left_pct"] == 87.0 and "own credit is separate" in got["about"]
    call = json.loads(seen.read_text())
    assert call["argv"][:2] == ["-p", "/usage"] and call["keys"] == []  # Never his API key


def test_new_wording_is_an_error_with_the_words(fake):
    _, out = fake
    out.write_text(json.dumps({"result": "Usage: see the app"}))
    with pytest.raises(AgentError, match="see the app"):
        plan.reading()
    assert plan.fact() == []
