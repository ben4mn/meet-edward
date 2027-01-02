"""``GET /api/health/spend?days=7`` — what Edward spent and
what it bought (``services/spend_report_service.py``). Behind the auth
middleware like every other ``/api/*`` route; an audit on this Mac may use
the bearer token instead (``services/audit_token.py``).

``claude.period`` (2026-12-21, the phone's Money screen): this grant
period's spend by label, from the owner's LOCAL midnight on the grant day
(``credits.period_start`` in ``claude.timezone``) — ``claude.by_purpose``
is only today. A failed read leaves ``period_error`` and the rest stands."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timezone
from typing import Any, Dict, Optional, Tuple
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query

from services.spend_report_service import build_spend_report

logger = logging.getLogger(__name__)

router = APIRouter()


def local_midnight_utc(day: str, tz_name: str) -> datetime:
    """Midnight of ``day`` in ``tz_name``, as naive UTC (the column's
    form). An unknown zone is read as UTC rather than raising. Pure."""
    try:
        tz: Any = ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001 — a bad setting must not sink the report
        tz = timezone.utc
    local = datetime.combine(date.fromisoformat(day), time.min, tzinfo=tz)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def period_plan(report: Dict[str, Any]) -> Optional[Tuple[str, str, datetime]]:
    """(period start day, zone, its start as naive UTC) from the report's
    ``claude`` block, or None when the block has no period. Pure."""
    claude = report.get("claude")
    if not isinstance(claude, dict):
        return None
    start = (claude.get("credits") or {}).get("period_start")
    if not isinstance(start, str) or not start:
        return None
    tz_name = str(claude.get("timezone") or "UTC")
    try:
        return start, tz_name, local_midnight_utc(start, tz_name)
    except ValueError:
        return None


async def period_by_purpose(start_utc: datetime) -> Dict[str, Dict[str, Any]]:
    """Calls and dollars per spend label since ``start_utc``, dearest
    first."""
    from sqlalchemy import func, select

    from services.database import async_session, LLMCallModel

    m = LLMCallModel
    async with async_session() as session:
        rows = (await session.execute(
            select(m.purpose, func.count().label("calls"), func.coalesce(func.sum(m.cost_usd), 0).label("cost"))
            .where(m.created_at >= start_utc)
            .group_by(m.purpose)
        )).all()
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        g = out.setdefault(str(r.purpose or "unknown"), {"calls": 0, "cost_usd": 0.0})
        g["calls"] += int(r.calls)
        g["cost_usd"] = round(g["cost_usd"] + float(r.cost or 0), 6)
    return dict(sorted(out.items(), key=lambda kv: (-kv[1]["cost_usd"], -kv[1]["calls"], kv[0])))


@router.get("/health/spend")
async def health_spend(days: int = Query(7, ge=1, le=30)):
    report = await build_spend_report(days)
    plan = period_plan(report)
    if plan is not None:
        start, tz_name, start_utc = plan
        try:
            report["claude"]["period"] = {"start": start, "timezone": tz_name,
                                          "by_purpose": await period_by_purpose(start_utc)}
        except Exception as exc:  # noqa: BLE001 — the breakdown is a nicety; the rest stands
            logger.warning("spend period breakdown unavailable: %s", exc)
            report["claude"]["period_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return report
