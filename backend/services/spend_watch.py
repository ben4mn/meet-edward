"""Money warnings, beside the daily cap (``services/llm_spend.py``).

The ``*/5`` ``proactive_sweep`` calls :func:`check` — code only, no model,
outside every spend path (``reach_service.tell_owner`` is delivery, not an LLM
call):

* **Credit floors**: when the credit left (``llm_spend.credits_status``, the
  figure ``/api/health/spend`` shows; only when it is tracked) falls to $50,
  $20 and $5 (``EDWARD_CREDIT_WARN_USD``, comma-separated dollars), the owner
  is told once per floor (``credit-warn:<since>:<floor>``), any hour (the
  ``credit`` origin pushes in quiet hours too).
* **A big day**: when one local day's spend passes $40
  (``EDWARD_SPEND_PACE_WARN_USD``), once that day (``spend-pace:<day>``). A
  warning only; for whoever raised the daily cap or runs without one.
* **Out of credit**: ``llm_spend._tell_credit_out`` pushes once per episode,
  with the same facts (:func:`facts_sentence`).

Each says what is left, today's spend, the pace ("about N days at this
pace") and the top 3 spenders today by label. ``EDWARD_SPEND_ALERTS=off``
silences them all."""

from __future__ import annotations

import logging
import os
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

DEFAULT_CREDIT_WARN_USD = (50.0, 20.0, 5.0)
DEFAULT_PACE_WARN_USD = 40.0
TOP_SPENDERS = 3


def _enabled() -> bool:
    return (os.getenv("EDWARD_SPEND_ALERTS") or "on").strip().lower() not in ("off", "0", "false", "no")


def _local_day(now: Optional[datetime]) -> date:
    """The owner's local day, best-effort."""
    try:
        from services import timezone_utils

        return timezone_utils.now_local().date()
    except Exception:  # noqa: BLE001 — fall back to UTC
        return (now or datetime.utcnow()).date()


def _usd(value: float) -> str:
    return f"${value:,.2f}"


def _dollars(raw: str) -> List[float]:
    out = []
    for part in raw.split(","):
        try:
            value = float(part.strip().lstrip("$"))
        except ValueError:
            continue
        if value > 0:
            out.append(value)
    return out


def credit_floors() -> tuple:
    """``EDWARD_CREDIT_WARN_USD``, dollars, descending; else
    ``DEFAULT_CREDIT_WARN_USD``. Read per call."""
    raw = (os.getenv("EDWARD_CREDIT_WARN_USD") or "").strip()
    return tuple(sorted(_dollars(raw), reverse=True)) or DEFAULT_CREDIT_WARN_USD


def pace_line() -> float:
    """``EDWARD_SPEND_PACE_WARN_USD``, else ``DEFAULT_PACE_WARN_USD``."""
    values = _dollars(os.getenv("EDWARD_SPEND_PACE_WARN_USD") or "")
    return values[0] if values else DEFAULT_PACE_WARN_USD


async def top_spenders(now: Optional[datetime] = None, limit: int = TOP_SPENDERS) -> List[Dict[str, Any]]:
    """Today's dearest spend labels (``llm_calls.purpose``), dearest first."""
    from services import llm_spend

    now = now or llm_spend._now_utc()
    _day, start, end = llm_spend.local_day_bounds(now, llm_spend._user_tz())
    groups = llm_spend.group_spend(await llm_spend._db_groups(start, end), "purpose")
    return [{"purpose": k, "cost_usd": v["cost_usd"]} for k, v in list(groups.items())[:limit]]


def facts_sentence(*, spent_today: Optional[float], top: Sequence[Dict[str, Any]],
                   remaining: Optional[float] = None, days_left: Any = None) -> str:
    """"$X left; spent $Y today; about N days at this pace. Most today:
    a $1.00, b $0.50." Pure."""
    parts = []
    if remaining is not None:
        parts.append(f"{_usd(float(remaining))} left")
    if spent_today is not None:
        parts.append(f"spent {_usd(float(spent_today))} today")
    if isinstance(days_left, (int, float)) and days_left:
        n = max(1, int(round(float(days_left))))
        parts.append(f"about {n} day{'s' if n != 1 else ''} at this pace")
    out = "; ".join(parts)
    out = (out[:1].upper() + out[1:] + ".") if out else ""
    shown = [t for t in top if t.get("purpose")][:TOP_SPENDERS]
    if shown:
        out += " Most today: " + ", ".join(f"{t['purpose']} {_usd(float(t.get('cost_usd') or 0.0))}"
                                           for t in shown) + "."
    return out.strip()


# A floor is told once: look this far back for it.
PERIOD_LOOKBACK_H = 24 * 31


async def _check_floor(credits: Dict[str, Any], spent: float, now: Optional[datetime],
                       reach_service) -> Dict[str, Any]:
    """Tell the owner once per floor as the credit falls."""
    from services import llm_spend

    remaining = credits.get("remaining_usd")
    if remaining is None or credits.get("credit_out"):
        return {"skipped": "no credits view" if remaining is None else "credit out"}
    remaining = float(remaining)
    # The tightest floor crossed: at $18, $20, never $50 again. One the count
    # began under is no news, and a new reading (a top-up) arms the floors
    # below it again.
    start = float(credits.get("start_usd") or float("inf"))
    reading = credits.get("reading") or {}
    crossed = min((f for f in credit_floors() if remaining <= f < start), default=None)
    if crossed is None:
        return {"remaining_usd": round(remaining, 2), "alerted": None}
    key = f"credit-warn:{credits.get('period_start') or _local_day(now).isoformat()}:{int(round(crossed))}"
    if reading:
        key += f":{reading['at']}"
    if await reach_service.delivered_within(key, hours=PERIOD_LOOKBACK_H):
        return {"remaining_usd": round(remaining, 2), "alerted": None, "already": crossed}
    renews = credits.get("renews_on")
    renews_s = f" The grant renews {date.fromisoformat(renews).strftime('%b %-d')}." if renews else ""
    facts = facts_sentence(spent_today=spent, top=await top_spenders(now), remaining=remaining,
                           days_left=credits.get("days_left"))
    msg = (f"Claude credit is down to {_usd(remaining)} by my ledger. {facts}{renews_s} "
           f"{llm_spend.when_out(first_person=True)} console.anthropic.com has the real number (other API keys may share it).")
    out = await reach_service.tell_owner(msg, title="Claude credit is low", urgent=True,
                                       origin=llm_spend.CREDIT_REACH_ORIGIN, dedupe_key=key)
    return {"remaining_usd": round(remaining, 2), "alerted": crossed, "reach": str(out)[:80]}


async def _check_pace(credits: Dict[str, Any], spent: float, now: Optional[datetime],
                      reach_service) -> Dict[str, Any]:
    """A big day: once per local day past the pace line. Nothing stops."""
    from services import llm_spend

    line = pace_line()
    if spent < line:
        return {"spent": round(spent, 2), "line": line, "alerted": None}
    key = f"spend-pace:{_local_day(now).isoformat()}"
    if await reach_service.delivered_within(key, hours=24):
        return {"spent": round(spent, 2), "line": line, "alerted": None, "already": True}
    facts = facts_sentence(spent_today=spent, top=await top_spenders(now), remaining=credits.get("remaining_usd"),
                           days_left=credits.get("days_left"))
    msg = f"Big day: I've spent {_usd(spent)} on Claude today, past {_usd(line)}. {facts} Just so you know."
    out = await reach_service.tell_owner(msg, title="Spend", urgent=False, origin=llm_spend.CREDIT_REACH_ORIGIN,
                                       dedupe_key=key)
    return {"spent": round(spent, 2), "line": line, "alerted": True, "reach": str(out)[:80]}


async def check(now: Optional[datetime] = None) -> Dict[str, Any]:
    """The money warnings, once each. Returns a small dict for the sweep's
    ledger. Never raises into the sweep."""
    if not _enabled():
        return {"skipped": "disabled"}
    try:
        from services import llm_spend, reach_service

        spent = float(await llm_spend.spent_today(now))
        out: Dict[str, Any] = {"spent": round(spent, 2)}
        try:
            credits = await llm_spend.credits_status(now)
        except (AttributeError, TypeError, NameError, KeyError):
            raise                      # a bug, not a transient
        except Exception as exc:  # noqa: BLE001 — the pace warning still runs
            logger.warning("credit warnings: the balance is unreadable: %s", exc)
            credits, out["credits"] = {}, {"error": type(exc).__name__}
        if credits:
            out["credits"] = await _check_floor(credits, spent, now, reach_service)
        out["pace"] = await _check_pace(credits, spent, now, reach_service)
        _LAST.clear()
        _LAST.update(out)
        return out
    except (AttributeError, TypeError, NameError, KeyError, ImportError) as exc:
        # A bug in this file, not a transient: loud, because the failure mode
        # here is looking healthy.
        logger.error("spend_watch BUG (no alert ran, fix this): %s: %s", type(exc).__name__, exc)
        return {"error": f"{type(exc).__name__}", "bug": True}
    except Exception as exc:  # noqa: BLE001 — a watch must never break the sweep
        logger.warning("spend_watch failed: %s", exc)
        return {"error": f"{type(exc).__name__}"}


_LAST: Dict[str, Any] = {}


def last_check() -> Dict[str, Any]:
    return dict(_LAST)
