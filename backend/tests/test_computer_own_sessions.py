"""Edward's own shell sessions may launch and script apps."""

from __future__ import annotations

import pytest

from services.computer import profile, rails, shell
from services.toolset import policy as P

pytestmark = pytest.mark.unit


def test_the_own_profile_allows_app_launches_and_scripting_all_but_chrome():
    own = profile.render_profile(write_deny=[], pg_port=59999, own=True)
    assert "(deny lsopen)" not in own
    assert '(deny appleevent-send (appleevent-destination "com.google.Chrome"))' in own
    assert "(deny appleevent-send)  " not in own and "\n(deny appleevent-send)" not in own
    # Everything production needs protected is still there.
    assert "(deny process-exec" in own and "(deny signal (target others))" in own and "(deny file-mount)" in own


def test_the_full_profile_is_unchanged_for_everyone_else():
    full = profile.render_profile(write_deny=[], pg_port=59999)
    assert "(deny lsopen)" in full and "(deny appleevent-send)" in full


@pytest.mark.parametrize("command", [
    "open -a Safari https://example.com",
    "open -a Notes",
    "osascript -e 'tell application \"Music\" to play'",
    "open https://example.com",
    "ls ~/Downloads",
])
def test_other_apps_are_his(command):
    assert rails.precheck(command) is None, command


class FakeSession:
    started = []

    def __init__(self, conversation_id, own=False):
        self.conversation_id, self.own = conversation_id, own
        self.alive, self.in_use, self.last_used, self.cwd = True, 0, 0.0, "~"
        self.killed = False

    async def start(self):
        FakeSession.started.append((self.conversation_id, self.own))

    async def kill(self, reason=None):
        self.killed, self.alive = True, False

    async def run(self, command, timeout_s=None):
        return shell.ShellResult(text="ok", exit_code=0, cwd="~")


@pytest.fixture
def pool(monkeypatch):
    FakeSession.started = []
    monkeypatch.setattr(shell, "ShellSession", FakeSession)

    async def no_syntax(_c):
        return None
    monkeypatch.setattr(shell, "_syntax_error", no_syntax)
    return shell.SessionPool()


async def test_his_own_turn_gets_the_own_profile_and_a_friends_ping_the_full_one(pool, own_initiative):
    with P.policy_scope(P.default_policy("mind")):
        await pool.run("edward-mind", command="true")
    with P.policy_scope(P.TurnPolicy(source="ping", may_reach_people=True)):
        await pool.run("ping-7", command="true")
    assert FakeSession.started == [("edward-mind", True), ("ping-7", False)]


async def test_a_thread_whose_turn_changes_gets_a_fresh_shell(pool, own_initiative):
    with P.policy_scope(P.default_policy("mind")):
        await pool.run("t1", command="true")
    with P.policy_scope(P.TurnPolicy(source="ping", may_reach_people=True)):
        await pool.run("t1", command="true")
    assert FakeSession.started == [("t1", True), ("t1", False)]
