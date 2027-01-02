"""Edward studies himself: one question, his own code, a strong mind.

    agents study "<question>"    a Claude Code session reads the exact commit he runs, changes nothing and
        answers in its last message, under 6,000 characters with file:line. The strongest Opus the installed
        Claude Code has (its ``opus`` alias) at high effort, in a throwaway clone under ``~/edward-evolve/``,
        where ``ClaudeBackend.env`` passes no API key: it runs on the owner's Claude Code login;
    agents study --list          what he asked and kept.

A turn of his own opens a file or two. How a whole part of him works, or why he did something, takes reading
fifty, and what a turn read is gone with it.

The watch ends a study: it keeps the answer as ``~/edward-home/studies/<date>-<slug>.md`` (:func:`keep`)
and wakes him with all of it. The ``*/5`` sweep then ends the idle session and removes the clone
(:func:`clean_up`). It goes by the registry, so a restart in between loses nothing, and it comes after the
session's Stop hook got its answer. A study is one
question; the next is a new study, which can be told to read what the first one found.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from services.agents import common, evolve
from services.agents.common import AgentError
from services.owner import owner_name

OVER = ("done", "stopped", "stopped_by_edward", "over_budget", "gone")
# A session that failed on a usage limit goes on by itself when the limit resets (Claude Code's interactive-mode
# page), so its worktree waits; after a day without a change nothing will come of it.
GIVEN_UP_AFTER = timedelta(days=1)
TITLE_CHARS = 200

def folder() -> Path:
    return common.edward_home() / "studies"


def _slug(question: str) -> str:
    return common.slug(" ".join(question.split()[:8]))


def running_commit(repo: Path) -> str:
    """The commit he runs: what the backend booted from, else the checkout's."""
    state = common.expand(os.getenv("EDWARD_HEALTH_STATE") or "~/.edward-health")
    with contextlib.suppress(OSError, IndexError, AgentError):
        sha = (state / "boot-commit").read_text(encoding="utf-8").split()[0]
        return common.git("rev-parse", "--verify", f"{sha}^{{commit}}", cwd=repo)
    return common.git("rev-parse", "--verify", "HEAD^{commit}", cwd=repo)


def build_prompt(*, question: str, worktree: str, commit: str) -> str:
    return f"""You are a Claude Code session that Edward started to study himself. Edward is {owner_name()}'s personal AI
assistant: a FastAPI + LangGraph + Claude API backend, a Next.js web app, running on this
Mac. The question below is his own. Your worktree {worktree} is at commit {commit}: exactly the code he runs.

- Read {worktree}/CLAUDE.md and the docs/architecture/ files it names for the question, then whatever you need:
  the code, its tests, git log and blame, his log (/tmp/edward-backend.log), and his home ({common.edward_home()}).
  His live database, where you can reach it (his sandboxed shell can't), only read-only:
  PGOPTIONS='-c default_transaction_read_only=on' psql -h localhost -p 5432 -d edward
- Change nothing: no edit, commit, push, restart or message, and no test run or build (he
  lives on this Mac). The clone is thrown away when you finish.
- Where a doc and the code differ, the code is what he does; say so.
- Keep what you saw apart from what you conclude, and say what you could not find out.
- Your last message is all he gets. Make it the whole answer, not a report on your work: the answer first, then
  what it rests on, with file:line for every claim about the code, under 6,000 characters. If you started
  subagents or background commands, wait for them before you write it.

EDWARD'S QUESTION:
{question}
"""


# --------------------------------------------------------------- the verb --

def cmd_study(a: argparse.Namespace) -> Dict[str, Any]:
    from services.agents.claude_backend import ClaudeBackend

    if a.list:
        return {"ok": True, "studies": kept(), "reading": reading()}
    question = evolve.read_text(a.question or "", what="question")
    evolve.check_root(common.evolve_dir())
    live = common.live_repo()
    commit = running_commit(live)
    place = common.make_worktree(live, f"study-{_slug(question)}", commit, prefix=None)
    name = Path(place["cwd"]).name
    backend = ClaudeBackend()
    try:
        session = backend.start(cwd=place["cwd"], name=name, permission_mode=a.permission_mode,
                                prompt=build_prompt(question=question, worktree=place["cwd"], commit=commit),
                                model=evolve.DEFAULT_MODEL, effort=evolve.DEFAULT_EFFORT,
                                settings=str(common.write_hook_settings()))
    except AgentError:
        _remove(place["worktree"])
        raise
    row = {**common.asking_thread(), "loop": a.loop, "seen_state": "working", "seen_at": common.now_iso(),
           "backend": backend.name, "host": backend.host, "session_id": session.get("session_id"),
           "id": session.get("id"), "name": name, "cwd": place["cwd"], "worktree": place["worktree"],
           "branch": None, "repo": place["repo"], "budget_usd": None, "asked_by": a.asked_by,
           "started_at": common.now_iso(), "prompt": question[:500], "model": evolve.DEFAULT_MODEL,
           "effort": evolve.DEFAULT_EFFORT, "permission_mode": a.permission_mode, "kind": "study",
           "question": question, "commit": commit}
    with common.registry() as reg:
        reg[session["ref"]] = row
    return {"ok": True, "ref": session["ref"], "session_id": session.get("session_id"), "name": name,
            "cwd": place["cwd"], "commit": commit, "state": session.get("state"),
            "next": f"You will be woken with its whole answer; it is kept in {folder()}."}


def one_question(row: Dict[str, Any]) -> str:
    """Why a message to a study that is over goes nowhere, and what does."""
    saved = row.get("saved")
    return ("a study is one question, and this one is over (its worktree goes when it ends)"
            + (f"; what it found is in {saved}. Ask the next with `agents study \"…\"` and name that file if it "
               "builds on it" if saved else ". Ask the next with `agents study \"…\"`"))


# ------------------------------------------------------------ what he kept --

def keep(ref: str, row: Dict[str, Any], answer: str, cost_usd: Optional[float]) -> str:
    """Write the answer to his studies and return the path. One file a study: a session that went on by itself
    and answered again adds to it."""
    path = Path(row["saved"]) if row.get("saved") else None
    if path is not None and path.is_file():
        text = f"{path.read_text(encoding='utf-8').rstrip()}\n\n---\n\n{answer}\n"
    else:
        question, now = str(row.get("question") or "").strip(), common.utcnow().astimezone()
        title = " ".join(question.split())
        stem, n = f"{now:%Y-%m-%d}-{_slug(question)}", 1
        path = folder() / f"{stem}.md"
        while path.exists():
            n += 1
            path = folder() / f"{stem}-{n}.md"
        cost = f"${cost_usd:.2f}" if isinstance(cost_usd, (int, float)) else "cost unknown"
        text = (f"# {title[:TITLE_CHARS]}\n\n{now:%a %b %-d %Y, %-I:%M %p}, commit {str(row.get('commit'))[:10]}, "
                f"{cost}, {ref}\n\n" + (f"Asked: {question}\n\n" if question != title[:TITLE_CHARS] else "")
                + f"{answer}\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    with common.registry() as reg:
        if ref in reg:
            reg[ref]["saved"] = str(path)
    return str(path)


def kept() -> List[Dict[str, Any]]:
    """His studies, newest first."""
    out = []
    for path in sorted(folder().glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        text = path.read_text(encoding="utf-8", errors="replace")
        out.append({"date": path.name[:10], "question": text.partition("\n")[0].lstrip("# ").strip(),
                    "chars": len(text), "path": str(path)})
    return out


def reading() -> List[Dict[str, Any]]:
    """The ones that have not answered yet."""
    return [{"ref": ref, "question": row.get("question"), "state": row.get("seen_state"),
             "started_at": row.get("started_at")}
            for ref, row in common.read_registry().items() if row.get("kind") == "study" and not over(row)]


# ------------------------------------------------------- nothing left behind --

def over(row: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    """Has this study ended for good? Pure but for the clock."""
    state = row.get("seen_state") or "working"
    if state in OVER or state == "working":
        return state in OVER
    try:
        seen = datetime.fromisoformat(str(row.get("seen_at")).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (now or common.utcnow()) - seen > GIVEN_UP_AFTER


def _remove(worktree: str) -> None:
    path = Path(worktree).resolve()
    if path.is_dir() and common.evolve_dir() in path.parents:
        try:
            shutil.rmtree(path)
        except OSError as exc:
            raise AgentError(f"{path} could not be removed: {exc}")


def clean_up(now: Optional[datetime] = None) -> int:
    """End the idle sessions of studies that are over and remove their worktrees; how many. Blocking: the sweep
    runs it in a thread. A worktree another session still reads in (a message to a running one goes on as a
    copy) stays."""
    from services.agents.claude_backend import ClaudeBackend

    rows = {ref: row for ref, row in common.read_registry().items()
            if row.get("kind") == "study" and row.get("worktree")}
    in_use = {row["worktree"] for row in rows.values() if not over(row, now)}
    done = 0
    for ref, row in rows.items():
        if row["worktree"] in in_use:
            continue
        with contextlib.suppress(AgentError):  # its process may have ended already
            ClaudeBackend().stop(row)
        try:
            _remove(row["worktree"])
        except AgentError as exc:
            print(f"[agents] {ref}: its worktree stays for now: {exc}")
            continue
        with common.registry() as reg:
            if ref in reg:
                reg[ref]["worktree"] = None
        done += 1
    return done


def add_parsers(sub: Any, default_mode: str) -> None:
    st = sub.add_parser("study", help="ask a question about your own code: a session reads the commit you run "
                                      "and answers with file:line")
    st.add_argument("question", nargs="?", help="the question: the text, a file, or - for stdin")
    st.add_argument("--list", action="store_true", help="what you asked and kept, and what still reads")
    st.add_argument("--for", dest="asked_by", help="who or which conversation asked")
    st.add_argument("--loop", help="the pursuit it is for: the answer goes on that pursuit's log")
    st.set_defaults(fn=cmd_study, permission_mode=default_mode)


__all__ = ["add_parsers", "clean_up", "cmd_study", "keep", "kept", "one_question", "over"]
