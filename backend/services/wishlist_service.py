"""Edward's wishlist — what he means to change about himself.

His own backlog: he files a wish with ``edward wish`` and builds it with
``agents evolve``, and it goes live once it passes its tests
(``services/agents/``): ``open → building → done``. In Settings → Work → Improving myself
the owner reads it, asks for a change of their own (``source: "owner"``),
puts one first, or drops one (``declined``, with a line saying it was them).
``planned`` counts as open.

Pure decisions (title normalization, duplicate detection, status and
priority validation) sit above the I/O so they can be tested without a
database. Wishing for the same thing twice merges into one row and
bumps ``times_wanted`` — the count is the signal the owner reads.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import delete, select

from services.database import WishlistItemModel, async_session
from services.owner import owner_name

STATUSES = ("open", "planned", "building", "done", "declined")
ACTIVE_STATUSES = ("open", "planned", "building")

MAX_TITLE = 200
# The evidence ids one wish keeps: the newest win past this.
MAX_EVIDENCE = 30
MAX_EVIDENCE_ID = 80
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_WS = re.compile(r"\s+")


# --------------------------------------------------------------------------
# pure
# --------------------------------------------------------------------------

def normalize_title(title: Optional[str]) -> str:
    """Lowercase, punctuation stripped, whitespace collapsed — the key two
    wishes are compared on."""
    if not title:
        return ""
    return _WS.sub(" ", _PUNCT.sub(" ", title.lower())).strip()


def find_existing(items: Iterable[Dict[str, Any]], title: str) -> Optional[Dict[str, Any]]:
    """The open / planned / building item whose normalized title matches,
    else None. Closed items never absorb a new wish."""
    key = normalize_title(title)
    if not key:
        return None
    for item in items:
        if (item.get("status") or "open") not in ACTIVE_STATUSES:
            continue
        if normalize_title(item.get("title")) == key:
            return item
    return None


def normalize_status(value: Any) -> str:
    """One of :data:`STATUSES` or ``ValueError`` naming them."""
    status = (value or "").strip().lower() if isinstance(value, str) else ""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)} (got {value!r})")
    return status


def normalize_priority(value: Any) -> int:
    """1 high, 2 normal, 3 low; anything unreadable is normal."""
    if value is None:
        return 2
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 2
    return max(1, min(3, n))


def merge_evidence(existing: Any, new: Any) -> List[str]:
    """``existing`` then what ``new`` adds, without repeats, the newest
    ``MAX_EVIDENCE`` kept. Either may be a list or a comma-separated string
    (``obs:<id>``, ``fail:<ErrorClass>``, ``note:<id>`` …). Pure."""
    def ids(raw: Any) -> List[str]:
        if raw is None:
            return []
        if isinstance(raw, str):
            raw = raw.split(",")
        try:
            return [" ".join(str(x).split())[:MAX_EVIDENCE_ID] for x in raw if str(x).strip()]
        except TypeError:
            return []

    out: List[str] = []
    for x in ids(existing) + ids(new):
        if x not in out:
            out.append(x)
    return out[-MAX_EVIDENCE:]


def _evidence(raw: Any) -> List[str]:
    try:
        return merge_evidence(json.loads(raw) if raw else [], None)
    except ValueError:
        return []


DROPPED_BY_OWNER = f"{owner_name()} dropped this."
# A line's date is the day it was written (UTC); how long the owner's no is worth telling.
DROPPED_DAYS = 30
_DROPPED = re.compile(r"\[(\d{4}-\d{2}-\d{2})\] " + re.escape(DROPPED_BY_OWNER))
_PR = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")


def last_pr(detail: Optional[str]) -> Optional[str]:
    """The newest pull request on the wish's lines (``agents pr`` and the
    ship write it there), or None. Pure."""
    found = _PR.findall(detail or "")
    return found[-1] if found else None


def in_order(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """His active wishes as he reads them: what the owner put first, then what the owner
    asked for, then his own, each newest first as given. Pure."""
    return sorted((w for w in items if (w.get("status") or "open") in ACTIVE_STATUSES),
                  key=lambda w: (normalize_priority(w.get("priority")) != 1, w.get("source") != "owner"))


def asked_words(wish: Dict[str, Any]) -> List[str]:
    """What the owner said about it, for a pack's line: they asked, it goes first. Pure."""
    out = [f"{owner_name()} asked for this"] if wish.get("source") == "owner" else []
    return out + (["first in line"] if normalize_priority(wish.get("priority")) == 1 else [])


def dropped_lines(items: Iterable[Dict[str, Any]], now: datetime) -> List[str]:
    """The wishes the owner dropped in the last ``DROPPED_DAYS``: their no is a fact
    he should have before he wishes for it again. Pure."""
    since = (now - timedelta(days=DROPPED_DAYS)).strftime("%Y-%m-%d")
    out = []
    for w in items:
        days = _DROPPED.findall(w.get("detail") or "") if w.get("status") == "declined" else []
        if days and days[-1] >= since:
            out.append(f"{w.get('title')} ({days[-1]})")
    return [f"  {owner_name()} dropped lately: " + "; ".join(out)] if out else []


def serialize(row: WishlistItemModel) -> Dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "why": row.why or "",
        "detail": row.detail,
        "status": row.status or "open",
        "priority": row.priority if row.priority is not None else 2,
        "source": row.source or "edward",
        "conversation_id": row.conversation_id,
        "times_wanted": row.times_wanted or 1,
        "evidence": _evidence(getattr(row, "evidence_json", None)),
        "roadmap_id": getattr(row, "roadmap_id", None) or None,
        "pr_url": last_pr(row.detail),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _merge_detail(existing: Optional[str], why: str, detail: Optional[str]) -> Optional[str]:
    """Append what the repeated wish adds, if anything new."""
    have = existing or ""
    additions: List[str] = []
    for piece in (why, detail):
        piece = (piece or "").strip()
        if piece and piece not in have and piece not in additions:
            additions.append(piece)
    if not additions:
        return existing
    return (have + ("\n" if have else "") + "\n".join(additions)).strip()


# --------------------------------------------------------------------------
# I/O
# --------------------------------------------------------------------------

async def add_wish(
    *,
    title: str,
    why: str,
    detail: Optional[str] = None,
    priority: int = 2,
    source: str = "edward",
    conversation_id: Optional[str] = None,
    evidence: Any = None,
    roadmap_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Log a wish, or fold it into the matching open one (``merged: True``).
    ``evidence`` ids are kept and merged on a repeat."""
    title = (title or "").strip()[:MAX_TITLE]
    if not title:
        raise ValueError("a wish needs a title")
    why = (why or "").strip()
    detail = (detail or "").strip() or None
    source = source if source in ("edward", "owner") else "edward"

    async with async_session() as session:
        rows = (await session.execute(
            select(WishlistItemModel).where(WishlistItemModel.status.in_(ACTIVE_STATUSES))
        )).scalars().all()
        existing = find_existing([serialize(r) for r in rows], title)
        if existing is not None:
            row = next(r for r in rows if r.id == existing["id"])
            row.times_wanted = (row.times_wanted or 1) + 1
            row.detail = _merge_detail(row.detail, why if why != (row.why or "") else "", detail)
            if not (row.why or "").strip() and why:
                row.why = why
            if normalize_priority(priority) < normalize_priority(row.priority):
                row.priority = normalize_priority(priority)
            if conversation_id and not row.conversation_id:
                row.conversation_id = conversation_id
            if evidence:
                row.evidence_json = json.dumps(merge_evidence(_evidence(row.evidence_json), evidence))
            if roadmap_id:
                row.roadmap_id = str(roadmap_id).strip()[:20]
            row.updated_at = datetime.utcnow()
            await session.commit()
            await session.refresh(row)
            out = serialize(row)
            out["merged"] = True
            return out

        row = WishlistItemModel(
            title=title,
            why=why,
            detail=detail,
            status="open",
            priority=normalize_priority(priority),
            source=source,
            conversation_id=conversation_id,
            times_wanted=1,
            evidence_json=json.dumps(merge_evidence([], evidence)) if evidence else None,
            roadmap_id=(str(roadmap_id).strip()[:20] or None) if roadmap_id else None,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        print(f"[wish] {source} wants: {title} — {why[:120]}")
        out = serialize(row)
        out["merged"] = False
        return out


async def list_wishes(status: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    """Newest-updated first; open / planned / building before done / declined."""
    async with async_session() as session:
        q = select(WishlistItemModel)
        if status:
            q = q.where(WishlistItemModel.status == normalize_status(status))
        q = q.order_by(WishlistItemModel.updated_at.desc()).limit(limit)
        rows = (await session.execute(q)).scalars().all()
    items = [serialize(r) for r in rows]
    # Stable sort: closed items sink; newest-updated order survives within each band.
    items.sort(key=lambda i: 0 if i["status"] in ACTIVE_STATUSES else 1)
    return items


async def update_wish(
    wish_id: str,
    *,
    status: Optional[str] = None,
    title: Optional[str] = None,
    why: Optional[str] = None,
    detail: Optional[str] = None,
    priority: Optional[int] = None,
    evidence: Any = None,
    roadmap_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Edit any field; None when there is no such wish. A bad status raises.
    ``evidence`` is added to what the wish has; ``roadmap_id`` "" clears it."""
    new_status = normalize_status(status) if status is not None else None
    async with async_session() as session:
        row = await session.get(WishlistItemModel, wish_id)
        if row is None:
            return None
        if new_status is not None:
            row.status = new_status
        if title is not None and title.strip():
            row.title = title.strip()[:MAX_TITLE]
        if why is not None:
            row.why = why.strip()
        if detail is not None:
            row.detail = detail.strip() or None
        if priority is not None:
            row.priority = normalize_priority(priority)
        if evidence:
            row.evidence_json = json.dumps(merge_evidence(_evidence(row.evidence_json), evidence))
        if roadmap_id is not None:
            row.roadmap_id = str(roadmap_id).strip()[:20] or None
        row.updated_at = datetime.utcnow()
        await session.commit()
        await session.refresh(row)
        return serialize(row)


async def raise_wish(
    wish_id: str,
    *,
    why: Optional[str] = None,
    evidence: Any = None,
    status: Optional[str] = None,
    roadmap_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Raise one wish by id (the nightly's ``edward wish --id``): the
    ``why`` goes on its detail, ``evidence`` joins its own, and it counts as
    wanted once more — unless a ``status`` is given (``done`` when it is
    built, ``declined``…), which changes it without a bump. None when there
    is no such wish."""
    new_status = normalize_status(status) if status else None
    async with async_session() as session:
        row = await session.get(WishlistItemModel, wish_id)
        if row is None:
            return None
        line = (why or "").strip()
        if line:
            stamp = datetime.utcnow().strftime("%Y-%m-%d")
            row.detail = ((row.detail or "") + ("\n" if row.detail else "") + f"[{stamp}] {line}").strip()
        if evidence:
            row.evidence_json = json.dumps(merge_evidence(_evidence(row.evidence_json), evidence))
        if roadmap_id:
            row.roadmap_id = str(roadmap_id).strip()[:20]
        if new_status is not None:
            row.status = new_status
        else:
            row.times_wanted = (row.times_wanted or 1) + 1
        row.updated_at = datetime.utcnow()
        await session.commit()
        await session.refresh(row)
        return serialize(row)


async def note_wish(wish_id: str, line: str) -> Optional[Dict[str, Any]]:
    """A dated line on a wish's detail — no bump, no status change (
    how a commissioned session ended). None when there is no such wish."""
    text = " ".join((line or "").split())
    async with async_session() as session:
        row = await session.get(WishlistItemModel, wish_id)
        if row is None or not text:
            return serialize(row) if row is not None else None
        stamp = datetime.utcnow().strftime("%Y-%m-%d")
        row.detail = ((row.detail or "") + ("\n" if row.detail else "") + f"[{stamp}] {text}").strip()
        row.updated_at = datetime.utcnow()
        await session.commit()
        await session.refresh(row)
        return serialize(row)


async def delete_wish(wish_id: str) -> bool:
    async with async_session() as session:
        result = await session.execute(delete(WishlistItemModel).where(WishlistItemModel.id == wish_id))
        await session.commit()
        return bool(result.rowcount)


async def wishes_since(hours: int = 24) -> List[Dict[str, Any]]:
    """Wishes logged or re-wanted in the last ``hours`` — Today's digest."""
    since = datetime.utcnow() - timedelta(hours=hours)
    async with async_session() as session:
        rows = (await session.execute(
            select(WishlistItemModel)
            .where(WishlistItemModel.updated_at >= since)
            .order_by(WishlistItemModel.updated_at.desc())
            .limit(20)
        )).scalars().all()
    return [serialize(r) for r in rows]
