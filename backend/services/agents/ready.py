"""Can he build and ship a change to himself on this Mac? What is there, and what is missing with the way to get it.

``facts()`` runs ``claude auth status`` (a second or so), so the health report and the settings page read the last
answer (``cached``), refreshed in a thread when it is older than ten minutes.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from services.agents import common
from services.agents.claude_backend import NO_CLAUDE, ClaudeBackend

FRESH_S = 600
SIGNED_OUT = "Claude Code is not signed in on this Mac: run `claude` in Terminal once and sign in"
_last: Optional[Tuple[float, Dict[str, Any]]] = None
_lock = threading.Lock()


def claude_problem() -> Optional[str]:
    """Why a coding session cannot start, in one line, or None. An answer that cannot be read is no problem: the
    session itself will say."""
    backend = ClaudeBackend()
    try:
        argv = [backend.binary(), "auth", "status"]
    except common.AgentError:
        return NO_CLAUDE
    try:
        r = subprocess.run(argv, env=backend.env(), capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        said = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return SIGNED_OUT if isinstance(said, dict) and said.get("loggedIn") is False else None


def facts() -> Dict[str, Any]:
    from services.agents import ship

    need: List[str] = []
    problem = claude_problem()
    if problem:
        need.append(problem)
    data = common.expand(os.getenv("EDWARD_TEST_PGDATA") or "~/.edward-test-pg")
    if not (data / "PG_VERSION").exists():
        need.append("The test database is missing, so nothing can be tested before it goes live: run `./setup.sh`")
    brew = os.getenv("HOMEBREW_PREFIX") or "/opt/homebrew"
    if not shutil.which("npm", path=os.pathsep.join([os.environ.get("PATH", ""), f"{brew}/bin", "/usr/local/bin"])):
        need.append("Node is missing, so changes to the app cannot be tested: `brew install node`")
    on = ship.self_deploy_on()
    return {"on": on, "ready": on and not need, "needs": need, "last": ship.last_result()}


def cached(*, wait: bool = False) -> Dict[str, Any]:
    """The last answer; asked again behind it when old, or now with ``wait``."""
    global _last

    def ask() -> None:
        global _last
        with _lock:
            if _last is None or time.time() - _last[0] > FRESH_S:
                try:
                    _last = (time.time(), facts())
                except Exception as exc:  # noqa: BLE001 — a report part, never its failure
                    _last = (time.time(), {"on": False, "ready": False, "needs": [], "error": repr(exc)[:200]})

    if _last is None or time.time() - _last[0] > FRESH_S:
        if wait:
            ask()
        else:
            threading.Thread(target=ask, daemon=True).start()
    return dict(_last[1]) if _last else {"on": None, "ready": None, "needs": [], "note": "asking now; look again in a moment"}
