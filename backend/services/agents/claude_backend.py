"""Claude Code as an ``agents`` backend (host ``mac``: this one).

The surface, checked against Claude Code 2.1.322:

* ``claude --bg --name N --permission-mode M [--model] [--effort] -- "<prompt>"``
  starts a background session and prints its short id.
* ``claude agents --json [--all]`` lists sessions (interactive and background)
  as a JSON array; ``--all`` adds finished background ones.
* ``claude logs <id|name>``, ``claude stop <id>``.
* ``claude --resume <sessionId> --bg "<msg>"`` continues a session under its
  own id once its process has ended, with the options it was started with. A
  repeated launch flag, or a process that still runs, makes a copy under a
  new id instead: its short id on stdout, why on a ``note:`` line on stderr.
* ``--max-budget-usd`` works only with ``--print``; a ``--bg`` session is
  interactive, so the budget is kept by ``cli.py`` (registry + watch), priced
  from the session's transcript with ``services.llm_pricing``.

Environment for ``claude``: the host user's ``HOME`` (Edward's shell has
``HOME=~/edward-home``), so his sessions run on the Claude Code login on this
Mac and show in the owner's agent view; never Edward's ``ANTHROPIC_API_KEY`` (a
long session would spend his credit) unless ``AGENTS_CLAUDE_AUTH=api``; never a
database URL (a session's test run must not find production).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from services.agents.common import AgentError, evolve_test_db_url, evolve_worktree_name, host_home, ms_to_iso

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
_SHORT = re.compile(r"\b[0-9a-f]{6,12}\b")
_NEVER_IN_ENV = ("DATABASE_URL", "TEST_DATABASE_URL", "PGHOST", "PGPORT", "PGUSER", "PGDATABASE", "PGPASSWORD",
                 "PGPASSFILE", "PGSERVICE", "PGSERVICEFILE", "VIRTUAL_ENV", "PIP_REQUIRE_VIRTUALENV", "CLAUDECODE")
_SECRET = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|HASH|SID)$")  # the backend's own, when it starts a session
NO_CLAUDE = ("Claude Code is not installed on this Mac: install it (https://claude.com/claude-code), then run `claude` "
             "in Terminal once and sign in")
_API_AUTH = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_STATUS_TO_STATE = {"busy": "working", "running": "working", "working": "working", "idle": "idle",
                    "waiting": "blocked", "blocked": "blocked", "done": "done", "exited": "done",
                    "failed": "failed", "error": "failed", "stopped": "stopped", "killed": "stopped"}


_CSI_SPACE = re.compile(r"\x1b\[\d*(?:;\d*)*[CG]")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
_RULE = re.compile(r"[\u2500-\u257f\u2580-\u259f]{5,}")


def clean_screen(text: str) -> str:
    """``claude logs`` prints the session's terminal screen (2.1.322): colour
    and cursor codes, rules drawn across it. Plain lines for a model to read."""
    text = _CSI_SPACE.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = _ANSI.sub("", text)
    out: List[str] = []
    for line in text.splitlines():
        line = " ".join(_RULE.sub(" ", line).split())
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


class ClaudeBackend:
    name = "claude"
    host = "mac"

    # ------------------------------------------------------------ plumbing --
    def claude_home(self) -> Path:
        env = os.getenv("AGENTS_CLAUDE_HOME")
        return Path(env).expanduser().resolve() if env else host_home()

    def binary(self) -> str:
        env = os.getenv("AGENTS_CLAUDE_BIN")
        if env:
            return env
        found = shutil.which("claude")
        if found:
            return found
        local = self.claude_home() / ".local" / "bin" / "claude"
        if local.exists():
            return str(local)
        raise AgentError(NO_CLAUDE)

    def env(self, cwd: Optional[str] = None) -> Dict[str, str]:
        """The session's environment. In a commission's worktree
        (``~/edward-evolve/<name>``) never an API key whatever
        ``AGENTS_CLAUDE_AUTH`` says, and ``TEST_DATABASE_URL`` is its own
        ``*_test`` database on :5433."""
        env = {k: v for k, v in os.environ.items() if v is not None}
        env["HOME"] = str(self.claude_home())
        for name in _NEVER_IN_ENV:
            env.pop(name, None)
        for name in [k for k in env if _SECRET.search(k) and k != "CLAUDE_CODE_OAUTH_TOKEN" and k not in _API_AUTH]:
            env.pop(name, None)
        for name in [k for k in env if k.startswith("PG")]:  # every libpq variable, not only the usual ones
            env.pop(name, None)
        for name in [k for k in env if k.startswith("CLAUDE_CODE_") and k != "CLAUDE_CODE_OAUTH_TOKEN"]:
            env.pop(name, None)
        evolve_name = evolve_worktree_name(cwd)
        if evolve_name or (os.getenv("AGENTS_CLAUDE_AUTH") or "login").lower() != "api":
            for name in _API_AUTH:
                env.pop(name, None)
        if evolve_name:
            env["TEST_DATABASE_URL"] = evolve_test_db_url(evolve_name)
        return env

    def run(self, args: List[str], *, cwd: Optional[str] = None, timeout: float = 60, notes: bool = False) -> str:
        """Its stdout; with ``notes`` what it said on stderr too."""
        argv = [self.binary(), *args]
        try:
            r = subprocess.run(argv, cwd=cwd or str(self.claude_home()), env=self.env(cwd), capture_output=True,
                               text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise AgentError(f"claude {args[0] if args else ''} did not answer in {int(timeout)} s")
        except OSError as exc:
            raise AgentError(f"claude could not run: {exc}")
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "").strip()[-600:]
            raise AgentError(f"claude {' '.join(args[:1])} exited {r.returncode}: {tail}")
        return f"{r.stdout}\n{r.stderr}" if notes else r.stdout

    def ensure_trusted(self, cwd: str) -> bool:
        """Claude Code refuses a ``--bg`` session in a workspace whose trust
        prompt nobody accepted ("Workspace not trusted", 2.1.322). Mark the one
        directory the session runs in — a worktree this command just made, or
        a ``--cwd`` that passed the where-rule — as trusted in the host's
        ``~/.claude.json``, keeping every other key. Under Claude Code's own
        lock convention (``<file>.lock`` as a directory); written atomically,
        0600. ``AGENTS_TRUST_WORKTREE=off`` leaves trust to the owner."""
        if (os.getenv("AGENTS_TRUST_WORKTREE") or "on").lower() == "off":
            return False
        cfg = self.claude_home() / ".claude.json"
        key = str(Path(cwd).resolve())
        lock = cfg.with_name(cfg.name + ".lock")
        got = False
        for _ in range(50):
            try:
                lock.mkdir()
                got = True
                break
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > 10:
                        break  # a stale lock: proceed without it, never remove another's
                except OSError:
                    continue
                time.sleep(0.1)
        try:
            try:
                data = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
            except ValueError:
                raise AgentError(f"{cfg} is not valid JSON; not touching it (trust {key} by running claude there once)")
            projects = data.setdefault("projects", {})
            entry = projects.get(key) if isinstance(projects.get(key), dict) else {"allowedTools": []}
            if entry.get("hasTrustDialogAccepted") is True:
                return False
            projects[key] = dict(entry, hasTrustDialogAccepted=True)
            tmp = cfg.with_name(f".{cfg.name}.agents.tmp")
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, cfg)
            return True
        finally:
            if got:
                try:
                    lock.rmdir()
                except OSError:
                    pass

    # ---------------------------------------------------------------- reads --
    def raw_list(self, *, include_done: bool = True) -> List[Dict[str, Any]]:
        out = self.run(["agents", "--json", *(["--all"] if include_done else [])])
        try:
            rows = json.loads(out or "[]")
        except ValueError:
            raise AgentError(f"claude agents --json printed something that is not JSON: {out[:200]!r}")
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def normalize(self, row: Dict[str, Any]) -> Dict[str, Any]:
        sid = str(row.get("sessionId") or row.get("session_id") or "")
        short = str(row.get("id") or (sid[:8] if sid else row.get("pid") or ""))
        state = row.get("state")
        if not state:
            state = _STATUS_TO_STATE.get(str(row.get("status") or "").lower(), row.get("status") or "unknown")
        cost = None
        for key in ("costUsd", "costUSD", "totalCostUsd", "total_cost_usd", "cost"):
            if isinstance(row.get(key), (int, float)):
                cost = float(row[key])
                break
        if cost is None and sid:
            cost = self.transcript_cost(sid)
        return {"ref": f"{self.host}:{short}", "id": short, "session_id": sid, "name": row.get("name") or "",
                "cwd": row.get("cwd") or "", "kind": row.get("kind") or "", "state": state,
                "waiting_for": row.get("waitingFor") or None, "started_at": ms_to_iso(row.get("startedAt")),
                "cost_usd": round(cost, 4) if cost is not None else None, "backend": self.name, "host": self.host}

    def list(self, *, include_done: bool = True) -> List[Dict[str, Any]]:
        return [self.normalize(r) for r in self.raw_list(include_done=include_done)]

    def transcript_cost(self, session_id: str) -> Optional[float]:
        """Dollars a session has used so far, priced from its transcript's
        usage (each message counted once; subagents' transcripts too)."""
        from services import llm_pricing

        base = self.claude_home() / ".claude" / "projects"
        if not base.is_dir():
            return None
        files = list(base.glob(f"*/{session_id}.jsonl")) + list(base.glob(f"*/{session_id}/**/*.jsonl"))
        if not files:
            return None
        seen, total = set(), 0.0
        for f in files:
            try:
                lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                if '"usage"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                msg = entry.get("message") if isinstance(entry, dict) else None
                if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                    continue
                key = msg.get("id") or entry.get("requestId") or entry.get("uuid") or line
                if key in seen:
                    continue
                seen.add(key)
                total += float(llm_pricing.cost(msg.get("model") or "", msg["usage"]))
        return total

    def logs(self, session: Dict[str, Any]) -> Tuple[str, str]:
        """(text, source): the live screen from ``claude logs``, or — once the
        session has stopped and its daemon is gone — its transcript's turns."""
        sid = session.get("session_id") or ""
        try:
            return clean_screen(self.run(["logs", session.get("id") or sid])), "screen"
        except AgentError as exc:
            text = self.transcript_text(sid) if sid else None
            if text is None:
                raise exc
            return text, "transcript"

    def transcript_files(self, session_id: str) -> List[Path]:
        base = self.claude_home() / ".claude" / "projects"
        if not base.is_dir():
            return []
        return sorted(base.glob(f"*/{session_id}.jsonl"))

    def transcript_text(self, session_id: str) -> Optional[str]:
        """The conversation's words (user and assistant text; never thinking
        or tool payloads), one ``role: text`` line per message."""
        files = self.transcript_files(session_id)
        if not files:
            return None
        lines: List[str] = []
        seen = set()
        for line in files[0].read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            msg = entry.get("message") if isinstance(entry, dict) else None
            if not isinstance(msg, dict) or msg.get("role") not in ("user", "assistant"):
                continue
            content = msg.get("content")
            if isinstance(content, str):
                words = content
            elif isinstance(content, list):
                words = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
            else:
                continue
            words = " ".join(words.split())
            key = (msg.get("id"), words)
            if not words or key in seen:
                continue
            seen.add(key)
            lines.append(f"{msg['role']}: {words}")
        return "\n".join(lines)

    def last_message(self, session_id: str) -> Optional[str]:
        """What it said last, whole and with its line breaks: the text of its
        last message in the transcript, the one the Stop hook sends as
        ``last_assistant_message``, for a finish no hook told.
        A message is several lines there, one per block under one id; a
        subagent's lines (``isSidechain``) are not its own."""
        files = self.transcript_files(session_id)
        if not files:
            return None
        key: Optional[str] = None
        texts: List[str] = []
        # Not splitlines(): it also breaks at U+2028 and friends, inside a JSON string.
        for line in files[0].read_text(encoding="utf-8", errors="replace").split("\n"):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict) or entry.get("type") != "assistant" or entry.get("isSidechain"):
                continue
            msg = entry.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            text = "\n".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
            if not text.strip():
                continue
            if key is None or msg.get("id") != key:
                key, texts = msg.get("id"), []
            if text not in texts:
                texts.append(text)
        return "\n".join(texts).strip() or None

    # --------------------------------------------------------------- writes --
    def _find(self, *, cwd: str, exclude: set, wait_s: float = 6.0) -> Optional[Dict[str, Any]]:
        deadline = time.monotonic() + wait_s
        while True:
            rows = [r for r in self.raw_list(include_done=True)
                    if r.get("cwd") and Path(r["cwd"]).resolve() == Path(cwd).resolve()
                    and str(r.get("sessionId") or "") not in exclude]
            if rows:
                return max(rows, key=lambda r: r.get("startedAt") or 0)
            if time.monotonic() >= deadline:
                return None
            time.sleep(1.0)

    def start(self, *, cwd: str, name: str, prompt: str, permission_mode: str, model: Optional[str] = None,
              effort: Optional[str] = None, settings: Optional[str] = None) -> Dict[str, Any]:
        args = ["--bg", "--name", name, "--permission-mode", permission_mode]
        if settings:
            args += ["--settings", settings]
        if model:
            args += ["--model", model]
        if effort:
            args += ["--effort", effort]
        before = {str(r.get("sessionId") or "") for r in self.raw_list(include_done=True)}
        self.ensure_trusted(cwd)
        out = self.run([*args, "--", prompt], cwd=cwd)
        row = self._find(cwd=cwd, exclude=before)
        if row:
            session = self.normalize(row)
        else:
            sid = (_UUID.findall(out) or [""])[0]
            short = (_SHORT.findall(out) or [sid[:8]])[0]
            session = {"ref": f"{self.host}:{short}", "id": short, "session_id": sid, "name": name, "cwd": cwd,
                       "state": "working", "backend": self.name, "host": self.host}
        session["output"] = out.strip()[-400:]
        return session

    def _copy_of(self, old: str, *, before: set, cwd: Optional[str], said: str,
                 wait_s: float = 8.0) -> Optional[Dict[str, Any]]:
        """The copy a resume started, or None when ``old`` carries on itself.
        The list decides, not the wording: a session that was not there before
        and is named in what Claude Code ``said``, or runs in the same
        directory. An unrecorded copy's answer would be lost."""
        named = set(_UUID.findall(said)) | set(_SHORT.findall(said))
        deadline = time.monotonic() + wait_s
        while True:
            rows = self.raw_list(include_done=True)
            new = [r for r in rows if str(r.get("sessionId") or "") not in before | {old}]
            here = [r for r in new if {str(r.get("id")), str(r.get("sessionId"))} & named] or [
                r for r in new if cwd and r.get("cwd") and Path(r["cwd"]).resolve() == Path(cwd).resolve()]
            if here:
                return max(here, key=lambda r: r.get("startedAt") or 0)
            itself = next((self.normalize(r)["state"] for r in rows if r.get("sessionId") == old), None)
            if itself == "working" or time.monotonic() >= deadline:
                return None
            time.sleep(1.0)

    def send(self, session: Dict[str, Any], message: str, *, settings: Optional[str] = None,
             permission_mode: Optional[str] = None, effort: Optional[str] = None) -> Dict[str, Any]:
        """Continue a session: itself when its process has ended, else a copy
        (the module docstring). Only a copy gets the flags: without them it
        would have neither his hooks nor his allowed tools, and would think at
        the model's default effort, which a resume does not bring back."""
        old = session.get("session_id") or session.get("id")
        cwd = session.get("cwd") or None
        if cwd and not Path(cwd).is_dir():
            cwd = None
        rows = self.raw_list(include_done=True)
        ended = any(r.get("sessionId") == old and not r.get("pid") for r in rows)
        extra: List[str] = []
        if settings and not ended:
            extra += ["--settings", settings]
        if permission_mode and not ended:
            extra += ["--permission-mode", permission_mode]
        if effort and not ended:
            extra += ["--effort", effort]
        out = self.run(["--resume", old, "--bg", *extra, "--", message], cwd=cwd, notes=True)
        note = next((ln.strip() for ln in out.splitlines() if ln.strip().lower().startswith("note:")), None)
        row = self._copy_of(old, before={str(r.get("sessionId") or "") for r in rows}, cwd=cwd, said=out)
        return {"session": self.normalize(row) if row else dict(session), "changed": row is not None, "note": note,
                "output": out.strip()[-400:]}

    def stop(self, session: Dict[str, Any]) -> str:
        return self.run(["stop", session.get("id") or session.get("session_id")]).strip()
