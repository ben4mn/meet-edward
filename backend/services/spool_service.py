"""The spool — how a script of Edward's reaches him.

His shell is sandboxed off the backend's port and both databases, so
nothing he wrote could wake him or touch Today: a ``nohup`` job finished
into a log nobody read. The bridge is files.

* ``~/edward-home/bin/edward`` (seeded by ``loops_seed``) drops one JSON
  file per command in ``~/edward-home/outbox/``:
  ``wake`` (text, loop?, minutes?), ``log`` (loop, text, wake?),
  ``note`` (text, title?, urgent?), ``wish`` (text = title, why?,
  evidence?, id?, status?, roadmap? — the nightly's failure facts
  onto the wishlist, ``wishlist_service.add_wish`` / ``raise_wish``),
  ``credit`` (usd — what the Anthropic Console shows is left,
  ``llm_spend.record_credit_reading``),
  ``shipped`` (id — a change of his own code went live or came back:
  ``scripts/self_rollout.py`` writes it, ``agents/ship.record_shipped``
  reads what happened from the rollout's record).
* The ``*/5`` ``proactive_sweep`` calls :func:`drain`: a wake becomes a
  one-shot ``mind_wake`` event (the scheduler runs it within 30 s and, with
  a ``loop``, hands him that loop's log); a log line goes on the loop
  (``pursuit_service.append_line``), due at once with ``--wake``; a note
  goes through ``reach_service.tell_owner`` as origin ``script``.
* Each file is moved to ``outbox/done/`` once acted on, or to
  ``outbox/bad/`` with nothing done — never retried, never deleted.
* :func:`write_snapshot` keeps ``~/edward-home/.state/loops.json`` — his
  open loops — for ``edward loops`` and any script of his to read — and
  ``wishes.json``, his active wishes with evidence (``agents evolve``).

Code only, no model. Never raises out of :func:`drain`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import weakref
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MAX_FILE_BYTES = 64 * 1024
MAX_PER_DRAIN = 100
MAX_TEXT = 2_000
KEEP_DONE = 300
CMDS = ("wake", "log", "note", "wish", "credit", "shipped")


def _home() -> Path:
    from services.computer import home

    return home.edward_home()


def _outbox() -> Path:
    return _home() / "outbox"


def _set_aside(path: Path, where: str) -> None:
    dest = path.parent / where
    dest.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(path, dest / path.name)
    except OSError:
        try:
            path.unlink()
        except OSError:
            pass


def _prune(folder: Path) -> None:
    try:
        files = sorted((p for p in folder.glob("*.json") if p.is_file()), key=lambda p: p.name)
        for p in files[:-KEEP_DONE]:
            p.unlink()
    except OSError:
        pass


def parse(raw: Any) -> Optional[Dict[str, Any]]:
    """One spooled command, cleaned, or None when it is not one. Pure."""
    if not isinstance(raw, dict):
        return None
    cmd = str(raw.get("cmd") or "").strip().lower()
    if cmd not in CMDS:
        return None
    text = " ".join(str(raw.get("text") or "").split())[:MAX_TEXT]
    loop = str(raw.get("loop") or "").strip()[:64] or None
    if cmd == "wish":
        return _parse_wish(raw, text)
    if cmd == "credit":
        return _parse_credit(raw)
    if cmd == "shipped":
        rollout = str(raw.get("id") or "")
        return {"cmd": cmd, "id": rollout} if re.fullmatch(r"[0-9a-f-]{10,40}", rollout) else None
    if not text or (cmd == "log" and not loop):
        return None
    out: Dict[str, Any] = {"cmd": cmd, "text": text, "loop": loop}
    if cmd == "wake":
        try:
            out["minutes"] = max(0.0, min(float(raw.get("minutes") or 0), 60 * 24 * 30))
        except (TypeError, ValueError):
            out["minutes"] = 0.0
    elif cmd == "log":
        out["wake"] = bool(raw.get("wake"))
    else:
        out["title"] = " ".join(str(raw.get("title") or "").split())[:120] or None
        out["urgent"] = bool(raw.get("urgent"))
    return out


def _parse_wish(raw: Dict[str, Any], title: str) -> Optional[Dict[str, Any]]:
    """A ``wish``: a title (a new wish, or a repeat merged into the open one)
    or the ``id`` of one to raise or close. Pure."""
    from services.wishlist_service import STATUSES, merge_evidence

    wish_id = str(raw.get("id") or "").strip()[:64] or None
    if not title and not wish_id:
        return None
    status = str(raw.get("status") or "").strip().lower() or None
    if status is not None and status not in STATUSES:
        return None
    return {"cmd": "wish", "text": title[:200], "id": wish_id, "status": status,
            "why": " ".join(str(raw.get("why") or "").split())[:MAX_TEXT],
            "evidence": merge_evidence([], raw.get("evidence")),
            "roadmap": str(raw.get("roadmap") or "").strip()[:20] or None}


def _parse_credit(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A ``credit``: the dollars the Console showed, and when he said so."""
    try:
        usd = float(raw["usd"])
        at = datetime.strptime(str(raw["at"]), "%Y-%m-%dT%H:%M:%S%z")
    except (KeyError, TypeError, ValueError):
        return None
    return {"cmd": "credit", "usd": usd, "at": at} if 0 <= usd < 100_000 else None


def read_outbox() -> Tuple[List[Tuple[Path, Dict[str, Any]]], List[Path]]:
    """The commands waiting, oldest first, and the files set aside as bad.
    A link or anything not a small regular file is set aside unread."""
    box = _outbox()
    items: List[Tuple[Path, Dict[str, Any]]] = []
    bad: List[Path] = []
    if not box.is_dir() or box.is_symlink():
        return items, bad
    for path in sorted(box.glob("*.json"), key=lambda p: p.name)[:MAX_PER_DRAIN]:
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
                bad.append(path)
                if path.is_symlink():
                    path.unlink()  # the link itself, never what it points at
                else:
                    _set_aside(path, "bad")
                continue
            item = parse(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            item = None
        if item is None:
            bad.append(path)
            _set_aside(path, "bad")
            continue
        items.append((path, item))
    return items, bad


async def _loop_lines(loop_id: Optional[str]) -> str:
    if not loop_id:
        return ""
    try:
        from services import pursuit_service

        p = await pursuit_service.get(loop_id)
    except Exception:  # noqa: BLE001
        p = None
    if p is None:
        return ""
    log = "\n".join(f"  {n}" for n in p.notes[-10:]) or "  (nothing yet)"
    return f"\n\nYour loop [{p.id}] {p.title} — done when: {p.goal}\nThe end of its log:\n{log}"


async def act(item: Dict[str, Any], now: Optional[datetime] = None) -> str:
    """Do one command. Returns what was done."""
    now = now or datetime.now(timezone.utc)
    cmd = item["cmd"]
    if cmd == "wake":
        from services import scheduled_events_service as ses

        why = f"A script of yours asked to wake you: {item['text']}"
        meta = {"type": "mind_wake", "kind": "wake", "why": why, "from": "script"}
        if item.get("loop"):
            meta["loop"] = item["loop"]
        at = now + timedelta(seconds=5) + timedelta(minutes=float(item.get("minutes") or 0))
        event = await ses.create_event(description=f"[mind wake] {why[:200]}", scheduled_at=at,
                                       conversation_id="edward-mind", delivery_channel="chat",
                                       created_by="edward", event_metadata=meta)
        return f"wake {event.id}"
    if cmd == "log":
        from services import pursuit_service

        await pursuit_service.append_line(item["loop"], f"(script) {item['text']}", look_now=bool(item.get("wake")),
                                          now=now)
        return f"log {item['loop']}"
    if cmd == "wish":
        from services import wishlist_service

        if item.get("id"):
            w = await wishlist_service.raise_wish(item["id"], why=item.get("why"), evidence=item.get("evidence"),
                                                  status=item.get("status"), roadmap_id=item.get("roadmap"))
            if w is None:
                raise ValueError(f"no wish {item['id']}")
        else:
            w = await wishlist_service.add_wish(title=item["text"], why=item.get("why") or "",
                                                evidence=item.get("evidence"), roadmap_id=item.get("roadmap"),
                                                source="edward")
        return f"wish {w['id']}"
    if cmd == "credit":
        from services import llm_spend

        reading = await llm_spend.record_credit_reading(item["usd"], item["at"])
        return f"credit {reading['usd']}"
    if cmd == "shipped":
        from services.agents import ship

        return await ship.record_shipped(item["id"], now)
    from services import reach_service

    out = await reach_service.tell_owner(item["text"], title=item.get("title"), urgent=bool(item.get("urgent")),
                                       origin="script")
    return f"note: {str(out)[:80]}"


_draining: "weakref.WeakKeyDictionary[Any, asyncio.Lock]" = weakref.WeakKeyDictionary()


async def drain(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Act on everything in the outbox. Never raises; two at once take turns (the sweep, ``agents evolve``)."""
    async with _draining.setdefault(asyncio.get_running_loop(), asyncio.Lock()):
        return await _drain(now)


async def _drain(now: Optional[datetime]) -> Dict[str, Any]:
    out: Dict[str, Any] = {**dict.fromkeys(CMDS, 0), "bad": 0, "failed": 0}
    try:
        items, bad = read_outbox()
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)[:200]}
    out["bad"] = len(bad)
    for path, item in items:
        try:
            await act(item, now)
            out[item["cmd"]] += 1
            _set_aside(path, "done")
        except Exception as exc:  # noqa: BLE001 — one bad command never stops the rest
            out["failed"] += 1
            print(f"[spool] {item['cmd']} from {path.name} failed: {exc}")
            _set_aside(path, "bad")
    _prune(_outbox() / "done")
    if any(out[k] for k in ("wake", "log", "note", "credit", "shipped", "bad", "failed")):
        print(f"[spool] drained {out}")
    try:
        await write_snapshot()
    except Exception as exc:  # noqa: BLE001
        out["snapshot_error"] = repr(exc)[:200]
    return out


async def write_snapshot() -> Path:
    """``~/edward-home/.state/loops.json``: his open loops, for his scripts."""
    from services import pursuit_service

    loops = await pursuit_service.list_pursuits()
    rows = []
    for p in loops:
        rows.append({
            "id": p.id, "title": p.title, "goal": p.goal, "status": p.status,
            "next_check_at": pursuit_service._iso_z(p.next_check_at),
            "deadline": pursuit_service._iso_z(p.deadline),
            "watch": getattr(p, "watch", None) or None,
            "last_notes": list(p.notes[-5:]),
            # The errand (/): for a script of his that works it.
            "sources": list(p.sources),
            "ceiling_usd": p.ceiling_usd,
            "terms": p.terms,
            "counterparties": [dict(c) for c in p.counterparties],
            "jobs": [{"id": j, **{k: v for k, v in ((p.job_runs or {}).get(j) or {}).items() if k != "hash"}}
                     for j in p.jobs],
            "spent_usd": round(float(p.spent_usd or 0.0), 4),
            "budget_usd": round(float(p.budget_usd or 0.0), 2),
            "checks": p.checks,
        })
    state = _home() / ".state"
    state.mkdir(parents=True, exist_ok=True)
    path = state / "loops.json"
    if path.is_symlink():
        path.unlink()
    tmp = state / ".loops.json.tmp"
    if tmp.is_symlink():
        tmp.unlink()
    tmp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    await _write_wishes(state)
    return path


async def _write_wishes(state: Path) -> None:
    """``~/edward-home/.state/wishes.json``: his active wishes with
    their evidence, for ``agents evolve`` to brief a session from."""
    from services import wishlist_service

    try:
        wishes = await wishlist_service.list_wishes(limit=100)
    except Exception as exc:  # noqa: BLE001 — the loops snapshot stands on its own
        print(f"[spool] wishes snapshot skipped: {exc}")
        return
    keep = ("id", "title", "why", "status", "times_wanted", "evidence", "roadmap_id", "updated_at")
    rows = [{k: w.get(k) for k in keep} for w in wishes if w.get("status") in wishlist_service.ACTIVE_STATUSES]
    path, tmp = state / "wishes.json", state / ".wishes.json.tmp"
    for p in (path, tmp):
        if p.is_symlink():
            p.unlink()
    tmp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    os.replace(tmp, path)


async def job_ran(loop_id: str, job_id: str, *, output: str, exit_code: int, label: Any = None,
                  now: Optional[datetime] = None) -> Optional[str]:
    """A run of a script job that belongs to a loop: the job's way to
    ask for its pursuit's wake, only when what it printed changed.

    Returns ``None`` when the loop does not exist (the caller wakes him the
    old way), else what happened: ``unchanged`` (counted, nothing else),
    ``woke`` (a line on the log, the loop due, a ``pursuit`` wake asked),
    ``logged`` (a paused loop: the line waits for him), or ``closed:<status>``
    (the loop is closed and its job still runs — the caller wakes him with
    that fact, because only he can say whether the job should go on)."""
    from services import pursuit_service

    p, changed = await pursuit_service.record_job_run(loop_id, job_id, output=output, exit_code=exit_code,
                                                      label=label, now=now)
    if p is None:
        return None
    if not changed:
        return "unchanged"
    if p.status in ("done", "given_up"):
        return f"closed:{p.status}"
    if p.status != "active":
        return "logged"
    try:
        from services import mind_service

        mind_service.request_wake(
            pursuit_service.WAKE_REASON, delay_s=10.0,
            extra=("A script job one of your pursuits owns printed something new — it is on the pursuit's log "
                   "and under its script jobs below."))
    except Exception as exc:  # noqa: BLE001 — the loop is due; the sweep asks within 5 min
        print(f"[spool] could not ask a pursuit wake for {loop_id}: {exc}")
    return "woke"


async def loop_extra(meta: Any) -> str:
    """What a wake for a loop carries: that loop's goal and the end of its
    log (``scheduler_service``'s ``mind_wake`` route)."""
    if not isinstance(meta, dict):
        return ""
    return await _loop_lines(meta.get("loop"))
