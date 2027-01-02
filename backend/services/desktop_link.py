"""Edward for Mac: the link to his body on the owner's desktop (2026-10-25).

The Mac app (``desktop/``) is a surface only — Edward still lives on the
host Mac. It signs in like the PWA (the ``edward_token`` session), then holds one server-sent-event stream open:
``GET /api/presence/desktop`` (``routers/desktop.py``). Commands from the
``screen`` tool (``target="desktop"``) go down that stream; the app answers
each on ``POST /api/presence/desktop/ack``.

Like the Chrome extension, the link can be down: a command with no app
connected, or one the app does not acknowledge in time, is a
``DesktopUnavailable`` the tool reports as ``Tool error:`` — never a silent
success. Nothing here decides what Edward does; it carries what he decided.

In memory only: a restart drops the stream and the app reconnects (it
retries with backoff).
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

#: What the app can do with its body. ``notify`` is a reach (reach rails apply,
#: see services/toolset/screen.py); the rest move or speak on the desktop only.
DESKTOP_ACTIONS = ("say", "walk_to", "point_at", "act", "notify")

#: How long a command waits for the app's ack.
ACK_TIMEOUT_S = 4.0

#: A client that has not pinged (the stream's keep-alive) for this long is dead.
STALE_AFTER_S = 45.0


class DesktopUnavailable(Exception):
    """No Edward for Mac is listening, or it did not answer."""


@dataclass
class _Client:
    id: int
    name: str
    queue: "asyncio.Queue[Dict[str, Any]]" = field(default_factory=asyncio.Queue)
    connected_at: float = field(default_factory=time.monotonic)
    seen_at: float = field(default_factory=time.monotonic)


_clients: Dict[int, _Client] = {}
_acks: Dict[str, "_Pending"] = {}


@dataclass
class _Pending:
    """One command's answers: done at the first yes, or once every Mac said no."""
    expected: int
    done: "asyncio.Event" = field(default_factory=asyncio.Event)
    answers: list = field(default_factory=list)
_ids = itertools.count(1)
_cmd_ids = itertools.count(1)


def connect(name: str = "Mac") -> _Client:
    """A new app stream. Several Macs may connect; commands go to all."""
    c = _Client(id=next(_ids), name=(name or "Mac")[:60])
    _clients[c.id] = c
    logger.info("[desktop] %s connected (%d live)", c.name, len(_clients))
    return c


def disconnect(client: _Client) -> None:
    if _clients.pop(client.id, None) is not None:
        logger.info("[desktop] %s disconnected (%d live)", client.name, len(_clients))


def touch(client: _Client) -> None:
    client.seen_at = time.monotonic()


def live_clients(now: Optional[float] = None) -> list:
    now = time.monotonic() if now is None else now
    return [c for c in _clients.values() if now - c.seen_at <= STALE_AFTER_S]


def status() -> Dict[str, Any]:
    live = live_clients()
    return {"connected": bool(live), "clients": [c.name for c in live]}


def ack(command_id: str, ok: bool, detail: str = "") -> bool:
    """The app's answer to a command. False when nobody is waiting for it."""
    pending = _acks.get(command_id)
    if pending is None or pending.done.is_set():
        return False
    pending.answers.append({"ok": bool(ok), "detail": str(detail or "")[:300]})
    if ok or len(pending.answers) >= pending.expected:
        pending.done.set()
    return True


async def send(action: str, payload: Dict[str, Any], timeout_s: float = ACK_TIMEOUT_S) -> Dict[str, Any]:
    """Send one command to every live app; done when one of them did it.

    With several Macs connected, one that can do it is enough (2026-10-26:
    a Mac without the Dock grant said no first and point_at failed). Raises
    ``DesktopUnavailable`` when no app is connected or none answers, and
    with the first Mac's reason when every one said it could not.
    """
    if action not in DESKTOP_ACTIONS:
        raise ValueError(f"unknown desktop action {action!r}")
    live = live_clients()
    if not live:
        raise DesktopUnavailable("Edward for Mac isn't connected (the app is closed or signed out)")
    cid = f"d{next(_cmd_ids)}"
    pending = _Pending(expected=len(live))
    _acks[cid] = pending
    try:
        for c in live:
            c.queue.put_nowait({"id": cid, "type": action, **payload})
        try:
            await asyncio.wait_for(pending.done.wait(), timeout=timeout_s)
        except asyncio.TimeoutError as exc:
            if not pending.answers:
                raise DesktopUnavailable("Edward for Mac didn't answer") from exc
    finally:
        _acks.pop(cid, None)
    yes = next((a for a in pending.answers if a["ok"]), None)
    if yes is not None:
        return yes
    raise DesktopUnavailable(pending.answers[0].get("detail") or "Edward for Mac couldn't do that")


def look_again() -> None:
    """His looks changed: every connected Mac gets his state now, not at its next tick."""
    for c in live_clients():
        c.queue.put_nowait({"type": "mind"})


def announce(title: str, body: str, url: Optional[str] = None, source: str = "push") -> int:
    """A push the owner is being sent goes to every connected Mac too.
    Fire and forget: no ack is awaited, so a push is never slowed or failed
    by a Mac. The app shows it as a speech bubble when his body is on
    screen (a click opens the thread), else as a native notification.
    Returns how many Macs it was handed to."""
    live = live_clients()
    event = {"type": "notice", "title": (title or "")[:120], "body": (body or "")[:400], "url": url or "/today",
             "source": source}
    for c in live:
        c.queue.put_nowait(event)
    return len(live)


def reset_for_tests() -> None:
    _clients.clear()
    _acks.clear()
