"""``GET /api/health/spend?days=7``: what Edward spent and what it bought.

``claude`` is ``llm_spend.claude_block`` (today's spend by label, the credit
left, a per-day series) with the out-of-credit episodes; ``bought`` counts
what the spend produced — memories extracted and used, mind wakes by outcome,
pushes sent and opened, documents written, what the owner did with it in the apps —
from the tables that already record them.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict


async def _bought(session, since: datetime) -> Dict[str, Any]:
    """What the spend produced, from the tables that already record it.
    Each count is isolated: one missing table degrades the section."""
    from sqlalchemy import func, select
    from services.database import (
        TurnLogModel, LedgerEventModel, PushLogModel, DocumentModel, UserSignalModel,
    )

    out: Dict[str, Any] = {}

    async def _try(name: str, fn) -> None:
        try:
            await fn()
        except Exception as exc:  # noqa: BLE001
            out.setdefault("errors", {})[name] = str(exc)[:120]
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001
                pass

    async def memories():
        extracted, used, turns = (await session.execute(
            select(func.coalesce(func.sum(TurnLogModel.memories_extracted), 0),
                   func.coalesce(func.sum(TurnLogModel.memories_used), 0),
                   func.count())
            .where(TurnLogModel.started_at >= since)
        )).one()
        out.update(memories_extracted=int(extracted), memories_used=int(used), turns=int(turns))

    async def wakes():
        rows = (await session.execute(
            select(LedgerEventModel.outcome, func.count())
            .where(LedgerEventModel.kind == "mind", LedgerEventModel.created_at >= since)
            .group_by(LedgerEventModel.outcome)
        )).all()
        out["mind_wakes"] = {str(o): int(c) for o, c in rows}

    async def pushes():
        sent, opened = (await session.execute(
            select(func.count().filter(PushLogModel.sent > 0),
                   func.count().filter(PushLogModel.opened_at.isnot(None)))
            # Not Live Activity pushes (``live:working`` / ``live:asking``,
            # 2026-11-09): an hour-long wake writes dozens of status rows
            # nobody "opens", and counted here they would read as the owner
            # ignoring what Edward pushed.
            .where(PushLogModel.sent_at >= since, PushLogModel.source.not_like("live:%"))
        )).one()
        out.update(pushes_sent=int(sent), pushes_opened=int(opened))

    async def documents():
        out["documents_created"] = int((await session.execute(
            select(func.count()).select_from(DocumentModel).where(DocumentModel.created_at >= since)
        )).scalar_one())

    async def signals():
        rows = (await session.execute(
            select(UserSignalModel.kind, func.count())
            .where(UserSignalModel.created_at >= since)
            .group_by(UserSignalModel.kind)
        )).all()
        out["signals"] = {str(k): int(c) for k, c in rows}

    for name, fn in (("memories", memories), ("mind_wakes", wakes), ("pushes", pushes),
                     ("documents", documents), ("signals", signals)):
        await _try(name, fn)
    return out


async def build_spend_report(days: int = 7) -> Dict[str, Any]:
    from services import llm_spend
    from services.database import async_session

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as session:
        bought = await _bought(session, now - timedelta(days=days))
    report: Dict[str, Any] = {"generated_at": now.isoformat() + "Z", "window_days": days, "bought": bought}
    try:
        report["claude"] = await llm_spend.claude_block(days=days)
    except Exception as exc:  # noqa: BLE001 — one section must not sink the report
        report["claude"] = {"error": str(exc)[:120]}
    # Credit truth: the ledger's figure is his own spend; when the API
    # said the credit was out is a fact from llm_calls, newest first.
    try:
        episodes = await llm_spend.credit_out_episodes()
        report["claude"]["credit_out_episodes"] = episodes
        report["claude"]["last_credit_out"] = episodes[0] if episodes else None
    except Exception as exc:  # noqa: BLE001
        report["claude"]["credit_out_episodes_error"] = str(exc)[:120]
    return report
