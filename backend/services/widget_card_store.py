"""What Edward has drawn on the owner's widget — the rows (2026-11-09).

``widget_cards`` is his memory of the surface: one small row per card, kept
when the ``screen`` tool puts one up, read by the surfaces pulse into its
trigger (never into ``signal_parts``: a card he drew is not news that runs
a pulse). The judgment about what to draw stays his; see
``services/widget_cards.py`` for the pure half and the why.

- ``record_card`` writes the row (his kind folded into a family, a title to
  remember it by, the offered spark it took up), closes the riddle a reveal
  answers, and prunes to the newest ``KEEP_CARDS`` — so storage is bounded
  by the write that grows it. The last card drawn again within minutes
  replaces its row (``widget_cards.is_redraw``): a fix is not a repeat.
  Never raises.
- ``recent_cards`` is the whole kept history, oldest first.
- ``backfill_from_ledger`` seeds the table once from the pulse's own
  decision notes in ``ledger_events`` (30 days of "I replaced the octopus
  card … with a riddle"), only the cards a note can name, only rows older
  than the first card he drew after this shipped, and never twice.

The spark the pulse offered rides a context variable set around the turn,
so a card drawn in the owner's own chat is never stamped with a pulse's offer.
"""

from __future__ import annotations

import json
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from services import widget_cards as wc

# Off in unit tests (conftest): a fire-and-forget row from a test without
# the test database is a write on a loop about to close.
ENABLED = True
BACKFILL_LEDGER_ROWS = 600

OFFERED_SPARKS: ContextVar[Tuple[Tuple[str, str], ...]] = ContextVar("widget_sparks_offered", default=())
# the pulse's trigger reason ("cron", "notice", …) around its turn, so
# a card's provenance says which pulse drew it.
PULSE_TRIGGER: ContextVar[Optional[str]] = ContextVar("widget_pulse_trigger", default=None)

_backfill_checked = False


def reset_for_tests() -> None:
    global _backfill_checked
    _backfill_checked = False


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_card(row: Any) -> Dict[str, Any]:
    def aware(dt: Optional[datetime]) -> Optional[datetime]:
        return dt.replace(tzinfo=timezone.utc) if dt is not None else None

    return {"id": row.id, "at": aware(row.created_at), "kind": row.kind or "other", "title": row.title or "",
            "note": row.note or "", "spark": row.spark, "answer": row.answer,
            "answered_at": aware(row.answered_at), "source": row.source or "",
            "provenance": _loads_provenance(getattr(row, "provenance", None))}


def _loads_provenance(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    try:
        out = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return out if isinstance(out, dict) else None


async def _checked_provenance(session: Any, provenance: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The provenance to keep: bounded, and the memory ids he cited split
    into those that exist (``memory_ids``) and those that do not
    (``missing``) — a fact for him, never a refusal."""
    if not isinstance(provenance, dict):
        return None
    from sqlalchemy import select
    from services.database import MemoryModel

    prov = dict(provenance)
    prov["said"] = " ".join(str(prov.get("said") or "").split())[: wc.MAX_SAID_CHARS]
    prov["source"] = [s for s in prov.get("source") or [] if isinstance(s, dict)][: wc.MAX_SOURCES]
    cited = [str(s.get("ref") or "").strip() for s in prov["source"] if s.get("kind") == "memory"]
    cited = [c for c in cited if c]
    found: set = set()
    if cited:
        found = set((await session.execute(select(MemoryModel.id).where(MemoryModel.id.in_(cited)))).scalars().all())
    prov["memory_ids"] = [c for c in cited if c in found]
    prov["missing"] = [c for c in cited if c not in found]
    return prov


async def recent_cards(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """The kept history, oldest first (at most ``KEEP_CARDS``). Raises on a
    database error; ``load_for_pulse`` is the never-raising reader."""
    if not ENABLED:
        return []
    from sqlalchemy import select
    from services.database import WidgetCardModel, async_session

    async with async_session() as session:
        rows = (await session.execute(
            select(WidgetCardModel).order_by(WidgetCardModel.created_at.desc(), WidgetCardModel.id.desc())
            .limit(int(limit or wc.KEEP_CARDS))
        )).scalars().all()
    return [_as_card(r) for r in reversed(rows)]


async def load_for_pulse() -> List[Dict[str, Any]]:
    """The history for the pulse's trigger, seeded from the ledger the first
    time a process asks. Never raises: a pulse without its memory is still
    a pulse."""
    if not ENABLED:
        return []
    global _backfill_checked
    try:
        if not _backfill_checked:
            added = await backfill_from_ledger()
            # Only once it has really run: a database blip on the first
            # pulse must not skip the seed until the next restart.
            _backfill_checked = True
            if added:
                print(f"[widget-cards] seeded {added} cards from the pulse's ledger notes")
        return await recent_cards()
    except Exception as exc:  # noqa: BLE001
        print(f"[widget-cards] history unavailable: {type(exc).__name__}: {exc}")
        return []


async def record_card(*, note: str = "", kind: Optional[str] = None, title: Optional[str] = None,
                      answer: Optional[str] = None, source: str = "", text: str = "",
                      provenance: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Keep the card that just went up. ``kind`` and ``title`` are his own
    words (the note decides when he gave none); ``answer`` is kept only for
    a riddle; ``text`` is what the card says (its HTML), used to tell which
    open riddle a reveal answers. Returns the kept card, or None when the
    store is off or the write failed — the card itself is already up."""
    if not ENABLED:
        return None
    try:
        from sqlalchemy import delete, select, update
        from services.database import WidgetCardModel, async_session

        clean_note = " ".join(str(note or "").split())[: wc.MAX_NOTE_CHARS]
        card_kind = wc.kind_of(kind, clean_note)[: wc.MAX_KIND_CHARS] or "other"
        card_title = wc.handle_of(title, clean_note, card_kind)[: wc.MAX_TITLE_CHARS]
        kept_answer = " ".join(str(answer or "").split())[: wc.MAX_ANSWER_CHARS] if card_kind == "riddle" else ""
        spark = wc.spark_for(card_kind, OFFERED_SPARKS.get())
        now = _now()
        async with async_session() as session:
            if card_kind == "answer":
                open_rows = (await session.execute(
                    select(WidgetCardModel)
                    .where(WidgetCardModel.kind == "riddle", WidgetCardModel.answered_at.is_(None),
                           WidgetCardModel.source != "backfill")
                    .order_by(WidgetCardModel.created_at.asc())
                )).scalars().all()
                owed = wc.open_riddles([_as_card(r) for r in open_rows], now.replace(tzinfo=timezone.utc))
                # What the card shows, never its markup (``text-shadow`` is
                # not the answer "a shadow"); and only an answer he called
                # one may close the oldest riddle when it names none.
                shown, spoken = wc.card_text(text)
                said_answer = bool(str(kind or "").strip()) and wc.kind_of(kind, "") == "answer"
                closing = wc.riddle_to_close(
                    owed, " . ".join([card_title, clean_note, shown] + [value for _name, value in spoken]),
                    said_answer=said_answer)
                if closing is not None:
                    # Every open riddle with that answer: one riddle drawn
                    # twice is answered once (Dec 16-18: two "candle" rows,
                    # two reveals).
                    same = wc._answer_phrase(closing.get("answer") or "")
                    ids = [c["id"] for c in owed
                           if c["id"] == closing["id"] or (same and wc._answer_phrase(c.get("answer") or "") == same)]
                    await session.execute(update(WidgetCardModel).where(WidgetCardModel.id.in_(ids))
                                          .values(answered_at=now))
            # A redraw is one card: the last card drawn again within minutes
            # (a stray word fixed, a line pulled back inside the edge)
            # replaces its row instead of reading as a repeat.
            last = (await session.execute(
                select(WidgetCardModel).order_by(WidgetCardModel.created_at.desc(), WidgetCardModel.id.desc()).limit(1)
            )).scalar_one_or_none()
            prov = await _checked_provenance(session, provenance)
            values = dict(created_at=now, kind=card_kind, title=card_title or None, note=clean_note or None,
                          spark=(spark or None) and spark[:160], source=(str(source or "") or "unknown")[:32],
                          provenance=json.dumps(prov, default=str) if prov is not None else None)
            # what he has shown in SHOWN_DAYS, for the repeat fact
            # and for a riddle he is drawing again while it is still owed.
            aware_now = now.replace(tzinfo=timezone.utc)
            shown = [_as_card(r) for r in (await session.execute(
                select(WidgetCardModel).where(WidgetCardModel.created_at >= now - timedelta(days=wc.SHOWN_DAYS))
                .order_by(WidgetCardModel.created_at.asc(), WidgetCardModel.id.asc())
            )).scalars().all()]
            repeat = wc.near_repeat(shown, kind=card_kind, title=card_title or clean_note, answer=kept_answer,
                                    text=text, now=aware_now)
            same_riddle = None
            if card_kind == "riddle" and kept_answer:
                phrase = wc._answer_phrase(kept_answer)
                same_riddle = next((c for c in reversed(wc.open_riddles(shown, aware_now))
                                    if phrase and wc._answer_phrase(c.get("answer") or "") == phrase), None)
            if last is not None and wc.is_redraw(_as_card(last), card_kind, card_title or clean_note, aware_now):
                row = last
                for name, value in values.items():
                    setattr(row, name, value)
                row.answer = kept_answer or row.answer
            elif same_riddle is not None:
                # The riddle drawn again while it is still owed (Dec 16: the
                # noon candle riddle, redrawn at dusk) is the same riddle:
                # its row keeps when it was asked, so one answer is owed.
                row = await session.get(WidgetCardModel, same_riddle["id"])
                row.title, row.note = values["title"], values["note"]
                row.provenance = values["provenance"] or row.provenance
            else:
                row = WidgetCardModel(answer=kept_answer or None, **values)
                session.add(row)
            await session.flush()
            # Bounded by the write that grows it: keep the newest KEEP_CARDS.
            edge = (await session.execute(
                select(WidgetCardModel.created_at)
                .order_by(WidgetCardModel.created_at.desc(), WidgetCardModel.id.desc())
                .offset(max(1, int(wc.KEEP_CARDS)) - 1).limit(1)
            )).scalar_one_or_none()
            if edge is not None:
                await session.execute(delete(WidgetCardModel).where(WidgetCardModel.created_at < edge))
            await session.commit()
            kept = _as_card(row)
            kept["repeat"] = repeat
            return kept
    except Exception as exc:  # noqa: BLE001
        print(f"[widget-cards] card not kept: {type(exc).__name__}: {exc}")
        return None


async def backfill_from_ledger() -> int:
    """Seed the history from the pulse's decision notes, once: only while no
    backfilled row exists, and only with notes older than the oldest card
    already kept (so nothing he drew since is doubled). Returns how many
    cards were added."""
    if not ENABLED:
        return 0
    from sqlalchemy import func, select
    from services.database import LedgerEventModel, WidgetCardModel, async_session

    async with async_session() as session:
        already = (await session.execute(
            select(func.count()).select_from(WidgetCardModel).where(WidgetCardModel.source == "backfill")
        )).scalar_one()
        if already:
            return 0
        oldest = (await session.execute(select(func.min(WidgetCardModel.created_at)))).scalar_one_or_none()
        query = (select(LedgerEventModel)
                 .where(LedgerEventModel.kind == "decision", LedgerEventModel.source == "pulse",
                        LedgerEventModel.outcome == "changed"))
        if oldest is not None:
            query = query.where(LedgerEventModel.created_at < oldest)
        rows = (await session.execute(
            query.order_by(LedgerEventModel.created_at.desc()).limit(BACKFILL_LEDGER_ROWS)
        )).scalars().all()
        added = 0
        for r in reversed(rows):
            got = wc.card_from_decision(r.reason or "")
            # Only a card the note can name: "other" rows (the calendar
            # glances from before the widget was a gift) are noise as memory.
            if got is None or got["kind"] == "other":
                continue
            session.add(WidgetCardModel(created_at=r.created_at, kind=got["kind"][: wc.MAX_KIND_CHARS],
                                        title=got["title"][: wc.MAX_TITLE_CHARS] or None,
                                        note=got["note"][: wc.MAX_NOTE_CHARS] or None, source="backfill"))
            added += 1
        if added:
            await session.commit()
        return added
