"""Type to him on the stage (2026-12-20).

On ``/screen`` a key pressed opens a small field, and what the owner
types there is their own turn — ``turn_source="chat"``, so the owner's policy
(``owner_asked``), their spend, the reply check — run as a detached turn
(``chat_detached.start_owner_turn``) in the screen's own thread, which the
page keeps and sends back each time. ``POST /api/screen/ask`` answers 202:
the tunnel gives up at 100 s.

The stage stays the stage: no reply card. The answer is said on the
screen in his lane (``screen_service.say``, aloud — the owner asked in the room,
and the page's speak-aloud setting still decides), short and plain
(``line_for``); the whole answer is in the thread. Nobody is pushed — the owner
is at the screen (``on_end`` replaces the "Edward — done" push). While the
turn runs its thinking shows on the stage like a wake's
(``screen_thoughts.ON_SCREEN``).
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Tuple

logger = logging.getLogger(__name__)

MAX_ASK_CHARS = 4_000
SAID_BY = "owner_screen"
# A turn that broke: honest, and where the rest is.
UNFINISHED_LINE = "I couldn't finish that. What I have is in our chat."
# An answer with nothing sayable in it (only a table, a secret…).
IN_THE_CHAT_LINE = "It's in our chat."


def line_for(answer: str, outcome: str = "done") -> str:
    """What he says on the screen for ``answer``: its first paragraphs as
    plain speech, at most a line's 240 characters (cut at a word); never a
    tool call written as text, never a secret (``IN_THE_CHAT_LINE``)."""
    from services import screen_service
    from services.voice.sentence_feed import strip_for_speech

    if outcome in ("failed", "stopped"):
        return UNFINISHED_LINE
    try:
        from services import tool_markup

        answer = tool_markup.safe_reply(answer, "")
    except Exception:  # noqa: BLE001 — unsure is not safe to show
        answer = ""
    paragraphs = [p for p in (answer or "").split("\n\n") if p.strip()]
    spoken = ""
    for para in paragraphs:
        flat = strip_for_speech(para)
        if not flat:
            continue
        spoken = f"{spoken} {flat}".strip() if spoken else flat
        if len(spoken) >= screen_service.MAX_LINE_CHARS:
            break
    if not spoken:
        return IN_THE_CHAT_LINE
    try:
        from services import secret_scan

        _redacted, kinds = secret_scan.redact_secrets(spoken, secret_scan.known_secrets())
    except Exception:  # noqa: BLE001
        kinds = ["unknown"]
    if kinds:
        return IN_THE_CHAT_LINE
    return screen_service.cut_at_word(" ".join(spoken.split()), screen_service.MAX_LINE_CHARS)


async def _say_answer(run: Any) -> None:
    """The turn ended with nobody's stream reading it: he says it on the stage."""
    from services import screen_service

    await screen_service.say(line_for(run.answer, run.outcome), aloud=True, by=SAID_BY)


async def ask(text: Any, conversation_id: Optional[str] = None, *,
              client_message_id: Optional[str] = None) -> Tuple[Any, str]:
    """Start the owner's typed words as their own turn in the screen's thread.
    ``(run, status)`` as ``chat_detached.start_owner_turn`` gives it.
    ValueError for nothing to say."""
    from services import chat_detached, screen_thoughts

    message = str(text or "").strip()[:MAX_ASK_CHARS]
    if not message:
        raise ValueError("there was nothing to say")
    token = screen_thoughts.ON_SCREEN.set(True)
    try:
        return await chat_detached.start_owner_turn(
            message, (conversation_id or "").strip() or None,
            client_message_id=chat_detached.clean_client_id(client_message_id),
            on_end=_say_answer,
        )
    finally:
        screen_thoughts.ON_SCREEN.reset(token)


async def settled(conversation_id: str) -> None:
    """Wait for the thread's screen turns to end and be said (tests, tools)."""
    import asyncio

    from services import chat_detached

    run = chat_detached.current(conversation_id)
    if run is not None and run.task is not None and not run.task.done():
        await asyncio.wait({run.task})
