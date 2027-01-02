"""The iPhone widget as Edward's expression space — the fallback card.

Why (2026-09-02): the iPhone widget only ever showed the
auto-generated "next 3 events" and nothing refreshed it on Edward's
initiative. Since 2026-09-03 Edward draws it himself in the surfaces pulse
(``expression_service``); this is only the floor when the pulse fails or
the spend cap is reached.

Since 2026-11-09 the card does not read the hub board: no doses, no bowls, no amber "Something
is late". The hub keeps its feeding and medication board (``hub.md``) and
the late-dose push (``care_watch``) is untouched.

Two halves:

* ``compose_widget_sections`` — pure. Edward's line if any, then the owner's
  upcoming events (the no-state default card's rule: their events in
  their zone, never Edward's plumbing), in the section types the renderer knows.
* ``refresh_widget_expression`` — I/O. Reads the events, composes, and
  writes ``widget_state`` with ``updated_by="system"``. If Edward set
  custom content himself (``updated_by="edward"``) it is left alone for
  ``CUSTOM_HOLD_HOURS`` — the composed default is a floor, not a ceiling.

Callers: the pulse's fallbacks (a failed turn, a signals timeout, the
spend cap) and ``POST /api/widget/refresh``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

CUSTOM_HOLD_HOURS = 6
MAX_UPCOMING_ROWS = 3

CALM_ACCENT = "#00d4aa"
THEME_BASE = {"backgroundColor": "#1a1a2e", "textColor": "#ffffff", "secondaryTextColor": "#a0a0a0"}


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def should_auto_refresh(*, updated_by: Optional[str], updated_at: Optional[datetime], now: datetime, force: bool = False) -> bool:
    """Leave Edward's own custom content alone for a while."""
    if force or updated_by != "edward" or updated_at is None:
        return True
    return _utc(now) - _utc(updated_at) >= timedelta(hours=CUSTOM_HOLD_HOURS)


def compose_widget_sections(
    *,
    attention: Optional[Any],
    now: datetime,
    edwards_line: Optional[str] = None,
    calendar_lines: Optional[List[str]] = None,
    upcoming: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """The fallback card: Edward's line if there is one, the owner's upcoming
    events (``widget_service.upcoming_items``), a calendar line or two.
    Pure. Nothing here reads the hub board (2026-11-09)."""
    sections: List[Dict[str, Any]] = []

    if edwards_line:
        sections.append({"type": "text", "role": "edward", "content": edwards_line.strip()[:200]})

    rows = list(upcoming or [])[:MAX_UPCOMING_ROWS]
    if rows:
        sections.append({"type": "header", "role": "upcoming-header", "title": "Upcoming", "icon": "calendar"})
        sections.append({"type": "list", "role": "upcoming", "items": rows})

    for line in (calendar_lines or [])[:2]:
        sections.append({"type": "text", "role": "calendar", "content": line[:120]})

    local = now.astimezone() if now.tzinfo else now
    subtitle = f"All quiet · {local.strftime('%-I:%M%p').lower()}"
    if attention is not None and getattr(attention, "owner_present", False) and getattr(attention, "active_surface", None):
        subtitle += f" · you're at {attention.active_surface.split(':')[0]}"

    theme = dict(THEME_BASE, accentColor=CALM_ACCENT)
    return {"title": "Edward", "subtitle": subtitle, "sections": sections[:7], "theme": theme}


# ---- I/O ------------------------------------------------------------------------

async def _upcoming() -> List[Dict[str, Any]]:
    """The owner's next events as the no-state default card lists them — his, in
    his zone, never Edward's housekeeping. Empty when they cannot be read;
    the card never fails over it."""
    try:
        from services.scheduled_events_service import list_events
        from services.widget_service import upcoming_items

        return upcoming_items(await list_events(status="pending", limit=500), limit=MAX_UPCOMING_ROWS)
    except Exception as exc:  # noqa: BLE001
        print(f"[widget] upcoming events unavailable: {exc}")
        return []


async def refresh_widget_expression(reason: str, *, force: bool = False, edwards_line: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Recompose and write the widget unless Edward's own content is fresh."""
    try:
        from sqlalchemy import select
        from services.database import WidgetStateModel, async_session

        now = datetime.now(timezone.utc)
        async with async_session() as session:
            state = (await session.execute(select(WidgetStateModel).where(WidgetStateModel.id == "default"))).scalar_one_or_none()
            # Edward's own content is honoured for CUSTOM_HOLD_HOURS, then replaced.
            if state is not None and not should_auto_refresh(updated_by=state.updated_by, updated_at=state.updated_at, now=now, force=force):
                print(f"[widget] skip ({reason}): Edward's own content from {state.updated_at} is still fresh")
                return None

        upcoming = await _upcoming()
        attention = None
        try:
            from services.presence_service import get_attention_state
            attention = await get_attention_state()
        except Exception:
            attention = None
        composed = compose_widget_sections(attention=attention, now=now, edwards_line=edwards_line, upcoming=upcoming)

        async with async_session() as session:
            state = (await session.execute(select(WidgetStateModel).where(WidgetStateModel.id == "default"))).scalar_one_or_none()
            if state is None:
                state = WidgetStateModel(id="default")
                session.add(state)
            state.script = None  # a leftover Scriptable script (retired ), never served
            state.picture_html = state.picture_png = state.picture_note = None
            state.title = composed["title"]
            state.subtitle = composed["subtitle"]
            state.sections = json.dumps(composed["sections"])
            state.theme = json.dumps(composed["theme"])
            state.updated_by = "system"
            await session.commit()
        print(f"[widget] refreshed ({reason}): {composed['subtitle']}")
        return composed
    except Exception as exc:  # noqa: BLE001 — never break the caller
        print(f"[widget] refresh failed ({reason}): {exc}")
        return None
