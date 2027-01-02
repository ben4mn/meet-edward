"""The text a background model call reads from a conversation. Pure.

A plain ``str(content)`` on a message carrying an inline image puts the
image's base64 into the prompt, hundreds of thousands of tokens of it. Every
background prompt built from messages goes through ``format_conversation``:
text blocks only (an image is ``[image]``, a PDF ``[document]``), each message
clipped, the whole capped keeping the newest lines.
"""

from __future__ import annotations

from typing import Any, Iterable

from services import answer_ui

MESSAGE_MAX_CHARS = 4_000
CONVERSATION_MAX_CHARS = 24_000
_CLIP = " …[clipped]"

_PLACEHOLDERS = {
    "image": "[image]",
    "image_url": "[image]",
    "input_image": "[image]",
    "document": "[document]",
    "file": "[file]",
    "input_file": "[file]",
}
_TEXT_TYPES = (None, "text", "input_text", "output_text")


def content_text(content: Any) -> str:
    """A message's content as text: strings and text blocks kept, media named,
    anything else (tool calls, thinking, unknown blocks) left out."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        content = [content]
    if isinstance(content, (list, tuple)):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                kind = block.get("type")
                if kind in _PLACEHOLDERS:
                    parts.append(_PLACEHOLDERS[kind])
                elif kind in _TEXT_TYPES and isinstance(block.get("text"), str):
                    parts.append(block["text"])
        return "\n".join(p for p in parts if p)
    return str(content)


def clip(text: str, limit: int = MESSAGE_MAX_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + _CLIP


def format_conversation(
    messages: Iterable[Any],
    window: int = 10,
    *,
    message_max_chars: int = MESSAGE_MAX_CHARS,
    max_chars: int = CONVERSATION_MAX_CHARS,
    skip_empty: bool = False,
) -> str:
    """``ROLE: text`` lines for the last ``window`` dict messages, each clipped
    to ``message_max_chars``; past ``max_chars`` the oldest lines go first."""
    msgs = [m for m in list(messages or [])[-window:] if isinstance(m, dict)] if window else []
    lines = []
    for m in msgs:
        text = content_text(m.get("content"))
        text = answer_ui.without_ui(text, "[an interface he drew]")  # its markup is nothing to remember
        if skip_empty and not text:
            continue
        lines.append(f"{str(m.get('role') or 'unknown').upper()}: {clip(text, message_max_chars)}")
    total = sum(len(line) + 1 for line in lines)
    while len(lines) > 1 and total > max_chars:
        total -= len(lines.pop(0)) + 1
    out = "\n".join(lines)
    return clip(out, max_chars) if len(out) > max_chars else out
