"""What's coming for the owner, with what of Edward's already touches each event.

A trip listed as one bare line under "Coming up" is looked at, found not urgent
and left: nothing says that nothing has been prepared for it (the judgement
check's ``trip_ahead``).

So the own-time and nightly packs show the next ``DAYS`` days of the owner's
calendar with, under each event, what of Edward's already mentions it — an
open pursuit, a document, a note for the owner, a pending reminder, an open
commitment, a recent thought or intention — or that nothing does. Facts
only: no code decides which event needs preparing or what to do about it;
that is his judgement. Matching is by the event's
own distinctive words, so a hit means "mentions", never "handled".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, List, Optional, Sequence
from services.owner import owner_name

DAYS = 14                 # each event here carries what of his touches it
LATER_DAYS = 21           # the plain lines after it, as "Coming up" always showed
MAX_EVENTS = 20
MAX_LATER = 10
MAX_TOUCHES = 3           # per event
LABEL_CHARS = 70
DOCUMENT_DAYS = 90
NOTE_DAYS = 14
THOUGHT_DAYS = 30
MAX_PREP_ROWS = 60        # per store

NOTHING = "nothing of yours mentions it yet"
SEARCHED = ("  (searched by each event's own words: your open pursuits, documents, notes, pending reminders, "
            f"commitments and recent thoughts; {owner_name()}'s texts and mail were not searched — `messages` does that)")
UNREADABLE = "  (the calendar could not be read this wake — do not assume the weeks ahead are empty)"

# Words every other title has: alone they say nothing about which event.
_GENERIC = frozenset("""
the and with for from at in on of to a an my our his her their your
trip dinner lunch breakfast brunch drinks coffee meeting meet call appointment appt birthday bday party
day days night week weekend team planning plan sync review event flight hotel home work office visit
annual check checkup session class practice game time due reminder holiday vacation travel out off
""".split())
_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class PrepItem:
    """One thing of Edward's that might touch an event: ``kind`` (pursuit,
    document, note, reminder, commitment, thought), its ``label`` as shown,
    and the ``text`` searched (the label is searched too)."""
    kind: str
    label: str
    text: str = ""


def _words(text: Any) -> List[str]:
    s = str(text or "").lower().replace("’", "'")
    s = re.sub(r"'s\b", "", s)
    return _WORD.findall(s)


def event_terms(title: Any, location: Any = "") -> List[str]:
    """The event's distinctive words: the title's, else the place's. Pure."""
    def keep(ws: Iterable[str]) -> List[str]:
        out: List[str] = []
        for w in ws:
            if len(w) >= 3 and w not in _GENERIC and not w.isdigit() and w not in out:
                out.append(w)
        return out

    return keep(_words(title)) or keep(_words(location))


def touches(event: Any, prep: Sequence[PrepItem]) -> List[PrepItem]:
    """The items whose label or text holds one of the event's distinctive
    words, as whole words. Pure."""
    terms = set(event_terms(getattr(event, "title", ""), getattr(event, "location", "")))
    if not terms:
        return []
    return [p for p in prep if terms & set(_words(f"{p.label} {p.text}"))]


def _day(dt: datetime) -> str:
    return dt.strftime("%a %b %-d")


def _event_line(ev: Any) -> str:
    title = " ".join(str(getattr(ev, "title", "") or "").split())
    start, end = ev.start, ev.end
    if getattr(ev, "all_day", False):
        last = end - timedelta(seconds=1) if end > start else start
        span = _day(start) if last.date() == start.date() else f"{_day(start)} – {_day(last)}"
        line = f"{span}: {title} (all day)"
    else:
        line = f"{_day(start)} {start.strftime('%-I:%M%p').lower()} {title}"
    where = " ".join(str(getattr(ev, "location", "") or "").split())
    return line + (f" @ {where[:80]}" if where else "")


def _away(days: int) -> str:
    return "tomorrow" if days == 1 else f"in {days} days"


def _label(p: PrepItem) -> str:
    text = " ".join(str(p.label or "").split())
    if len(text) > LABEL_CHARS:
        text = text[:LABEL_CHARS - 1].rstrip() + "…"
    return f"{p.kind} “{text}”"


def ahead_lines(events: Optional[Sequence[Any]], now: datetime, *, prep: Sequence[PrepItem],
                days: int = DAYS, later_days: int = LATER_DAYS) -> List[str]:
    """The section. ``events`` None means the calendar could not be read.
    Events that start today are left to the pack's "Today" line; each event
    in the next ``days`` days gets its distance and what of his touches it;
    the rest up to ``later_days`` are listed plainly. Pure."""
    head = f"Coming up for {owner_name()} (the next {days} days), each with what of yours already touches it:"
    if events is None:
        return [head, UNREADABLE]
    tz = next((e.start.tzinfo for e in events if getattr(e.start, "tzinfo", None)), None) or timezone.utc
    today = now.astimezone(tz).date()
    near: List[str] = []
    later: List[str] = []
    for ev in sorted(events, key=lambda e: e.start):
        if not str(getattr(ev, "title", "") or "").strip():
            continue
        away = (ev.start.astimezone(tz).date() - today).days
        if away < 1 or away > later_days:
            continue
        if away > days:
            later.append(f"  {_event_line(ev)}")
            continue
        hits = touches(ev, prep)
        near.append(f"  {_event_line(ev)} — {_away(away)}")
        near.append("      " + ("yours: " + " · ".join(_label(p) for p in hits[:MAX_TOUCHES]) if hits else NOTHING))
    out = [head]
    out.extend(near[:2 * MAX_EVENTS] or ["  (nothing on the calendar)"])
    if near:
        out.append(SEARCHED)
    if later:
        out.append(f"Further out (to day {later_days}):")
        out.extend(later[:MAX_LATER])
    return out


def _naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


async def collect_prep(now: datetime) -> List[PrepItem]:
    """What of Edward's might touch an event: open pursuits, his documents
    (not ``Edward:`` ones, which mention everything), notes of the last two
    weeks, pending reminders, open commitments and his own recent thoughts
    and intentions. Each store is read on its own; one that fails is left
    out, never the rest."""
    from sqlalchemy import or_, select

    from services.database import (DocumentModel, EdwardNoteModel, MemoryModel, PursuitModel,
                                   ScheduledEventModel, async_session)

    at = _naive_utc(now)
    out: List[PrepItem] = []

    async def read(stmt):
        async with async_session() as s:
            return (await s.execute(stmt.limit(MAX_PREP_ROWS))).all()

    try:
        for title, goal in await read(select(PursuitModel.title, PursuitModel.goal)
                                      .where(PursuitModel.status.in_(("active", "paused")))
                                      .order_by(PursuitModel.created_at.desc())):
            out.append(PrepItem("pursuit", title, goal or ""))
    except Exception:  # noqa: BLE001
        pass
    try:
        for title, content in await read(select(DocumentModel.title, DocumentModel.content)
                                         .where(DocumentModel.updated_at >= at - timedelta(days=DOCUMENT_DAYS),
                                                ~DocumentModel.title.ilike("Edward:%"))
                                         .order_by(DocumentModel.updated_at.desc())):
            out.append(PrepItem("document", title, (content or "")[:2000]))
    except Exception:  # noqa: BLE001
        pass
    try:
        for title, body in await read(select(EdwardNoteModel.title, EdwardNoteModel.body)
                                      .where(EdwardNoteModel.created_at >= at - timedelta(days=NOTE_DAYS))
                                      .order_by(EdwardNoteModel.created_at.desc())):
            out.append(PrepItem("note", title or (body or "")[:LABEL_CHARS], body or ""))
    except Exception:  # noqa: BLE001
        pass
    try:
        for desc, fire in await read(select(ScheduledEventModel.description, ScheduledEventModel.next_fire_at)
                                     .where(ScheduledEventModel.status == "pending",
                                            ScheduledEventModel.next_fire_at >= at)
                                     .order_by(ScheduledEventModel.next_fire_at)):
            out.append(PrepItem("reminder", " ".join(str(desc or "").split()), ""))
    except Exception:  # noqa: BLE001
        pass
    try:
        from services import commitment_service

        for c in await commitment_service.list_commitments(status="open", limit=MAX_PREP_ROWS):
            out.append(PrepItem("commitment", str(c.get("what") or ""), ""))
    except Exception:  # noqa: BLE001
        pass
    try:
        for (content,) in await read(select(MemoryModel.content)
                                     .where(MemoryModel.about == "self",
                                            MemoryModel.origin.in_(("thought", "did")),
                                            or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > at),
                                            or_(MemoryModel.memory_type == "intention",
                                                MemoryModel.created_at >= at - timedelta(days=THOUGHT_DAYS)))
                                     .order_by(MemoryModel.created_at.desc())):
            out.append(PrepItem("thought", " ".join(str(content or "").split()), ""))
    except Exception:  # noqa: BLE001
        pass
    return out


async def source(now: datetime) -> List[str]:
    """The section for a wake: ``LATER_DAYS`` of the owner's calendar after today
    and what of Edward's touches each event. An unreadable calendar says
    so, never "nothing on the calendar"."""
    from services import calendar_service

    _, end_of_today = calendar_service.day_bounds(now)
    try:
        events: Optional[List[Any]] = await calendar_service.events_between(
            end_of_today, end_of_today + timedelta(days=LATER_DAYS))
    except Exception:  # noqa: BLE001 — CalendarUnavailable or a read error
        events = None
    prep = await collect_prep(now) if events else []
    return ahead_lines(events, now, prep=prep)
