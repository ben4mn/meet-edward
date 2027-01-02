"""The widget render surface — things Edward makes in his free time.

Edward's free-time prompt (``services/mind_service.py``) invites him to write
``~/edward-home/widgets/<name>.html`` and tells him "it shows up as a live
card for the owner." This module is the read side of that promise: it lists the
``*.html`` files in that dir (for Today's "What Edward made" card and the
``/made`` gallery) and hands back one file's HTML for a **sandboxed** iframe.

Nothing here writes or overwrites a widget — Edward writes them with his own
shell; the owner removes one through the router's ``DELETE``. Old widgets are kept.

Safety (the router enforces the HTTP side; this is the shared core):
- a name is a plain basename matching :data:`NAME_RE` (``^[A-Za-z0-9._-]+\\.html$``)
  and must resolve to a file *directly inside* the widgets dir, so traversal
  (``../``) and a symlink pointing out of the dir are both refused;
- :func:`read_html` runs the file through the egress secret scanner
  (:func:`services.secret_scan.redact_secrets`) so a widget that embedded a
  key by accident never leaves the machine with it;
- a per-file size cap (:data:`MAX_BYTES`): a card is a small page, not a dump.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from services.computer.home import edward_home
from services.secret_scan import redact_secrets

# A widget file: a plain basename of these characters ending in ``.html``.
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.html$")

# Per-file cap. A widget is a small, self-contained card; anything larger is
# skipped in the listing and refused on serve.
MAX_BYTES = 512 * 1024

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_TITLE_SNIFF_BYTES = 8192


@dataclass(frozen=True)
class Widget:
    """One widget as the listing shows it."""

    name: str  # basename without the .html
    title: str  # parsed from <title>, else the name
    modified_at: str  # Z-suffixed UTC ISO (lib/time.parseIso on the frontend)
    size: int  # bytes on disk

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "title": self.title,
            "modified_at": self.modified_at,
            "size": self.size,
        }


def widgets_dir() -> Path:
    """``~/edward-home/widgets`` (follows ``EDWARD_HOME``). Created if missing.

    Resolved so later path checks compare resolved paths with a resolved base.
    """
    d = (edward_home() / "widgets").resolve()
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return d


def parse_title(html: str, fallback: str) -> str:
    """The ``<title>`` text (whitespace collapsed, trimmed), else *fallback*."""
    m = _TITLE_RE.search(html)
    if m:
        title = re.sub(r"\s+", " ", m.group(1)).strip()
        if title:
            return title[:200]
    return fallback


def _iso_z(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def resolve_widget(name: str) -> Optional[Path]:
    """The resolved path for *name*, or ``None`` if it is not a safe widget.

    Safe means: a plain basename matching :data:`NAME_RE` whose resolved path
    sits *directly inside* the widgets dir. This refuses traversal and a
    symlink that escapes the dir (``resolve`` follows the link, so its parent
    is then the outside dir, not the base).
    """
    if not NAME_RE.match(name):
        return None
    base = widgets_dir()
    try:
        real = (base / name).resolve()
    except OSError:
        return None
    if real.parent != base:
        return None
    return real


def list_widgets() -> List[Widget]:
    """Every servable ``*.html`` in the widgets dir, newest first.

    Non-``.html`` files, anything over :data:`MAX_BYTES`, and names that fail
    :func:`resolve_widget` are left out. Never raises on a bad dir or file.
    """
    base = widgets_dir()
    out: List[Widget] = []
    try:
        entries = list(base.iterdir())
    except OSError:
        return out
    for entry in entries:
        name = entry.name
        if not NAME_RE.match(name):
            continue
        path = resolve_widget(name)
        if path is None:
            continue
        try:
            if not path.is_file():
                continue
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > MAX_BYTES:
            continue
        title = name[: -len(".html")]
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:_TITLE_SNIFF_BYTES]
            title = parse_title(head, title)
        except OSError:
            pass
        out.append(
            Widget(
                name=name[: -len(".html")],
                title=title,
                modified_at=_iso_z(stat.st_mtime),
                size=stat.st_size,
            )
        )
    out.sort(key=lambda w: w.modified_at, reverse=True)
    return out


class WidgetTooLarge(Exception):
    """The file exists but is over :data:`MAX_BYTES`."""


def read_html(name: str) -> Optional[str]:
    """The widget's HTML with every secret redacted, or ``None`` if missing.

    Raises :class:`WidgetTooLarge` for a file over the cap and returns
    ``None`` for a name that is not a safe widget or does not exist.
    """
    path = resolve_widget(name)
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        if path.stat().st_size > MAX_BYTES:
            raise WidgetTooLarge(name)
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    redacted, _kinds = redact_secrets(raw)
    return redacted


def delete_widget(name: str) -> bool:
    """Remove the widget. ``True`` if it was there and is gone, else ``False``.

    Only a safe, in-dir widget can be removed. ``None`` from
    :func:`resolve_widget` (a bad name or an escaping symlink) means no delete.
    """
    path = resolve_widget(name)
    if path is None:
        return False
    try:
        if not path.is_file():
            return False
        path.unlink()
        return True
    except OSError:
        return False
