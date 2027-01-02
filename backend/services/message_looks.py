"""What he already made of the owner's messages, chat by chat.

Three parts of him read the same text: the noticer (does it matter to the owner?),
the missed-texts look (has he missed it?) and the pulse (what should his
surfaces show?). Apart, they can disagree: one judges a text private or not worth
raising while another pushes it to the lock screen. One Edward: what one
concluded, the next one knows. These are the conclusions, as facts, for any run
that reads the owner's messages; what it makes of them is its judgement.

Reads what is already recorded; no model.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, NamedTuple, Optional
from services.owner import owner_name

HOURS = 4.0
MAX_CHATS = 8
MAX_NOTICED = 3
CLAIM_CHARS = 160
WHY_CHARS = 200
_WENT = {"spoken": f"told {owner_name()}", "held": "waiting", "open": "being weighed", "dropped": "let go", "silent": "let go",
         "answered": "settled", "expired": "let go", "failed": "not finished", "shadow": "kept to yourself"}


class Looks(NamedTuple):
    lines: List[str]
    names: Dict[str, str]       # a chat's or sender's identifier -> what the owner calls it


def _short(text: Any, n: int) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= n else flat[:n - 1].rstrip() + "…"


def missed_words(answer: Any, clock: Any) -> str:
    """The missed-texts look's answer. Pure."""
    if answer.verdict == "later":
        return (f"{clock(answer.at)} looked whether they missed it: too soon to say"
                + (f", looking again at {clock(answer.again_at)}" if answer.again_at else ""))
    if answer.verdict == "missed":
        return f"{clock(answer.at)} they missed it, and Today shows it: {_short(answer.say, 100)}"
    return f"{clock(answer.at)} looked whether they missed it: nothing was waiting"


def chat_line(name: str, last: Any, answer: Optional[Any], noticed: List[Any], clock: Any) -> str:
    """One chat's conclusions. ``last`` is its newest text to the owner. Pure."""
    from services.noticing_service import _aware

    said: List[str] = []
    for n in noticed[:MAX_NOTICED]:
        why = _short(n.decision_reason, WHY_CHARS)
        said.append(f"{clock(_aware(n.created_at))} noticed “{_short(n.claim, CLAIM_CHARS)}”: {_WENT.get(n.status, n.status)}"
                    + (f" ({why})" if why and n.status != "spoken" else ""))
    if not noticed:
        said.append("read for what matters to them, nothing raised" if last.notification_batch_id else
                    "not read for what matters to them yet")
    if answer is not None:
        said.append(missed_words(answer, clock) + (" (before the newest text)" if answer.seen_at and
                                                    answer.seen_at < _aware(last.created_at) else ""))
    return f"{name} (newest {clock(_aware(last.created_at))}): " + "; ".join(said)


async def read(now: datetime, *, hours: float = HOURS) -> Looks:
    """The chats somebody wrote in during the last ``hours``, newest first."""
    from sqlalchemy import select

    from services import missed_texts
    from services.database import HeartbeatEventModel as E, NoticingModel as N, async_session
    from services.noticing_service import _clock, _naive

    since = _naive(now) - timedelta(hours=hours)
    async with async_session() as s:
        texts = (await s.execute(select(E).where(
            E.source == "imessage", E.chat_identifier.is_not(None), E.is_from_user.is_not(True),
            E.created_at >= since, E.created_at <= _naive(now)).order_by(E.created_at.desc()))).scalars().all()
        noticed = (await s.execute(select(N).where(N.chat_identifier.is_not(None), N.created_at >= since)
                                   .order_by(N.created_at.desc()))).scalars().all()
    names: Dict[str, str] = {}
    newest: Dict[str, Any] = {}
    for t in texts:
        newest.setdefault(t.chat_identifier, t)
        who = t.contact_name or t.display_label
        if who and t.sender:
            names.setdefault(t.sender, who)
        name = t.chat_name or (who if t.sender == t.chat_identifier else None)
        if name:
            names.setdefault(t.chat_identifier, name)
    answers = await missed_texts.answers(now)
    return Looks([chat_line(names.get(chat, chat), last, answers.get(chat),
                            [n for n in noticed if n.chat_identifier == chat], _clock)
                  for chat, last in list(newest.items())[:MAX_CHATS]], names)
