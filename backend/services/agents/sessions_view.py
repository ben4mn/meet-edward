"""Coding sessions as the owner sees them: the Work room and Today.

``cli.collect()`` asks Claude Code, which takes seconds. A page never waits on
that: the listing is served from a cache with its age, and a stale cache
starts one refresh in the background (one at a time). The very first call
waits at most ``FIRST_WAIT_S`` for it.

The owner's taps (stop, message) run as tasks — ``POST`` answers 202 (a
tunnel gives up at about 100 s) — and their result rides on the session's
``last_op``. They are the owner's own acts, so they go to the owner's sessions as
well as Edward's; each leaves a ``ledger_events`` row (kind ``agent``, source
``owner_tap``) so Edward knows the owner stepped in.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from services.agents import common
from services.owner import owner_name

CACHE_FRESH_S = 20.0
FIRST_WAIT_S = 1.5
LOG_TIMEOUT_S = 45.0
LOG_LINES = 40
LAST_LINE_SESSIONS = 8  # live sessions whose last log line is read per refresh
PUT_AWAY_MAX = 50  # questions the owner put away on Today that are remembered
_LIVE = ("working", "blocked", "idle")
_WHERE = {"mac": "this Mac"}

_cache: Dict[str, Any] = {"sessions": None, "errors": [], "at": None, "at_iso": None}
_task: Optional[asyncio.Task] = None
_ops: Set[asyncio.Task] = set()
_last_op: Dict[str, Dict[str, Any]] = {}


def reset() -> None:
    """Forget the cache (tests; a restart)."""
    global _task
    _cache.update(sessions=None, errors=[], at=None, at_iso=None)
    _task = None
    _last_op.clear()


# --------------------------------------------------------------- shaping --

def _last_line(text: str) -> Optional[str]:
    for ln in reversed((text or "").splitlines()):
        ln = " ".join(ln.split())
        if ln:
            return ln[:200]
    return None


def shape(s: Dict[str, Any], row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """One session for the owner's screens. Pure. ``row`` is Edward's registry row
    (None for the owner's own sessions)."""
    row = row or {}
    mine = bool(s.get("mine")) or bool(row)
    state = str(s.get("state") or "unknown").lower()
    if row.get("over_budget"):
        state = "over_budget"
    elif state in ("exited", "idle"):
        state = "done"  # its turn ended: the watch's "done" (``watch.classify``)
    stale = bool(s.get("stale"))
    terminal = state in common.TERMINAL_STATES or state == "over_budget"
    host = s.get("host") or row.get("host") or "mac"
    task = " ".join(str(row.get("prompt") or "").split()) or s.get("name") or ""
    finished_at = row.get("seen_at") if terminal and row.get("seen_state") not in (None, "working") else None
    return {
        "ref": s.get("ref"),
        "name": s.get("name") or row.get("name") or "",
        "owner": "edward" if mine else "owner",
        "host": host,
        "where": _WHERE.get(host, host),
        "backend": s.get("backend") or row.get("backend"),
        "provider": s.get("provider") or row.get("provider"),
        "state": state,
        "waiting_for": s.get("waiting_for"),
        "last_line": s.get("last_line"),
        "task": task[:300],
        "cwd": s.get("cwd") or row.get("cwd") or "",
        "branch": row.get("branch"),
        "started_at": s.get("started_at") or row.get("started_at"),
        "finished_at": finished_at,
        "cost_usd": s.get("cost_usd"),
        "budget_usd": row.get("budget_usd") if row else s.get("budget_usd"),
        "stale": stale,
        "as_of": s.get("as_of"),
        "as_of_age": s.get("as_of_age"),
        "conversation_id": row.get("conversation_id"),
        "asked_by": row.get("asked_by") or s.get("asked_by"),
        "loop": row.get("loop"),
        "today_done_at": row.get("today_done_at"),
        "reports": list(row.get("reports") or [])[-3:],
        "can_stop": not stale and not terminal,
        "can_message": not stale,
    }


def _row_for(reg: Dict[str, Any], s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    row = reg.get(s.get("ref") or "")
    if row is None and s.get("session_id"):
        row = next((r for r in reg.values() if r.get("session_id") == s["session_id"]), None)
    return row


# --------------------------------------------------------------- reading --

def _collect() -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, str]]]:
    from services.agents import cli

    return cli.collect()


def _add_last_lines(sessions: List[Dict[str, Any]]) -> None:
    """The last line of each live session's log — "what it is doing"."""
    from services.agents import cli

    live = [s for s in sessions if not s.get("stale") and str(s.get("state")) in _LIVE][:LAST_LINE_SESSIONS]
    for s in live:
        try:
            text, _ = cli.backend_for_host(s.get("host") or cli.DEFAULT_HOST()).logs(s)
        except Exception:  # noqa: BLE001 — a line is a nicety
            continue
        s["last_line"] = _last_line(text)


def _read() -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    sessions, _notes, errors = _collect()
    _add_last_lines(sessions)
    reg = common.read_registry()
    away = common.read_registry(_put_away_path())
    return [dict(shape(s, _row_for(reg, s)), today_done_asks=away.get(s.get("ref"))) for s in sessions], list(errors)


async def refresh() -> None:
    sessions, errors = await asyncio.to_thread(_read)
    _cache.update(sessions=sessions, errors=errors, at=time.monotonic(), at_iso=common.now_iso())


async def _refresh_quietly() -> None:
    try:
        await refresh()
    except Exception as exc:  # noqa: BLE001 — the old listing stays
        print(f"[agents] sessions refresh failed: {exc}")


def kick() -> Optional[asyncio.Task]:
    """Start a refresh unless one is running."""
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(_refresh_quietly())
    return _task


def _age() -> Optional[float]:
    return None if _cache["at"] is None else max(0.0, time.monotonic() - _cache["at"])


async def listing(*, wait_s: float = FIRST_WAIT_S) -> Dict[str, Any]:
    """What ``GET /api/agents/sessions`` answers. Never waits on a host
    longer than ``wait_s`` (and only before the first listing)."""
    age = _age()
    if age is None or age > CACHE_FRESH_S:
        task = kick()
        if _cache["sessions"] is None and task is not None and wait_s > 0:
            try:
                await asyncio.wait_for(asyncio.shield(task), wait_s)
            except asyncio.TimeoutError:
                pass
    return _payload()


def _payload() -> Dict[str, Any]:
    sessions = []
    for s in _cache["sessions"] or []:
        op = _last_op.get(s["ref"])
        sessions.append(dict(s, last_op=op) if op else s)
    return {"sessions": sessions, "errors": _cache["errors"], "as_of": _cache["at_iso"], "age_s": _age(),
            "refreshing": bool(_task is not None and not _task.done())}


def cached() -> Optional[List[Dict[str, Any]]]:
    """The last listing, or None before the first; starts a refresh when old.
    For Today, which never waits on a host."""
    age = _age()
    if age is None or age > CACHE_FRESH_S:
        try:
            kick()
        except RuntimeError:  # no running loop
            pass
    return _cache["sessions"]


def find_cached(ref: str) -> Optional[Dict[str, Any]]:
    return next((s for s in _cache["sessions"] or [] if s.get("ref") == ref), None)


async def ensure_listed() -> None:
    if _cache["sessions"] is None:
        await listing()


# ------------------------------------------------------------------ taps --

_FIND = re.compile(r"^[\w.-]+:[\w.-]+$")


def _do(action: str, ref: str, text: Optional[str]) -> Dict[str, Any]:
    from services.agents import cli

    if action == "stop":
        return cli.cmd_stop(argparse.Namespace(id=ref))
    return cli.cmd_send(argparse.Namespace(id=ref, message=text or ""))


async def _ledger(action: str, ref: str, ok: bool, message: str, s: Dict[str, Any]) -> None:
    try:
        from services import event_ledger

        await event_ledger.record_event_now(
            kind="agent", source="owner_tap", outcome=action, ref_id=ref,
            reason=f"{owner_name()} {'stopped' if action == 'stop' else 'messaged'} {s.get('name') or ref} "
                   f"({'their own' if s.get('owner') == 'owner' else 'yours'}){'' if ok else ': failed'}"[:300],
            detail={"ok": ok, "message": message[:300], "owner": s.get("owner"), "name": s.get("name")})
    except Exception as exc:  # noqa: BLE001
        print(f"[agents] could not record {owner_name()}'s tap: {exc}")


async def _run_op(action: str, ref: str, text: Optional[str], s: Dict[str, Any]) -> None:
    from services.agents.common import AgentError

    try:
        out = await asyncio.to_thread(_do, action, ref, text)
        ok = bool(out.get("ok", True))
        message = str(out.get("note") or out.get("output") or ("Stopped." if action == "stop" else "Sent."))
    except AgentError as exc:
        ok, message = False, str(exc)
    except Exception as exc:  # noqa: BLE001
        ok, message = False, f"{type(exc).__name__}: {exc}"
    _last_op[ref] = {"action": action, "ok": ok, "message": message[:300], "at": common.now_iso()}
    await _ledger(action, ref, ok, message, s)
    await _refresh_quietly()


def start_op(action: str, ref: str, text: Optional[str] = None) -> Dict[str, Any]:
    """The owner's stop or message, as a task. The session must be in the listing."""
    s = find_cached(ref)
    if s is None:
        raise KeyError(ref)
    _last_op[ref] = {"action": action, "ok": None, "message": "working on it", "at": common.now_iso()}
    task = asyncio.get_running_loop().create_task(_run_op(action, ref, text, s))
    _ops.add(task)
    task.add_done_callback(_ops.discard)
    return {"ok": True, "ref": ref, "action": action, "status": "started"}


async def drain() -> None:
    """Wait for every tap and refresh in flight (tests, shutdown)."""
    while _ops or (_task is not None and not _task.done()):
        pending = list(_ops) + ([_task] if _task is not None and not _task.done() else [])
        await asyncio.gather(*pending, return_exceptions=True)


async def log_tail(ref: str, lines: int = LOG_LINES) -> Dict[str, Any]:
    from services.agents import cli

    def read() -> Dict[str, Any]:
        backend, s, _ = cli.find(ref)
        text, source = backend.logs(s)
        return {"ref": s["ref"], "state": s.get("state"), "source": source, "log": cli._tail(text, lines)}

    return await asyncio.wait_for(asyncio.to_thread(read), LOG_TIMEOUT_S)


def _asks(s: Dict[str, Any]) -> str:
    """What a blocked session asks, as its Today card says it."""
    return " ".join(str(s.get("waiting_for") or s.get("last_line") or "").split())


def _put_away_path():
    return common.registry_path().with_name("today-put-away.json")


def mark_done(ref: str) -> bool:
    """The owner's "Done" on a session's Today card. A blocked one, the owner's own too, is
    put away with the question it asks now, so its next question is a card
    again; the session itself is not touched. A finished one is stamped in
    the registry: False when it is not his (Edward's) to mark."""
    s = find_cached(ref)
    if s is not None and s.get("state") == "blocked":
        with common.registry(_put_away_path()) as kept:
            kept.pop(ref, None)
            kept[ref] = _asks(s)
            for old in list(kept)[:-PUT_AWAY_MAX]:
                del kept[old]
        s["today_done_asks"] = _asks(s)
        return True
    with common.registry() as reg:
        row = reg.get(ref)
        if row is None:
            return False
        row["today_done_at"] = common.now_iso()
    for c in _cache["sessions"] or []:
        if c.get("ref") == ref:
            c["today_done_at"] = row["today_done_at"]
    return True


def is_ref(ref: str) -> bool:
    return bool(_FIND.match(ref or ""))
