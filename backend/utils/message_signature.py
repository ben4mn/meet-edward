"""
Message signature enforcement for Edward's outgoing messages.

Ensures every outgoing message is signed with "- Edward 🤖" so recipients
know the message came from the AI assistant, not from the owner directly.
"""

import re


SIGNATURE = "- Edward 🤖"

# Patterns that count as an existing signature (case-insensitive, at end of message)
_SIGNATURE_PATTERNS = [
    r"-\s*Edward\s*🤖\s*$",
    r"-\s*Edward\s*$",
    r"—\s*Edward\s*🤖\s*$",
    r"—\s*Edward\s*$",
]


# A sign-off the model wrote itself, at the very end (2026-12-19: ping replies
# went out as "– Edward - Edward 🤖" because an en dash was not recognised).
# A dash (hyphen, en, em, tilde) then "Edward" then at most a few emoji or
# punctuation; or a last line that is only "Edward" with an emoji. The dash
# must start the line or follow whitespace, so "mr-Edward.com" is text.
_MODEL_SIGNOFF = re.compile(
    r"(?:(?:^|(?<=\s))[-\u2013\u2014~]{1,2}[ \t]*Edward(?:[ \t]*[^\w\s]){0,4}"
    r"|(?:^|(?<=\n))[ \t]*Edward(?:[ \t]*[^\w\s]){1,4})[ \t]*$",
    re.IGNORECASE,
)


def ensure_message_signature(message: str) -> str:
    """
    End the message with exactly one canonical signature, "- Edward 🤖".

    Any sign-off already at the end — the canonical one, or a variant the
    model wrote ("– Edward", "— Edward 💙", "Edward 🤖" on its own line) — is
    taken off first, so signing is idempotent and a message is never signed
    twice.

    Args:
        message: The outgoing message text

    Returns:
        The message ending in one "\\n\\n- Edward 🤖"
    """
    body = (message or "").rstrip()
    while True:
        cut = _MODEL_SIGNOFF.sub("", body).rstrip()
        if cut == body:
            break
        body = cut
    return f"{body}\n\n{SIGNATURE}" if body else SIGNATURE
