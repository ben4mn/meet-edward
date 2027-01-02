"""What his sandboxed shell may ask the backend to do for it.

With ``EDWARD_GUARDRAILS=on`` (the default) his shell can reach neither the backend's port nor his own code, so the
commands he changes himself with (``agents …``, ``edward settings|set|health|rules|app``) cannot do their work there.
They ask here instead, through files: ``~/bin/agents`` and ``~/bin/edward`` drop one JSON file in
``~/edward-home/outbox/asks/``, the backend looks twice a second, and the answer lands in
``~/edward-home/.state/answers/``.

Only these named requests, never a command line: an ``agents`` verb runs as ``services.agents.cli`` outside the sandbox
(a coding session must be, to build and test) with an environment that carries no key; the rest is one of the routes in
``ROUTES``, asked of this backend. An ask must carry the key his own turns' shells have and a friend's never does. The
switches that hold him (``OWNERS``) are the owner's alone to turn, from the app.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

KEY_ENV = "EDWARD_ASK_KEY"
POLL_S = 0.5
AGENTS_S = 170.0  # his shell gives up on a command at 180 s
WAIT_S = 140.0
MAX_BYTES = 256 * 1024
MAX_AT_ONCE = 4
VERBS = frozenset({"start", "run", "list", "ls", "status", "logs", "send", "wait", "stop", "kill", "budget", "study", "evolve",
                   "review", "ship", "undo", "pr", "plan"})
NOT_HERE = ("--permission-mode", "--interval")
ROUTES = frozenset({("GET", "settings/own"), ("POST", "settings/own"), ("GET", "rules/own"), ("POST", "rules/own"),
                    ("GET", "app/own"), ("POST", "app/see"), ("GET", "health/report"), ("GET", "health/spend")})
# The rails, the money, and whether he ships his own code.
OWNERS = frozenset({"guardrails", "own_initiative", "ask_first", "strangers", "daily_cap", "self_deploy"})
_SECRET = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|HASH|SID|DATABASE_URL)$")
_PLAIN = re.compile(r"^(EDWARD_.*|AGENTS_.*|HOME|USER|LOGNAME|SHELL|TMPDIR|LANG|LC_.*|PATH|HOMEBREW_PREFIX|TIMEZONE|TEST_PG_.*|"
                    r"CLAUDE_CONFIG_DIR|CLAUDE_CODE_OAUTH_TOKEN|SSH_AUTH_SOCK|GH_CONFIG_DIR|SSL_CERT_FILE|NODE_EXTRA_CA_CERTS|"
                    r"https?_proxy|HTTPS?_PROXY|no_proxy|NO_PROXY)$")
BASE = "http://127.0.0.1:8000/api/"

_task: Optional[asyncio.Task] = None
_working: set = set()


def key() -> str:
    """Made from the signing key, so a job that outlives a restart still has the right one."""
    from services.auth_service import JWT_SECRET_KEY

    return hmac.new(JWT_SECRET_KEY.encode(), b"edward's own shell", hashlib.sha256).hexdigest()


def shell_env() -> Dict[str, str]:
    """What a sandboxed shell of his gets: the key, or nothing when somebody else is behind the turn."""
    from services.toolset import policy

    theirs = policy._in_friends_scope() or policy.current_policy().third_party
    return {KEY_ENV: "" if theirs else key()}


def agents_env(ask: Dict[str, Any]) -> Dict[str, str]:
    """The command's environment: settings and paths, no key of the backend's. Pure but for ``os.environ``."""
    env = {k: v for k, v in os.environ.items()
           if _PLAIN.match(k) and (not _SECRET.search(k) or k == "CLAUDE_CODE_OAUTH_TOKEN")}
    env.update(PYTHONPATH=str(Path(__file__).resolve().parents[1]), AGENTS_TEXT_ONLY="1", PYTHONUNBUFFERED="1")
    for name, field in (("EDWARD_CONVERSATION_ID", "conversation"), ("EDWARD_PING", "ping")):
        env.pop(name, None)
        if isinstance(ask.get(field), str) and ask[field]:
            env[name] = ask[field][:4000]
    return env


def agents_problem(argv: Any) -> Optional[str]:
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
        return "say what you want: `agents --help`"
    if argv[0] not in VERBS and argv[0] not in ("-h", "--help"):
        return f"agents has no {argv[0]!r}: `agents --help`"
    used = next((x for x in argv if x.split("=")[0] in NOT_HERE), None)
    return f"{used} is not yours to set from this shell" if used else None


async def _agents(ask: Dict[str, Any]) -> Tuple[int, str]:
    from services import spool_service
    from services.computer import home

    argv: List[str] = ask.get("argv")
    problem = agents_problem(argv)
    if problem:
        return 2, problem
    if argv[0] == "wait":
        argv = [*argv, "--timeout", str(min(WAIT_S, float(ask.get("timeout") or WAIT_S)))]
    if argv[0] == "evolve":
        await spool_service.drain()  # a wish he filed a moment ago is one to build
    cwd = Path(str(ask.get("cwd") or ""))
    mine = home.edward_home()
    p = await asyncio.create_subprocess_exec(
        sys.executable, "-P", "-m", "services.agents.cli", *argv, env=agents_env(ask), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
        cwd=str(cwd if cwd.is_absolute() and cwd.is_dir() and (cwd == mine or mine in cwd.parents) else mine))
    try:
        out, _ = await asyncio.wait_for(p.communicate(), AGENTS_S)
    except asyncio.TimeoutError:
        p.kill()
        return 1, f"agents {argv[0]} took more than {int(AGENTS_S)} s and was stopped: `agents list` shows what came of it"
    return p.returncode or 0, out.decode("utf-8", "replace").rstrip()


async def _route(ask: Dict[str, Any]) -> Tuple[int, str]:
    import httpx

    from services import audit_token
    from services.computer import home

    method, _, rest = str(ask.get("route") or "").partition(" ")
    path, _, query = rest.partition("?")
    if (method, path) not in ROUTES:
        return 2, f"that is not something this shell can ask: {method} {path}"
    body = ask.get("body") if method == "POST" else None
    if method == "POST" and not isinstance(body, dict):
        return 2, "there is nothing in it"
    if (method, path) == ("POST", "settings/own") and str(body.get("id")) in OWNERS:
        from services.owner import owner_name

        return 1, f"{body.get('id')} is {owner_name()}'s to change: in the app, under Settings"
    if path == "app/see":
        draft = body.get("draft")
        if body.get("base") or (draft and home.edward_home() not in Path(str(draft)).resolve().parents):
            return 1, "from this shell you can look at your own app, with a draft from your own home"
    headers = {"Authorization": f"Bearer {audit_token.read_token()}"} if path.startswith("health/") else {}
    async with httpx.AsyncClient(trust_env=False, timeout=AGENTS_S) as http:
        r = await http.request(method, BASE + path + (f"?{query}" if query else ""), json=body, headers=headers)
    if r.is_success:
        return 0, r.text
    try:
        why = r.json().get("detail")
    except (ValueError, AttributeError):
        why = r.reason_phrase
    return 1, str(why)


async def answer(ask: Any) -> Dict[str, Any]:
    """One ask, done or refused. Never raises."""
    if not isinstance(ask, dict):
        return {"code": 2, "out": "that could not be read"}
    if not hmac.compare_digest(str(ask.get("key") or ""), key()):
        return {"code": 1, "out": "somebody else is behind this turn, so your code and settings stay as they are: wake yourself "
                                  "(`edward wake`) and decide it on your own"}
    try:
        code, out = await (_agents(ask) if ask.get("what") == "agents" else _route(ask))
    except Exception as exc:  # noqa: BLE001 — he hears what went wrong
        code, out = 1, f"{type(exc).__name__}: {exc}"
    return {"code": code, "out": out}


# ----------------------------------------------------------------- files --

def _folders() -> Tuple[Path, Path]:
    from services.computer import home

    root = home.edward_home()
    return root / "outbox" / "asks", root / ".state" / "answers"


async def _serve(ask_id: str, raw: str, answers: Path) -> None:
    try:
        ask = json.loads(raw)
    except ValueError:
        ask = None
    said = await answer(ask)
    if answers.is_symlink() or answers.parent.is_symlink():
        return
    answers.mkdir(parents=True, exist_ok=True)
    tmp = answers / f".{ask_id}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(said, f)
    os.replace(tmp, answers / f"{ask_id}.json")


def _take(asks: Path) -> List[Tuple[str, str]]:
    out = []
    if not asks.is_dir() or asks.is_symlink() or asks.parent.is_symlink():
        return out
    for path in sorted(asks.glob("*.json"))[:MAX_AT_ONCE - len(_working)]:
        try:
            ok = re.fullmatch(r"[0-9a-f]{32}", path.stem) and not path.is_symlink() and path.stat().st_size <= MAX_BYTES
            raw = path.read_text(encoding="utf-8") if ok else ""
            path.unlink()
        except (OSError, ValueError):
            continue
        if ok:
            out.append((path.stem, raw))
    return out


def _prune(answers: Path) -> None:
    for path in answers.glob("*.json") if answers.is_dir() else ():
        try:
            if time.time() - path.stat().st_mtime > 3600:
                path.unlink()
        except OSError:
            pass


async def look() -> int:
    """Take what waits; each ask runs as its own task."""
    asks, answers = _folders()
    taken = _take(asks) if len(_working) < MAX_AT_ONCE else []
    for ask_id, raw in taken:
        task = asyncio.create_task(_serve(ask_id, raw, answers))
        _working.add(task)
        task.add_done_callback(_working.discard)
    if taken:
        _prune(answers)
    return len(taken)


async def _run() -> None:
    while True:
        try:
            await look()
        except Exception as exc:  # noqa: BLE001
            print(f"[bridge] {exc!r}")
        await asyncio.sleep(POLL_S)


def start() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(_run())


async def stop() -> None:
    global _task
    task, _task = _task, None
    if task is not None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
