"""What Edward says about money unasked: the credit running low, a day that runs fast, the credit out.
None of it stops a call (the daily cap does that: ``test_llm_spend.py``)."""

from __future__ import annotations

from services import llm_spend as ls


class _Reach:
    def __init__(self):
        self.calls = []
        self.delivered = set()

    async def tell_owner(self, message, title=None, urgent=False, link=None, *, origin=None, dedupe_key=None, **kw):
        self.calls.append({"message": message, "title": title, "urgent": urgent, "origin": origin,
                           "dedupe_key": dedupe_key})
        self.delivered.add(dedupe_key)
        return "pushed"

    async def delivered_within(self, key, hours=24):
        return key in self.delivered


def _wire(monkeypatch, *, remaining, today, days_left=6.0,
          top=(("mind:free", 9.0), ("turn:chat", 4.0), ("pulse", 2.0), ("background", 0.5))):
    from services import reach_service, spend_watch

    monkeypatch.setenv("EDWARD_SPEND_ALERTS", "on")
    for name in ("EDWARD_CREDIT_WARN_USD", "EDWARD_SPEND_PACE_WARN_USD", "EDWARD_CREDIT_FLOORS_USD"):
        monkeypatch.delenv(name, raising=False)

    async def _spent(now=None, *, fresh=False):
        return today

    async def _status(now=None):
        return {"remaining_usd": remaining, "days_left": days_left, "burn_window_days": 3, "grant_usd": 200.0,
                "extra_usd": 0.0, "spent_usd": 200.0 - remaining, "period_start": "2026-12-11",
                "renews_on": "2027-01-11", "credit_out": False}

    async def _top(now=None, limit=3):
        return [{"purpose": p, "cost_usd": c} for p, c in top][:limit]

    monkeypatch.setattr(ls, "spent_today", _spent)
    monkeypatch.setattr(ls, "credits_status", _status)
    monkeypatch.setattr(spend_watch, "top_spenders", _top)
    r = _Reach()
    monkeypatch.setattr(reach_service, "tell_owner", r.tell_owner)
    monkeypatch.setattr(reach_service, "delivered_within", r.delivered_within)
    return r, spend_watch


async def test_plenty_left_and_a_quiet_day_says_nothing(monkeypatch):
    r, sw = _wire(monkeypatch, remaining=150.0, today=3.0)
    await sw.check()
    assert r.calls == []


async def test_a_credit_floor_warns_once_per_grant_period_with_the_facts(monkeypatch):
    r, sw = _wire(monkeypatch, remaining=18.0, today=7.25)
    await sw.check()
    assert len(r.calls) == 1
    c = r.calls[0]
    assert c["dedupe_key"] == "credit-warn:2026-12-11:20"
    assert c["origin"] == ls.CREDIT_REACH_ORIGIN and c["urgent"] is True   # Pushes at any hour
    for must in ("$18.00", "$7.25", "about 6 days at this pace", "mind:free", "turn:chat", "pulse"):
        assert must in c["message"], must
    assert "background" not in c["message"]       # The top 3 only
    await sw.check()
    assert len(r.calls) == 1                      # Never repeated


async def test_each_floor_fires_once_as_the_credit_falls(monkeypatch):
    r, sw = _wire(monkeypatch, remaining=45.0, today=1.0)
    await sw.check()
    _wire_again = _wire(monkeypatch, remaining=4.0, today=1.0)[0]
    _wire_again.delivered = r.delivered
    await sw.check()
    assert [c["dedupe_key"] for c in r.calls] == ["credit-warn:2026-12-11:50"]
    assert [c["dedupe_key"] for c in _wire_again.calls] == ["credit-warn:2026-12-11:5"]


async def test_floors_are_env_tunable(monkeypatch):
    r, sw = _wire(monkeypatch, remaining=90.0, today=1.0)
    monkeypatch.setenv("EDWARD_CREDIT_WARN_USD", "100,10")
    await sw.check()
    assert [c["dedupe_key"] for c in r.calls] == ["credit-warn:2026-12-11:100"]


async def test_a_big_day_is_a_pace_warning_once(monkeypatch):
    r, sw = _wire(monkeypatch, remaining=150.0, today=41.0)
    await sw.check()
    assert len(r.calls) == 1
    c = r.calls[0]
    assert c["dedupe_key"].startswith("spend-pace:") and "$41.00" in c["message"] and "mind:free" in c["message"]
    await sw.check()
    assert len(r.calls) == 1


async def test_the_pace_line_is_env_tunable(monkeypatch):
    r, sw = _wire(monkeypatch, remaining=150.0, today=12.0)
    monkeypatch.setenv("EDWARD_SPEND_PACE_WARN_USD", "10")
    await sw.check()
    assert len(r.calls) == 1 and r.calls[0]["dedupe_key"].startswith("spend-pace:")


async def test_no_fraction_of_a_cap_alerts_any_more(monkeypatch):
    r, sw = _wire(monkeypatch, remaining=150.0, today=30.0)
    monkeypatch.setenv("EDWARD_DAILY_SPEND_CAP_USD", "10")
    await sw.check()
    assert r.calls == []


async def test_the_credit_out_push_carries_todays_spend_and_top_spenders(monkeypatch):
    from datetime import datetime, timezone

    from services import spend_watch

    async def _spent(now=None, *, fresh=False):
        return 12.5

    async def _top(now=None, limit=3):
        return [{"purpose": "mind:free", "cost_usd": 8.0}, {"purpose": "turn:chat", "cost_usd": 3.0}]

    monkeypatch.setattr(ls, "spent_today", _spent)
    monkeypatch.setattr(spend_watch, "top_spenders", _top)
    text = await ls.credit_out_push_facts(datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc))
    assert "$12.50" in text and "mind:free" in text and "turn:chat" in text
