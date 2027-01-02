"""What on the owner's calendar is worth preparing for, chosen by reading it.

A word list alone picks badly ("dinner", "vet", "flight" …): a hike or a
parent's birthday gets nothing, and a weekly lunch gets a full wake.
Here Edward reads each new event once, on the ``background`` route, with the owner's
instructions and his own playbook beside it, and says whether preparing would
help, what with, and how long before. The answer is kept in ``ledger_events``
(kind ``prep_look``, one row per occurrence and title), so an event is read
once and most sweeps ask no model at all. The preparing itself stays the full
``speak`` wake.

The word list runs beside it; ``EDWARD_PREP_WORDS=off`` ends
it, ``EDWARD_PREP_LOOK=off`` ends this. A look that fails leaves the list, and
is asked again half an hour later.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence
from services.owner import owner_name

KIND = "prep_look"
PURPOSE = "mind:prep-look"
TIMEOUT_S = 45.0
MAX_EVENTS = 25             # in one look; the rest wait for the next sweep
MAX_PASSES = 2
MAX_HELP_CHARS = 180
MAX_RUN_LINES = 60
PLAYBOOK_CHARS = 2_000
RETRY_AFTER = timedelta(minutes=30)
_retry_at: Optional[datetime] = None

LOOK_PROMPT = f"""You are Edward, {owner_name()}'s assistant. These events are new on their calendar. For each one, decide whether some work of yours beforehand would really help them, and when to do it. That work is a full session with your tools: research, confirmations in their mail, the weather, bookings that are missing, a gift idea, a reminder of what was said last time.

Judge the event, not its words. A trip nobody has planned wants you early, and once more just before. A birthday of someone close may want a gift idea a week ahead. A routine meeting, a repeating chore, a public holiday or a block of time they keep for themselves wants nothing. What {owner_name()} has told you, and what your playbook says helped or did not, comes first. Something is new here when you add or change it too: "Your other runs" shows what you just did. What one of them already looked into and told {owner_name()} needs you again only for what may still change, close to the time. A pass whose hour has already come starts a session at once, right after them, and a reminder you just set for them is itself the preparation.

Answer with one JSON object and nothing else, with every event's number:
{{"events": [{{"n": 1, "passes": [{{"hours_before": 200, "help": "what you would do, in one short sentence"}}]}}, {{"n": 2, "passes": []}}]}}
No passes means it needs nothing. At most two passes: one early, while there is time to book or buy, and one in the last 36 hours."""


def _on(name: str) -> bool:
    return (os.getenv(name) or "on").strip().lower() not in ("off", "0", "false", "no")


def enabled() -> bool:
    """``EDWARD_PREP_LOOK`` (default on). Read per call."""
    return _on("EDWARD_PREP_LOOK")


def words_enabled() -> bool:
    """``EDWARD_PREP_WORDS`` (default on): the word list beside it. Read per call."""
    return _on("EDWARD_PREP_WORDS")


def event_ref(ev: Any) -> str:
    """One occurrence under one title and place: a move or a rename is read again. Pure."""
    text = "\n".join(str(getattr(ev, k, "") or "") for k in ("id", "start", "title", "location"))
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def render(events: Sequence[Any], now: datetime, instructions: Sequence[str] = (), playbook: str = "",
           runs: Sequence[str] = ()) -> str:
    """The look's message. Pure."""
    out = [f"Now: {now:%A %b} {now.day}, {now:%-I:%M %p}", "", f"New on {owner_name()}'s calendar:"]
    out += [f"{i}. {ev.line()}" for i, ev in enumerate(events, 1)]
    if instructions:
        out += ["", f"{owner_name()}'s standing instructions:", *(f"- {x}" for x in instructions)]
    if (playbook or "").strip():
        out += ["", f"Your playbook (what you've learned about helping {owner_name()}):", playbook.strip()[:PLAYBOOK_CHARS]]
    if runs:
        out += ["", "Your other runs, now and in the last hour (each is you):", *runs[-MAX_RUN_LINES:]]
    return "\n".join(out)


def parse(text: Any, count: int) -> Optional[Dict[int, List[Dict[str, Any]]]]:
    """``{event number: its passes}``, or None when it is no answer. An event
    it left out is not in it. Pure."""
    from services.json_parsing import extract_json_payload

    try:
        payload = extract_json_payload(text, expected="object", subsystem="prep-look")
    except Exception:  # noqa: BLE001
        return None
    rows = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    out: Dict[int, List[Dict[str, Any]]] = {}
    for row in rows:
        n = row.get("n") if isinstance(row, dict) else None
        if not isinstance(n, int) or not 1 <= n <= count:
            continue
        passes = []
        for p in row.get("passes") if isinstance(row.get("passes"), list) else ():
            try:
                hours = float(p["hours_before"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 < hours < 10_000:
                passes.append({"h": round(hours, 1), "help": " ".join(str(p.get("help") or "").split())[:MAX_HELP_CHARS]})
        out[n] = passes[:MAX_PASSES]
    return out or None


def due(passes: Sequence[Dict[str, Any]], start: datetime, now: datetime) -> Optional[Dict[str, Any]]:
    """The pass whose time has come: the latest one, when two have. Pure."""
    come = [p for p in passes if now >= start - timedelta(hours=float(p["h"]))]
    return min(come, key=lambda p: p["h"]) if come and start > now else None


async def _answers(refs: Sequence[str]) -> Dict[str, List[Dict[str, Any]]]:
    from sqlalchemy import select

    from services.database import LedgerEventModel, async_session

    async with async_session() as s:
        rows = (await s.execute(select(LedgerEventModel.ref_id, LedgerEventModel.detail_json).where(
            LedgerEventModel.kind == KIND, LedgerEventModel.ref_id.in_(list(refs))))).all()
    out: Dict[str, List[Dict[str, Any]]] = {}
    for ref, detail in rows:
        try:
            out[ref] = list((json.loads(detail or "{}") or {}).get("passes") or [])
        except (TypeError, ValueError):
            out[ref] = []
    return out


async def _ask(events: Sequence[Any], now: datetime) -> Optional[Dict[int, List[Dict[str, Any]]]]:
    from services import mind_service, one_edward

    async def text(read: Any, empty: Any) -> Any:
        try:
            return await read or empty
        except Exception:  # noqa: BLE001 — background, never worth the look
            return empty

    message = render(events, now, await text(mind_service._instructions_source(now), []),
                     await text(mind_service.load_playbook_document(), ""), await text(one_edward.run_lines(), []))
    try:
        said = await mind_service.background_look(LOOK_PROMPT, message, purpose=PURPOSE, timeout_s=TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 — the word list stands in; asked again later
        print(f"[notice] prep look failed ({type(exc).__name__}): asking again in half an hour")
        return None
    return parse(said, len(events))


async def candidates(events: Sequence[Any], now: datetime) -> List[Dict[str, Any]]:
    """The events he chose whose time has come, soonest first: ``{"event",
    "help"}``. Reads the new ones first, once each."""
    from services.event_ledger import record_event_now

    global _retry_at
    if not enabled():
        return []
    ahead = {event_ref(ev): ev for ev in sorted(events or (), key=lambda e: e.start) if ev.start > now}
    if not ahead:
        return []
    known = await _answers(list(ahead))
    new = [ref for ref in ahead if ref not in known][:MAX_EVENTS]
    if new and (_retry_at is None or now >= _retry_at):
        answers = await _ask([ahead[r] for r in new], now)
        _retry_at = now + RETRY_AFTER if answers is None else None
        for i, ref in enumerate(new, 1):
            if answers is None:
                break
            # One it left out counts as nothing to do: never asked every sweep.
            known[ref] = answers.get(i, [])
            await record_event_now(kind=KIND, source="sweep", ref_id=ref,
                                   outcome="prepare" if known[ref] else "nothing" if i in answers else "left_out",
                                   reason=ahead[ref].line(), detail={"passes": known[ref]})
    out = []
    for ref, ev in ahead.items():
        p = due(known.get(ref) or [], ev.start, now)
        if p is not None:
            out.append({"event": ev, "help": p.get("help") or ""})
    return out
