"""Which Messages chat a texted ask came from.

Every text to Edward runs in a conversation of its own (``ping-<id>``), so
the owner's list held 43 rows for 9 chats. The phone shows one row per chat now,
and ``GET /api/conversations`` tells it which: ``asked_in``, one bounded query
over ``pings`` for the page's ids, with how many asks the whole chat has.

Names only, never a word of what was said.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import text as sql

OWNERS_CHAT = "Your chat with me"  # owner_direct: the owner's own chat with Edward
_NUMBER = re.compile(r"[0-9+()\-.\s]+")

# Names the address book gave, by handle. It is a file read per handle, and
# the list is read whenever the app comes to the front.
_names: Dict[str, str] = {}

_QUERY = """
WITH page AS (
  SELECT conversation_id, chat_identifier FROM pings
  WHERE conversation_id = ANY(:ids) AND chat_identifier IS NOT NULL
), chats AS (
  SELECT p.chat_identifier, count(*) AS asks, bool_or(p.is_group) AS is_group,
         bool_or(p.kind = 'owner_direct') AS owner,
         (array_agg(p.chat_name ORDER BY p.asked_at DESC) FILTER (WHERE p.chat_name <> ''))[1] AS chat_name,
         array_agg(p.sender_label ORDER BY p.asked_at DESC) FILTER (WHERE NOT p.from_owner) AS friends
  FROM pings p JOIN conversations c ON c.id = p.conversation_id
  WHERE p.chat_identifier IN (SELECT chat_identifier FROM page)
  GROUP BY p.chat_identifier
)
SELECT page.conversation_id, chats.*, m.chat_name AS mapped_name
FROM page JOIN chats USING (chat_identifier)
LEFT JOIN imessage_chat_conversations m USING (chat_identifier)
"""


def reset_for_tests() -> None:
    _names.clear()


def _name(value: Optional[str]) -> Optional[str]:
    """``value`` when it names somebody: not empty, not a number, not an email."""
    t = str(value or "").strip()
    return None if not t or "@" in t or _NUMBER.fullmatch(t) else t


def name_of(row: Dict[str, Any]) -> Optional[str]:
    """What the owner would call the chat, or None. A group nobody named goes by
    who asked in it and says it is a group: one friend's name alone would
    read as his own chat with them. Pure."""
    if row.get("owner"):
        return OWNERS_CHAT
    name = _name(row.get("chat_name")) or _name(row.get("mapped_name"))
    friends = list(dict.fromkeys(n for n in map(_name, row.get("friends") or []) if n))
    if name or not friends:
        return name
    if not row.get("is_group"):
        return friends[0]
    return "Group with " + " and ".join(f.split()[0] for f in friends[:2])


def _contact_name(handle: str) -> Optional[str]:
    """The owner's address book, read-only and never through Contacts.app."""
    from services.toolset import messaging

    return messaging._contact_name(handle)


async def _name_or_contact(row: Dict[str, Any]) -> Optional[str]:
    name, handle = name_of(row), str(row["chat_identifier"])
    if name or row.get("is_group"):
        return name
    if handle not in _names:
        found = await asyncio.to_thread(_contact_name, handle)
        if not found:
            return None
        _names[handle] = found
    return _names[handle]


async def asked_in(conversation_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """conversation id → ``{chat, name, is_group, asks}`` for the asks among
    them; an id with no ping is left out. ``asks`` counts the whole chat
    (what the owner deleted is not in it), so a page never undercounts."""
    ids: List[str] = [str(i) for i in conversation_ids]
    if not ids:
        return {}
    from services.database import async_session

    async with async_session() as session:
        rows = [dict(r._mapping) for r in (await session.execute(sql(_QUERY), {"ids": ids})).all()]
    known: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        chat = str(row["chat_identifier"])
        if chat not in known:
            known[chat] = {"chat": chat, "name": await _name_or_contact(row), "is_group": bool(row["is_group"]),
                           "asks": int(row["asks"])}
    return {str(r["conversation_id"]): known[str(r["chat_identifier"])] for r in rows}
