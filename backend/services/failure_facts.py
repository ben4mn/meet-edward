"""What kept failing this week, counted by code.

What keeps going wrong lives in the ledgers, where no wake would read it.

The nightly reads three kinds of recurring failure over the last
``WINDOW_DAYS``, each counted only when it happened at least ``MIN_REPEATS``
times, each with evidence ids he can attach to a wish:

* a tool failure that recurred — ``self_observation_hits`` per observation
  (key ``obs:<observation id>``);
* work of his that failed the same way — ``ledger_events`` with outcome
  ``failed``, grouped by the error class (the ``reason`` up to its first
  colon, or ``detail.error_class``) across kinds and sources (key
  ``fail:<ErrorClass>``, plus the newest row as ``ledger:<id>``);
* a "can't" he kept telling the owner — ``edward_notes`` bodies with "I can't /
  couldn't / am unable to <verb>", grouped by the verb (key
  ``said:can't <verb>``, plus ``note:<id>`` each).

A failure some wish already carries in its evidence is marked with that
wish. Facts only: no code files, raises or closes a wish — he does, with
``edward wish`` (``spool_service``), or leaves it.

Pure grouping and rendering above the I/O (``collect``); tests in
``tests/test_wishlist_from_failures.py``.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence
from services.owner import owner_name

WINDOW_DAYS = 7
MIN_REPEATS = 2
MAX_PER_KIND = 5
MAX_NOTES_READ = 500
MAX_LEDGER_READ = 20_000
MAX_WISHES_SHOWN = 12
EXAMPLE_CHARS = 160

_CANT = re.compile(
    r"\bI(?:\s+(?:can['’]?t|cannot|can not|couldn['’]?t|could not|wasn['’]?t able to|am unable to|have no way to)"
    r"|['’]m unable to)\s+([a-z]+)", re.IGNORECASE)
_ERROR_CLASS = re.compile(r"^([A-Z][A-Za-z0-9_]*(?:Error|Exception|Exhausted|Reached|Deferred|Refused|Timeout"
                          r"|Failed|Failure)?)\s*:")


def _aware(dt: Any) -> Optional[datetime]:
    if not isinstance(dt, datetime):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _days(times: Iterable[Any]) -> int:
    return len({t.date() for t in (_aware(x) for x in times) if t is not None})


def _last(times: Iterable[Any]) -> Optional[datetime]:
    seen = [t for t in (_aware(x) for x in times) if t is not None]
    return max(seen) if seen else None


def _one_line(text: Any, limit: int) -> str:
    out = " ".join(str(text or "").split())
    return out if len(out) <= limit else out[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------- grouping --

def group_tool_failures(observations: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """``[{id, description, hits: [datetime…]}]`` → the ones hit at least
    ``MIN_REPEATS`` times, most first. Pure."""
    out = []
    for o in observations or ():
        hits = list(o.get("hits") or [])
        if len(hits) < MIN_REPEATS:
            continue
        key = f"obs:{o.get('id')}"
        out.append({"key": key, "label": _one_line(o.get("description"), EXAMPLE_CHARS), "count": len(hits),
                    "days": _days(hits), "last": _last(hits), "evidence": [key]})
    return sorted(out, key=lambda g: (-g["count"], g["label"]))[:MAX_PER_KIND]


def error_class(reason: Any, detail: Any) -> Optional[str]:
    """The error class of a failed ledger row: ``detail.error_class``, else
    the reason up to its first colon when that reads as a class name. Pure."""
    if isinstance(detail, dict) and detail.get("error_class"):
        return str(detail["error_class"])[:60]
    m = _ERROR_CLASS.match(str(reason or "").strip())
    return m.group(1) if m else None


def group_failed_work(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Failed ledger rows (``{id, kind, source, reason, detail, at}``) → one
    group per error class seen at least ``MIN_REPEATS`` times, with a count
    per ``kind/source``, most first. Rows with no readable class are left
    out (their reasons are prose, not a repeatable fact). Pure."""
    groups: Dict[str, Dict[str, Any]] = {}
    for r in rows or ():
        cls = error_class(r.get("reason"), r.get("detail"))
        if not cls:
            continue
        g = groups.setdefault(cls, {"rows": [], "by": {}})
        g["rows"].append(r)
        where = f"{r.get('kind')}/{r.get('source')}"
        g["by"][where] = g["by"].get(where, 0) + 1
    out = []
    for cls, g in groups.items():
        if len(g["rows"]) < MIN_REPEATS:
            continue
        times = [r.get("at") for r in g["rows"]]
        newest = max(g["rows"], key=lambda r: (_aware(r.get("at")) or datetime.min.replace(tzinfo=timezone.utc),
                                               r.get("id") or 0))
        key = f"fail:{cls}"
        out.append({"key": key, "label": cls, "count": len(g["rows"]), "days": _days(times), "last": _last(times),
                    "by": sorted(g["by"].items(), key=lambda kv: (-kv[1], kv[0])),
                    "evidence": [key, f"ledger:{newest.get('id')}"]})
    return sorted(out, key=lambda g: (-g["count"], g["label"]))[:MAX_PER_KIND]


def cant_key(body: Any) -> Optional[str]:
    """"can't <verb>" for the first "I can't / couldn't / am unable to
    <verb>" in a note, or None. Pure."""
    m = _CANT.search(str(body or ""))
    return f"can't {m.group(1).lower()}" if m else None


def _sentence(body: str, key: str) -> str:
    for part in re.split(r"(?<=[.!?])\s+", " ".join(body.replace("’", "'").split())):
        if cant_key(part) == key:
            return _one_line(part, EXAMPLE_CHARS)
    return _one_line(body, EXAMPLE_CHARS)


def group_cant_lines(notes: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Notes to the owner (``{id, at, body}``) → one group per "can't <verb>" told
    at least ``MIN_REPEATS`` times, each with its note ids and one example
    sentence. Pure."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for n in notes or ():
        key = cant_key(n.get("body"))
        if key:
            groups.setdefault(key, []).append(n)
    out = []
    for key, ns in groups.items():
        if len(ns) < MIN_REPEATS:
            continue
        ns = sorted(ns, key=lambda n: _aware(n.get("at")) or datetime.min.replace(tzinfo=timezone.utc))
        times = [n.get("at") for n in ns]
        gid = f"said:{key}"
        out.append({"key": gid, "label": key, "count": len(ns), "days": _days(times), "last": _last(times),
                    "example": _sentence(str(ns[-1].get("body") or ""), key),
                    "evidence": [gid] + [f"note:{n.get('id')}" for n in ns[-5:]]})
    return sorted(out, key=lambda g: (-g["count"], g["label"]))[:MAX_PER_KIND]


# ---------------------------------------------------------------- rendering --

def _times(n: int) -> str:
    return "once" if n == 1 else f"{n:,} times"


def _on_wishlist(group: Dict[str, Any], wishes: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    for w in wishes or ():
        if group["key"] in (w.get("evidence") or []):
            return w
    return None


def _local(dt: Optional[datetime]) -> str:
    return f"{dt:%a %b} {dt.day}" if dt else "?"


def wish_lines(wishes: Sequence[Dict[str, Any]], now: Optional[datetime] = None) -> List[str]:
    """His wishlist with what he needs to keep it straight: id, status, how
    often wanted, the roadmap item, how much evidence. Pure."""
    from services import wishlist_service as ws

    shown = ws.in_order(wishes or ())
    lines = ["Your wishlist, to keep straight (raise one by id, close one that is built):"]
    if not shown:
        lines.append("  (nothing open)")
    for w in shown[:MAX_WISHES_SHOWN]:
        bits = [*ws.asked_words(w), w.get("status") or "open", f"wanted {_times(int(w.get('times_wanted') or 1))}"]
        if w.get("roadmap_id"):
            bits.append(f"roadmap {w['roadmap_id']}")
        if w.get("evidence"):
            bits.append(f"{len(w['evidence'])} evidence")
        lines.append(f"  - [{w.get('id')}] {_one_line(w.get('title'), 120)} ({', '.join(bits)})")
    if shown:
        lines.append("  One you could build yourself: `agents evolve <id> --brief …` commissions a Claude Code "
                     "session on your code (skills/evolve/SKILL.md); you review it and it goes live once its tests pass. The session "
                     f"runs on {owner_name()}'s Claude plan (`agents plan`: what is left of it): of your credit a whole build "
                     "takes your own turns, about $1.")
    lines.extend(ws.dropped_lines(wishes or (), now or datetime.now(timezone.utc)))
    return lines


def render(facts: Dict[str, List[Dict[str, Any]]], wishes: Sequence[Dict[str, Any]],
           now: datetime) -> List[str]:
    """The nightly's section. One line when nothing recurred. Pure."""
    groups = list(facts.get("tools") or []) + list(facts.get("work") or []) + list(facts.get("said") or [])
    if not groups:
        return [f"What kept failing this week: nothing failed twice in {WINDOW_DAYS} days (counted by your code)."]
    lines = [f"What kept failing this week (counted by your code over {WINDOW_DAYS} days; facts, not asks):"]

    def line(g: Dict[str, Any], head: str, verb: str = "failed") -> None:
        on = _on_wishlist(g, wishes)
        tail = f" — on your wishlist: {_one_line(on.get('title'), 80)} [{on.get('id')}]" if on else ""
        lines.append(f"  - {head} — {verb} {_times(g['count'])} this week on {g['days']} "
                     f"day{'s' if g['days'] != 1 else ''}, last {_local(g.get('last'))}{tail}")
        if g.get("by"):
            lines.append("    where: " + ", ".join(f"{w} {n:,}" for w, n in g["by"]))
        if g.get("example"):
            lines.append(f"    you wrote: \"{g['example']}\"")
        lines.append("    evidence: " + " ".join(g["evidence"]))

    for g in facts.get("tools") or []:
        line(g, g["label"])
    for g in facts.get("work") or []:
        line(g, f"Your work, with {g['label']}")
    for g in facts.get("said") or []:
        line(g, f"You told {owner_name()} \"I {g['label']}\"", verb="said")
    lines.append(
        "  A wall that a change to your code or tools would take down can go on your wishlist with its evidence "
        f"(`edward wish \"<title>\" --why \"<what it costs {owner_name()} or you>\" --evidence <ids>`; the same title adds to "
        "the open one, `--id <wish>` raises one you name, `--id <wish> --status done --why \"<what built it>\"` "
        "closes one that is built). Noise, or something already fixed, you can leave. A change is not "
        f"live until you hear that it is — never promise {owner_name()} the fix before then.")
    lines.extend(wish_lines(wishes, now))
    return lines


# ---------------------------------------------------------------------- I/O --

def _naive(dt: datetime) -> datetime:
    return (_aware(dt) or dt).astimezone(timezone.utc).replace(tzinfo=None)


async def collect(now: Optional[datetime] = None, days: int = WINDOW_DAYS) -> Dict[str, List[Dict[str, Any]]]:
    """Read the week's failures and group them. Each part on its own: one
    unreadable table leaves its part empty, never the others."""
    from sqlalchemy import select

    from services.database import (EdwardNoteModel, LedgerEventModel, SelfObservationHitModel,
                                   SelfObservationModel, async_session)

    now = now or datetime.now(timezone.utc)
    since = _naive(now - timedelta(days=days))
    out: Dict[str, List[Dict[str, Any]]] = {"tools": [], "work": [], "said": []}
    async with async_session() as s:
        try:
            rows = (await s.execute(
                select(SelfObservationModel.id, SelfObservationModel.description, SelfObservationHitModel.seen_at)
                .join(SelfObservationHitModel, SelfObservationHitModel.observation_id == SelfObservationModel.id)
                .where(SelfObservationHitModel.seen_at >= since))).all()
            obs: Dict[str, Dict[str, Any]] = {}
            for oid, desc, at in rows:
                obs.setdefault(oid, {"id": oid, "description": desc, "hits": []})["hits"].append(at)
            out["tools"] = group_tool_failures(list(obs.values()))
        except Exception as exc:  # noqa: BLE001
            print(f"[failures] observations unreadable: {exc}")
        try:
            rows = (await s.execute(
                select(LedgerEventModel.id, LedgerEventModel.kind, LedgerEventModel.source, LedgerEventModel.reason,
                       LedgerEventModel.detail_json, LedgerEventModel.created_at)
                .where(LedgerEventModel.outcome == "failed", LedgerEventModel.created_at >= since)
                .order_by(LedgerEventModel.created_at.desc()).limit(MAX_LEDGER_READ))).all()
            work = []
            for rid, kind, source, reason, detail, at in rows:
                try:
                    d = json.loads(detail) if detail else None
                except ValueError:
                    d = None
                work.append({"id": rid, "kind": kind, "source": source, "reason": reason, "detail": d, "at": at})
            out["work"] = group_failed_work(work)
        except Exception as exc:  # noqa: BLE001
            print(f"[failures] ledger unreadable: {exc}")
        try:
            rows = (await s.execute(
                select(EdwardNoteModel.id, EdwardNoteModel.created_at, EdwardNoteModel.body)
                .where(EdwardNoteModel.created_at >= since)
                .order_by(EdwardNoteModel.created_at.desc()).limit(MAX_NOTES_READ))).all()
            out["said"] = group_cant_lines([{"id": i, "at": at, "body": b} for i, at, b in rows])
        except Exception as exc:  # noqa: BLE001
            print(f"[failures] notes unreadable: {exc}")
    return out
