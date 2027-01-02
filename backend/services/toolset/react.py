"""``react`` — an emoji on one of the owner's messages in the chat with Edward.
His to use when he feels like it: ``services/reactions.py``."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langchain_core.tools import tool

from services import reactions
from services.toolset import policy as policy_mod
from services.toolset.result import ToolFailure
from services.owner import owner_doc, owner_name

# Turns whose question is one of the owner's messages in the app.
HERE_SOURCES = frozenset({"chat", "voice", "widget"})
IN_MESSAGES = (f"this chat is in Messages, and react marks {owner_name()}'s messages in your own app. A tapback there takes the "
               "Messages app itself")

# What the last call did, for the stream to show at once (as ``plan`` does).
_pending: Dict[str, List[Dict[str, Any]]] = {}


def take_events(conversation_id: str) -> List[Dict[str, Any]]:
    return _pending.pop(conversation_id, [])


async def react_impl(emoji: str, to: Optional[str] = None, remove: Any = False) -> str:
    mark = reactions.one_emoji(emoji)
    if mark is None:
        raise ToolFailure(f"emoji must be one emoji, not {str(emoji)[:40]!r}")
    turn = reactions.current_turn()
    policy = policy_mod.current_policy()
    here = turn is not None and turn.source in HERE_SOURCES
    words = (to or "").strip()
    mine: List[Any] = []
    if here:
        mine = reactions.owners_messages(turn.messages)
        found = (turn.conversation_id, reactions.holding(mine, words) if words else mine[-1] if mine else None)
        if found[1] is None:
            found = await reactions.find_owners(words) if words else None
    elif policy.source in policy_mod.PING_SOURCES and not words:
        raise ToolFailure(IN_MESSAGES)
    elif not words:
        raise ToolFailure(f"this turn did not come from {owner_name()}'s message in the app: give `to`, a few words of the "
                          "message you mean")
    else:
        found = await reactions.find_owners(words)
    if not found or found[1] is None:
        raise ToolFailure(f"none of {owner_name()}'s recent messages in the app says {words[:60]!r}")
    cid, message = found
    off = remove in (True, "true", "True", 1, "1")
    said = reactions.words_of(message)
    await reactions.put(conversation_id=cid, message_id=message.id, by=reactions.EDWARD, emoji=mark, on=not off,
                        role="user", said=said)
    if turn is not None and cid == turn.conversation_id:
        _pending.setdefault(cid, []).append({"message_id": message.id, "emoji": mark, "by": reactions.EDWARD,
                                             "on": not off})
    if off:
        return f"Took {mark} off {owner_name()}'s “{reactions.quote(said)}”."
    # Asked for an emoji and no words, he would otherwise write the same emoji again.
    alone = here and turn.source == "chat" and mine and message is mine[-1]
    return (f"{mark} is on {owner_name()}'s “{reactions.quote(said)}”."
            + (" They see it there; if that says it all, end your turn with no text." if alone else ""))


@tool
@owner_doc
async def react(emoji: str, to: Optional[str] = None, remove: bool = False) -> str:
    """Put an emoji on one of {OWNER}'s messages in your app, the way friends do: any emoji, when you feel like it, never
    because you should. With words after it or, in a chat, on its own: a reaction can be the whole answer.
    to: a few words of the message you mean; empty is the one you are answering. remove=true takes it back."""
    return await react_impl(emoji=emoji, to=to, remove=remove)
