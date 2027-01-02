"""What Edward looks like: Pebble, his small round robot, or any shape he molds
himself into.

One body, one look (One Edward): the shape on now is the same on every screen,
whichever run put it on. ``GET /api/mind/now`` carries it (``wearing``) for
every surface; each draws it with the
same engine (``frontend/lib/clay``), and his picture beforehand comes from
that engine too (``frontend/public/edward/body.html`` in his headless shell),
so what he sees is what everybody gets. The engine is also the only judge of
a shape: nothing here second-guesses his JSON beyond "is it one".

Everything is a file in his home, ``~/edward-home/shapes``: ``<name>.json``
are the ones he kept (edit or delete them there), ``.wearing.json`` the one on
now. A few ready ones come with the code (``shapes_ready.json``); one he keeps
under the same name wins. No model runs here and nothing picks for him.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

UTC = timezone.utc
HERE = Path(__file__).resolve().parent
READY = HERE / "shapes_ready.json"
GUIDE = HERE / "shapes_guide.md"
PAGE = HERE.parents[1] / "frontend" / "public" / "edward" / "body.html"
DEFAULT_SECONDS = 3600
MAX_CHARS = 20_000  # every surface polls it
HIMSELF = {"pebble", "edward", "me", "myself", "yourself", "robot"}


class ShapeError(ValueError):
    """Not a shape, or no shape of that name; the words say which."""


def folder() -> Path:
    from services.headless_browser import edward_home

    return edward_home() / "shapes"


def slug(name: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:40]


def parse(body: Any) -> Dict[str, Any]:
    """His JSON as a shape. Pure."""
    if isinstance(body, str):
        text = re.sub(r"^```\w*|```$", "", body.strip()).strip()
        if len(text) > MAX_CHARS:
            raise ShapeError(f"that is {len(text)} characters; a shape is at most {MAX_CHARS}")
        try:
            body = json.loads(text)
        except ValueError as exc:
            raise ShapeError(f"body is not JSON: {exc}") from exc
    if not isinstance(body, dict) or not isinstance(body.get("parts"), list) or not body["parts"]:
        raise ShapeError('a shape is {"name": …, "parts": [ … ]}; action guide says how to write one')
    if len(json.dumps(body)) > MAX_CHARS:
        raise ShapeError(f"a shape is at most {MAX_CHARS} characters")
    return body


def _read(path: Path) -> Optional[Dict[str, Any]]:
    try:
        value = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _write(path: Path, value: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    tmp.replace(path)


def ready() -> Dict[str, Dict[str, Any]]:
    return _read(READY) or {}


def kept() -> List[str]:
    try:
        return sorted(p.stem for p in folder().glob("*.json") if not p.name.startswith("."))
    except OSError:
        return []


def find(name: str) -> Dict[str, Any]:
    key = slug(name)
    shape = (_read(folder() / f"{key}.json") if key else None) or ready().get(key)
    if not shape:
        raise ShapeError(f"no shape called {name!r}. Kept: {', '.join(kept()) or 'none'}. "
                         f"Ready-made: {', '.join(ready())}")
    return parse(shape)


def keep(name: str, shape: Dict[str, Any]) -> Path:
    key = slug(name)
    if not key or key in HIMSELF:
        raise ShapeError("keep needs title: a name for the shape")
    path = folder() / f"{key}.json"
    _write(path, shape)
    return path


def wearing(now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """``{shape, name, why, by, at, until}`` for the shape on now; None while
    he is himself. Never raises."""
    row = _read(folder() / ".wearing.json")
    if not row or not isinstance(row.get("shape"), dict):
        return None
    try:
        until = datetime.fromisoformat(str(row.get("until")).replace("Z", "+00:00"))
        if until <= (now or datetime.now(UTC)):
            return None
    except (TypeError, ValueError):
        return None
    return row


def _z(at: datetime) -> str:
    return at.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def wear(shape: Dict[str, Any], *, seconds: int = 0, why: str = "", by: str = "",
         now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(UTC)
    row = {"shape": shape, "name": str(shape.get("name") or "something")[:40], "why": " ".join(why.split())[:200], "by": by,
           "at": _z(now), "until": _z(now + timedelta(seconds=min(seconds if seconds > 0 else DEFAULT_SECONDS, 30 * 86400)))}
    _write(folder() / ".wearing.json", row)
    return row


def be_himself() -> None:
    (folder() / ".wearing.json").unlink(missing_ok=True)


def line(now: Optional[datetime] = None) -> str:
    """What he looks like, for him. One fact."""
    from services.timezone_utils import clock_words

    now = now or datetime.now(UTC)
    on = wearing(now)
    if not on:
        return "You look like yourself: Pebble, the small round robot."
    at, until = (datetime.fromisoformat(on[k].replace("Z", "+00:00")) for k in ("at", "until"))
    return (f"You are a {on['name']} on every screen, since {clock_words(at, now)}, until {clock_words(until, now)}"
            + (f"; put on by {on['by']}" if on.get("by") else "") + (f": {on['why']}" if on.get("why") else "") + ".")


async def picture(shape: Optional[Dict[str, Any]], face: Any = None) -> Tuple[bytes, List[str]]:
    """The shape (None: himself), with ``face`` on, as every surface will draw it, and what the engine had to
    put right. ``ShapeError`` when it cannot be drawn as a shape at all."""
    from services import headless_browser as hb

    doc = PAGE.read_text("utf-8")
    seen = await hb.ask_page(
        doc, "(a) => { try { return window.edward.picture(a.shape, a.face) } catch (e) { return {error: String(e.message || e)} } }", {"shape": shape, "face": face})
    if seen.get("error"):
        raise ShapeError(f"your body could not make that: {seen['error']}")
    return base64.b64decode(seen["image"].split(",", 1)[1]), [str(n) for n in seen.get("notes") or []]
