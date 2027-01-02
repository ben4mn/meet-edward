"""Emoji reactions on the messages of the owner's chats with Edward, both ways.

Edward's is a tool (``toolset/react.py``) he uses when he feels
like it; nothing asks him to, and in the app a reaction may be his whole answer
(``tool_loop``). The owner's is a tap (``PUT /api/conversations/{id}/reactions``). It
starts no turn: it is a fact Edward sees the next time he is awake, in that
chat (:func:`turn_line`), in a wake's pack (:func:`pack_lines`) and when he
looks back (``memory(action="history", kind="reactions")``). What it means is
Edward's to read. It is never a grade he asked for.

A row names its message by the id the checkpoint keeps it under, with the first
words of it, so a line can quote it after the thread was trimmed.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from services.owner import owner_name

logger = logging.getLogger(__name__)

OWNER, EDWARD = "owner", "edward"
MAX_CODEPOINTS = 12         # a family with skin tones is one emoji and eleven of these
QUOTE_STORED = 200
QUOTE_SHOWN = 80
IN_A_TURN = 8               # the newest, on a chat's own line
IN_A_PACK = 6
PACK_HOURS = 24
THREADS_BACK = 12           # the chats a turn outside one looks for his message in
THREADS_DAYS = 14


@dataclass(frozen=True)
class Turn:
    """The chat turn that is running: where, whose, and what it holds (its own
    question is not in the checkpoint until it ends)."""
    conversation_id: str
    source: Optional[str]
    messages: Sequence[Any]


_turn: ContextVar[Optional[Turn]] = ContextVar("reactions_turn", default=None)


def note_turn(conversation_id: str, source: Optional[str], messages: Sequence[Any]) -> None:
    _turn.set(Turn(conversation_id, source, messages))


def current_turn() -> Optional[Turn]:
    return _turn.get()


# ------------------------------------------------------------------ pure --

def one_emoji(value: Any) -> Optional[str]:
    """``value`` when it is one emoji, else None. Words, two emoji and plain
    punctuation are not."""
    text = str(value or "").strip()
    if not text or len(text) > MAX_CODEPOINTS:
        return None
    seen = 0
    joined = False
    flag = False            # the first half of a flag is waiting for its second
    for ch in text:
        cp = ord(ch)
        if cp == 0x200D:
            if not seen or joined:
                return None
            joined = True
        elif cp in (0xFE0E, 0xFE0F, 0x20E3) or 0x1F3FB <= cp <= 0x1F3FF or 0xE0020 <= cp <= 0xE007F:
            if not seen:    # a variation, a skin tone, a tag: only after something
                return None
        elif 0x1F1E6 <= cp <= 0x1F1FF:
            seen += 0 if flag else 1
            flag = not flag
        elif unicodedata.category(ch) in ("So", "Sm") or cp in (0x203C, 0x2049, 0x3030, 0x303D) \
                or (ch in "0123456789#*" and text.endswith("\u20e3")):
            if cp < 0x80 and not text.endswith("\u20e3"):
                return None
            seen += 0 if joined else 1
            joined = False
        else:
            return None
        if seen > 1:
            return None
    return text if seen == 1 and not joined and not flag else None


def words_of(message: Any) -> str:
    """What a message says, flat: no media, no interface he drew, no pack."""
    from services import answer_ui
    from services.message_text import content_text

    text = answer_ui.without_ui(content_text(getattr(message, "content", message)))
    return " ".join(text.split())


def quote(text: str, n: int = QUOTE_SHOWN) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= n else flat[:n - 1].rstrip() + "…"


def owners_messages(messages: Sequence[Any]) -> List[Any]:
    """The messages in a thread that the owner wrote, oldest first."""
    from services.graph.history_window import is_scaffolding
    from services.trigger_detection import detect_trigger

    return [m for m in messages or () if getattr(m, "type", "") == "human" and not is_scaffolding(m)
            and not detect_trigger(words_of(m))[0] and not words_of(m).startswith("[WAKE:")]


def _plain(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower().replace("’", "'").replace("'", "")).strip()


def holding(messages: Sequence[Any], words: str) -> Optional[Any]:
    """The newest of ``messages`` that says ``words``."""
    wanted = _plain(words)
    return next((m for m in reversed(list(messages)) if wanted and wanted in _plain(words_of(m))), None)


def line(row: Any, *, chat: Optional[str] = None) -> str:
    """"The owner put ❤️ on your “Booked for 7…” (Thu 2:05 pm)"."""
    from services import outcomes

    who, whose = (f"{owner_name()}", "your" if row.role == "assistant" else "their own") if row.by == OWNER else ("you", "their")
    on = f"“{quote(row.said)}”" if row.said else "message"
    where = f' in "{quote(chat, 60)}"' if chat else ""
    return f"{who} put {row.emoji} on {whose} {on}{where} ({outcomes._when(outcomes._aware(row.created_at))})"


# ------------------------------------------------------------------- I/O --

def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def put(*, conversation_id: str, message_id: str, by: str, emoji: str, on: bool = True,
              role: str = "assistant", said: str = "") -> None:
    """Add or take back one reaction. The same one twice is one."""
    from sqlalchemy import delete
    from sqlalchemy.dialects.postgresql import insert

    from services.database import MessageReactionModel as R, async_session

    key = {"conversation_id": conversation_id, "message_id": message_id, "by": by, "emoji": emoji}
    async with async_session() as s:
        if on:
            await s.execute(insert(R).values(**key, role=role, said=quote(said, QUOTE_STORED), created_at=_now())
                            .on_conflict_do_nothing(index_elements=list(key)))
        else:
            await s.execute(delete(R).where(*(getattr(R, k) == v for k, v in key.items())))
        await s.commit()


async def _rows(*where: Any, most: int = 500) -> List[Any]:
    """Newest first."""
    from sqlalchemy import select

    from services.database import MessageReactionModel as R, async_session

    async with async_session() as s:
        return list((await s.execute(select(R).where(*where).order_by(R.created_at.desc()).limit(most))).scalars().all())


async def on_messages(conversation_id: str) -> Dict[str, List[Dict[str, str]]]:
    """message id → its reactions, in the order they were put, as the apps draw
    them. Empty when they cannot be read: the thread still opens."""
    from services.database import MessageReactionModel as R

    out: Dict[str, List[Dict[str, str]]] = {}
    try:
        for r in reversed(await _rows(R.conversation_id == conversation_id)):
            out.setdefault(r.message_id, []).append({"emoji": r.emoji, "by": r.by})
    except Exception as exc:  # noqa: BLE001
        logger.warning("reactions of %s could not be read: %s", conversation_id, type(exc).__name__)
    return out


async def forget_chat(conversation_id: str) -> None:
    """Its reactions go with a deleted conversation."""
    from sqlalchemy import delete

    from services.database import MessageReactionModel as R, async_session

    async with async_session() as s:
        await s.execute(delete(R).where(R.conversation_id == conversation_id))
        await s.commit()


async def saved_messages(conversation_id: str) -> List[Any]:
    from services.graph import get_graph

    state = await (await get_graph()).aget_state({"configurable": {"thread_id": conversation_id}})
    return list((state.values or {}).get("messages") or []) if state else []


def opening_id(conversation_id: str) -> str:
    """The id of the words Edward opened a thread with, the same before the
    first reply checkpoints them and after."""
    return f"opening-{conversation_id}"


async def find(conversation_id: str, message_id: str) -> Optional[Tuple[str, str]]:
    """(role, words) of a message of this conversation, or None."""
    for m in await saved_messages(conversation_id):
        if getattr(m, "id", None) == message_id and getattr(m, "type", "") in ("human", "ai"):
            return ("assistant" if m.type == "ai" else "user"), words_of(m)
    if message_id == opening_id(conversation_id):
        from services.conversation_service import get_conversation

        row = await get_conversation(conversation_id)
        if row is not None and (row.initial_message or "").strip():
            return "assistant", quote(row.initial_message, QUOTE_STORED)
    return None


async def find_owners(words: str) -> Optional[Tuple[str, Any]]:
    """(conversation id, message): the newest of the owner's messages in his chats of
    the last two weeks that says ``words``."""
    from sqlalchemy import func, select

    from services import recent_self
    from services.database import TurnLogModel as T, async_session

    async with async_session() as s:
        threads = (await s.execute(
            select(T.conversation_id).where(T.source.in_(recent_self.OWNERS_THREADS), T.conversation_id.is_not(None),
                                            T.started_at >= _now() - timedelta(days=THREADS_DAYS))
            .group_by(T.conversation_id).order_by(func.max(T.started_at).desc()).limit(THREADS_BACK))).scalars().all()
    for cid in threads:
        found = holding(owners_messages(await saved_messages(cid)), words)
        if found is not None and getattr(found, "id", None):
            return cid, found
    return None


async def turn_line(conversation_id: Optional[str]) -> str:
    """The reactions in this chat, for a turn in it. "" without any."""
    from services.database import MessageReactionModel as R

    if not conversation_id:
        return ""
    try:
        rows = await _rows(R.conversation_id == str(conversation_id), most=IN_A_TURN)
    except Exception as exc:  # noqa: BLE001 — never costs a turn
        logger.warning("reactions line skipped: %s", type(exc).__name__)
        return ""
    return f"\nReactions in this chat, oldest first: {'; '.join(line(r) for r in reversed(rows))}." if rows else ""


async def owners(since: datetime, most: int = 500) -> List[Tuple[datetime, str]]:
    """The owner's reactions since ``since`` (aware), newest first: (when, line)."""
    from sqlalchemy import select

    from services import outcomes
    from services.database import ConversationModel as C, MessageReactionModel as R, async_session

    rows = await _rows(R.by == OWNER, R.created_at >= outcomes._naive(since), most=most)
    if not rows:
        return []
    async with async_session() as s:
        titles = dict((await s.execute(select(C.id, C.title).where(
            C.id.in_({r.conversation_id for r in rows})))).tuples().all())
    return [(outcomes._aware(r.created_at), line(r, chat=titles.get(r.conversation_id))) for r in rows]


async def pack_lines(now: datetime) -> List[str]:
    return [text for _, text in await owners(now - timedelta(hours=PACK_HOURS), IN_A_PACK)]
