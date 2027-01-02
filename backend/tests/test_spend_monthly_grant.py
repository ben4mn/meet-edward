"""An optional monthly grant that expires unspent."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from services import llm_spend as ls

CHI = ZoneInfo("America/Chicago")


# ------------------------------------------------------------ the period --

@pytest.mark.parametrize("today,start,renews", [
    (date(2026, 11, 23), date(2026, 11, 11), date(2026, 12, 11)),
    (date(2026, 11, 11), date(2026, 11, 11), date(2026, 12, 11)),   # The grant day opens a period
    (date(2026, 11, 10), date(2026, 10, 11), date(2026, 11, 11)),
    (date(2026, 12, 25), date(2026, 12, 11), date(2027, 1, 11)),    # Across a year
    (date(2027, 1, 3), date(2026, 12, 11), date(2027, 1, 11)),
])
def test_the_period_runs_from_the_last_grant_to_the_next(today, start, renews):
    assert ls.grant_period(today, 11) == (start, renews)


def test_a_grant_day_past_the_month_s_end_is_its_last_day():
    assert ls.grant_period(date(2027, 2, 28), 31) == (date(2027, 2, 28), date(2027, 3, 31))
    assert ls.grant_period(date(2027, 2, 27), 31) == (date(2027, 1, 31), date(2027, 2, 28))


# ------------------------------------------------------------ the env --

def test_the_grant_comes_from_the_env(monkeypatch):
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    monkeypatch.setenv("EDWARD_CREDIT_EXTRA_USD", "50")
    g = ls.grant_settings()
    assert (g.grant, g.day, g.extra) == (200.0, 11, 50.0)
    assert ls.SpendLimits.from_env().grant == 250.0


def test_a_grant_is_optional(monkeypatch):
    for key in ("EDWARD_CREDIT_GRANT_USD", "EDWARD_CREDITS_START_USD", "EDWARD_CREDITS_START_DATE"):
        monkeypatch.delenv(key, raising=False)
    assert ls.grant_settings().grant == 0.0 and ls.prepaid_start() is None
    monkeypatch.setenv("EDWARD_CREDITS_START_USD", "100")
    assert ls.prepaid_start() is None                        # it takes both
    monkeypatch.setenv("EDWARD_CREDITS_START_DATE", "2026-11-11")
    assert ls.prepaid_start() == (100.0, date(2026, 11, 11))


def test_the_pack_line_tells_him_the_facts():
    view = ls.credit_view(source="grant", start_usd=200.0, grant=200.0, since=date(2026, 11, 11),
                          renews_on=date(2026, 12, 11), spent=85.0, spent_before_today=80.0, today=date(2026, 11, 23),
                          burn_spent=0.0, burn_span_days=1.0)
    assert view["remaining_usd"] == pytest.approx(115.0)
    assert view["days_to_renewal"] == 18
    line = ls.budget_line(view, spent_today=5.0)
    assert "$85.00 of this month's $200 grant" in line.lower()
    assert "$115.00" in line and "estimate" in line          # The ledger's figure, labelled as such
    assert "renews Dec 11" in line and "my own spend" in line
    assert "credit left: $115.00" in line.lower() and "your own work today" not in line.lower()


# ------------------------------------------------------------ the read --

@pytest.mark.integration
async def test_credits_status_sums_the_period_and_remembers_the_day_start(clean_db, monkeypatch):
    from services import timezone_utils
    from services.database import LLMCallModel, async_session

    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: CHI)
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    now = datetime(2026, 11, 23, 18, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(ls, "_now_utc", lambda: now)

    def row(at, cost):
        return LLMCallModel(created_at=at, provider="anthropic", model="claude-sonnet-5-5", purpose="turn:chat",
                            priority="interactive", input_tokens=1, cache_read_tokens=0, cache_write_tokens=0,
                            output_tokens=1, thinking_tokens=0, web_searches=0, cost_usd=cost, ok=True)

    async with async_session() as s:
        s.add(row(datetime(2026, 11, 11, 5, 0), 40.0))
        s.add(row(datetime(2026, 11, 11, 7, 0), 30.0))    # Nov 11, 1 am: this period
        s.add(row(datetime(2026, 11, 20, 18, 0), 50.0))
        s.add(row(datetime(2026, 11, 23, 15, 0), 5.0))    # today
        await s.commit()
    ls.reset_balance_cache()
    view = await ls.credits_status(now)
    assert view["spent_usd"] == pytest.approx(85.0)
    assert view["remaining_usd"] == pytest.approx(115.0)
    assert view["renews_on"] == "2026-12-11"
    assert ls.balance_cached() == pytest.approx(120.0)               # Left when today began
    lim = ls.limits_now()
    assert lim.days_left == 18 and lim.balance == pytest.approx(120.0)
