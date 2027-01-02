"""Binding chat stand-downs.

When someone in a chat tells Edward to stay out, he records it himself (the
``stand_down`` tool, or ``messages(stand_down)``). A fresh ``@edward``
mention in that chat releases it (the mind path and the ping runner), and
so does expiry after 24 h. Stored in ``chat_standdowns``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from services.database import async_session

STANDDOWN_DURATION_HOURS = 24


async def record_standdown(chat_identifier: str, requested_by: Optional[str] = None) -> None:
    """Record (or refresh) a stand-down for a chat."""
    from services.database import ChatStanddownModel

    now = datetime.now(timezone.utc)
    async with async_session() as session:
        row = await session.get(ChatStanddownModel, chat_identifier)
        if row is None:
            row = ChatStanddownModel(chat_identifier=chat_identifier)
            session.add(row)
        row.requested_by = requested_by
        row.requested_at = now
        row.expires_at = now + timedelta(hours=STANDDOWN_DURATION_HOURS)
        row.released_at = None
        await session.commit()
    print(f"[Heartbeat] STAND-DOWN recorded for {chat_identifier} (by {requested_by or 'unknown'})")


async def get_active_standdown(chat_identifier: Optional[str]):
    """Active stand-down row for a chat, or None. Fails open to None — a DB
    hiccup must not wedge a cycle (worst case Edward is merely un-muted)."""
    if not chat_identifier:
        return None
    try:
        from services.database import ChatStanddownModel

        async with async_session() as session:
            row = await session.get(ChatStanddownModel, chat_identifier)
        if row is None or row.released_at is not None:
            return None
        expires = row.expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires is not None and expires <= datetime.now(timezone.utc):
            return None
        return row
    except Exception as exc:
        print(f"[Heartbeat] standdown lookup failed: {exc}")
        return None


async def release_standdown(chat_identifier: str) -> None:
    from services.database import ChatStanddownModel

    async with async_session() as session:
        row = await session.get(ChatStanddownModel, chat_identifier)
        if row is not None:
            row.released_at = datetime.now(timezone.utc)
            await session.commit()
    print(f"[Heartbeat] stand-down released for {chat_identifier} (re-invited)")
