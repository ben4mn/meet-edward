"""Edward improves himself: he commissions a Claude Code session on his own code, and puts what it built live.

Nothing in the backend writes code or picks what to build. Edward does what
a person does with a coding agent:

    agents evolve <wish> --brief <file|-|text> [--budget <usd>]
        a fresh clone of his own code under ``~/edward-evolve/`` on branch
        ``evolve/<name>``, a Claude Code session there on his brief wrapped in
        the rules below (tests first, red/red/green, the test cluster, never
        the live repo, a report file), the wish marked ``building``;
    agents review <id> [--pass <what he checked>]
        the branch's facts: commits, files, tests touched, protected paths
        touched, uncommitted leftovers, the session's report. With ``--pass``
        his review is kept and, unless ``EDWARD_SELF_DEPLOY=off``, the gate
        and the rollout start (``ship.py``);
    agents pr <id> [--title T] [--draft]
        optional: a pull request, only in a private repository of the
        owner's own (``may_push``).

The watch wakes him when the session ends. What code keeps is plumbing,
never a judgement: where the clone may be (never in or above the live repo
or the owner's worktrees), that a commission carries his own brief, and that
nothing he builds leaves this Mac for a repository other people can read.

It needs Claude Code installed and signed in on this Mac (``ready.py``).
"""

from __future__ import annotations

import argparse
import contextlib
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from services.agents import common, plan, ready
from services.agents.common import TERMINAL_STATES, AgentError
from services.owner import owner_name

DEFAULT_MODEL = "opus"
# His own code gets the strong model thinking hard: without the flag Claude
# Code uses the model's default effort.
DEFAULT_EFFORT = "high"
REPORT_CHARS = 12_000
BRIEF_CHARS = 20_000
LIVE_SEEN = ("working", "blocked", "silent")

# Told to the session, and a second model reads a change to one before it goes live (``ship.py``): the money, the rails, sign-in, the
# tests' own safety, what installs and restarts him, and the builder itself.
PROTECTED = (
    "backend/tests/conftest.py", "backend/services/llm_spend.py", "backend/services/llm_pricing.py",
    "backend/services/money_rails.py", "backend/services/guardrails.py", "backend/services/secret_scan.py",
    "backend/services/computer/rails.py", "backend/services/computer/profile.py",
    "backend/services/toolset/policy.py", "backend/services/owner.py", "backend/services/auth_service.py",
    "backend/services/setup_code.py", "backend/services/client_ip.py", "backend/routers/auth.py",
    "backend/services/agents/*", "backend/services/sandbox_env.py",
    "scripts/with-test-db-lock.sh", "scripts/test-pg-cluster.sh", "scripts/health_check.sh",
    "scripts/install-launchagents.sh", "setup.sh", "restart.sh", "frontend/deploy-build.sh",
    "frontend/rollback-build.sh", "frontend/ensure-build.sh",
    "frontend/pwa-caching.js", "frontend/next.config.js", ".env*", "backend/.env*",
    "scripts/self_gate.py", "scripts/self_rollout.py", "scripts/lib/*", "scripts/judgement_eval.py",
    "backend/start.sh", "backend/scripts/backup_memories.sh", "backend/scripts/judgement_eval.py",
    "backend/services/shell_bridge.py", "backend/services/spool_service.py", "backend/middleware/auth.py",
)
_TEST_FILE = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]+\.py$|\.test\.tsx?$")


# ---------------------------------------------------------------- inputs --

def read_text(value: str, *, what: str) -> str:
    """``-`` reads stdin, an existing file is read, anything else is the text."""
    if os.getenv("AGENTS_TEXT_ONLY"):  # his shell read it already (``shell_bridge``): nothing is opened for him here
        text = value
    elif value == "-":
        text = sys.stdin.read()
    else:
        path = None
        with contextlib.suppress(OSError):  # longer than a file's name can be: it is the text
            path = common.user_path(value) if value and "\n" not in value else None
        text = path.read_text(encoding="utf-8", errors="replace") if path and path.is_file() else value
    text = (text or "").strip()
    if not text:
        raise AgentError(f"the {what} is empty: write it (a file, `-` for stdin, or the text itself)")
    return text


def wishes_snapshot() -> List[Dict[str, Any]]:
    """His active wishes, as the ``*/5`` sweep last wrote them
    (``spool_service.write_snapshot``)."""
    path = common.edward_home() / ".state" / "wishes.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def find_wish(ident: str) -> Optional[Dict[str, Any]]:
    ident = (ident or "").strip().strip("[]")
    rows = wishes_snapshot()
    exact = [r for r in rows if r["id"] == ident]
    if exact:
        return exact[0]
    pref = [r for r in rows if ident and str(r["id"]).startswith(ident)]
    return pref[0] if len(pref) == 1 else None


def spool_wish(wish_id: str, why: str, status: Optional[str] = None) -> None:
    """A line on the wish through his outbox (``spool_service`` drains it
    within five minutes, as ``edward wish --id`` does)."""
    out = common.edward_home() / "outbox"
    out.mkdir(parents=True, exist_ok=True)
    item = {"cmd": "wish", "id": wish_id, "text": "", "why": " ".join(why.split())[:1900], "v": 1,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if status:
        item["status"] = status
    name = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
    tmp = out / f".{name}.tmp"
    tmp.write_text(json.dumps(item), encoding="utf-8")
    os.replace(tmp, out / f"{name}.json")


# ------------------------------------------------------------------ where --

def check_root(root: Path) -> None:
    """The evolve root is never in or above the live repo or the owner's
    worktrees."""
    root = root.resolve()
    places = [("Edward's live code", common.live_repo())]
    places += [(f"{owner_name()}'s worktrees", r) for r in common.human_worktree_roots()]
    for label, place in places:
        if common._inside(root, place) or common._inside(place, root):
            raise AgentError(f"an evolve clone never goes in or above {label} ({place}); "
                             f"EDWARD_COMPUTER_WORKTREE_ROOTS points at {root}. Use ~/edward-evolve.")


def tool_env() -> Dict[str, str]:
    """``git push`` and ``gh`` as the host user (his shell's HOME is
    ~/edward-home: no ssh key, no gh login there), never a database URL."""
    from services.agents.claude_backend import ClaudeBackend

    return {**ClaudeBackend().env(), **{k: os.environ[k] for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR")
                                        if os.environ.get(k)}}


def gh_binary() -> str:
    env = os.getenv("AGENTS_GH_BIN")
    if env:
        return env
    for cand in (shutil.which("gh"), "/opt/homebrew/bin/gh", "/usr/local/bin/gh"):
        if cand and Path(cand).exists():
            return cand
    raise AgentError("gh (GitHub CLI) is not installed on this Mac: `brew install gh`, then `gh auth login`")


def _test_db(name: str) -> str:
    return common.evolve_test_db(name)


def push_url(live: Path) -> str:
    """Where ``git push origin`` would go from the checkout, when that is one place."""
    urls = common.git("remote", "get-url", "--push", "--all", "origin", cwd=live, check=False).splitlines()
    return urls[0] if len(urls) == 1 else ""


def origin_repo(url: str) -> Optional[str]:
    """``owner/name`` (``host/owner/name`` off github.com) of a git remote's
    URL, for ``gh --repo``: a fork's pull request goes to the fork, not to
    the project it came from. None when it is not a hosted remote. Pure."""
    m = (re.match(r"^(?:https?|ssh|git)://(?:[^@/]+@)?([^/:]+)(?::\d+)?/([^/]+/[^/]+?)(?:\.git)?/?$", url.strip())
         or re.match(r"^(?:[^@/\s]+@)?([^/:\s]+):([^/]+/[^/]+?)(?:\.git)?/?$", url.strip()))
    if not m:
        return None
    host, name = m.groups()
    return name if host in ("github.com", "www.github.com", "ssh.github.com") else f"{host}/{name}"


def protected_in(clone: Path, base: str, head: str) -> List[str]:
    """What a change touches that is protected, a test it takes away among them."""
    files = _git_lines("diff", "--name-only", f"{base}...{head}", cwd=clone)
    gone = _git_lines("diff", "--name-only", "--diff-filter=D", f"{base}...{head}", cwd=clone)
    return [f for f in files if matches_protected(f) or (f in gone and _TEST_FILE.search(f))]


UPSTREAM = "ben4mn/meet-edward"  # the public project he came from


def may_push(live: Path) -> Tuple[Optional[str], str]:
    """``(owner/name, "")`` when the checkout's ``origin`` is a PRIVATE repository of the owner's own, else ``(None,
    why)``. Fails closed: a brief, a test or a report of his may carry the owner's life, and a push to a repository
    others can read cannot be taken back."""
    repo = origin_repo(push_url(live))
    if not repo or repo.count("/") != 1:
        return None, "this checkout's origin is not one GitHub repository"
    if repo.lower() == UPSTREAM:
        return None, f"origin is the public project ({repo}), and my work never goes there"
    try:
        gh = gh_binary()
        asked = [subprocess.run([gh, *args], cwd=str(live), env=tool_env(), capture_output=True, text=True, timeout=60,
                                stdin=subprocess.DEVNULL)
                 for args in (("repo", "view", repo, "--json", "nameWithOwner,visibility,viewerPermission"),
                              ("api", "user", "--jq", ".login"))]
        if any(r.returncode for r in asked):
            return None, f"gh could not say who can read {repo}: {(asked[0].stderr or asked[1].stderr).strip()[-200:]}"
        said, me = json.loads(asked[0].stdout), asked[1].stdout.strip().lower()
    except (AgentError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return None, f"gh could not say who can read {repo}: {exc}"
    if not isinstance(said, dict) or str(said.get("nameWithOwner") or "").lower() != repo.lower():
        return None, f"GitHub knows {repo} by another name"
    if said.get("visibility") != "PRIVATE":
        return None, f"{repo} is {str(said.get('visibility') or 'of unknown visibility').lower()}, not private"
    if not me or (repo.split("/")[0].lower() != me and said.get("viewerPermission") != "ADMIN"):
        return None, f"{repo} is not {owner_name()}'s own"
    return repo, ""


def matches_protected(path: str) -> bool:
    return any(fnmatch.fnmatch(path, pat) for pat in PROTECTED)


# ------------------------------------------------------------------ brief --

def build_prompt(*, brief: str, wish: Dict[str, Any], worktree: str, branch: str, report: str,
                 live: str, test_db: str) -> str:
    """The rules a commissioned session works by, then the wish and his brief."""
    who = owner_name()
    evidence = ", ".join(wish.get("evidence") or []) or "(none recorded)"
    protected = ", ".join(PROTECTED)
    wt = worktree
    rules = f"""You are a Claude Code session that Edward commissioned to build one change to his own code. Edward is
{who}'s personal AI assistant; he runs on this Mac from {live}. You work in your own clone of it,
{wt}, on branch {branch}. Read {wt}/CLAUDE.md first, then the docs/architecture/ file(s) for what you change.

Rules:
- Work only in {wt}. Never edit, build in, restart or deploy from {live}. Commit on {branch} only; never
  push it anywhere, merge it or open a PR: Edward reviews your work and puts it live himself.
- Tests first, red/red/green: write the failing tests, run them and see them fail twice for the same
  reason, then implement until they pass. Keep the test names and the failure line from both red runs.
- Backend tests: only the files you need, from {wt}/backend, on your own test database on :5433, never with a
  DATABASE_URL on :5432:
  TEST_DATABASE_URL=postgresql+asyncpg://edward:edward@localhost:5433/{test_db} {live}/scripts/with-test-db-lock.sh {live}/backend/.venv/bin/python -m pytest tests/<file> -q
- Frontend: cd {wt}/frontend && npm test && npx tsc --noEmit -p . && npm run lint (npm ci first; never
  npm run build in {live}).
- Edward's principles: tools, not rules (when he gets something wrong, give him a general way to see or do it,
  and facts in tool results; never a growing list of special cases); one Edward (a chat, a text and a wake are
  all him, and they share what they did).
- Nothing personal goes into the code: no names, numbers, addresses or hosts of {who}'s life. The repo may be public.
- Leave these alone unless the brief is about them (they keep the money, the rails, sign-in and the tests'
  safety honest; a second model reads any you touch before it goes live): {protected}.
- Update the docs/architecture/*.md file for the subsystem you change (CLAUDE.md only if a rule or an
  index line changes); keep backend/tests/test_doc_lint.py green.
- The database: the version that runs now must still work on what yours leaves behind, because he
  goes back to it by himself when a new version breaks. Add tables and optional columns (or with a default) freely;
  drop, rename or retype only in a later change, once nothing that runs uses the old one.
- When done, write your report to {report}: what changed (files), the red/red/green evidence (test names,
  the failure line both times, then the green run), the focused test results, anything you could not do.
  Then stop. If you are stuck on something only {who} can give (a login, a secret), say so and stop.
"""
    wish_text = (f"THE WISH [{wish.get('id')}]: {wish.get('title') or '(title not in the snapshot)'}\n"
                 f"Why: {wish.get('why') or '-'}\nEvidence ids: {evidence}\n")
    return f"{rules}\n{wish_text}\nEDWARD'S BRIEF:\n{brief}\n"


# --------------------------------------------------------------- registry --

def _find_row(ident: str) -> Tuple[str, Dict[str, Any]]:
    reg = common.read_registry()
    host, _, rest = ident.partition(":") if ":" in ident else ("", "", ident)
    for ref, row in reg.items():
        if ident == ref or rest in (row.get("id"), row.get("session_id"), row.get("name")):
            return ref, row
    raise AgentError(f"no session of yours {ident!r} — `agents list --mine` shows them")


def in_flight(reg: Dict[str, Any], *, skip: Optional[str] = None) -> List[str]:
    out = []
    for ref, row in reg.items():
        if ref == skip or row.get("kind") != "evolve" or row.get("seen_state") not in LIVE_SEEN:
            continue
        out.append(f"{ref} \u201c{row.get('name')}\u201d ({row.get('seen_state')}, branch {row.get('branch')}"
                   + (f", wish {row.get('wish_title')}" if row.get("wish_title") else "") + ")")
    return out


# --------------------------------------------------------------- commands --

def cmd_evolve(a: argparse.Namespace) -> Dict[str, Any]:
    from services.agents import cli
    from services.agents.claude_backend import ClaudeBackend

    cli._budget_of(a)
    brief = read_text(a.brief, what="brief")[:BRIEF_CHARS]
    root = common.evolve_dir()
    check_root(root)
    live = common.live_repo()
    problem = ready.claude_problem()
    if problem:
        raise AgentError(problem)
    if a.base is not None and (not a.base.strip() or a.base.lstrip().startswith("-")):
        raise AgentError(f"--base {a.base!r} is not a commit or branch name")
    known = find_wish(a.wish)
    wish = dict(known) if known else {"id": a.wish.strip().strip("[]")}
    name = a.name or common.slug(" ".join(str(wish.get("title") or brief).split()[:6]))
    branch = common.git("symbolic-ref", "--quiet", "--short", "HEAD", cwd=live, check=False)
    place = common.make_worktree(live, name, a.base, prefix="evolve")  # what runs now is what it builds on
    wt = Path(place["cwd"])
    if not common._inside(wt, root):
        raise AgentError(f"the clone {wt} is not under {root}: {live} is not Edward's code here")
    common.check_where(wt, in_place=False)
    base_sha = common.git("rev-parse", "HEAD", cwd=wt)
    folder = common.edward_home() / "evolve" / wt.name
    folder.mkdir(parents=True, exist_ok=True)
    brief_path, report_path = folder / "brief.md", folder / "report.md"
    for old in (brief_path, report_path):  # a name used before: keep the old files, never read them as new
        if old.exists():
            old.rename(old.with_name(f"{old.stem}.{int(old.stat().st_mtime)}{old.suffix}"))
    brief_path.write_text(brief + "\n", encoding="utf-8")
    prompt = build_prompt(brief=brief, wish=wish, worktree=str(wt), branch=place["branch"],
                          report=str(report_path), live=str(live), test_db=_test_db(wt.name))
    backend = ClaudeBackend()
    reg_before = common.read_registry()
    others = in_flight(reg_before)
    session = backend.start(cwd=str(wt), name=wt.name, prompt=prompt, permission_mode=a.permission_mode,
                            model=a.model or DEFAULT_MODEL, effort=a.effort or DEFAULT_EFFORT,
                            settings=str(common.write_hook_settings()))
    row = {**common.asking_thread(), "loop": None, "seen_state": "working", "seen_at": common.now_iso(),
           "backend": backend.name, "host": backend.host, "session_id": session.get("session_id"),
           "id": session.get("id"), "name": wt.name, "cwd": str(wt), "worktree": str(wt),
           "branch": place["branch"], "repo": place["repo"], "budget_usd": cli._budget_of(a),
           "asked_by": a.asked_by or f"your wish {wish['id']}", "started_at": common.now_iso(),
           "prompt": brief[:500], "model": a.model or DEFAULT_MODEL, "effort": a.effort or DEFAULT_EFFORT,
           "permission_mode": a.permission_mode, "kind": "evolve", "wish_id": wish["id"],
           "wish_title": wish.get("title"), "brief": str(brief_path), "report": str(report_path),
           "base_sha": base_sha, "base_branch": branch or "main"}
    with common.registry() as reg:
        reg[session["ref"]] = row
    cli._spawn_watch(session["ref"], wt.name)
    spool_wish(wish["id"], f"Commissioned a Claude Code session {session['ref']} on branch {place['branch']} "
                           f"({'$%.2f budget' % a.budget if a.budget else 'no budget'}; brief {brief_path}).", status="building")
    out: Dict[str, Any] = {
        "ok": True, "ref": session["ref"], "session_id": session.get("session_id"), "name": wt.name,
        "cwd": str(wt), "branch": place["branch"], "base": f"{branch or 'HEAD'} @ {base_sha[:10]}",
        "budget_usd": cli._budget_of(a), "brief": str(brief_path), "report": str(report_path),
        "wish": {k: wish.get(k) for k in ("id", "title", "evidence") if wish.get(k) is not None},
        "state": session.get("state"),
        "next": "You will be woken when it finishes, fails or asks; then `agents review "
                f"{session['ref']}` and, when you are satisfied, `agents review {session['ref']} --pass \"…\"`.",
    }
    left = plan.fact()
    if left:
        out["claude_plan"] = left
    if others:
        out["in_flight"] = others
    if not known:
        out["note"] = (f"no wish {a.wish!r} in your wishlist snapshot (~/edward-home/.state/wishes.json, "
                       "rewritten every 5 min); the session started anyway, and the wish line was spooled "
                       "under that id")
    return out


def _git_lines(*args: str, cwd: Path) -> List[str]:
    return [ln for ln in common.git(*args, cwd=cwd, check=False).splitlines() if ln.strip()]


def facts(ref: str, row: Dict[str, Any]) -> Dict[str, Any]:
    wt = Path(row.get("worktree") or row.get("cwd") or "")
    if not wt.is_dir():
        raise AgentError(f"{ref}'s worktree {wt} is gone")
    branch, base = row.get("branch"), row.get("base_sha")
    if not branch:
        raise AgentError(f"{ref} has no branch: it ran in place, not in a worktree")
    if not base:
        base = common.git("merge-base", common.git("rev-parse", "HEAD", cwd=common.live_repo()), branch, cwd=wt, check=False)
    rng = f"{base}..{branch}"
    commits = []
    for ln in _git_lines("log", "--format=%h%x1f%s", rng, cwd=wt):
        sha, _, subject = ln.partition("\x1f")
        commits.append({"sha": sha, "subject": subject})
    files = _git_lines("diff", "--name-only", f"{base}...{branch}", cwd=wt)
    uncommitted = [ln.split(None, 1)[1] for ln in _git_lines("status", "--porcelain", cwd=wt)]
    notes: List[str] = []
    report_path = Path(row["report"]) if row.get("report") else None
    report = None
    if report_path and report_path.is_file():
        report = report_path.read_text(encoding="utf-8", errors="replace").strip()[:REPORT_CHARS] or None
    if report is None:
        notes.append(f"the session wrote no report ({report_path}); its log (`agents logs {ref}`) is what it said")
    moved = common.git("rev-list", "--count", f"{base}..HEAD", cwd=common.live_repo(), check=False)
    if moved and moved != "0":
        notes.append(f"the code you run has moved {moved} commit(s) past this branch's base; shipping brings them together")
    if uncommitted:
        notes.append(f"{len(uncommitted)} uncommitted path(s) in the worktree: only commits go live")
    wish = find_wish(row.get("wish_id") or "") or {"id": row.get("wish_id"), "title": row.get("wish_title")}
    return {"worktree": str(wt), "branch": branch, "base_branch": row.get("base_branch") or "main",
            "base_sha": base, "commits": commits, "files": files,
            "diffstat": common.git("diff", "--shortstat", f"{base}...{branch}", cwd=wt, check=False),
            "tests_touched": [f for f in files if _TEST_FILE.search(f)],
            "protected_touched": protected_in(wt, base, branch), "uncommitted": uncommitted,
            "report": report, "report_path": str(report_path) if report_path else None,
            "brief_path": row.get("brief"), "wish": wish, "pr_url": row.get("pr_url"), "notes": notes}


def cmd_review(a: argparse.Namespace) -> Dict[str, Any]:
    ref, row = _find_row(a.id)
    if a.passed:
        from services.agents import ship

        return ship.reviewed(ref, row, read_text(a.passed, what="review"))
    out: Dict[str, Any] = {"ok": True, "ref": ref, **facts(ref, row)}
    try:
        from services.agents import cli

        _, s, _ = cli.find(ref)
        out["state"], out["cost_usd"] = s.get("state"), s.get("cost_usd")
    except AgentError as exc:
        out["notes"].append(f"state unknown: {exc}")
    others = in_flight(common.read_registry(), skip=ref)
    if others:
        out["in_flight"] = others
    out["next"] = (f"Read the diff yourself (`git -C {out['worktree']} diff {out['base_sha'][:10]}...{out['branch']}`)"
                   f" and run its tests if you doubt the report; then `agents review {ref} --pass \"<what you checked>\"` "
                   f"puts it live, or `agents send {ref} \"…\"` to have it fix something, or leave it and tell "
                   "the wish why (`edward wish --id <wish> --status open --why \"…\"`).")
    return out


def pr_body(*, ref: str, f: Dict[str, Any], review: str, brief: str) -> str:
    wish = f.get("wish") or {}
    evidence = ", ".join(wish.get("evidence") or []) or "(none recorded)"
    lines = ["Edward commissioned this change to himself: a Claude Code session in its own clone, on his brief.", "",
             f"**Wish** [{wish.get('id')}]: {wish.get('title') or '-'}", f"Why: {wish.get('why') or '-'}",
             f"Evidence: {evidence}", "", "## Edward's review", review, "",
             "## The session's report (red/red/green)",
             f["report"] or f"The session wrote no report ({f.get('report_path')}); see its commits and tests.", "",
             "## Edward's brief", brief, "", "## Facts",
             f"- Session {ref}, branch `{f['branch']}` off `{f['base_branch']}` @ {str(f['base_sha'])[:10]}",
             f"- {f['diffstat'] or 'no diff'}",
             f"- Tests touched: {', '.join(f['tests_touched']) or 'none'}",
             f"- Protected paths touched: {', '.join(f['protected_touched']) or 'none'}"]
    return "\n".join(lines) + "\n"


def cmd_pr(a: argparse.Namespace) -> Dict[str, Any]:
    ref, row = _find_row(a.id)
    review = read_text(a.review, what="review") if a.review else str(row.get("review_note") or "")
    if not review:
        raise AgentError(f"say what you checked: `agents pr {ref} --review \"…\"`")
    branch = str(row.get("branch") or "")
    if row.get("kind") != "evolve":
        raise AgentError(f"{ref} is not a commission (`agents evolve`): `agents pr` pushes only those")
    if not common.EVOLVE_BRANCH.fullmatch(branch):
        raise AgentError(f"{ref}'s branch {branch!r} is not an evolve/<name> branch: `agents pr` pushes only that")
    f = facts(ref, row)
    current = common.git("branch", "--show-current", cwd=Path(f["worktree"]), check=False)
    if current != branch or f["base_branch"] == branch:
        raise AgentError(f"{ref}'s worktree is on {current!r}, not its own branch {branch!r}")
    if not f["commits"]:
        raise AgentError(f"no commits on {f['branch']} past its base: nothing to open a PR for "
                         f"(uncommitted: {len(f['uncommitted'])})")
    wt, env = Path(f["worktree"]), tool_env()
    repo, why = may_push(common.live_repo())
    if not repo:
        raise AgentError(f"no pull request: {why}. The change stays on this Mac, in {wt}; it goes live without one "
                         f"(`agents review {ref} --pass \"…\"`).")
    # Its own branch to the same name, never forced, to the one address that was checked.
    push = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "push", push_url(common.live_repo()),
                           f"refs/heads/{branch}:refs/heads/{branch}"], cwd=str(wt), env=env, capture_output=True, text=True,
                          timeout=180, stdin=subprocess.DEVNULL)
    if push.returncode != 0:
        raise AgentError(f"git push to {repo} failed: {(push.stderr or push.stdout).strip()[-500:]}")
    brief = ""
    if row.get("brief") and Path(row["brief"]).is_file():
        brief = Path(row["brief"]).read_text(encoding="utf-8", errors="replace").strip()
    body = pr_body(ref=ref, f=f, review=review, brief=brief or row.get("prompt") or "")
    title = a.title or (f"Edward: {f['wish'].get('title')}" if (f.get("wish") or {}).get("title")
                        else f["commits"][0]["subject"])
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as tmp:
        tmp.write(body)
        body_file = tmp.name
    try:
        argv = [gh_binary(), "pr", "create", "--repo", repo, "--base", f["base_branch"], "--head", f["branch"], "--title",
                title[:240], "--body-file", body_file]
        if a.draft:
            argv.append("--draft")
        r = subprocess.run(argv, cwd=str(wt), env=env, capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL)
    finally:
        os.unlink(body_file)
    if r.returncode != 0:
        raise AgentError(f"gh pr create failed (the branch is pushed): {(r.stderr or r.stdout).strip()[-500:]}")
    url = next((w for w in reversed(r.stdout.split()) if w.startswith("https://")), r.stdout.strip()[-200:])
    with common.registry() as reg:
        if ref in reg:
            before = reg[ref].get("pr_url")
            earlier = list(reg[ref].get("earlier_prs") or [])
            if before and before != url and before not in earlier:
                earlier.append(before)
            reg[ref].update(pr_url=url, pr_at=common.now_iso(), pr_review=review[:500], earlier_prs=earlier)
    if row.get("wish_id"):
        spool_wish(row["wish_id"], f"PR opened: {url} (branch {f['branch']}, {len(f['commits'])} commit(s)).",
                   status="building")
    out = {"ok": True, "ref": ref, "url": url, "branch": f["branch"], "title": title[:240],
           "commits": len(f["commits"]), "protected_touched": f["protected_touched"]}
    if f["notes"]:
        out["notes"] = f["notes"]
    out["next"] = f"It is not live: `agents review {ref} --pass \"…\"` puts it live here."
    return out


def add_parsers(sub: Any, default_mode: str, modes: Tuple[str, ...]) -> None:
    ev = sub.add_parser("evolve", help="commission a Claude Code session on your own code, for a wish")
    ev.add_argument("wish", help="the wish's id (or the start of it)")
    ev.add_argument("--brief", required=True, help="your brief: a file, - for stdin, or the text")
    ev.add_argument("--budget", type=float, default=None,
                    help="optional dollars; the session is stopped past it (none: no stop, cost still shown)")
    ev.add_argument("--name")
    ev.add_argument("--model", help=f"default {DEFAULT_MODEL}")
    ev.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"), help=f"default {DEFAULT_EFFORT}")
    ev.add_argument("--permission-mode", choices=modes, default=default_mode)
    ev.add_argument("--base", help="the clone's starting point (default: the code you run now)")
    ev.add_argument("--for", dest="asked_by", help="who or which conversation asked")
    ev.set_defaults(fn=cmd_evolve)

    rv = sub.add_parser("review", help="a session's branch: commits, files, tests, protected paths, its report")
    rv.add_argument("id")
    rv.add_argument("--pass", dest="passed", metavar="WHAT_YOU_CHECKED",
                    help="your review (a file, - for stdin, or the text): it is right, test it and put it live")
    rv.set_defaults(fn=cmd_review)

    pr = sub.add_parser("pr", help="a pull request for it, only in a private repository of the owner's own")
    pr.add_argument("id")
    pr.add_argument("--review", help="what you checked (default: your review of it): a file, - for stdin, or the text")
    pr.add_argument("--title")
    pr.add_argument("--draft", action="store_true")
    pr.set_defaults(fn=cmd_pr)


__all__ = ["may_push", "cmd_evolve", "cmd_review", "cmd_pr", "add_parsers", "PROTECTED", "TERMINAL_STATES"]
