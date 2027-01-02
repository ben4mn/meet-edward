"""
Session briefing service for Edward: what he did these last two days, split at
the owner's last conversation, so a chat or a spoken turn starts knowing it.

The lines are
``services/recent_self.py``'s, and they are for the owner alone (``READERS``).
"""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

from sqlalchemy import func, or_, select

from services import recent_self, timezone_utils
from services.database import (
    async_session,
    ConversationModel,
    TurnLogModel,
)

logger = logging.getLogger(__name__)

# The turns that get it: the owner in one of his own threads. Not a friend's ping,
# the household's panel or speaker, another agent, or his own wakes.
READERS = recent_self.OWNERS_THREADS
# A thread picked up again after this much silence is a new conversation.
SITTING = timedelta(hours=3)


async def get_last_conversation_end(exclude_conversation_id: str) -> Optional[datetime]:
    """When the owner last talked to him before this conversation, naive UTC: his
    newest turn in any other thread, or the newest here that a ``SITTING`` of
    silence followed. Being that old was once enough, and in a thread they had
    written in all afternoon it said "4h ago". A thread older than
    the turn log is dated by its own last update."""
    next_at = func.lead(TurnLogModel.started_at, 1, timezone_utils.utcnow_naive()).over(
        partition_by=TurnLogModel.conversation_id, order_by=TurnLogModel.started_at)
    owners = select(TurnLogModel.conversation_id, TurnLogModel.started_at, next_at.label("next_at")).where(
        TurnLogModel.source.in_(READERS)).subquery()
    turns = select(func.max(owners.c.started_at)).where(
        or_(owners.c.conversation_id != exclude_conversation_id, owners.c.next_at >= owners.c.started_at + SITTING))
    threads = select(func.max(ConversationModel.updated_at)).where(
        ConversationModel.source == "user", ConversationModel.id != exclude_conversation_id)
    async with async_session() as session:
        for newest in (turns, threads):
            row = (await session.execute(newest)).scalar_one_or_none()
            if row:
                return row.replace(tzinfo=None) if row.tzinfo else row
    return None


def _format_time_ago(dt: datetime) -> str:
    """Format a datetime as a human-readable 'time ago' string."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = timezone_utils.now_utc() - dt
    hours = delta.total_seconds() / 3600
    if hours < 1:
        minutes = int(delta.total_seconds() / 60)
        return f"{minutes}m ago"
    elif hours < 24:
        return f"{int(hours)}h ago"
    else:
        days = int(hours / 24)
        return f"{days}d ago"


async def generate_briefing(conversation_id: str) -> Optional[str]:
    """What he did lately, for a turn of the owner's in this thread. ``None`` when he
    did nothing. Under a second (``recent_self.SOURCE_S``)."""
    (items, cut, missed), last = await asyncio.gather(
        recent_self.recent_self_items(recent_self.OWNER, exclude=conversation_id),
        recent_self.within(get_last_conversation_end(conversation_id), None))
    if not items and not missed:
        return None
    ago = f" ({_format_time_ago(last)})" if last else ""
    since = [i.line() for i in items if last is None or i.at > last.replace(tzinfo=timezone.utc)]
    before = [i.line() for i in items[len(since):]]
    out = [f"## Since Your Last Conversation{ago}:", *(since or ([] if missed else ["- nothing new"])),
           *([missed] if missed else [])]
    if before:
        out += ["Before that:", *before]
    if cut:
        out.append(cut)
    if last and last < timezone_utils.utcnow_naive() - timedelta(hours=recent_self.HOURS):
        out.append("(Only the last two days are listed.)")
    return "\n".join(out)


# ------------------------------------------------------------- by voice --
# A spoken turn never waits for it (it was part of 2 s of silence
# before the first word). ``voice_ws`` has it made when the owner opens the
# microphone and again as he talks; the turn takes what is there. Ages are by
# the host's clock.

REMAKE_S = 30
KEEP_S = 15 * 60
_made: Dict[str, Tuple[float, str]] = {}
_making: Dict[str, "asyncio.Task[None]"] = {}


def _age(conversation_id: str) -> float:
    return time.monotonic() - _made.get(conversation_id, (float("-inf"), ""))[0]


def warm(conversation_id: str) -> None:
    """Make this thread's briefing in the background, unless one is being made
    or is seconds old."""
    if conversation_id in _making or _age(conversation_id) < REMAKE_S:
        return

    async def make() -> None:
        try:
            text = await generate_briefing(conversation_id) or ""
            for old in [c for c in _made if _age(c) > KEEP_S]:
                del _made[old]
            _made[conversation_id] = (time.monotonic(), text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("session briefing not made for voice: %s", type(exc).__name__)
        finally:
            _making.pop(conversation_id, None)

    _making[conversation_id] = asyncio.create_task(make())


def ready(conversation_id: str) -> str:
    """The briefing already made for this thread, or ``""``. Never waits."""
    return _made[conversation_id][1] if _age(conversation_id) < KEEP_S else ""
