"""The remembered grant balance (a sum over up to 400 days, cached with its own TTL)."""

import pytest

from services import llm_spend as ls


@pytest.fixture(autouse=True)
def _clean_balance_cache(monkeypatch):
    from datetime import date

    monkeypatch.setenv("EDWARD_CREDIT_GRANT_DAY", "11")
    monkeypatch.setattr(ls, "_today_local", lambda: date(2026, 12, 7))   # 4 days to the grant
    ls.reset_balance_cache()
    yield
    ls.reset_balance_cache()


# ------------------------------------------------------------- the cache

def test_a_cold_cache_reads_as_unknown_and_so_fails_open():
    assert ls.balance_cached() is None
    assert ls.limits_now().balance is None
    assert ls.limits_now().credit_left(5.0) is None


def test_a_remembered_balance_reaches_the_limits(monkeypatch):
    ls.remember_balance(101.0)
    assert ls.balance_cached() == pytest.approx(101.0)
    limits = ls.limits_now()
    assert limits.balance == pytest.approx(101.0)
    assert limits.credit_left(1.0) == pytest.approx(100.0)


def test_the_remembered_balance_expires(monkeypatch):
    ls.remember_balance(101.0)
    assert ls.balance_cached() is not None
    # Walk the clock past the TTL.
    clock = [ls._clock() + ls.BALANCE_CACHE_TTL_SECONDS + 1.0]
    monkeypatch.setattr(ls, "_clock", lambda: clock[0])
    assert ls.balance_cached() is None, "a stale balance must not keep gating"


def test_a_negative_balance_is_remembered_as_spent_out():
    # The tracker can go past zero; it must not wrap into "plenty left".
    ls.remember_balance(-20.0)
    assert ls.balance_cached() == pytest.approx(-20.0)
    assert ls.limits_now().credit_left(0.0) == pytest.approx(-20.0)


def test_rubbish_is_not_remembered():
    for value in (None, float("nan"), float("inf")):
        ls.reset_balance_cache()
        ls.remember_balance(value)
        assert ls.balance_cached() is None, f"{value!r} should not become a balance"
