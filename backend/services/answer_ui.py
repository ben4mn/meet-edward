"""An answer that is an interface.

Edward could already build small pages (``~/edward-home/widgets``), but in
chat he answered in text. Now a fenced ``ui`` block in his answer is drawn
live where the owner reads it, while he is still writing it
(``frontend/components/chat/AnswerUi.tsx``, ``public/edward-ui.html``).

It is part of the answer, not a tool: no extra model call, and it streams.
When to use it is his call. What the code owns is the fact he can't know:
whether the client the owner is writing from draws these blocks. A client that does
says so on each message (``X-Edward-Draws: ui``), and only then is he told —
a text, a call, the screen or an older app never shows the owner raw HTML.
"""

from __future__ import annotations

import re
from services.owner import owner_name

HEADER = "x-edward-draws"

# Per-turn (after the cached prompt), about 200 tokens.
LINE = (
    f"\n\nWhere {owner_name()} is reading, a ```ui block in your answer is drawn as a live interface while you write it. It is "
    "yours to use when seeing or touching something beats reading about it; when words are enough, use words.\n"
    "Inside it, HTML with inline <style> and <script> (scripts run when the block closes). Plain tags already look "
    "right in light and dark, on a phone (about 350 px) and a desktop, so write little CSS: every line is a wait. "
    "Also there: .card .row .grid .big .muted .pill, button.primary, and var(--text|muted|surface|border|accent|ok|"
    "warn|bad|info). No network but https images, so put the data in. edward.send(\"…\") on a tap says it to you "
    f"as {owner_name()}; a link opens. It is as tall as its content. Read aloud and notifications skip it, so lead with a line of words."
)

_BLOCK = re.compile(r"^[ \t]*(`{3,}|~{3,})ui[ \t]*\n.*?(?:^[ \t]*\1[ \t]*$|\Z)", re.MULTILINE | re.DOTALL)


def drawn_by(headers) -> bool:
    """Whether the client that sent this request draws ``ui`` blocks."""
    return "ui" in re.split(r"[,\s]+", str(headers.get(HEADER) or "").lower())


def line(draws_ui: bool) -> str:
    return LINE if draws_ui else ""


def without_ui(text: str, instead: str = "") -> str:
    """``text`` with each interface replaced by ``instead``: for a reader
    that wants his words (a notification, memory extraction)."""
    return _BLOCK.sub(lambda _m: instead, text) if text and "ui" in text else text
