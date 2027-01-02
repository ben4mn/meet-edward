"""Watches — the I/O half. The matching is ``watch_logic``.

An email, a group thread and the owner's reply about one thing arrive
separately. A loop of his can declare what it watches;
this module is the sense that brings what arrives to that loop:

* every listener (iMessage, Gmail, Mail) calls :func:`kick` with the ids it
  just stored, after its commit;
* :func:`on_stored` reads those events, skips Edward's own echoes, and for
  each open loop with a watch that matches, puts one ``arrived:`` line on
  its log (``pursuit_service.append_line``; a second match of the same
  event is known by its ``hb:`` id) and makes it due;
* then it asks for one ``pursuit`` wake (``mind_service.request_wake``,
  coalesced), whose pack carries the loop and its log.

A name in ``who`` reaches the person's aliases (``entities``): "Nick"
matches Nico Fern's number. Code only, never a model, never raises
out of :func:`kick` or :func:`on_stored`.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set

from services import watch_logic as wl

WAKE_DELAY_S = 60.0
_TASKS: Set["asyncio.Task"] = set()


def kick(event_ids: Sequence[str]) -> None:
    """Hand freshly stored events to the watches, in the background."""
    ids = [str(i) for i in event_ids or () if i]
    if not ids:
        return
    try:
        task = asyncio.get_running_loop().create_task(on_stored(ids))
    except RuntimeError:
        return
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _raw(row: Any) -> Dict[str, Any]:
    try:
        raw = json.loads(getattr(row, "raw_data", None) or "{}")
    except (TypeError, ValueError):
        raw = {}
    return raw if isinstance(raw, dict) else {}


def event_view(row: Any) -> Optional[Dict[str, Any]]:
    """A stored event as ``watch_logic`` reads it, or None for one that is
    never evidence (Edward's own echo)."""
    raw = _raw(row)
    if raw.get("edward_echo"):
        return None
    who = [getattr(row, "contact_name", None), getattr(row, "display_label", None), getattr(row, "sender", None),
           raw.get("sender"), raw.get("to")]
    if isinstance(raw.get("to"), list):
        who = who[:-1] + [str(x) for x in raw["to"]]
    text = raw.get("full_text") or raw.get("snippet") or getattr(row, "summary", None) or ""
    return {"id": row.id, "source": row.source, "from_me": bool(getattr(row, "is_from_user", False)),
            "who": [str(w) for w in who if w], "chat": getattr(row, "chat_identifier", None),
            "chat_name": getattr(row, "chat_name", None), "subject": raw.get("subject") or "", "text": str(text)}


async def _aliases(names: Sequence[str]) -> Dict[str, List[str]]:
    """Each name in a ``who`` with the names and aliases of the people it is
    (``entities``), lowercased."""
    from sqlalchemy import func, or_, select

    from services.database import EntityModel, async_session

    out: Dict[str, List[str]] = {}
    async with async_session() as s:
        for name in dict.fromkeys(names):
            rows = (await s.execute(select(EntityModel).where(
                EntityModel.entity_type == "person",
                or_(func.lower(EntityModel.name) == name, func.lower(EntityModel.name).like(f"{name} %"),
                    func.lower(EntityModel.aliases).like(f'%"{name}"%'))).limit(5))).scalars().all()
            more: List[str] = [name]
            for r in rows:
                more.append(str(r.name).lower())
                try:
                    more += [str(a).lower() for a in json.loads(r.aliases or "[]") if a]
                except (TypeError, ValueError):
                    pass
            out[name] = list(dict.fromkeys(m for m in more if m))[:30]
    return out


def _clock(row: Any) -> str:
    from datetime import timezone

    from services.timezone_utils import get_user_tz

    at = getattr(row, "created_at", None)
    if at is None:
        return "?"
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return at.astimezone(get_user_tz()).strftime("%a %-I:%M %p").replace("AM", "am").replace("PM", "pm")


def _chat_of(ev: Dict[str, Any]) -> str:
    """The key a watch's churn is counted under: the chat, else the source
    (mail has no chat)."""
    from services.speak_gate import chat_key

    return chat_key(ev.get("chat")) or str(ev.get("source") or "other")


async def _wake_outcome(since: Optional[datetime], now: datetime) -> Optional[str]:
    """The outcome of the first ``pursuit`` wake recorded at or after
    ``since`` (``kind='mind'``), or None when none has finished yet."""
    if since is None or since > now:
        return None
    from sqlalchemy import select

    from services.database import LedgerEventModel, async_session

    async with async_session() as s:
        return (await s.execute(select(LedgerEventModel.outcome).where(
            LedgerEventModel.kind == "mind", LedgerEventModel.source == "pursuit",
            LedgerEventModel.created_at >= since.astimezone(timezone.utc).replace(tzinfo=None))
            .order_by(LedgerEventModel.created_at.asc(), LedgerEventModel.id.asc()).limit(1))).scalar_one_or_none()


async def _churn_step(churn: Dict[str, Any], ev: Dict[str, Any], now: datetime) -> datetime:
    """Fold the chat's pending wake in, count this match, and say when its
    wake should be. ``churn`` is updated in place."""
    key = _chat_of(ev)
    entry = churn.get(key)
    if isinstance(entry, dict) and entry.get("pending"):
        outcome = await _wake_outcome(wl._when(entry.get("pending")), now)
        if outcome is not None:
            entry = wl.churn_settle(entry, outcome)
    name = ev.get("chat_name") or ev.get("chat") or ("mail" if ev.get("source") in ("gmail", "email") else key)
    entry, when = wl.churn_on_match(entry if isinstance(entry, dict) else None, now, name=str(name))
    churn[key] = entry
    return when


async def on_stored(event_ids: Sequence[str], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Match stored events against every open loop's watch. Never raises.

    after 3 wakes in a row from one chat that did nothing, that
    chat's matches still go on the log but make the loop due once every
    3 h instead of waking him at once (``watch_logic.churn_*``)."""
    now = now or datetime.now(timezone.utc)
    out: Dict[str, Any] = {"events": 0, "matched": 0, "queued": 0, "loops": []}
    try:
        from sqlalchemy import select

        from services import pursuit_service
        from services.database import HeartbeatEventModel, async_session

        loops = [p for p in await pursuit_service.list_pursuits(statuses=("active", "paused")) if p.watch]
        if not loops:
            return out
        async with async_session() as s:
            rows = (await s.execute(select(HeartbeatEventModel)
                                    .where(HeartbeatEventModel.id.in_([str(i) for i in event_ids])))).scalars().all()
        rows = sorted(rows, key=lambda r: (str(r.created_at), r.id))
        out["events"] = len(rows)
        names = [n for p in loops for n in (p.watch or {}).get("who") or []]
        aliases = await _aliases(names) if names else {}
        woke = False
        for p in loops:
            watch = dict(p.watch or {})
            if watch.get("who"):
                watch["who"] = list(dict.fromkeys(a for n in watch["who"] for a in aliases.get(n, [n])))
            have = "\n".join(p.notes)
            churn: Dict[str, Any] = dict(p.watch_churn or {})
            for row in rows:
                ev = event_view(row)
                if ev is None or f"(hb:{row.id})" in have or not wl.matches(watch, ev):
                    continue
                try:
                    when = await _churn_step(churn, ev, now)
                except Exception as exc:  # noqa: BLE001 — bookkeeping never costs the arrival
                    print(f"[watch] churn bookkeeping failed for {p.id} (non-fatal): {exc}")
                    when = now
                active = p.status == "active"
                queued = active and when > now
                line = wl.arrival_line(ev, _clock(row), by_words=wl.by_words(watch, ev))
                await pursuit_service.append_line(p.id, line,
                                                  look_now=active and not queued,
                                                  check_at=when if queued else None, churn=churn, now=now)
                have += f"\n(hb:{row.id})"
                out["matched"] += 1
                out["queued"] += int(queued)
                woke = woke or (active and not queued)
                if p.id not in out["loops"]:
                    out["loops"].append(p.id)
        if woke:
            from services import mind_service

            mind_service.request_wake(
                pursuit_service.WAKE_REASON, delay_s=WAKE_DELAY_S,
                extra=("Something one of your loops watches just arrived — it is on the loop's log below "
                       "(\"arrived: …\")."))
        if out["matched"]:
            print(f"[watch] {out['matched']} arrival(s) on {len(out['loops'])} loop(s)"
                  + (f", {out['queued']} batched (a watch matching nothing)" if out["queued"] else ""))
    except Exception as exc:  # noqa: BLE001 — a sense that fails must never cost the listener
        out["error"] = repr(exc)[:200]
        print(f"[watch] matching failed (non-fatal): {exc}")
    return out
