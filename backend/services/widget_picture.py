"""Picture mode for the owner's widget (2026-10-24).

Edward writes an HTML scene; it is rendered once, here on this Mac, to a PNG
at the widget's size (``headless_browser.render_html_png``: Playwright's
headless shell, public http(s) only), stored on ``widget_state``, and the
phone shows it edge to edge as the widget's background with any sections
drawn over it. iOS draws a widget as a still and redraws it on its own
schedule, so the picture is a still: scripts run for under a second before
the shot, and nothing animates on the phone.

Size: a picture is for the large widget, a near-square on the phone's screen, so the scene is ``WIDGET_W`` × ``WIDGET_H`` CSS px at
3×, and the phone scales it to fill.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from typing import Any, Dict, List, Optional

from services.secret_scan import redact_secrets

WIDGET_W = 364
WIDGET_H = 372
SCALE = 3
MAX_HTML_CHARS = 60_000
MAX_NOTE_CHARS = 200

_BASE_STYLE = (f"<style>html,body{{margin:0;padding:0;width:{WIDGET_W}px;height:{WIDGET_H}px;"
               "overflow:hidden;background:#10151b;color:#f4f6f8;"
               "font-family:system-ui,'Helvetica Neue',sans-serif}</style>")
# The headless shell has the Mac's fonts (Avenir Next, Futura, Didot,
# Snell Roundhand, Marker Felt, Menlo, Apple Color Emoji…) and SF as
# ``system-ui``, but not the ``-apple-system`` keyword (it fell back to
# Times, 2026-10-24) — so it is rewritten.
_APPLE_SYSTEM_RE = re.compile(r"-apple-system|BlinkMacSystemFont", re.IGNORECASE)
_HEAD_RE = re.compile(r"<head[^>]*>", re.IGNORECASE)
_HTML_RE = re.compile(r"<html[^>]*>", re.IGNORECASE)


class PictureRefused(ValueError):
    """The HTML cannot be drawn (empty, too large)."""


class PictureRenderFailed(RuntimeError):
    """The headless shell could not render it."""


def check_html(html: Any) -> str:
    text = str(html or "")
    if not text.strip():
        raise PictureRefused("the picture needs HTML (body)")
    if len(text) > MAX_HTML_CHARS:
        raise PictureRefused(f"the picture's HTML is {len(text):,} chars; keep it under {MAX_HTML_CHARS:,}")
    # It ends up on the owner's home screen: never a key, even by accident.
    redacted, _kinds = redact_secrets(text)
    return redacted


def wrap_html(html: str) -> str:
    """A whole document at the widget's size. A fragment gets a skeleton; a
    document keeps its own, with the size style first in its head (its own
    styles still win)."""
    html = _APPLE_SYSTEM_RE.sub("system-ui", html)
    if _HTML_RE.search(html):
        if _HEAD_RE.search(html):
            return _HEAD_RE.sub(lambda m: m.group(0) + '<meta charset="utf-8">' + _BASE_STYLE, html, count=1)
        return _HTML_RE.sub(lambda m: m.group(0) + '<head><meta charset="utf-8">' + _BASE_STYLE + "</head>",
                            html, count=1)
    return f'<!doctype html><html><head><meta charset="utf-8">{_BASE_STYLE}</head><body>{html}</body></html>'


# Where ``render_png`` leaves what the still cut off, for the ``set_picture``
# that asked (a list of ``{text, px, side}``; None when nobody is asking).
_CLIPPED: ContextVar[Optional[List[Dict[str, Any]]]] = ContextVar("widget_picture_clipped", default=None)
CLIPPED_NAMED = 3
CLIPPED_TEXT_CHARS = 60


async def render_png(doc: str) -> bytes:
    from services import headless_browser as hb

    found: List[Dict[str, Any]] = []
    try:
        png = await hb.render_html_png(doc, WIDGET_W, WIDGET_H, scale=SCALE, clipped=found)
    except Exception as exc:  # noqa: BLE001
        raise PictureRenderFailed(str(exc) or type(exc).__name__) from exc
    if not png:
        raise PictureRenderFailed("the render came back empty")
    sink = _CLIPPED.get()
    if sink is not None:
        sink.extend(found)
    return png


def clipped_note(clipped: Any) -> str:
    """What to tell him when text fell off the card (2026-11-09: he writes
    the HTML and never sees the still, and two of the first 28 cards of the
    card check lost their last line to the bottom edge). A note on a card
    that is already up, never a refusal — type that bleeds off an edge can
    be the drawing. Empty when nothing was cut."""
    items = [c for c in (clipped or []) if isinstance(c, dict) and str(c.get("text") or "").strip()]
    if not items:
        return ""
    named = []
    for c in items[:CLIPPED_NAMED]:
        text = " ".join(str(c["text"]).split())
        if len(text) > CLIPPED_TEXT_CHARS:
            text = text[: CLIPPED_TEXT_CHARS - 1].rstrip() + "…"
        named.append(f"“{text}” ({int(c.get('px') or 0)} px past the {c.get('side') or 'edge'})")
    more = len(items) - len(named)
    return (" Some of its text falls outside the widget and is cut off: " + ", ".join(named)
            + (f", and {more} more" if more > 0 else "") + ". Draw it again with less or smaller if that matters.")


async def set_picture(html: str, note: str = "", sections: Optional[List[Dict]] = None) -> Dict[str, Any]:
    """Render ``html`` and put it on the widget. A failed render changes
    nothing (``PictureRenderFailed``). ``clipped`` in the answer is the text
    the still cut off (``clipped_note`` words it for him)."""
    from services.widget_service import store_widget_picture

    clean = check_html(html)
    clipped: List[Dict[str, Any]] = []
    token = _CLIPPED.set(clipped)
    try:
        png = await render_png(wrap_html(clean))
    finally:
        _CLIPPED.reset(token)
    note = " ".join(str(note or "").split())[:MAX_NOTE_CHARS]
    await store_widget_picture(clean, png, note, sections or [])
    return {"note": note, "bytes": len(png), "clipped": clipped}
