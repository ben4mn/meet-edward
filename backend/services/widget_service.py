"""
Widget service for Edward's iPhone home screen widget.

Manages widget state (what the widget displays) and the access tokens the
widget fetches its content with. Scriptable was retired in 
(2026-12-20): the ``widget_state.script`` column stays, never served.
"""

import json
import secrets
from datetime import datetime, timezone
from typing import Any, Iterable, List, Optional

from sqlalchemy import select

from services.database import async_session, WidgetStateModel, WidgetTokenModel


def is_configured() -> bool:
    """Check if widget service is configured. Always True (no external deps)."""
    return True


def get_status() -> dict:
    """Get widget service status."""
    return {
        "status": "connected",
        "status_message": "Widget service ready",
    }


async def get_or_create_token() -> str:
    """Get the active widget token, creating one if none exists."""
    async with async_session() as session:
        result = await session.execute(
            select(WidgetTokenModel).where(WidgetTokenModel.is_active == True)
        )
        token_row = result.scalar_one_or_none()

        if token_row:
            return token_row.token

        # Create a new token
        token_row = WidgetTokenModel(
            token=secrets.token_urlsafe(32),
        )
        session.add(token_row)
        await session.commit()
        return token_row.token


async def regenerate_token() -> str:
    """Deactivate all existing tokens and create a new one."""
    async with async_session() as session:
        # Deactivate all existing tokens
        result = await session.execute(
            select(WidgetTokenModel).where(WidgetTokenModel.is_active == True)
        )
        for row in result.scalars().all():
            row.is_active = False

        # Create new token
        token_row = WidgetTokenModel(
            token=secrets.token_urlsafe(32),
        )
        session.add(token_row)
        await session.commit()
        return token_row.token


async def verify_token(token: str, touch: bool = True) -> bool:
    """Verify a widget token and (by default) update last_used_at.

    ``touch=False`` is for callers that are not the iPhone widget — presence
    beacons from other Macs reuse the token but must not look like a widget
    fetch, because ``last_used_at`` is read as an iPhone liveness signal.
    """
    async with async_session() as session:
        result = await session.execute(
            select(WidgetTokenModel).where(
                WidgetTokenModel.token == token,
                WidgetTokenModel.is_active == True,
            )
        )
        token_row = result.scalar_one_or_none()

        if not token_row:
            return False

        if touch:
            token_row.last_used_at = datetime.utcnow()
            await session.commit()
        return True


def _until_of(raw: Any, tz: Any) -> Optional[datetime]:
    """A section's ``until`` as an aware time; a naive one is the owner's local
    time (``tz``). None when it cannot be read."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    try:
        when = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=tz or timezone.utc)
    return when


def live_sections(sections: Any, now: datetime, tz: Any = None) -> list:
    """The sections still live at ``now``: a section whose ``until`` has
    passed is dropped (2026-10-11 — the pulse is change-only, so nothing
    else would take a stale "visit at 3:40" down). No ``until``, or one that
    cannot be read, keeps the section. Pure."""
    if not isinstance(sections, list):
        return []
    now = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    kept = []
    for sec in sections:
        if isinstance(sec, dict) and "until" in sec:
            until = _until_of(sec.get("until"), tz)
            if until is not None and until <= now:
                continue
        kept.append(sec)
    return kept


# The renderer's own field names (the native widget's). The toolset's
# ``screen`` tool once listed only the types, so Edward wrote ``text`` for a
# text section and the phone drew a blank body under the title (2026-10-24).
WIDGET_SECTION_TYPES = ("header", "text", "list", "stat", "stats_row", "progress", "countdown", "divider", "spacer")
_ALIASES = {
    "text": {"content": ("text", "body", "value", "line", "message")},
    "header": {"title": ("text", "content", "label")},
    "stat": {"label": ("title", "name", "text"), "value": ("content", "text")},
    "progress": {"label": ("title", "text")},
    "countdown": {"label": ("title", "text"), "target_date": ("date", "target", "until_date")},
}
_ITEM_ALIASES = {"label": ("text", "title", "content", "name")}


def _alias(d: dict, table: dict) -> dict:
    out = dict(d)
    for want, alts in table.items():
        if out.get(want) in (None, ""):
            for alt in alts:
                if out.get(alt) not in (None, ""):
                    out[want] = out.pop(alt)
                    break
    return out


def normalize_sections(sections: Any) -> list:
    """Sections in the renderer's field names; unknown types and non-dicts
    are dropped (the phone ignores them). ``until`` and ``role`` ride along."""
    if not isinstance(sections, list):
        return []
    out = []
    for sec in sections:
        if not isinstance(sec, dict) or sec.get("type") not in WIDGET_SECTION_TYPES:
            continue
        sec = _alias(sec, _ALIASES.get(sec["type"], {}))
        if sec["type"] == "list":
            items = []
            for it in sec.get("items") or []:
                if isinstance(it, str):
                    items.append({"label": it})
                elif isinstance(it, dict):
                    items.append(_alias(it, _ITEM_ALIASES))
            sec["items"] = items
        elif sec["type"] == "stats_row":
            sec["stats"] = [st if isinstance(st, dict) else {"label": "", "value": str(st)}
                            for st in sec.get("stats") or []]
        if sec["type"] == "stat" and sec.get("value") is not None:
            sec["value"] = str(sec["value"])
        out.append(sec)
    return out


def _user_tz() -> Any:
    try:
        from services.timezone_utils import get_user_tz
        return get_user_tz()
    except Exception:  # noqa: BLE001
        return timezone.utc


def serve_sections(raw: Optional[str], now: Optional[datetime] = None) -> list:
    """Stored sections JSON → the live ones (``live_sections`` in the owner's zone)."""
    try:
        sections = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        sections = []
    return normalize_sections(live_sections(sections, now or datetime.now(timezone.utc), tz=_user_tz()))


def widget_mood() -> Optional[str]:
    """What Edward is doing right now, for the phone's ``mood`` (2026-11-09):
    ``"think"`` while a wake or the surfaces pulse runs in this process
    (``wake_state.current`` — the ``waking`` of ``GET /api/mind/now``), else
    None. The animation is a claim, so it must be true: never "think" when
    nothing runs. ``"work"`` is not sent — a running wake is ``think`` in the
    app's own mood too (``lib/edwardMood.ts``, ``EdwardMood.swift``).
    In memory only, and it never raises: ``GET /api/widget`` is polled by
    widgets and must not slow or fail over it."""
    try:
        from services import wake_state

        return "think" if wake_state.current() else None
    except Exception:  # noqa: BLE001
        return None


async def get_widget_state() -> dict:
    """Get the current widget state, falling back to auto-generated content.
    A section past its ``until`` is never served (``live_sections``)."""
    async with async_session() as session:
        result = await session.execute(
            select(WidgetStateModel).where(WidgetStateModel.id == "default")
        )
        state = result.scalar_one_or_none()

    if state:
        response = {
            "title": state.title,
            "subtitle": state.subtitle,
            "theme": json.loads(state.theme) if state.theme else None,
            "sections": serve_sections(state.sections),
            "updated_at": state.updated_at.isoformat() + "Z" if state.updated_at else None,
            "updated_by": state.updated_by,
        }
        # ``state.script`` (Scriptable, retired ) is never served: the
        # native widget never ran it, and it must not hide a picture.
        if state.picture_png:
            response["picture"] = {"url": f"/api/widget/picture?v={_picture_version(state.picture_png)}",
                                   "note": state.picture_note or ""}
        return response

    # No custom state — generate default content
    return await _generate_default_content()


async def update_widget_state(
    sections: list,
    title: Optional[str] = None,
    subtitle: Optional[str] = None,
    theme: Optional[dict] = None,
) -> dict:
    """Upsert the widget state. Edward's latest write wins: it takes down a
    picture and clears a leftover Scriptable script (retired )."""
    async with async_session() as session:
        result = await session.execute(
            select(WidgetStateModel).where(WidgetStateModel.id == "default")
        )
        state = result.scalar_one_or_none()

        if not state:
            state = WidgetStateModel(id="default")
            session.add(state)

        state.sections = json.dumps(normalize_sections(sections))
        state.script = None
        _drop_picture(state)
        state.updated_by = "edward"

        if title is not None:
            state.title = title
        if subtitle is not None:
            state.subtitle = subtitle
        if theme is not None:
            state.theme = json.dumps(theme)

        await session.commit()
        await session.refresh(state)
        _tell_native_widget("sections", state.sections, state.title, state.subtitle, state.theme)

        return {
            "title": state.title,
            "subtitle": state.subtitle,
            "theme": json.loads(state.theme) if state.theme else None,
            "sections": json.loads(state.sections) if state.sections else [],
            "updated_at": state.updated_at.isoformat() + "Z" if state.updated_at else None,
            "updated_by": state.updated_by,
        }


def _tell_native_widget(*what: Any) -> None:
    """The stored widget changed: tell Edward for iPhone, so it reloads its
    widget now instead of at its next 15-minute timeline (2026-11-09,
    ``push_apns.widget_changed`` — a silent push, rate-limited there, a
    no-op with ``APNS_*`` unset). ``what`` is fingerprinted so re-storing the
    same content spends nothing. Called after the commit, from the writers
    below and nowhere else; it never raises and never waits on Apple."""
    try:
        import hashlib

        from services import push_apns

        push_apns.widget_changed(hashlib.sha256(repr(what).encode("utf-8", "replace")).hexdigest()[:16])
    except Exception:  # noqa: BLE001 — a nudge must never cost a widget write
        pass


def _drop_picture(state: Any) -> None:
    state.picture_html = None
    state.picture_png = None
    state.picture_note = None


def _picture_version(png: bytes) -> str:
    import hashlib

    return hashlib.sha256(png).hexdigest()[:12]


async def store_widget_picture(html: str, png: bytes, note: str, sections: list) -> None:
    """Picture mode (``services.widget_picture``): the rendered PNG becomes the
    widget; sections ride over it; no title unless a section brings one.
    Like every write, it clears a leftover script."""
    async with async_session() as session:
        state = (await session.execute(
            select(WidgetStateModel).where(WidgetStateModel.id == "default"))).scalar_one_or_none()
        if not state:
            state = WidgetStateModel(id="default")
            session.add(state)
        state.picture_html = html
        state.picture_png = png
        state.picture_note = note
        state.sections = json.dumps(normalize_sections(sections))
        state.script = None
        state.title = ""
        state.subtitle = ""
        state.updated_by = "edward"
        await session.commit()
    _tell_native_widget("picture", _picture_version(png), note, sections)


async def get_widget_picture_png() -> Optional[bytes]:
    async with async_session() as session:
        state = (await session.execute(
            select(WidgetStateModel).where(WidgetStateModel.id == "default"))).scalar_one_or_none()
    if state is None:
        return None
    return state.picture_png or None


# ---- the fallback card (2026-09-27, followups L13) ----------------------------
#
# Shown only while no custom widget state is set. It printed
# ``next_fire_at`` — naive UTC, as the column holds it — as if it were local
# ("Sep 27, 10:00 PM" for a 5 pm reminder), greeted the owner by the host's clock,
# and listed Edward's own housekeeping (the surfaces pulse, the surplus tick,
# the mind's wakes and ticks) as "Upcoming" and counted it as "Pending".

def _is_plumbing(event: Any) -> bool:
    """One of Edward's own housekeeping rows — the kinds Today leaves out
    (``today_service.PLUMBING_EVENT_TYPES``). Unreadable metadata is the owner's."""
    from services.today_service import PLUMBING_EVENT_TYPES

    try:
        meta = json.loads(getattr(event, "event_metadata", None) or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(meta, dict) and meta.get("type") in PLUMBING_EVENT_TYPES


def _fire_label(dt: Optional[datetime]) -> str:
    """"Sep 27, 5:00 pm" in the owner's zone; the column is naive UTC."""
    if dt is None:
        return "TBD"
    from services.timezone_utils import utc_to_local

    local = utc_to_local(dt)
    clock = f"{local.hour % 12 or 12}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"
    return f"{local.strftime('%b')} {local.day}, {clock}"


def upcoming_items(events: Iterable[Any], limit: int = 3) -> List[dict]:
    """The owner's next ``limit`` scheduled events for the fallback card,
    soonest first, in their zone; Edward's housekeeping left out. Pure (reads the
    user zone)."""
    mine = [e for e in events if not _is_plumbing(e)]
    mine.sort(key=lambda e: e.next_fire_at or datetime.max)
    return [{"label": str(e.description or "")[:50], "detail": _fire_label(e.next_fire_at), "icon": "calendar"}
            for e in mine[:limit]]


def greeting_for(now: datetime) -> str:
    """The card's greeting by the owner's clock, not the host's — with
    their name when ``EDWARD_OWNER_NAME`` is set ("Good morning, Sam")."""
    from services.owner import owner_name, owner_name_is_set
    from services.timezone_utils import utc_to_local

    hour = utc_to_local(now).hour
    part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    return f"Good {part}, {owner_name()}" if owner_name_is_set() else f"Good {part}"


async def _generate_default_content() -> dict:
    """Auto-generate widget content from scheduled events and memory stats."""
    from services.timezone_utils import now_utc

    greeting = greeting_for(now_utc())

    sections = []
    pending_events: Optional[int] = None

    # Upcoming events: the owner's, never Edward's own housekeeping.
    try:
        from services.scheduled_events_service import list_events
        events = await list_events(status="pending", limit=500)
        pending_events = sum(1 for e in events if not _is_plumbing(e))
        items = upcoming_items(events)

        if items:
            sections.append({
                "type": "header",
                "title": "Upcoming",
                "icon": "calendar",
            })
            sections.append({
                "type": "list",
                "items": items,
            })
    except Exception:
        pass

    # Stats row
    try:
        from services.database import MemoryModel
        async with async_session() as session:
            from sqlalchemy import func
            mem_count = await session.execute(
                select(func.count()).select_from(MemoryModel)
            )
            memory_total = mem_count.scalar() or 0

        stats = [{"label": "Memories", "value": str(memory_total)}]
        if pending_events is not None:
            stats.append({"label": "Pending", "value": str(pending_events)})
        sections.append({
            "type": "stats_row",
            "stats": stats,
        })
    except Exception:
        pass

    return {
        "title": "Edward",
        "subtitle": greeting,
        "theme": None,
        "sections": sections,
        "updated_at": datetime.utcnow().isoformat() + "Z",
        "updated_by": "system",
    }
