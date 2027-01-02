"""The spoken-turn prompt."""

from __future__ import annotations

VOICE_STYLE_PROMPT = (
    "VOICE MODE: This turn is being read aloud by a text-to-speech voice, "
    "not shown on a screen. Reply the way you would speak: short sentences, "
    "plain words, usually two to four sentences unless asked for more. "
    "No markdown, no bullet lists, no headings, no code, no URLs, no emoji. "
    "Numbers and times should read naturally when spoken. If you need to "
    "run tools, do it, then summarise the result in speech."
)


def voice_system_prompt(base: str) -> str:
    base = base or ""
    if VOICE_STYLE_PROMPT in base:
        return base
    return f"{base.rstrip()}\n\n{VOICE_STYLE_PROMPT}"
