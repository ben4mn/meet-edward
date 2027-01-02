"""What is left of the owner's Claude plan: ``agents plan``.

Sessions he commissions run on that plan, which the owner uses too. A fact to
look up, never a limit: no code reads it to decide anything.

The reading is Claude Code's own ``/usage``, asked of the ``claude`` on this
Mac with the sign-in it already has: no model call, nothing spent, no
credential read or moved. It is text meant for people, so the lines are kept
as they are and parsed only where they match; a version that words them
differently still gives him the text.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from typing import Any, Dict, List

from services.agents import common
from services.agents.common import AgentError
from services.owner import owner_name

TIMEOUT_S = 30
_WINDOW = re.compile(r"^(?P<what>[^:\n]{3,60}):\s*(?P<used>\d+(?:\.\d+)?)% used(?:\s*·\s*(?P<rest>.*))?$")


def parse(text: str) -> List[Dict[str, Any]]:
    """The limit lines of ``/usage``: "Current week (all models): 13% used ·
    day 4 of 7 · resets Jan 2 …". Pure."""
    out = []
    for line in text.splitlines():
        m = _WINDOW.match(line.strip())
        if m:
            used = float(m["used"])
            out.append({"window": m["what"].strip(), "used_pct": used, "left_pct": round(max(0.0, 100 - used), 1),
                        "note": (m["rest"] or "").strip() or None})
    return out


def reading() -> Dict[str, Any]:
    """The plan's windows now. Raises AgentError with what was said instead."""
    from services.agents.claude_backend import ClaudeBackend

    backend = ClaudeBackend()
    env = backend.env()
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(name, None)  # the sign-in's plan, whatever else this shell carries
    cwd = common.edward_home()
    try:
        r = subprocess.run([backend.binary(), "-p", "/usage", "--output-format", "json"], cwd=str(cwd), env=env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           timeout=float(os.getenv("AGENTS_PLAN_TIMEOUT_S") or TIMEOUT_S))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AgentError(f"Claude Code did not answer /usage: {exc}")
    try:
        text = str(json.loads(r.stdout).get("result") or "")
    except (ValueError, AttributeError):
        text = r.stdout
    windows = parse(text)
    if not windows:
        said = " ".join((text or r.stderr).split())[:300]
        raise AgentError(f"Claude Code gave no limit reading (exit {r.returncode}): {said or 'nothing'}")
    return {"windows": windows, "read_at": common.now_iso()}


def fact() -> List[str]:
    """One line per window for another verb's answer; [] when unreadable."""
    try:
        got = reading()
    except Exception:  # noqa: BLE001 — a fact beside the answer, never its failure
        return []
    return [f"{w['window']}: {w['left_pct']:g}% left" + (f" ({w['note']})" if w["note"] else "") for w in got["windows"]]


def cmd_plan(a: argparse.Namespace) -> Dict[str, Any]:
    return {"ok": True, **reading(), "about": f"{owner_name()}'s Claude plan, shared by them and your "
                                              "sessions. Your own credit is separate."}


def add_parsers(sub: Any) -> None:
    pl = sub.add_parser("plan", help=f"how much of {owner_name()}'s Claude plan is left (free to ask)")
    pl.set_defaults(fn=cmd_plan)
