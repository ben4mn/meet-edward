"""Just listening: a running log of what is said in live voice (2026-12-26).

Every pause in live voice is a turn: a model call and a spoken reply. That is
right for a conversation and wrong when somebody wants to talk and have it
taken down (an inventory, a meeting, thoughts on a walk). Edward starts a log
when he sees that is what they want (``memory(action="log")``); from then on
``routers/voice_ws.py`` writes each thing said in that chat to a file, with no
model call and no reply, until he ends it.

A line with his name in it still comes to him as a turn, so "Edward, that's
all" or "Edward, how many is that?" is his to understand; nothing here guesses
what a line means. The file is written line by line and the list of open logs
is a file too, so a dropped session or a restart loses nothing: voice opened
again in the same chat goes on. A log quiet for ``LAPSE_S`` is over, so a chat
picked up the next day answers as usual.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

LAPSE_S = 30 * 60
# Said back whole when the log ends; the file has the rest.
READBACK_CHARS = 20_000

_NAME = re.compile(r"\bedward\b", re.IGNORECASE)


def addressed(text: str) -> bool:
    """Is this said to him, rather than for the log?"""
    return bool(_NAME.search(text or ""))


def _state_path() -> Path:
    from services.computer.home import edward_home

    return edward_home() / ".state" / "listening.json"


def _load() -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(state: Dict[str, Dict[str, Any]]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _live(row: Any) -> bool:
    return isinstance(row, dict) and time.time() - float(row.get("last") or 0) < LAPSE_S


def active(conversation_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The open log of this chat, or None."""
    row = _load().get(conversation_id or "")
    return row if _live(row) else None


def _clock() -> str:
    from services.timezone_utils import now_local

    return now_local().strftime("%I:%M:%S %p").lstrip("0").lower()


def _write(path: Path, lines: Iterable[str]) -> int:
    said = [" ".join(line.split()) for line in lines if line and line.strip()]
    if said:
        now = _clock()
        with path.open("a", encoding="utf-8") as f:
            f.writelines(f"- [{now}] {line}\n" for line in said)
            f.flush()
            os.fsync(f.fileno())
    return len(said)


def _new_file(title: str) -> Path:
    from services.computer.home import edward_home
    from services.timezone_utils import now_local

    folder = edward_home() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "log"
    stem = f"{now_local():%Y-%m-%d}-{slug}"
    n = 1
    while True:
        path = folder / (f"{stem}.md" if n == 1 else f"{stem}-{n}.md")
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(f"# {title}\n\n")
            return path
        except FileExistsError:
            n += 1


def start(conversation_id: str, title: str, first: Optional[List[str]] = None) -> Dict[str, Any]:
    """Open a log for this chat (the open one goes on), with what was already said."""
    state = {cid: row for cid, row in _load().items() if _live(row)}
    row = state.get(conversation_id)
    if row is None:
        title = " ".join((title or "").split()) or "Log"
        row = {"title": title, "path": str(_new_file(title)), "since": _clock(), "lines": 0}
    row["lines"] += _write(Path(row["path"]), first or [])
    row["last"] = time.time()
    state[conversation_id] = row
    _save(state)
    return row


def add(conversation_id: str, text: str) -> bool:
    """Take a line down. False when this chat has no open log."""
    state = _load()
    row = state.get(conversation_id)
    if not _live(row):
        return False
    row["lines"] += _write(Path(row["path"]), [text])
    row["last"] = time.time()
    _save(state)
    return True


def stop(conversation_id: str) -> Optional[Dict[str, Any]]:
    """End this chat's log and give back its row with ``text``; None without one."""
    state = _load()
    row = state.pop(conversation_id, None)
    if not isinstance(row, dict):
        return None
    _save(state)
    try:
        row["text"] = Path(row["path"]).read_text(encoding="utf-8")
    except OSError as exc:
        row["text"] = f"(the file could not be read: {exc})"
    return row


def turn_line(conversation_id: Optional[str]) -> str:
    """What a turn in this chat is told while the log is open; never raises."""
    try:
        row = active(conversation_id)
    except Exception:  # noqa: BLE001 — never costs a turn
        return ""
    if row is None:
        return ""
    return (f"\nYou are taking a log of live voice in this chat: \"{row['title']}\", {row['lines']} lines since "
            f"{row['since']}, in {row['path']}. What is said goes there without a turn; only a line with your name "
            "in it comes to you. It stays open until you end it (memory, action=log, outcome).")
