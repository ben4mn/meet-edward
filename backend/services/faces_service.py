"""The face Edward puts on when he wants to.

Left alone his face follows what he is doing. When he wants one of his own he
names a feeling, mixes several ("proud + shy", "curious 40%"), or sets the
parts himself (``PARTS``, with ``of`` for the feeling to start from). It goes
over whatever his body does, a shape he wears included, and is the same on
every screen (One Edward): one row, ``.face.json`` beside the shape he has
on, carried by ``moves_service.for_screens``. The names and the numbers are
``frontend/lib/clay/faces.js``'s, which draws them. Nothing here picks one.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Union
from uuid import uuid4

from services import shapes_service as shapes

UTC = timezone.utc
FEELINGS = (
    "calm", "content", "happy", "grin", "laugh", "delighted", "excited", "love", "proud", "relieved",
    "cheeky", "wink", "shy", "smug", "curious", "hopeful", "puzzled", "thinking", "skeptical", "surprised",
    "amazed", "focus", "determined", "effort", "listening", "worried", "sad", "teary", "sorry", "wince",
    "grumpy", "unimpressed", "sleepy", "yawn", "asleep",
)
ALSO = {"glad": "happy", "joy": "delighted", "joyful": "delighted", "laughing": "laugh", "hearts": "love", "loving": "love",
        "stars": "excited", "neutral": "calm", "confused": "puzzled", "angry": "grumpy", "crying": "teary", "embarrassed": "shy",
        "tired": "sleepy", "focused": "focus", "smile": "content", "sceptical": "skeptical", "winking": "wink", "blush": "shy"}
#: What each part of his face does. R and L are the sides as people see him; a name in SIDED alone is both.
PARTS: Dict[str, str] = {
    "w": "eye half width .02-.2 (.105)", "h": "eye half height .01-.26 (.165)", "bend": "eyes curled up -.9 to .9",
    "gap": "eyes apart .2-.36 (.27)", "mw": "mouth half width .02-.2 (.1)", "curve": "smile -1.2 to 1.2 (.5)", "open": "mouth open 0-1.8",
    "lid": "lid down over the eye 0-1", "slant": "the lid's slope, -1 fierce to 1 worried", "cheek": "cheek pushed up 0-1",
    "wink": "shut 0-1", "brow": "how much brow shows 0-1", "brows": "how high both are -1 to 1.5 (browR, browL: one)",
    "tilt": "brow, inner end down -1 to up 1", "side": "mouth to one side -1 to 1", "skew": "one corner up -1 to 1", "round": "an O, 0-1",
    "blush": "0-1, fades in seconds", "tear": "0-1", "heart": "heart eyes 0-1", "star": "star eyes 0-1", "tongue": "0-1", "big": "eye bigger -.5 to .5",
    "shine": "light in the eyes 0-1",
}
SIDED = ("lid", "slant", "cheek", "wink", "tilt", "big")
_KEYS = set(PARTS) | {f"{k}{s}" for k in (*SIDED, "brow") for s in "RL"}
HOLD_SECONDS = 180
MAX_SECONDS = 12 * 3600
MAX_MIX = 4

Face = Union[str, Dict[str, Any]]


class FaceError(ValueError):
    """Not a face he can make; the words say which he can."""


def guide() -> str:
    return (f"Faces: {', '.join(FEELINGS)}. Mix them: \"proud + shy\", \"curious 40% + happy\". "
            f"Or your own, as body: {{\"of\": \"happy\", \"browR\": 1, \"lidL\": .4}} with {'; '.join(f'{k} ({v})' for k, v in PARTS.items())}. "
            f"{', '.join(SIDED)}: both sides, or R / L for one.")


def words(line: Any) -> str:
    """"Proud and a bit shy" as the engine reads it: ``proud + shy 40%``. Pure."""
    out: List[str] = []
    for part in re.split(r"[+,&;]|\band\b|\bwith\b", str(line or "").lower()):
        found = re.fullmatch(r"\s*(?:a (?:bit|little)|slightly)?\s*([a-z]+)\s*(?:[:*]?\s*(\d*\.?\d+)\s*(%)?)?\s*", part)
        if not found:
            raise FaceError(f"that is no face: {part.strip()!r}. {guide()}")
        name = ALSO.get(found[1], found[1])
        if name not in FEELINGS:
            raise FaceError(f"you have no face called {found[1]!r}. {guide()}")
        share = float(found[2]) if found[2] else None
        if share is None and re.match(r"\s*(a (bit|little)|slightly)\b", part):
            share = 40.0
        elif share is not None and not found[3] and share <= 1:
            share *= 100
        out.append(name if share is None else f"{name} {min(100, round(share))}%")
    return " + ".join(out[:MAX_MIX])


def parse(face: Any) -> Face:
    """A face from his words or his own numbers. Pure."""
    if isinstance(face, str) and face.strip().startswith("{"):
        try:
            face = json.loads(face)
        except ValueError as exc:
            raise FaceError(f"that JSON does not read: {exc}") from exc
    if not isinstance(face, dict):
        return words(face)
    out: Dict[str, Any] = {}
    for key, value in face.items():
        if key == "of":
            out["of"] = words(value)
        elif key not in _KEYS:
            raise FaceError(f"no part of your face is called {key!r}. {guide()}")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > 10:
            raise FaceError(f"{key} takes a number: {PARTS.get(key, PARTS.get(key[:-1], ''))}")
        else:
            out[key] = round(float(value), 3)
    if not out:
        raise FaceError(f"an empty face. {guide()}")
    return out


def said(face: Face) -> str:
    return face if isinstance(face, str) else json.dumps(face, separators=(",", ":"))


def _path():
    return shapes.folder() / ".face.json"


def _at(row: Dict[str, Any], key: str) -> datetime:
    return datetime.fromisoformat(str(row[key]).replace("Z", "+00:00"))


def show(face: Face, *, seconds: int = 0, why: str = "", by: str = "", now: Optional[datetime] = None) -> None:
    now = now or datetime.now(UTC)
    long = min(seconds, MAX_SECONDS) if seconds > 0 else HOLD_SECONDS
    shapes._write(_path(), {"id": uuid4().hex[:12], "face": face, "why": " ".join(why.split())[:200], "by": by,
                            "at": shapes._z(now), "until": shapes._z(now + timedelta(seconds=long))})


def rest() -> None:
    """His face follows what he does again."""
    _path().unlink(missing_ok=True)


def current(now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The row on now; None when his face is left to follow him. Never raises."""
    row = shapes._read(_path())
    try:
        return row if row and isinstance(row["id"], str) and isinstance(row["face"], (str, dict)) and _at(row, "at") and _at(row, "until") > (now or datetime.now(UTC)) else None
    except (KeyError, TypeError, ValueError):
        return None


def for_screens(now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    now = now or datetime.now(UTC)
    row = current(now)
    return {"id": row["id"], "show": row["face"], "left_s": int((_at(row, "until") - now).total_seconds())} if row else None


def line(now: Optional[datetime] = None) -> str:
    """The face he put on, for him; empty when it just follows him."""
    from services.timezone_utils import clock_words

    now = now or datetime.now(UTC)
    row = current(now)
    return (f"Your face is {said(row['face'])}, as you chose, until {clock_words(_at(row, 'until'), now)}"
            + (f"; put on by {row['by']}" if row.get("by") else "") + (f": {row['why']}" if row.get("why") else "") + ".") if row else ""
