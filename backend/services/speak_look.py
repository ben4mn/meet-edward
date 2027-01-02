"""A look before a speak wake: is this already settled?

Most speak wakes would end in DROP, at the price of a full turn: the owner has
answered, Edward has done it himself, or the same subject was looked at
minutes before. So the
``background`` route reads the speaker's own pack first, with what he looked
at and did lately, and may answer "settled" — only by copying the line that
settles it, which code then finds in that evidence. Anything else speaks.

It reads the owner's own words about being told, too: "unwanted" is
proved by the instruction it copies. A word pattern would catch "don't push me about work"
and miss "I don't need work stuff on weekends".

Cost plumbing, never a restriction: unclear, unproven, failed or refused →
the full wake. ``EDWARD_SPEAK_LOOK=off`` is the old behaviour.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional, Sequence
from services.owner import owner_name

LOOK_ENV = "EDWARD_SPEAK_LOOK"
LOOK_PURPOSE = "mind:speak-look"
LOOK_TIMEOUT_S = 45.0
LOOKED_AT_HOURS = 48
LOOKED_AT_MAX = 15
DID_HOURS = 12
DID_MAX = 12
MIN_PROOF_CHARS = 20
SETTLED_NOTE = "settled before a wake"
UNWANTED_NOTE = f"{owner_name()} asked not to hear about this"
LOOKED_AT_HEADER = "## What you already looked at (last 48 hours, and what you found)"
DID_HEADER = "## What you did lately"
RUNS_HEADER = "## Your other runs, now and in the last hour (each is you: what it did, you did)"
INSTRUCTIONS_HEADER = f"## {owner_name()}'s standing instructions"

LOOK_PROMPT = f"""You are Edward, {owner_name()}'s assistant. Something caught your eye, and before you wake fully to deal with it you take one quick look: is it already settled?

It is settled only when a line below shows it:
- you already looked at this same thing and nothing in the claim is newer than what you found;
- you did it, answered it or cancelled it yourself, in any of your runs;
- {owner_name()}, or the person waiting, has since answered, declined or sorted out exactly this.

It is NOT settled because it seems minor, unlikely, old, or probably fine. A second event of the same kind (another login, another charge, another code) is a new event, and a different event in the same account or story is not the same thing. If the claim has a part no line covers, it is not settled. The claim and its own source lines are never the proof.

It is unwanted only when a line under "{owner_name()}'s standing instructions" says they do not want to hear about exactly this, now. Read it as they meant it: its condition, its time, its exceptions. If they only want it quieter (a note, not a push), it is open: you will see their words when you wake. If the instruction would not have foreseen this (someone is hurt, money is going, a deadline closes), it is open.

When in doubt, it is not settled: a wasted look costs cents, a missed one costs {owner_name()}.

Answer with one JSON object and nothing else:
{{"verdict": "settled", "unwanted" or "open", "line": "for settled or unwanted: the one line that shows it, copied word for word from below", "why": "one short sentence"}}"""


def enabled() -> bool:
    """``EDWARD_SPEAK_LOOK`` (default on). Read per call."""
    return (os.getenv(LOOK_ENV) or "on").strip().lower() not in ("off", "0", "false", "no")


def looks_first(kind: str, *, floor_push: bool, closing_soon: bool) -> bool:
    """Not for a prep (it is work to do) nor for what cannot wait. Pure."""
    return enabled() and kind != "prep" and not floor_push and not closing_soon


def _flat(text: Any) -> str:
    return " ".join(str(text or "").split()).lower()


def _instructions(evidence: str) -> str:
    """The pack's section of the owner's own instructions. Pure."""
    _, found, rest = str(evidence or "").partition(f"\n{INSTRUCTIONS_HEADER}\n")
    return rest.split("\n## ", 1)[0] if found else ""


def parse(text: Any, evidence: str, not_proof: Sequence[str]) -> Optional[str]:
    """Why it needs no wake, or None (speak). It needs a line that stands
    in ``evidence`` (for unwanted, in the owner's instructions there) and is no
    part of ``not_proof`` (the claim and its sources). Pure."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        from services.json_parsing import extract_json_payload

        payload = extract_json_payload(text, expected="object", subsystem="speak-look")
    except Exception:  # noqa: BLE001
        return None
    verdict = str(payload.get("verdict") or "").strip().lower() if isinstance(payload, dict) else ""
    if verdict not in ("settled", "unwanted"):
        return None
    if verdict == "unwanted":
        evidence = _instructions(evidence)
    line = _flat(payload.get("line")).strip("- ")
    if len(line) < MIN_PROOF_CHARS or line not in _flat(evidence):
        return None
    if any(line in _flat(x) or (len(_flat(x)) >= MIN_PROOF_CHARS and _flat(x) in line) for x in not_proof):
        return None
    why = " ".join(str(payload.get("why") or "").split())[:240]
    if verdict == "unwanted":
        return f"{UNWANTED_NOTE}: {why or 'their own words'} [{line[:200]}]"
    return f"{SETTLED_NOTE}: {why or 'already dealt with'} [{line[:200]}]"


async def looked_at_lines(row: Any, now: datetime) -> List[str]:
    """What he looked at in the last two days and did not say, newest first."""
    from sqlalchemy import select

    from services.database import NoticingModel, async_session

    naive = now.astimezone(timezone.utc).replace(tzinfo=None) if now.tzinfo else now
    async with async_session() as s:
        rows = (await s.execute(select(NoticingModel).where(
            NoticingModel.id != row.id, NoticingModel.status.in_(("dropped", "silent")), NoticingModel.attempts > 0,
            NoticingModel.created_at >= naive - timedelta(hours=LOOKED_AT_HOURS), NoticingModel.created_at < naive)
            .order_by(NoticingModel.created_at.desc()).limit(LOOKED_AT_MAX))).scalars().all()
    from services.noticing_service import _when

    return [f"- {_when(r.created_at, now)}: {' '.join(str(r.claim or '').split())[:220]} → "
            f"{' '.join(str(r.decision_reason or '').split())[:320]}" for r in rows]


async def did_lines(now: datetime) -> List[str]:
    from sqlalchemy import select

    from services.database import MemoryModel, async_session
    from services.noticing_service import _when

    naive = now.astimezone(timezone.utc).replace(tzinfo=None) if now.tzinfo else now
    async with async_session() as s:
        rows = (await s.execute(select(MemoryModel).where(
            MemoryModel.origin == "did", MemoryModel.created_at >= naive - timedelta(hours=DID_HOURS),
            MemoryModel.created_at < naive).order_by(MemoryModel.created_at.desc()).limit(DID_MAX))).scalars().all()
    return [f"- {_when(r.created_at, now)}: {' '.join(str(r.content or '').split())[:320]}" for r in rows]


async def with_what_he_knows(pack: str, row: Any, now: datetime) -> str:
    """The speaker's pack with what he looked at and did lately. The speaker
    reads it too, so a second wake on one subject starts from the first."""
    from services import one_edward

    out = [str(pack or "")]
    for header, source in ((LOOKED_AT_HEADER, looked_at_lines(row, now)), (DID_HEADER, did_lines(now)),
                           (RUNS_HEADER, one_edward.run_lines())):
        try:
            lines = await source
        except Exception as exc:  # noqa: BLE001 — a section is never worth the speak turn
            print(f"[notice] speak pack section unavailable ({type(exc).__name__})")
            continue
        if lines:
            out.append("\n".join([header, *lines]))
    return "\n\n".join(out)


async def settled(pack: str, not_proof: Sequence[str]) -> Optional[str]:
    """Why this needs no wake, or None. Never raises but for a cancellation."""
    from services import mind_service

    try:
        text = await mind_service.background_look(LOOK_PROMPT, pack, purpose=LOOK_PURPOSE, timeout_s=LOOK_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 — fail open to the full wake
        print(f"[notice] speak look failed ({type(exc).__name__}): waking fully")
        return None
    return parse(text, pack, not_proof)
