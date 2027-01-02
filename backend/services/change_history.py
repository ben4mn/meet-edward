"""What a memory or a page said before, and the way back.

Editing freely is easier when nothing is lost by it: every
change of a memory's words, kind or horizon and of a page's text, title or tags
leaves what stood there in ``memory_changes`` (the table sleep's tidy already
writes), whoever made it. ``memory(action="undo", id=…)`` puts the last one
back; undoing twice brings the change back again.

Verified forget takes the history with the row (``forget_service``).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

PAGE = "page"
EDIT = "edit"
ROW_COLUMNS = ("content", "memory_type", "temporal_nature", "origin", "about", "importance", "confidence")
# What counts as an edit of a row; a score moving by itself (reinforcement) is not one.
EDITED_COLUMNS = ("content", "memory_type", "temporal_nature", "origin", "about", "valid_until")
SHOWN_CHARS = 200


def _now() -> datetime:
    from services import timezone_utils

    return timezone_utils.utcnow_naive()


def row_state(m: Any) -> Dict[str, Any]:
    """A memory as the history keeps it. Pure."""
    state = {c: getattr(m, c) for c in ROW_COLUMNS}
    state["valid_until"] = m.valid_until.isoformat() if m.valid_until else None
    return state


def page_state(doc: Any) -> Dict[str, Any]:
    return {"title": doc.title, "content": doc.content, "tags": doc.tags}


def note(session: Any, id_: str, before: Dict[str, Any], after: Dict[str, Any], *, action: str = EDIT,
         why: Optional[str] = None) -> bool:
    """Keep ``before`` when the edit changed something, in the caller's own
    transaction. Returns whether it did."""
    from services.database import MemoryChangeModel

    keys = before.keys() if action == PAGE else EDITED_COLUMNS
    if all(before.get(k) == after.get(k) for k in keys):
        return False
    session.add(MemoryChangeModel(stamp=_now(), memory_id=id_, action=action, by="edit", why=why,
                                  before_json=json.dumps(before, ensure_ascii=False), after=after.get("content")))
    return True


async def earlier(id_: str, limit: int = 3) -> List[Dict[str, Any]]:
    """The last changes of one memory or page, newest first."""
    from sqlalchemy import select

    from services.database import MemoryChangeModel, async_session

    async with async_session() as session:
        rows = (await session.execute(select(MemoryChangeModel).where(MemoryChangeModel.memory_id == id_)
                                      .order_by(MemoryChangeModel.id.desc()).limit(limit))).scalars().all()
    return [{"at": r.stamp, "action": r.action, "by": r.by, "why": r.why, "into": r.into_id,
             "before": json.loads(r.before_json)} for r in rows]


async def undo(id_: str) -> Optional[str]:
    """Put back what stood before the last change of this memory or page.
    None when there is no change on record; else what was done, in a line."""
    from sqlalchemy import select

    from services.database import DocumentModel, MemoryChangeModel, MemoryModel, async_session
    from services.memory_service import get_embedding
    from services.provenance_service import dump_source_ref, parse_source_ref

    async with async_session() as session:
        last = (await session.execute(select(MemoryChangeModel).where(MemoryChangeModel.memory_id == id_)
                                      .order_by(MemoryChangeModel.id.desc()).limit(1))).scalar_one_or_none()
        if last is None:
            return None
        was = json.loads(last.before_json)
        when = f"{last.stamp:%Y-%m-%d %H:%M} UTC"
        if last.action == PAGE:
            doc = await session.get(DocumentModel, id_)
            if doc is None:
                return None
            now_state = page_state(doc)
            doc.title, doc.content, doc.tags = was["title"], was["content"], was["tags"]
            doc.embedding = get_embedding(f"{doc.title} {(doc.content or '')[:500]}")
            note(session, id_, now_state, page_state(doc), action=PAGE, why="undone")
            await session.commit()
            return (f"ok (\"{was['title']}\" is back as it was before the change of {when}: "
                    f"{len(now_state['content'] or ''):,} → {len(was['content'] or ''):,} characters)")
        m = await session.get(MemoryModel, id_)
        if m is None:
            return None
        now_state = row_state(m)
        if m.content != was["content"]:
            m.embedding = get_embedding(was["content"])
            m.reviewed_at = None
        for column in ROW_COLUMNS:
            setattr(m, column, was[column])
        m.valid_until = datetime.fromisoformat(was["valid_until"]) if was.get("valid_until") else None
        ref = parse_source_ref(m.source_ref)
        if ref.pop("tidied", None) is not None:
            m.source_ref = dump_source_ref(ref)
        note(session, id_, now_state, row_state(m), why="undone")
        await session.commit()
        tail = f"; it had been merged into {last.into_id}, which keeps its text" if last.into_id else ""
        return f"ok (as it was before the {last.action} of {when}: “{was['content'][:SHOWN_CHARS]}”{tail})"
