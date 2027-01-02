"""What Edward asked his body to do: moves in order, a stroll, or to stay put.

Left alone he stands where he is and his body does small gentle things of its
own on every screen (``PLAYS`` in ``frontend/lib/clay/pebble.js``); no page
walks him about any more. What he picks is one row, ``.moving.json`` beside
the shape he has on, and the same on every screen (One Edward): ``GET
/api/screen/live``, ``/api/mind/now`` and ``/api/mind/shape`` carry it and
``frontend/lib/clay/moves.ts`` plays it. Times go out as seconds, so a screen
with a wrong clock still plays it. A move can have its own face ("wave
(delighted)"), and the face he put on (``faces_service``) goes out with it.
Nothing here picks for him.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from services import faces_service
from services import shapes_service as shapes

UTC = timezone.utc
#: What his body can do, in his words. The names are lib/clay/moves.ts's.
STORIES: Dict[str, str] = {
    "look": "hear something, look for it, shrug", "hips": "hands on hips, rather pleased",
    "behind": "hands behind you, up on your toes, humming", "clasp": "hands together, looking up at someone nice",
    "tune": "bob along to a tune", "toss": "throw a small ball too high and catch it",
    "scuff": "draw on the floor with one foot, shyly", "bead": "try to catch your own light looking at you",
    "dance": "dance", "sit": "sit down, admire your feet, get up", "flex": "show your muscles",
    "moth": "follow a moth until it lands on you", "sneeze": "sneeze",
}
GESTURES = ("wave", "nod", "tilt", "stretch", "yawn", "wiggle", "joyhop", "shimmy", "tap", "flick")
PLACES = ("left", "middle", "right")
ALSO = {"center": "middle", "centre": "middle", "hop": "joyhop", "jump": "joyhop", "hum": "tune", "music": "tune", "lookaround": "look"}
MAX_MOVES = 12
ROAM_SECONDS = 900
ONCE_SECONDS = 300  # a list played once is over by then
MAX_SECONDS = 12 * 3600


class MoveError(ValueError):
    """Not something his body does; the words say what it does."""


def guide() -> str:
    return ("Moves: " + "; ".join(f"{k} ({v})" if v != k else k for k, v in STORIES.items())
            + f". Gestures: {', '.join(GESTURES)}. Walk to: {', '.join(PLACES)}. A face for one: \"wave (delighted)\".")


def parse(line: Any) -> List[str]:
    """"walk left, dance, wave (proud + shy)" as names, a face after a colon. Pure."""
    out: List[str] = []
    for part in re.split(r"(?:[,;>\n]+|\bthen\b)(?![^(]*\))", str(line or "").lower()):
        part, _, face = part.partition("(")
        words = re.sub(r"[^a-z ]", "", part).split()
        words = [w for w in words if w not in ("walk", "go", "to", "the", "a", "and")]
        if not words:
            continue
        name = ALSO.get("".join(words), "".join(words))
        if name not in STORIES and name not in GESTURES and name not in PLACES:
            raise MoveError(f"your body has no move called {part.strip()!r}. {guide()}")
        try:
            out.append(f"{name}:{faces_service.words(face.strip(' )'))}" if face.strip(" )") else name)
        except faces_service.FaceError as exc:
            raise MoveError(str(exc)) from exc
    return out[:MAX_MOVES]


def _path():
    return shapes.folder() / ".moving.json"


def _at(row: Dict[str, Any], key: str) -> datetime:
    return datetime.fromisoformat(str(row[key]).replace("Z", "+00:00"))


def ask(moves: List[str], *, seconds: int = 0, roam: bool = False, why: str = "", by: str = "",
        now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(UTC)
    loop = seconds > 0 and bool(moves)
    long = min(seconds, MAX_SECONDS) if seconds > 0 else ROAM_SECONDS if roam else ONCE_SECONDS
    row = {"id": uuid4().hex[:12], "moves": moves, "loop": loop, "roam": roam, "why": " ".join(why.split())[:200], "by": by,
           "at": shapes._z(now), "until": shapes._z(now + timedelta(seconds=long))}
    shapes._write(_path(), row)
    return row


def stay() -> None:
    _path().unlink(missing_ok=True)


def current(now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The row on now; None when he left it to his body. Never raises."""
    row = shapes._read(_path())
    try:
        return row if row and isinstance(row["id"], str) and isinstance(row["moves"], list) and _at(row, "at") and _at(row, "until") > (now or datetime.now(UTC)) else None
    except (KeyError, TypeError, ValueError):
        return None


def for_screens(now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """What a live Edward needs to play it."""
    now = now or datetime.now(UTC)
    row, face = current(now), faces_service.for_screens(now)
    if not row:
        return {"id": "", "moves": [], "loop": False, "roam": False, "age_s": 0, "left_s": face["left_s"], "face": face} if face else None
    return {"face": face, "id": row["id"], "moves": row["moves"], "loop": bool(row.get("loop")), "roam": bool(row.get("roam")),
            "age_s": max(0, int((now - _at(row, "at")).total_seconds())), "left_s": int((_at(row, "until") - now).total_seconds())}


def line(now: Optional[datetime] = None) -> str:
    """What his body is doing, for him. Facts."""
    from services.timezone_utils import clock_words

    now = now or datetime.now(UTC)
    row, face = current(now), faces_service.line(now)
    face = f" {face}" if face else ""
    if not row:
        return "You are standing in one place, doing small gentle things on your own (a look around, a hum, a sit)." + face
    what = [f"strolling about until {clock_words(_at(row, 'until'), now)}"] if row.get("roam") else []
    if row["moves"]:
        what.append(", ".join(f"{name} ({how})" if how else name for name, _, how in (m.partition(":") for m in row["moves"])) + (f", over and over until {clock_words(_at(row, 'until'), now)}" if row.get("loop") else ", once"))
    return (f"Your body, as you asked at {clock_words(_at(row, 'at'), now)}: {'; '.join(what)}"
            + (f"; asked by {row['by']}" if row.get("by") else "") + (f": {row['why']}" if row.get("why") else "") + "." + face)
