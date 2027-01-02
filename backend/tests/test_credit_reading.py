"""What Edward is told about his credit."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from services import llm_spend as ls, spend_watch, spool_service
from tests.test_spend_watch import _wire
from tests.edward_home import _cli, _spooled, home  # noqa: F401

NOW = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)


def _view(**kw):
    args = dict(source="grant", start_usd=200.0, grant=200.0, since=date(2026, 12, 11), renews_on=date(2027, 1, 11),
                spent=106.0, spent_before_today=104.0, today=date(2026, 12, 26), burn_spent=27.0, burn_span_days=3.0)
    return ls.credit_view(**{**args, **kw})


@pytest.mark.unit
def test_running_out_is_told_as_it_is(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv(ls.FAILOVER_ENV, "on")
    for line in (ls.pace_line(_view()), ls.budget_line(_view(), spent_today=2.0)):
        assert "cannot answer" not in line and "still answers Ellis" in line and "DeepSeek" in line
    monkeypatch.setenv(ls.FAILOVER_ENV, "off")
    assert "can't answer anyone, Ellis included" in ls.pace_line(_view())


@pytest.mark.unit
def test_the_count_starts_from_a_real_balance():
    view = _view(source="console", start_usd=48.0, spent=1.5, spent_before_today=0.0,
                 reading={"usd": 48.0, "at": "2026-12-26T15:00:00Z"})
    assert view["remaining_usd"] == pytest.approx(46.5) and view["source"] == "console"
    line = ls.budget_line(view, spent_today=2.0)
    assert "Credit left: $46.50" in line and "$48.00 the Console showed on Dec 26" in line


@pytest.mark.integration
async def test_a_spooled_reading_is_what_credits_status_counts_from(clean_db, home, monkeypatch):  # noqa: F811
    from services import timezone_utils
    from services.database import LLMCallModel, async_session

    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: ZoneInfo("America/Chicago"))
    monkeypatch.setattr(ls, "_now_utc", lambda: NOW)
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")

    def row(at, cost):
        return LLMCallModel(created_at=at, provider="anthropic", model="claude-sonnet-5-6", purpose="mind:free",
                            priority="interactive", input_tokens=1, cache_read_tokens=0, cache_write_tokens=0,
                            output_tokens=1, thinking_tokens=0, web_searches=0, cost_usd=cost, ok=True)

    async with async_session() as s:
        s.add_all([row(datetime(2026, 12, 20, 12), 90.0), row(datetime(2026, 12, 26, 17), 3.0)])
        await s.commit()
    assert (await ls.credits_status(NOW))["remaining_usd"] == pytest.approx(107.0)

    await spool_service.act({"cmd": "credit", "usd": 48.0, "at": datetime(2026, 12, 26, 16, tzinfo=timezone.utc)})
    view = await ls.credits_status(NOW)
    assert view["remaining_usd"] == pytest.approx(45.0) and view["spent_usd"] == pytest.approx(3.0)
    # The grant's renewal starts a fresh count.
    after = await ls.credits_status(datetime(2027, 1, 12, 18, tzinfo=timezone.utc))
    assert after["reading"] is None and after["remaining_usd"] == pytest.approx(200.0)


@pytest.mark.unit
def test_the_cli_takes_the_amount_as_the_console_prints_it(home):  # noqa: F811
    assert _cli(home, "credit", "$1,048.20").returncode == 0
    item = spool_service.parse(_spooled(home)[0])
    assert item["cmd"] == "credit" and item["usd"] == 1048.20 and item["at"].tzinfo is not None
    assert _cli(home, "credit", "plenty").returncode != 0
    assert spool_service.parse({"cmd": "credit", "usd": "nan", "at": "2026-12-26T09:00:00-0600"}) is None


@pytest.mark.unit
async def test_a_reading_warns_only_for_floors_below_it_and_a_new_one_arms_them_again(monkeypatch):
    async def status(now=None):
        return {"remaining_usd": left, "days_left": 5.0, "period_start": "2026-12-11", "start_usd": 48.0,
                "reading": {"usd": 48.0, "at": at}}

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    left, at = 46.0, "2026-12-26T15:00:00Z"
    r = _wire(monkeypatch)
    monkeypatch.setattr(ls, "credits_status", status)
    await spend_watch.check()
    assert r.calls == []
    left = 19.0
    await spend_watch.check()
    at = "2026-12-30T15:00:00Z"
    await spend_watch.check()
    keys = [c["dedupe_key"] for c in r.calls]
    assert len(set(keys)) == 2 and all(k.startswith("credit-warn:2026-12-11:20:") for k in keys)
    assert "stop answering" not in r.calls[0]["message"] and "DeepSeek" in r.calls[0]["message"]
