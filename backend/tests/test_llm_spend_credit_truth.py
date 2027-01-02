"""Credit truth: the ledger never claims money it cannot see."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from services import llm_spend as ls

CHI = ZoneInfo("America/Chicago")
TODAY = date(2026, 12, 3)
CREDIT_ERR = ("credit_exhausted: Your credit balance is too low to access the Anthropic API. Please go to "
              "Plans & Billing to upgrade or purchase credits.")


@pytest.fixture
def episode(monkeypatch):
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    monkeypatch.delenv("EDWARD_CREDIT_EXTRA_USD", raising=False)
    monkeypatch.setattr(ls, "_today_local", lambda: TODAY)
    told = []

    async def _tell(msg, **kw):
        told.append((msg, kw))
        return "told"

    monkeypatch.setattr("services.reach_service.tell_owner", _tell)

    async def _none():
        return None

    monkeypatch.setattr(ls, "_open_told_episode", _none, raising=False)
    ls.reset_credit_state()
    ls.reset_balance_cache()
    clock = [1000.0]
    monkeypatch.setattr(ls, "_clock", lambda: clock[0])
    ls.remember_balance(150.0, TODAY)
    yield {"told": told, "clock": clock}
    ls.reset_credit_state()
    ls.reset_balance_cache()


# ------------------------------------------------------- left is zero --

def test_after_the_api_says_credit_is_out_the_limits_report_nothing_left(episode):
    assert ls.limits_now().balance == pytest.approx(150.0)
    ls.note_credit_exhausted()
    lim = ls.limits_now()
    assert lim.balance == 0.0
    assert lim.credit_left(0.0) == 0.0
    assert lim.credit_left(3.0) == 0.0
    assert lim.to_dict()["credit_out"] is True
    assert lim.to_dict()["balance_usd"] == 0.0


def test_a_successful_call_closes_the_episode_and_the_estimate_returns(episode):
    ls.note_credit_exhausted()
    assert ls.limits_now().balance == 0.0
    ls.record_claude_call("claude-sonnet-5-5", {"input_tokens": 1, "output_tokens": 1}, ok=True)
    lim = ls.limits_now()
    assert not ls.credit_out()
    assert lim.balance == pytest.approx(150.0)
    assert lim.to_dict()["credit_out"] is False


async def test_the_gate_still_lets_owner_try_and_one_probe_an_hour(episode, monkeypatch):
    """Zero left is the truth for surfaces; the gate still lets Ellis's turn and the hourly probe reach
    the API, which is the only judge."""
    from services.call_purpose import purpose_scope

    async def _spent(*a, **k):
        return 1.0


    monkeypatch.setattr(ls, "spent_today", _spent)
    ls.note_credit_exhausted()
    await ls.check_spend("interactive", purpose="turn:chat")          # Ellis's turn tries
    episode["clock"][0] += 3601
    with purpose_scope("mind:free"):
        await ls.check_spend("interactive")                           # The probe
        with pytest.raises(ls.CreditExhausted):
            await ls.check_spend("interactive")


# -------------------------------------------------------- the sentence --

_MONEY_LEFT = re.compile(r"\$\s?\d")


def test_the_sentence_quotes_no_balance_and_says_when_a_grant_renews(episode, monkeypatch):
    s = ls.credit_exhausted_sentence()
    assert not _MONEY_LEFT.search(s) and "used up" in s and "renews Dec 11" in s
    monkeypatch.delenv("EDWARD_CREDIT_GRANT_USD")
    s = ls.credit_exhausted_sentence()
    assert "renews" not in s and "console.anthropic.com" in s


async def test_owner_is_told_without_a_balance(episode, monkeypatch):
    """No balance; today's spend and its top spenders ride along."""
    import asyncio

    from services import spend_watch

    async def _spent(now=None, *, fresh=False):
        return 12.5

    async def _top(now=None, limit=3):
        return [{"purpose": "mind:free", "cost_usd": 8.0}]

    monkeypatch.setattr(ls, "spent_today", _spent)
    monkeypatch.setattr(spend_watch, "top_spenders", _top)
    ls.note_credit_exhausted()
    for _ in range(20):
        if episode["told"]:
            break
        await asyncio.sleep(0)
    (msg, _kw), = episode["told"]
    assert not re.search(r"\$[\d.,]+ (left|remaining)", msg), msg
    assert "other API keys" in msg and "spent $12.50 today" in msg.lower() and "mind:free" in msg


# ------------------------------------------------- the extra is not real --

def test_extra_unset_gives_the_same_limits_as_zero(monkeypatch):
    monkeypatch.setattr(ls, "_today_local", lambda: TODAY)
    ls.reset_credit_state()
    monkeypatch.delenv("EDWARD_CREDIT_EXTRA_USD", raising=False)
    unset = ls.limits_now().to_dict()
    monkeypatch.setenv("EDWARD_CREDIT_EXTRA_USD", "0")
    assert ls.limits_now().to_dict() == unset


# ---------------------------------------------------------- episodes --

def test_episodes_group_credit_errors_until_the_next_success():
    rows = [
        (datetime(2026, 12, 2, 3, 0), datetime(2026, 12, 12, 20, 20)),
        (datetime(2026, 12, 3, 9, 0), datetime(2026, 12, 12, 20, 20)),
        (datetime(2026, 12, 12, 20, 15), datetime(2026, 12, 12, 20, 20)),
        (datetime(2026, 12, 15, 1, 0), None),                       # Still out
    ]
    eps = ls.group_credit_episodes(rows)
    assert [e["start"] for e in eps] == ["2026-12-15T01:00:00Z", "2026-12-02T03:00:00Z"]    # Newest first
    assert eps[0]["end"] is None and eps[0]["errors"] == 1
    assert eps[1]["end"] == "2026-12-12T20:20:00Z" and eps[1]["errors"] == 3
    assert eps[1]["last_error"] == "2026-12-12T20:15:00Z"
    assert ls.group_credit_episodes([]) == []


def test_the_pack_line_calls_it_my_own_spend_and_shows_the_last_episode():
    view = ls.credit_view(source="grant", start_usd=200.0, grant=200.0, since=date(2026, 12, 11),
                          renews_on=date(2027, 1, 11), spent=6.55, spent_before_today=5.0, today=date(2026, 12, 19),
                          burn_spent=0.0, burn_span_days=1.0)
    view["last_credit_out"] = {"start": "2026-12-02T03:00:00Z", "end": "2026-12-12T20:20:00Z", "errors": 12}
    line = ls.budget_line(view, spent_today=1.55)
    assert "my own spend" in line.lower()
    assert "$6.55" in line
    assert "Dec 1" in line and "Dec 12" in line
    assert "estimate" in line


def test_while_credit_is_out_the_pack_claims_nothing_left():
    view = ls.credit_view(source="grant", start_usd=200.0, grant=200.0, since=date(2026, 11, 11),
                          renews_on=date(2026, 12, 11), spent=6.55, spent_before_today=5.0, today=date(2026, 12, 3),
                          burn_spent=0.0, burn_span_days=1.0)
    view["credit_out"] = True
    line = ls.budget_line(view, spent_today=1.55)
    assert "my own spend" in line.lower()
    assert "$193.45" not in line and " left" not in line.replace("nothing is left", "")
    assert "credit is out" in line.lower()


# ------------------------------------------------- from llm_calls --

def _row(at, *, ok, error=None, cost=0.0):
    from services.database import LLMCallModel

    return LLMCallModel(created_at=at, provider="anthropic", model="claude-sonnet-5-5", purpose="turn:chat",
                        priority="interactive", input_tokens=1, cache_read_tokens=0, cache_write_tokens=0,
                        output_tokens=1, thinking_tokens=0, web_searches=0, cost_usd=cost, ok=ok, error=error)


@pytest.mark.integration
async def test_the_spend_report_reconstructs_the_episodes_from_llm_calls(clean_db, monkeypatch):
    from services import timezone_utils
    from services.database import async_session
    from services.spend_report_service import build_spend_report

    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: CHI)
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    monkeypatch.delenv("EDWARD_CREDIT_EXTRA_USD", raising=False)
    now = datetime(2026, 12, 19, 18, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(ls, "_now_utc", lambda: now)
    ls.reset_credit_state()
    ls.reset_balance_cache()
    async with async_session() as s:
        s.add(_row(datetime(2026, 11, 28, 20, 0), ok=True, cost=2.0))
        s.add(_row(datetime(2026, 12, 2, 3, 0), ok=False, error=CREDIT_ERR))
        s.add(_row(datetime(2026, 12, 2, 4, 0), ok=False, error="cancelled"))
        s.add(_row(datetime(2026, 12, 5, 9, 0), ok=False, error=CREDIT_ERR))
        s.add(_row(datetime(2026, 12, 12, 20, 15), ok=False, error=CREDIT_ERR))
        s.add(_row(datetime(2026, 12, 12, 20, 20), ok=True, cost=0.5))
        s.add(_row(datetime(2026, 12, 19, 15, 0), ok=True, cost=1.0))
        await s.commit()

    eps = await ls.credit_out_episodes()
    assert eps == [{"start": "2026-12-02T03:00:00Z", "end": "2026-12-12T20:20:00Z",
                    "last_error": "2026-12-12T20:15:00Z", "errors": 3}]

    report = await build_spend_report(7)
    claude = report["claude"]
    assert claude["credit_out_episodes"] == eps
    assert claude["last_credit_out"] == eps[0]
    assert "my own spend" in claude["credits"]["label"].lower()
    assert claude["credits"]["own_spend_usd"] == pytest.approx(1.5)      # This period: Dec 11 on
    ls.reset_balance_cache()



DAWN = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)


class _FakePush:
    def __init__(self):
        self.calls = []

    async def __call__(self, title, body, url=None, tag=None, icon=None, target=None, delivery_id=None,
                       source="unknown", conversation_id=None, respect_quiet_hours=False, approval_id=None):
        import uuid

        from services import reach_service
        from services.database import PushLogModel, async_session

        self.calls.append({"title": title, "body": body, "source": source})
        lid = str(uuid.uuid4())
        sent_at = reach_service._now().astimezone(timezone.utc).replace(tzinfo=None)
        async with async_session() as s:
            s.add(PushLogModel(id=lid, source=source, title=title, body=body, url=url, tag=tag,
                               conversation_id=conversation_id, sent=1, failed=0, sent_at=sent_at))
            await s.commit()
        return {"sent": 1, "failed": 0, "total": 1, "ledger_id": lid}


@pytest.fixture
def pushes(monkeypatch):
    from services import push_service, reach_service, timezone_utils

    fake = _FakePush()
    clock = {"now": DAWN}
    monkeypatch.setattr(push_service, "send_push_notification", fake)
    monkeypatch.setattr(push_service, "is_configured", lambda: True)
    monkeypatch.setattr(timezone_utils, "_tz", None)
    monkeypatch.setattr(timezone_utils, "_tz_name", "America/Chicago")
    monkeypatch.setattr(reach_service, "_now", lambda: clock["now"])
    monkeypatch.setattr(ls, "_now_utc", lambda: clock["now"])
    monkeypatch.setattr(ls, "_today_local", lambda: TODAY)
    monkeypatch.setattr(ls, "WRITES_ENABLED", False)
    monkeypatch.delenv("EDWARD_OWNER_CHANNEL", raising=False)
    monkeypatch.delenv("EDWARD_LLM_FAILOVER", raising=False)
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    ls.reset_credit_state(process=True)
    fake.clock = clock
    yield fake
    ls.reset_credit_state(process=True)


def _ok_call():
    ls.record_claude_call("claude-sonnet-5-5", {"input_tokens": 1, "output_tokens": 1}, ok=True)


@pytest.mark.integration
async def test_a_credit_out_episode_pushes_once_quiet_hours_or_not(clean_db, pushes):
    ls.note_credit_exhausted()
    await ls.drain()
    ls.note_credit_exhausted()
    ls.note_credit_exhausted()
    await ls.drain()
    (push,) = pushes.calls
    assert push["title"] == "I'm out of Claude credit"
    assert push["source"] == "reach:credit"
    body = push["body"]
    assert "2:00 am" in body                      # When it started, on Ellis's clock
    assert "yours too" in body                    # no backup model set up
    assert not _MONEY_LEFT.search(body), body


@pytest.mark.integration
async def test_a_restart_mid_episode_does_not_push_again(clean_db, pushes):
    ls.note_credit_exhausted()
    await ls.drain()
    ls.reset_credit_state(process=True)           # The backend restarted; the API still says no
    pushes.clock["now"] = DAWN + timedelta(days=2)
    ls.note_credit_exhausted()
    await ls.drain()
    assert len(pushes.calls) == 1


@pytest.mark.integration
async def test_recovery_pushes_back_on_claude_once(clean_db, pushes):
    ls.note_credit_exhausted()
    await ls.drain()
    pushes.clock["now"] = DAWN + timedelta(hours=30)
    _ok_call()
    await ls.drain()
    _ok_call()
    await ls.drain()
    assert [c["title"] for c in pushes.calls] == ["I'm out of Claude credit", "I'm back on Claude"]


@pytest.mark.integration
async def test_recovery_after_a_restart_still_says_back(clean_db, pushes):
    ls.note_credit_exhausted()
    await ls.drain()
    ls.reset_credit_state(process=True)
    pushes.clock["now"] = DAWN + timedelta(days=3)
    _ok_call()
    await ls.drain()
    assert [c["title"] for c in pushes.calls] == ["I'm out of Claude credit", "I'm back on Claude"]


@pytest.mark.integration
async def test_a_success_with_no_episode_pushes_nothing(clean_db, pushes):
    _ok_call()
    await ls.drain()
    assert pushes.calls == []


@pytest.mark.integration
async def test_a_second_episode_gets_its_own_push(clean_db, pushes):
    ls.note_credit_exhausted()
    await ls.drain()
    pushes.clock["now"] = DAWN + timedelta(hours=1)
    _ok_call()
    await ls.drain()
    pushes.clock["now"] = DAWN + timedelta(days=4)
    ls.note_credit_exhausted()
    await ls.drain()
    assert [c["title"] for c in pushes.calls] == ["I'm out of Claude credit", "I'm back on Claude",
                                                  "I'm out of Claude credit"]


@pytest.mark.parametrize("flag,expect", [(None, "my backup model, DeepSeek"), ("off", "yours too")])
def test_the_push_says_what_still_works(monkeypatch, flag, expect):
    from services import timezone_utils

    monkeypatch.setattr(timezone_utils, "_tz", None)
    monkeypatch.setattr(timezone_utils, "_tz_name", "America/Chicago")
    monkeypatch.setattr(ls, "_today_local", lambda: TODAY)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_USD", "200")
    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    if flag is None:
        monkeypatch.delenv("EDWARD_LLM_FAILOVER", raising=False)
    else:
        monkeypatch.setenv("EDWARD_LLM_FAILOVER", flag)
    text = ls.credit_out_push_text(DAWN)
    assert expect in text
    assert "Dec 11" in text                        # When the grant renews


@pytest.mark.integration
async def test_a_credit_floor_pushes_once_a_period_through_the_real_reach_path(clean_db, pushes, monkeypatch):
    from services import reach_service, spend_watch

    view = {"grant_usd": 200.0, "extra_usd": 0.0, "spent_usd": 182.0, "remaining_usd": 18.0,
            "period_start": "2026-11-11", "renews_on": "2026-12-11", "days_left": 3.2, "credit_out": False}

    async def _top(now=None, limit=3):
        return [{"purpose": "mind:free", "cost_usd": 4.0}]

    monkeypatch.setattr(spend_watch, "top_spenders", _top)
    await spend_watch._check_floor(dict(view), 6.0, DAWN, reach_service)
    pushes.clock["now"] = DAWN + timedelta(days=2)
    await spend_watch._check_floor(dict(view), 6.0, DAWN + timedelta(days=2), reach_service)
    (push,) = pushes.calls
    assert push["source"] == "reach:credit"
    assert "$18.00" in push["body"] and "about 3 days at this pace" in push["body"]
