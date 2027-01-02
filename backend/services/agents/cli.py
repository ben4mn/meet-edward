"""agents — start, watch, steer and stop Claude Code sessions.

    agents start --repo <path> [--budget <usd>] [--name N] [--model M] [--effort E]
                 [--permission-mode P] [--base REF] [--for WHO] "<prompt>"
    agents start --cwd <dir> … "<prompt>"                    (in place: a plain directory, no worktree)
    agents list [--active] [--mine]      every Claude Code session on this Mac (the owner's too)
    agents status <id>                   one session: finished, its whole answer; else the end of its log
    agents logs <id> [--tail N]          its recent output
    agents send <id> "<message>"         continue or steer it
    agents wait <id> [--timeout S]       until it stops working (finished, blocked, stopped)
    agents stop <id>                     stop it (the conversation is kept)
    agents budget <id> <usd>             set the budget of a session of his (it may then be resumed)
    agents evolve <wish> --brief <file|-|text> [--budget <usd>]   commission a session on his own code
    agents study "<question>" | --list   a session reads the commit he runs and answers with file:line (``study.py``)
    agents review <id>                   a session's branch: commits, files, tests, protected paths, its report
    agents review <id> --pass <file|-|text>   his review: it is right, so test it and put it live (``ship.py``)
    agents ship <id>                     start that again after it stopped
    agents undo [<id>] --why <text>      take a change of his back out (default: the last)
    agents pr <id> [--review …] [--title T] [--draft]   a pull request, only in a private repository of the owner's
    agents plan                          how much of the owner's Claude plan is left

Every command prints one JSON object; ``"ok": false`` carries a
``Tool error: …`` line. ``<id>`` is a ref (``mac:ab12cd34``), a short id, a
session id or a name. ``run`` = ``start``, ``ls`` = ``list``.

Edward decides; nothing here asks anyone. What the code keeps is plumbing:
where a session may run (``common.check_where``), the budget he gave one, if
any (``list``/``status``/``wait`` and a small watch process stop a session of
his that goes over it) and the registry (``~/edward-home/.state/agents.json``)
of what he started and for whom. The owner's own sessions are listed, never
stopped for budget; every session says whose it is (``owner``).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from services.owner import owner_name

if __package__ in (None, ""):  # run as a file: put backend/ on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.agents import common  # noqa: E402
from services.agents.claude_backend import ClaudeBackend  # noqa: E402
from services.agents import evolve  # noqa: E402
from services.agents import plan  # noqa: E402
from services.agents import ship  # noqa: E402
from services.agents import study  # noqa: E402
from services.agents.common import TERMINAL_STATES, AgentError  # noqa: E402

# Backends by name. A ref's host prefix picks the backend, so another coding
# agent can be added here without the verbs changing.
BACKENDS: Dict[str, Callable[[], Any]] = {"claude": ClaudeBackend}
DEFAULT_BACKEND = "claude"
PERMISSION_MODES = ("acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan")
# His background sessions have nobody to answer a prompt, so they run in
# ``dontAsk`` with every tool allowed (``common.ALLOWED_TOOLS`` in the
# ``--settings`` file): nothing prompts; what is not allowed is denied and
# the session carries on, in its own worktree, never the live repo
# (``common.check_where``). Not ``bypassPermissions``: Claude Code refuses it
# for ``--bg`` until the owner accepts its disclaimer once in their own
# settings. ``AGENTS_PERMISSION_MODE`` or ``--permission-mode`` overrides; a
# session that still stops (a login, a question) is a fact the watch wakes
# him with.
DEFAULT_PERMISSION_MODE = "dontAsk"


OWNER_EDWARD = "Edward's"
OWNER_OWNER = f"{owner_name()}'s"


def backends() -> List[Any]:
    return [factory() for factory in BACKENDS.values()]


def backend_for_host(host: str) -> Any:
    for b in backends():
        if b.host == host:
            return b
    raise AgentError(f"no backend for host {host!r} (known: {', '.join(b.host for b in backends())})")


# ------------------------------------------------------------- sessions --

def _merge(session: Dict[str, Any], reg: Dict[str, Any]) -> Dict[str, Any]:
    row = reg.get(session["ref"])
    if row is None and session.get("session_id"):
        row = next((r for r in reg.values() if r.get("session_id") == session["session_id"]), None)
    session["mine"] = row is not None
    session["owner"] = OWNER_EDWARD if row is not None else OWNER_OWNER
    session["budget_usd"] = row.get("budget_usd") if row else None
    session["asked_by"] = row.get("asked_by") if row else None
    if row and row.get("over_budget") and session.get("state") not in TERMINAL_STATES:
        session["state"] = "stopped"
    elif row and row.get("kind") == "study" and row.get("seen_state") == "done" and session.get("state") == "stopped":
        session["state"] = "done"  # it answered; the sweep ended its idle process (``study.clean_up``)
    return session


def _enforce(backend: Any, sessions: List[Dict[str, Any]], notes: List[str]) -> None:
    """Stop any session of Edward's that is past its budget. The owner's are never touched."""
    for s in sessions:
        budget, cost = s.get("budget_usd"), s.get("cost_usd")
        if not s.get("mine") or budget is None or cost is None or s.get("state") in TERMINAL_STATES:
            continue
        if cost < budget:
            continue
        try:
            backend.stop(s)
        except AgentError as exc:
            notes.append(f"{s['ref']} ({s.get('name')}) is over its ${budget:.2f} budget but would not stop: {exc}")
            continue
        s["state"] = "stopped"
        with common.registry() as reg:
            row = reg.get(s["ref"]) or next((r for r in reg.values() if r.get("session_id") == s.get("session_id")),
                                            None)
            if row is not None:
                row["over_budget"] = True
                row["stopped_at"] = common.now_iso()
        notes.append(f"Stopped {s['ref']} ({s.get('name')}): ${cost:.2f} is over its ${budget:.2f} budget.")


def collect(*, include_done: bool = True, hosts: Optional[set] = None
            ) -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, str]]]:
    sessions: List[Dict[str, Any]] = []
    notes: List[str] = []
    errors: List[Dict[str, str]] = []
    reg = common.read_registry()
    for b in backends():
        if hosts is not None and b.host not in hosts:
            continue
        try:
            rows = [_merge(s, reg) for s in b.list(include_done=include_done)]
        except AgentError as exc:
            errors.append({"host": b.host, "backend": b.name, "error": str(exc)})
            continue
        _enforce(b, rows, notes)
        sessions.extend(rows)
    sessions.sort(key=lambda s: s.get("started_at") or "", reverse=True)
    return sessions, notes, errors


def find(ident: str) -> Tuple[Any, Dict[str, Any], List[str]]:
    """A session by ref, short id, session id or name."""
    host, _, rest = ident.partition(":") if ":" in ident else ("", "", ident)
    if host:
        backend_for_host(host)
    sessions, notes, errors = collect(hosts={host} if host else None)
    matches = [s for s in sessions if (not host or s["host"] == host)
               and rest in (s["id"], s["session_id"], s.get("name"))]
    if not matches:
        reg = common.read_registry()
        for ref, row in reg.items():
            if ident == ref or rest in (row.get("session_id"), row.get("name")):
                matches = [dict(row, ref=ref, state=row.get("state") or "gone", mine=True)]
                break
    if not matches:
        where = f" ({'; '.join(e['error'] for e in errors)})" if errors else ""
        raise AgentError(f"no session {ident!r} — `agents list` shows what exists{where}")
    if len(matches) > 1:
        raise AgentError(f"{ident!r} matches {len(matches)} sessions: "
                         + ", ".join(f"{m['ref']} ({m.get('name')})" for m in matches) + "; use a ref")
    s = matches[0]
    return backend_for_host(s.get("host") or DEFAULT_HOST()), s, notes


def DEFAULT_HOST() -> str:  # noqa: N802
    return BACKENDS[DEFAULT_BACKEND]().host


# -------------------------------------------------------------- the watch --

def _spawn_watch(ref: str, name: str) -> None:
    """A small detached process that keeps the budget while nobody is
    listing: every 30 s until the session stops (at most a day)."""
    if (os.getenv("AGENTS_WATCH") or "on").lower() == "off":
        return
    logs = common.edward_home() / "jobs"
    logs.mkdir(parents=True, exist_ok=True)
    backend_dir = str(Path(__file__).resolve().parents[2])
    env = dict(os.environ, PYTHONPATH=backend_dir + (os.pathsep + os.environ["PYTHONPATH"]
                                                     if os.environ.get("PYTHONPATH") else ""))
    with open(logs / f"agents-watch-{common.slug(name)}.log", "a") as out:
        subprocess.Popen([sys.executable, "-m", "services.agents.cli", "_watch", ref], cwd=backend_dir, env=env,
                         stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)


def _watch(ref: str) -> int:
    interval = float(os.getenv("AGENTS_WATCH_INTERVAL_S") or 30)
    deadline = time.monotonic() + 24 * 3600
    misses = 0
    while time.monotonic() < deadline:
        time.sleep(interval)
        try:
            _, s, notes = find(ref)
        except AgentError as exc:
            misses += 1
            if misses >= 10:
                print(f"{common.now_iso()} gave up: {exc}", flush=True)
                return 0
            continue
        misses = 0
        for n in notes:
            print(f"{common.now_iso()} {n}", flush=True)
        if s.get("state") in TERMINAL_STATES:
            print(f"{common.now_iso()} {ref} is {s['state']}; cost ${s.get('cost_usd') or 0:.2f}", flush=True)
            return 0
    return 0


# --------------------------------------------------------------- commands --

def _budget_of(a: argparse.Namespace) -> Optional[float]:
    """``--budget`` is optional: none means no budget stop; the cost is still
    recorded and shown."""
    if a.budget is None:
        return None
    if a.budget <= 0:
        raise AgentError("--budget must be more than 0 dollars (or leave it out: no budget)")
    return float(a.budget)


def cmd_start(a: argparse.Namespace) -> Dict[str, Any]:
    budget = _budget_of(a)
    backend = BACKENDS[a.backend]()
    name = a.name or common.slug(" ".join(a.prompt.split()[:6]))
    if a.cwd:
        where = common.user_path(a.cwd)
        if not where.is_dir():
            raise AgentError(f"--cwd {where} is not a directory")
        common.check_where(where, in_place=True)
        place = {"cwd": str(where), "worktree": None, "branch": None, "repo": None}
    elif a.repo:
        place = common.make_worktree(common.user_path(a.repo), name, a.base)
    else:
        raise AgentError("say where: --repo <git repo> (it gets its own worktree) or --cwd <plain directory>")
    common.check_where(Path(place["cwd"]), in_place=False)
    session = backend.start(cwd=place["cwd"], name=name, prompt=a.prompt, permission_mode=a.permission_mode,
                            model=a.model, effort=a.effort, settings=str(common.write_hook_settings()))
    row = {**common.asking_thread(), "loop": a.loop, "seen_state": "working", "seen_at": common.now_iso(),
           "backend": backend.name, "host": backend.host, "session_id": session.get("session_id"),
           "id": session.get("id"), "name": name, "cwd": place["cwd"], "worktree": place["worktree"],
           "branch": place["branch"], "repo": place["repo"], "budget_usd": budget,
           "asked_by": a.asked_by, "started_at": common.now_iso(), "prompt": a.prompt[:500],
           "model": a.model, "effort": a.effort, "permission_mode": a.permission_mode}
    with common.registry() as reg:
        reg[session["ref"]] = row
    _spawn_watch(session["ref"], name)
    return {"ok": True, "ref": session["ref"], "session_id": session.get("session_id"), "name": name,
            "cwd": place["cwd"], "branch": place["branch"], "budget_usd": budget,
            "state": session.get("state"), "output": session.get("output")}


def cmd_list(a: argparse.Namespace) -> Dict[str, Any]:
    sessions, notes, errors = collect()
    if a.active:
        sessions = [s for s in sessions if s.get("state") not in TERMINAL_STATES]
    if a.mine:
        sessions = [s for s in sessions if s.get("mine")]
    out: Dict[str, Any] = {"ok": True, "sessions": sessions}
    if notes:
        out["notes"] = notes
    if errors:
        out["errors"] = errors
    return out


def _tail(text: str, n: int) -> str:
    lines = [ln.rstrip() for ln in text.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines[-n:])


def cmd_status(a: argparse.Namespace) -> Dict[str, Any]:
    backend, s, notes = find(a.id)
    out: Dict[str, Any] = {"ok": True, "session": s}
    read = getattr(backend, "last_message", None)
    answer = read(s["session_id"]) if read and s.get("state") in ("done", "idle") and s.get("session_id") else None
    if answer:  # finished: what it said, whole, not the last lines of its screen
        out["answer"] = answer
    else:
        try:
            out["log_tail"] = _tail(backend.logs(s)[0], 15)
        except AgentError as exc:
            out["log_tail"] = str(exc)
    if notes:
        out["notes"] = notes
    return out


def cmd_logs(a: argparse.Namespace) -> Dict[str, Any]:
    backend, s, _ = find(a.id)
    text, source = backend.logs(s)
    return {"ok": True, "ref": s["ref"], "state": s.get("state"), "source": source, "log": _tail(text, a.tail)}


def cmd_send(a: argparse.Namespace) -> Dict[str, Any]:
    backend, s, _ = find(a.id)
    mine = bool(s.get("mine"))
    row = common.read_registry().get(s["ref"]) or {}
    if row.get("kind") == "study" and study.over(row):
        raise AgentError(study.one_question(row))
    res = backend.send(s, a.message, settings=str(common.write_hook_settings()) if mine else None,
                       permission_mode=row.get("permission_mode") if mine else None, effort=row.get("effort"))
    fresh = res["session"]
    with common.registry() as reg:
        old = reg.get(s["ref"]) or {}
        # It works again: its next finish is news, one he or its budget had stopped too.
        again = {k: v for k, v in old.items() if k not in ("stopped_at", "over_budget")}
        again.update(seen_state="working", seen_at=common.now_iso())
        if res["changed"] and (old or mine):
            reg[fresh["ref"]] = dict(again, session_id=fresh.get("session_id"), id=fresh.get("id"),
                                     previous=list(old.get("previous") or []) + [s.get("session_id")],
                                     started_at=common.now_iso())
        elif old:
            reg[s["ref"]] = again
    out = {"ok": True, "ref": fresh["ref"], "session_id": fresh.get("session_id"), "changed": res["changed"],
           "note": res["note"], "output": res["output"], "owner": OWNER_EDWARD if mine else OWNER_OWNER}
    if res["changed"] and mine and s.get("state") == "blocked":
        with contextlib.suppress(AgentError):  # the copy has his answer: the one that asked would wait for good
            _stop(backend, s)
            out["stopped"] = s["ref"]
    return out


def _stop(backend: Any, s: Dict[str, Any]) -> str:
    """Stop one and note that it was him: its end is no news (``watch.classify``)."""
    out = backend.stop(s)
    with common.registry() as reg:
        if s["ref"] in reg:
            reg[s["ref"]]["stopped_at"] = common.now_iso()
    return out


def cmd_stop(a: argparse.Namespace) -> Dict[str, Any]:
    backend, s, _ = find(a.id)
    owner = OWNER_EDWARD if s.get("mine") else OWNER_OWNER
    if s.get("state") in TERMINAL_STATES:
        return {"ok": True, "ref": s["ref"], "state": s["state"], "output": "already " + s["state"], "owner": owner}
    return {"ok": True, "ref": s["ref"], "state": "stopped", "output": _stop(backend, s)[-400:], "owner": owner}


def cmd_budget(a: argparse.Namespace) -> Dict[str, Any]:
    """A new budget for a session of his: past its old one the code
    stopped it and woke him; raising it is how he lets it carry on (then
    ``send``). The owner's sessions carry no budget of Edward's."""
    if a.usd <= 0:
        raise AgentError("the budget must be more than 0 dollars")
    _, s, _ = find(a.id)
    if not s.get("mine"):
        raise AgentError(f"{s['ref']} ({s.get('name')}) is {owner_name()}'s: it carries no budget of yours")
    with common.registry() as reg:
        row = reg.get(s["ref"]) or next((r for r in reg.values() if r.get("session_id") == s.get("session_id")),
                                        None)
        if row is None:
            raise AgentError(f"{s['ref']} is not in your registry")
        old = row.get("budget_usd")
        row["budget_usd"] = float(a.usd)
        row.pop("over_budget", None)
    cost = s.get("cost_usd")
    out: Dict[str, Any] = {"ok": True, "ref": s["ref"], "budget_usd": float(a.usd), "was_usd": old,
                           "cost_usd": cost, "state": s.get("state")}
    if s.get("state") in TERMINAL_STATES:
        out["note"] = f"it is {s.get('state')}; `agents send {s['ref']} \"…\"` resumes it"
    if cost is not None and cost >= a.usd:
        out["note"] = f"${cost:.2f} is already past ${a.usd:.2f}: the next list stops it again"
    return out


def cmd_wait(a: argparse.Namespace) -> Dict[str, Any]:
    deadline = time.monotonic() + a.timeout
    while True:
        _, s, notes = find(a.id)
        if s.get("state") != "working" or time.monotonic() >= deadline:
            out = {"ok": True, "session": s, "timed_out": s.get("state") == "working"}
            if notes:
                out["notes"] = notes
            return out
        time.sleep(min(a.interval, max(0.0, deadline - time.monotonic())))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agents", description="Start, watch, steer and stop Claude Code "
                                "sessions on this Mac. Every command prints JSON.")
    sub = p.add_subparsers(dest="cmd", required=True,
                           metavar="{start,list,status,logs,send,wait,stop,budget,study,evolve,review,ship,undo,pr,plan}")

    s = sub.add_parser("start", aliases=["run"], help="start a background session")
    s.add_argument("prompt")
    s.add_argument("--repo", help="a git repo: the session gets its own worktree and branch agents/<name>")
    s.add_argument("--cwd", help="run in place in a plain directory (never a repo's own checkout)")
    s.add_argument("--budget", type=float, default=None,
                   help="optional dollars; the session is stopped past it (none: no stop, cost still shown)")
    s.add_argument("--name")
    s.add_argument("--backend", choices=sorted(BACKENDS), default=DEFAULT_BACKEND)
    s.add_argument("--model", help="opus, sonnet, haiku, fable or a full model name")
    s.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"))
    s.add_argument("--permission-mode", choices=PERMISSION_MODES,
                   default=os.getenv("AGENTS_PERMISSION_MODE") or DEFAULT_PERMISSION_MODE)
    s.add_argument("--base", help="the worktree's starting point (default: the repo's HEAD)")
    s.add_argument("--for", dest="asked_by", help="who or which conversation asked (kept in the registry)")
    s.add_argument("--loop", help="the pursuit it works for: its news goes on that pursuit's log")
    s.set_defaults(fn=cmd_start)

    ls = sub.add_parser("list", aliases=["ls"], help="every session, with state, cost and budget")
    ls.add_argument("--active", action="store_true", help="only sessions not finished or stopped")
    ls.add_argument("--mine", action="store_true", help="only sessions Edward started")
    ls.set_defaults(fn=cmd_list)

    st = sub.add_parser("status", help="one session: finished, its whole answer; else the end of its log")
    st.add_argument("id")
    st.set_defaults(fn=cmd_status)

    lg = sub.add_parser("logs", help="a session's recent output")
    lg.add_argument("id")
    lg.add_argument("--tail", type=int, default=40)
    lg.set_defaults(fn=cmd_logs)

    se = sub.add_parser("send", help="continue or steer a session")
    se.add_argument("id")
    se.add_argument("message")
    se.set_defaults(fn=cmd_send)

    wa = sub.add_parser("wait", help="until the session stops working")
    wa.add_argument("id")
    wa.add_argument("--timeout", type=float, default=600)
    wa.add_argument("--interval", type=float, default=15)
    wa.set_defaults(fn=cmd_wait)

    so = sub.add_parser("stop", aliases=["kill"], help="stop a session (its conversation is kept)")
    so.add_argument("id")
    so.set_defaults(fn=cmd_stop)

    bu = sub.add_parser("budget", help="set the budget of a session of his (then `send` resumes a stopped one)")
    bu.add_argument("id")
    bu.add_argument("usd", type=float)
    bu.set_defaults(fn=cmd_budget)

    mode = os.getenv("AGENTS_PERMISSION_MODE") or DEFAULT_PERMISSION_MODE
    study.add_parsers(sub, mode)
    evolve.add_parsers(sub, mode, PERMISSION_MODES)
    ship.add_parsers(sub)
    plan.add_parsers(sub)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["_watch"] and len(argv) == 2:
        return _watch(argv[1])
    if argv[:1] == ["_ship"] and len(argv) == 2:
        return ship.run_job(argv[1])
    a = parser().parse_args(argv)
    try:
        out = a.fn(a)
        code = 0
    except AgentError as exc:
        out, code = {"ok": False, "error": str(exc)}, 1
    print(json.dumps(out, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
