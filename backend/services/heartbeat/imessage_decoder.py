"""Decode iMessage ``attributedBody`` blobs to plain text.

Since April 2026 nearly every message is stored only in the
``attributedBody`` column of ``chat.db`` (before: mentions, replies, pasted
links), as an NSArchiver typedstream. The prior heuristic regex-scanned the
raw bytes for printable runs and often surfaced framing artefacts such as
``X$versionY$archiverT$topX$objects``, or a message behind its own length
byte, like ``%Sorry I didn't sneak one in yo shit`` (37 bytes: ``%``).

This module does it properly:

1. A typedstream says where its text starts and how long it is: return
   exactly those bytes.
2. Anything else is parsed as a binary plist (``plistlib.loads``): walk
   ``$objects`` for every non-class string, skip the structural keys
   (``$version``, ``$archiver``, ``NSMutable…``) and take the longest.
3. ``None`` rather than guessing when the blob is neither.

Nothing is cut from the front of a message. ``%Sorry``,
``KIdk`` and ``'Im`` were read as "reply framing" and one leading mark was
peeled off every text; they were length bytes, and on a framed body the cut
ate the quote, bracket, ``*`` or ``$`` someone had typed (65 since September).
"""

from __future__ import annotations

import plistlib
import re
from typing import Optional

# NSKeyedArchiver wrapper keys and Foundation class names that must never
# be surfaced as "the message".
_WRAPPER_STRINGS = {
    "$null",
    "$version",
    "$archiver",
    "$objects",
    "$top",
    "NSKeyedArchiver",
    "NSString",
    "NSMutableString",
    "NSAttributedString",
    "NSMutableAttributedString",
    "NSObject",
    "NSDictionary",
    "NSMutableDictionary",
    "NSArray",
    "NSMutableArray",
    "NSNumber",
    "NSValue",
    "NSData",
    "NSMutableData",
    "NSDate",
    "NSParagraphStyle",
    "NSFont",
    "NSColor",
    "__kIMMessagePartAttributeName",
    "__kIMBaseWritingDirectionAttributeName",
    "__kIMDataDetectedAttributeName",
    "__kIMFileTransferGUIDAttributeName",
    "__kIMTextItalicAttributeName",
    "__kIMTextBoldAttributeName",
    "__kIMTextUnderlineAttributeName",
    "__kIMTextStrikethroughAttributeName",
    "__kIMMentionConfirmedMention",
    "NS.string",
    "NSAttributes",
    "NS.keys",
    "NS.objects",
}


_TYPEDSTREAM_MAGIC = b"\x04\x0bstreamtyped"
# What stands in front of the message. The byte after ``\x01`` points back at
# NSString's superclass in the stream's own class table: 0x94 under an
# NSAttributedString, 0x95 under an NSMutableAttributedString, whose extra
# class moves NSObject down one. Every body in a real chat.db carries one or
# the other; only 0x94 was known at first, so 1 body in 10
# fell to the legacy regex.
NSSTRING_PAYLOAD = re.compile(rb"NSString\x01[\x94\x95]\x84\x01\+")
# In front of a plist's string, control characters are framing.
_CONTROL = "".join(map(chr, range(33))) + "\x7f"


def _read_typedstream_length(blob: bytes, pos: int) -> tuple[int, int] | tuple[None, None]:
    """Read a typedstream length prefix starting at ``pos``. Returns
    ``(length, new_pos)`` or ``(None, None)`` when the blob is too short.

    Encoding:
      * 0x00–0x7f: single-byte length (direct value).
      * 0x81: next 2 bytes are a **little-endian** uint16.
      * 0x82: next 4 bytes are a **little-endian** uint32.

    Little-endian: every real ``0x81`` blob checked on the
    host Mac decodes read LE; read big-endian, almost none fit
    (``scripts/verify_typedstream.py`` counts them). Until then every
    message of 128 bytes or more that lived only in ``attributedBody``
    (mentions, inline replies, rich text) failed here and fell through to
    the legacy regex, which kept its first line — an ask on line two of a
    long ``@edward`` message never reached Edward.
    """
    if pos >= len(blob):
        return None, None
    sentinel = blob[pos]
    pos += 1
    if sentinel == 0x81:
        if pos + 2 > len(blob):
            return None, None
        return int.from_bytes(blob[pos : pos + 2], "little"), pos + 2
    if sentinel == 0x82:
        if pos + 4 > len(blob):
            return None, None
        return int.from_bytes(blob[pos : pos + 4], "little"), pos + 4
    return sentinel, pos


def _decode_typedstream(blob: bytes) -> Optional[str]:
    """Pull the first NSString payload out of an NSArchiver typedstream.

    The on-disk shape is ``…NSString\\x01\\x94\\x84\\x01+<len><utf-8>…``
    (or ``\\x95``, see ``NSSTRING_PAYLOAD``).
    For strings shorter than 128 bytes the length is a single byte; for
    longer ones it is the standard 0x81/0x82 multi-byte prefix. Subsequent
    NSStrings in the same stream use backreferences (``\\x92…``) which we
    ignore — the primary message text is always first.
    """
    frame = NSSTRING_PAYLOAD.search(blob)
    if frame is None:
        return None
    length, pos = _read_typedstream_length(blob, frame.end())
    if length is None or pos is None:
        return None
    if pos + length > len(blob) or length <= 0:
        return None
    try:
        return blob[pos : pos + length].decode("utf-8", errors="replace")
    except Exception:
        return None


def _decode_bplist(blob: bytes) -> Optional[str]:
    """Fallback for the newer NSKeyedArchiver format (rare on iMessage,
    but seen on some macOS versions and on mentions)."""
    try:
        parsed = plistlib.loads(blob, fmt=plistlib.FMT_BINARY)
    except Exception:
        return None

    objects = parsed.get("$objects") if isinstance(parsed, dict) else None
    if not isinstance(objects, list):
        return None

    candidates: list[str] = []
    for obj in objects:
        if not isinstance(obj, str):
            continue
        stripped = obj.strip().lstrip(_CONTROL)
        if not stripped or stripped in _WRAPPER_STRINGS:
            continue
        candidates.append(stripped)

    if not candidates:
        return None
    return max(candidates, key=len)


def decode_attributed_body(blob: Optional[bytes]) -> Optional[str]:
    """Return the user-visible text carried by an iMessage ``attributedBody``
    blob, or ``None`` if the blob is empty / unparsable / contains no text.

    Tries the typedstream (NSArchiver) format first — that's what iMessage
    writes on macOS today — then falls back to NSKeyedArchiver bplist."""
    if not blob:
        return None

    if blob[: len(_TYPEDSTREAM_MAGIC)] == _TYPEDSTREAM_MAGIC:
        return _decode_typedstream(blob)
    return _decode_bplist(blob)
