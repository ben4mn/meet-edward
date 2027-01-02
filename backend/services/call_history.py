"""His phone calls, for him to look through when he thinks one matters
(2026-12-25): ``messages(action="calls")``.

A tool, not a rule: every call, both ways: found by person, number or any words said on it, and
one of them whole with its transcript and what he learned.

He sees all of it whoever is asking, and each call says whose task it was: what
to tell whom is his to judge.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from services import call_service as cs
from services.owner import owner_name

LIST_DEFAULT = 10
LIST_MAX = 50
OWNERS = ("chat", "voice", "widget", "alexa", "ping_owner", "phone:owner")
SCAN_MAX = 1_000        # the newest calls looked through
FIELD_CHARS = 240
WHOLE = 10 ** 6         # one call is given whole; the loop caps a tool's result


def _flat(text: Any) -> str:
    return " ".join(str(text or "").split())


def _short(text: Any) -> str:
    t = _flat(text)
    return t if len(t) <= FIELD_CHARS else t[:FIELD_CHARS - 1].rstrip() + "…"


def _transcript(row: Dict[str, Any]) -> str:
    return cs.transcript_text(row.get("transcript_json"), WHOLE, str(row.get("id") or ""), row.get("asks_json"),
                              row.get("duration_s"))


def matches(row: Dict[str, Any], name: str, contact: str, query: str) -> bool:
    """Is it with ``contact`` (a number, a name, or somebody its goal or
    summary names) and does it hold every word of ``query``? Pure."""
    said = f"{row.get('goal') or ''} {row.get('summary') or ''}"
    if contact:
        digits = re.sub(r"\D", "", contact)
        if len(digits) >= 7:
            if re.sub(r"\D", "", str(row.get("to_number") or ""))[-10:] != digits[-10:]:
                return False
        elif contact.lower() not in f"{name} {said}".lower():
            return False
    if query:
        text = f"{name} {row.get('to_number') or ''} {cs._kind(row).replace('_', ' ')} {said} "
        text += f"{row.get('lesson') or ''} {row.get('error') or ''} {_transcript(row)}"
        return all(w in text.lower() for w in query.lower().split())
    return True


def _head(row: Dict[str, Any], name: str) -> str:
    number = str(row.get("to_number") or "a hidden number")
    way = "from" if row.get("direction") == cs.INBOUND else "to"
    ended = cs._kind(row).replace("_", " ")
    if row.get("duration_s"):
        ended += f", {cs.length_words(row['duration_s'])}"
    return (f"{cs._day(row.get('created_at'))}, {cs._local(row.get('created_at'))} · {way} "
            f"{f'{name} ({number})' if name else number} · {ended} · {str(row.get('id'))[:8]}")


def whose(row: Dict[str, Any]) -> str:
    """Whose task the call was. Pure."""
    if row.get("direction") == cs.INBOUND:
        return ""
    asked = cs._asked(row) or {}
    if asked.get("third_party"):
        return f"asked for by somebody other than {owner_name()}, in {asked.get('chat_name') or asked.get('chat_identifier') or '?'}"
    if asked or cs.asked_by_phone(row) or row.get("source") in OWNERS:
        return f"{owner_name()}'s task"
    return "your own doing"


def _facts(row: Dict[str, Any], cut: Any) -> List[str]:
    met = {True: "goal met", False: "goal not met"}.get(row.get("goal_met"))
    facts = [("whose", whose(row)), ("goal", row.get("goal")), ("why", row.get("reason")), ("what came of it", row.get("summary")),
             ("error", row.get("error")), ("your review", met), ("your lesson", row.get("lesson"))]
    return [f"  {label}: {cut(v)}" for label, v in facts if v]


async def _rows() -> List[Dict[str, Any]]:
    from sqlalchemy import select

    from services.database import CallModel, async_session

    async with async_session() as s:
        rows = (await s.execute(select(CallModel).order_by(CallModel.created_at.desc()).limit(SCAN_MAX)))\
            .scalars().all()
    return [cs._row_dict(r) for r in rows]


async def look(*, others: bool = False, contact: Optional[str] = None, query: Optional[str] = None,
               call_id: Optional[str] = None, limit: Optional[int] = None) -> Optional[str]:
    """The calls that match, newest first, or the one ``call_id`` names,
    whole; ``None`` for no such call. ``others``: somebody besides the owner reads
    what he answers in this turn, and the first line says so."""
    from services import call_answer

    rows = await _rows()
    cid = str(call_id or "").strip().lstrip("#").lower()
    if cid:
        rows = [r for r in rows if len(cid) >= 8 and str(r["id"]).lower().startswith(cid)]
        if len(rows) != 1:
            return None
    names = await cs.names_for([r["to_number"] for r in rows])

    def name(r: Dict[str, Any]) -> str:
        return f"{owner_name()}" if r.get("source") == call_answer.SOURCE_OWNER else names.get(str(r.get("to_number"))) or ""

    note = f"Somebody besides {owner_name()} reads your answer here; what to tell of whose task is yours to judge.\n" if others else ""
    if cid:
        [row] = rows
        said = _transcript(row)
        return note + "\n".join([_head(row, name(row)), *_facts(row, _flat),
                                 f"Transcript:\n{said}" if said else "No transcript came back."])

    found = [r for r in rows if matches(r, name(r), _flat(contact), _flat(query))]
    if not found:
        return f"No calls{' match that' if contact or query else ''}."
    n = max(1, min(int(limit or LIST_DEFAULT), LIST_MAX))
    lines = [f"Your phone calls, newest first ({min(n, len(found))} of {len(found)}; id= gives one whole, with its "
             "transcript):"]
    for r in found[:n]:
        lines += [f"- {_head(r, name(r))}", *_facts(r, _short)]
    return note + "\n".join(lines)
