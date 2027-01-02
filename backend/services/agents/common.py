"""Paths, the where-rule, worktrees and the registry for ``agents``.

Edward's shell runs with ``HOME=~/edward-home``, so every "~" in the
system's configuration (``~/edward-evolve``) is read against the host user's
real home here, never ``$HOME``.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import json
import os
import pwd
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from services import repo_paths
from services.owner import owner_name

TERMINAL_STATES = frozenset({"done", "failed", "stopped"})


class AgentError(Exception):
    """A failure the CLI reports as ``{"ok": false, "error": "Tool error: …"}``."""

    def __init__(self, message: str):
        if not message.startswith("Tool error:"):
            message = f"Tool error: {message}"
        super().__init__(message)


# ---------------------------------------------------------------- paths --

def host_home() -> Path:
    """The real user's home (``/Users/me``), whatever ``$HOME`` says."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()


def expand(raw: str) -> Path:
    text = os.fspath(raw).strip()
    if text == "~" or text.startswith("~/"):
        text = str(host_home()) + text[1:]
    return Path(text)


def edward_home() -> Path:
    env = os.getenv("EDWARD_HOME")
    return (expand(env) if env else host_home() / "edward-home").resolve()


def live_repo() -> Path:
    return expand(os.getenv("EDWARD_LIVE_REPO") or repo_paths.running_repo_root()).resolve()


def evolve_dir() -> Path:
    roots = os.getenv("EDWARD_COMPUTER_WORKTREE_ROOTS") or "~/edward-evolve"
    return expand(roots.split(os.pathsep)[0]).resolve()


def human_worktree_roots() -> List[Path]:
    roots = os.getenv("EDWARD_HUMAN_WORKTREE_ROOTS") or "~/edward-worktrees"
    return [expand(r).resolve() for r in roots.split(os.pathsep) if r.strip()]


def worktree_root() -> Path:
    """Where sessions on other repos get their worktrees."""
    return expand(os.getenv("AGENTS_WORKTREE_ROOT") or "~/edward-worktrees/agents").resolve()


def registry_path() -> Path:
    return edward_home() / ".state" / "agents.json"


# ---------------------------------------------------------------- hooks --
# every session Edward starts (or resumes) carries ``--settings`` with
# these. Stop / StopFailure / Notification POST the hook's own JSON (stdin)
# to the backend's loopback route, which wakes him on a finish, a failure or
# a question; the ``*/5`` sweep is the fallback when the POST cannot land.
# ``permissions.allow`` names every tool: with the default ``dontAsk`` mode
# (``cli.DEFAULT_PERMISSION_MODE``) nothing ever prompts — what is not
# allowed is denied and the session carries on.
HOOK_EVENTS = ("Stop", "StopFailure", "Notification")
ALLOWED_TOOLS = ("Bash", "Edit", "Write", "Read", "Glob", "Grep", "LS", "NotebookEdit", "WebFetch", "WebSearch",
                 "Task", "Agent", "TodoWrite", "Skill")


def event_url() -> str:
    return os.getenv("AGENTS_EVENT_URL") or "http://127.0.0.1:8000/api/agents/event"


def hook_settings() -> Dict[str, Any]:
    cmd = (f"curl -s -m 5 -X POST -H 'Content-Type: application/json' --data-binary @- "
           f"'{event_url()}' >/dev/null 2>&1 || true")
    hook = [{"hooks": [{"type": "command", "command": cmd, "timeout": 10}]}]
    return {"permissions": {"allow": list(ALLOWED_TOOLS)},
            "hooks": {name: [dict(h) for h in hook] for name in HOOK_EVENTS}}


def write_hook_settings() -> Path:
    """``~/edward-home/.state/agents-settings.json``, rewritten when it
    differs (the URL is an env knob)."""
    path = edward_home() / ".state" / "agents-settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(hook_settings(), indent=1, sort_keys=True)
    try:
        if path.read_text(encoding="utf-8") == text:
            return path
    except OSError:
        pass
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def asking_thread() -> Dict[str, Any]:
    """The thread whose turn ran this command: his shell carries
    ``EDWARD_CONVERSATION_ID`` and, in a ping turn or a caller's,
    ``EDWARD_PING`` (who asked), so a session's news can go back where it was
    asked."""
    out: Dict[str, Any] = {}
    conv = (os.getenv("EDWARD_CONVERSATION_ID") or "").strip()
    if conv:
        out["conversation_id"] = conv
    raw = os.getenv("EDWARD_PING") or ""
    if raw:
        try:
            ping = json.loads(raw)
        except ValueError:
            ping = None
        if isinstance(ping, dict):
            out["ping"] = ping
    return out


def user_path(raw: str) -> Path:
    """A path Edward typed. His shell expands ``~`` to his own home, so
    ``~/edward-worktrees/x`` arrives as ``~/edward-home/edward-worktrees/x``;
    when that does not exist and the host-home reading does, use that."""
    p = expand(raw)
    if not p.is_absolute():
        p = Path.cwd() / p
    if not p.exists():
        mine = edward_home()
        with contextlib.suppress(ValueError):
            alt = host_home() / p.resolve().relative_to(mine)
            if alt.exists():
                p = alt
    return p.resolve()


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


# A commission's branch: the only kind ``agents pr`` pushes.
EVOLVE_BRANCH = re.compile(r"^evolve/[a-z0-9][a-z0-9-]*$")


def evolve_test_db(name: str) -> str:
    """A commission's own test database: always ``*_test``, on the :5433 cluster."""
    return "evolve_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] + "_test"


def evolve_test_db_url(name: str) -> str:
    return f"postgresql+asyncpg://edward:edward@localhost:5433/{evolve_test_db(name)}"


def evolve_worktree_name(cwd: Optional[str]) -> Optional[str]:
    """The worktree's name when ``cwd`` is inside ``~/edward-evolve``, else None."""
    if not cwd:
        return None
    try:
        rel = Path(cwd).resolve().relative_to(evolve_dir())
    except ValueError:
        return None
    return rel.parts[0] if rel.parts else None


# ------------------------------------------------------------------ git --

def git(*args: str, cwd: Path, check: bool = True, timeout: float = 60) -> str:
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise AgentError(f"git {' '.join(args[:2])} failed in {cwd}: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout.strip()


def _git_dirs(path: Path) -> Optional[tuple]:
    """(toplevel, git-dir, common-dir) for a path inside a git checkout, else None."""
    r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir",
                        "--git-common-dir"], cwd=str(path), capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        return None
    lines = r.stdout.strip().splitlines()
    if len(lines) != 3:
        return None
    return tuple(Path(x).resolve() for x in lines)


# ------------------------------------------------------- the where-rule --

def check_where(path: Path, *, in_place: bool) -> None:
    """Where a session may run. This is plumbing, not a permission: never in
    Edward's live code, and never in place in a checkout someone works in —
    those get a worktree (``--repo``)."""
    path = path.resolve()
    live = live_repo()
    if _inside(path, live):
        raise AgentError(
            f"a session never runs in Edward's live code ({live}): an edit there is live at the next restart. "
            f"Use --repo {live} and it gets its own copy under {evolve_dir()}.")
    if not in_place:
        return
    ours = worktree_root()
    if not _inside(path, ours) and not _inside(path, evolve_dir()):
        for root in human_worktree_roots():
            if _inside(path, root):
                raise AgentError(
                    f"a session never runs in place in {owner_name()}'s worktrees ({root}); "
                    "use --repo <repo> and it gets its own worktree.")
    dirs = _git_dirs(path) if path.is_dir() else None
    if dirs and dirs[1] == dirs[2] and not _inside(path, ours) and not _inside(path, evolve_dir()):
        raise AgentError(
            f"a session never runs in place in a repo's own checkout ({dirs[0]}): someone works there. "
            f"Use --repo {dirs[0]} and it gets its own worktree.")


def slug(text: str, *, limit: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:limit].rstrip("-")) or "session"


def is_edwards_code(repo_top: Path) -> bool:
    mine, live = _git_dirs(repo_top), live_repo()
    theirs = _git_dirs(live) if live.is_dir() else None
    return bool(mine and theirs and mine[2] == theirs[2])


def make_worktree(repo: Path, name: str, base: Optional[str] = None, *,
                  prefix: Optional[str] = "agents") -> Dict[str, Any]:
    """A fresh working copy for a session: ``~/edward-evolve/<name>`` for
    Edward's own code (a clone, so nothing is written in the live repo's
    ``.git``, which his shell can't write under ``EDWARD_GUARDRAILS=on``),
    a git worktree at ``~/edward-worktrees/agents/<name>`` for anything
    else, on branch ``<prefix>/<name>`` (``agents``; ``evolve`` for a
    commission; None: detached, for a study that changes nothing) off
    ``base`` (default: HEAD)."""
    if not repo.is_dir():
        raise AgentError(f"--repo {repo} does not exist")
    if base is not None and (not base.strip() or base.lstrip().startswith("-")):
        raise AgentError(f"--base {base!r} is not a commit or branch name")
    dirs = _git_dirs(repo)
    if not dirs:
        raise AgentError(f"--repo {repo} is not a git repository (use --cwd for a plain directory)")
    top = dirs[0]
    own = is_edwards_code(top)
    root = evolve_dir() if own else worktree_root()
    root.mkdir(parents=True, exist_ok=True)
    base_name = slug(name)
    path, branch, n = root / base_name, prefix and f"{prefix}/{base_name}", 1
    while path.exists() or (branch and git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=top,
                                           check=False)):
        n += 1
        path, branch = root / f"{base_name}-{n}", prefix and f"{prefix}/{base_name}-{n}"
    check_where(path, in_place=False)
    if own:
        _clone(top, path, branch, base or "HEAD")
        return {"cwd": str(path.resolve()), "worktree": str(path.resolve()), "branch": branch, "repo": str(top)}
    git("worktree", "add", "-q", *(("-b", branch) if branch else ("--detach",)), str(path), base or "HEAD", cwd=top)
    return {"cwd": str(path.resolve()), "worktree": str(path.resolve()), "branch": branch, "repo": str(top)}


def _clone(top: Path, path: Path, branch: Optional[str], base: str) -> None:
    """``path``: a clone of the checkout ``top`` at ``base``, with no remote: what a session writes there may say
    things about the owner, so nothing in it knows where to push (``evolve.may_push`` decides that)."""
    sha = git("rev-parse", "--verify", f"{base}^{{commit}}", cwd=top)
    git("clone", "-q", "--no-hardlinks", "--no-checkout", str(top), str(path), cwd=top, timeout=600)
    git("remote", "remove", "origin", cwd=path)
    for key, other in (("user.name", "Edward"), ("user.email", "edward@localhost")):  # a Mac may have neither
        git("config", key, git("config", "--get", key, cwd=top, check=False) or other, cwd=path)
    git("checkout", "-q", *(("-b", branch) if branch else ("--detach",)), sha, cwd=path)


# ------------------------------------------------------------- registry --

@contextlib.contextmanager
def registry(path: Optional[Path] = None) -> Iterator[Dict[str, Any]]:
    """The registry of sessions Edward started, locked and written back;
    ``path``: another one kept the same way (his jobs')."""
    import fcntl

    path = path or registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        before = json.dumps(data, sort_keys=True)
        yield data
        if json.dumps(data, sort_keys=True) != before:
            tmp = path.with_name(f".{path.name}.tmp")
            tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)


def read_registry(path: Optional[Path] = None) -> Dict[str, Any]:
    with registry(path) as reg:
        return json.loads(json.dumps(reg))


def utcnow() -> _dt.datetime:
    """Now, in UTC. ``AGENTS_CLOCK_OFFSET_S`` moves it (an eval's clock: the
    judgement check's orchestration cases); unset in production."""
    now = _dt.datetime.now(_dt.timezone.utc)
    raw = os.getenv("AGENTS_CLOCK_OFFSET_S")
    if raw:
        try:
            now += _dt.timedelta(seconds=float(raw))
        except ValueError:
            pass
    return now


def now_iso() -> str:
    return utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def ms_to_iso(value: Any) -> Optional[str]:
    if isinstance(value, (int, float)) and value > 0:
        secs = value / 1000 if value > 1e11 else value
        return _dt.datetime.fromtimestamp(secs, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, str) and value:
        return value
    return None
