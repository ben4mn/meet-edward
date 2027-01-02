"""First words: the line Edward writes before his first tool goes into the
chat while he works, as an ``ack``.

An ask that takes tools can take ten seconds or more, and until the answer the
chat shows nothing. When Edward writes a line
before his first tool call it goes out at once; when he writes none, nothing
does. He decides (``prompt.OWNERS_OWN``): no timer, no canned line, no extra
model call. Friends' pings too, where he must answer and the
work takes minutes (``prompt.FRIENDS_WAIT``).

An ack is never the answer. An "On it" sent with the send tool would close the
ping, and a turn that then died would never be answered. So this line is sent by the harness
and marked: the outcome rules and the ledger pass over an ``ack``
(``outcomes.answering_send``, ``store.answered_in_ledger``,
``loop_close.reported_since``), and the row's note carries it from before it is
posted, so recovery tells its chat.db row from an answer and a retry sends no
second one (``said``).

One ``FirstWords`` per turn, in the ping's shared context
(``ctx["first_words"]``): the tool loop calls ``before_tool``, the send tool
and the runner ask ``answers`` before anything else goes into the chat.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

NOTE = "first words: "
# One line. Anything longer is an answer, or thinking aloud, and stays in the
# turn as text before a tool always did. (Sonnet 5.5 and 5.6 send a note longer than
# a sentence or two as a thinking block, not as text, so it is never seen here.)
MAX_CHARS = 240


def said(row: Dict[str, Any]) -> str:
    """The line this ping already has in its chat, from its note; "" when none."""
    return str(row.get("note") or "").partition(NOTE)[2]


class FirstWords:
    def __init__(self, row: Dict[str, Any], ctx: Dict[str, Any]):
        self._row, self._ctx = row, ctx
        self._open = True
        self._task: Optional[asyncio.Task] = None
        self.text = ""  # the line of this turn, as he wrote it

    def before_tool(self, text: str, *, answering: bool = False) -> None:
        """His first tool starts, and ``text`` is what he wrote before it.
        ``answering``: the same response already answers the chat. Only the
        first call counts: whatever he writes later stays in the turn. A
        retry's line does not go: the chat has one."""
        from services.pings import delivery

        line = str(text or "").strip()
        was_open, self._open = self._open, False
        if (not was_open or answering or not line or "\n" in line or len(line) > MAX_CHARS
                or not delivery.postable(line)):
            return
        self.text = text
        if not said(self._row):
            self._task = asyncio.create_task(self._send(line))

    async def _send(self, line: str) -> None:
        from services.pings import delivery, store

        self._row["note"] = NOTE + line
        await store.mark(int(self._row["id"]), note=self._row["note"])
        await delivery.ack(self._row, line, ctx=self._ctx)

    async def answers(self, text: Optional[str]) -> Optional[Dict[str, Any]]:
        """Before ``text`` goes into the chat as the answer: waits until the
        line has landed, so nothing overtakes it. When ``text`` is that very
        line it is there already: its send counts as the answer, and is
        returned."""
        from services import imessage_sent

        self._open = False  # nothing goes out early once he answers
        if self._task is None:
            return None
        await asyncio.wait({self._task})
        sent = next((s for s in self._ctx["sends"] if s.get("purpose") == "ack" and s.get("ok")), None)
        if sent is None or imessage_sent.normalize(text) != imessage_sent.normalize(self.text):
            return None
        sent["purpose"] = "tool"
        return sent


async def before_send(chat: Optional[str], text: str) -> Optional[Dict[str, Any]]:
    """The send tool, before ``text`` goes into ``chat``: ``answers`` for the
    ping whose chat this is. The transport's result when it is there already."""
    from services.pings import hooks

    ctx = hooks.current_ping()
    first = (ctx or {}).get("first_words")
    if first is None or not hooks.same_chat(ctx, chat):
        return None
    sent = await first.answers(text)
    return {"success": True, "confirmed": sent.get("rowid") is not None} if sent else None
