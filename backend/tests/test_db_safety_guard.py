"""Tests must never truncate the live database."""

from services.sandbox_env import is_test_db_url, safe_test_database_url


def test_live_db_is_not_a_test_db():
    assert not is_test_db_url("postgresql+asyncpg://edward:edward@localhost:5432/edward")
    assert not is_test_db_url("postgresql://edward:edward@localhost/edward?sslmode=disable")


def test_test_db_names_qualify():
    # On the test cluster (:5433); a *_test name on :5432 is refused
    # (tests/test_conftest_isolation.py).
    assert is_test_db_url("postgresql+asyncpg://edward:edward@localhost:5433/edward_test")
    assert is_test_db_url("postgresql://x:y@h:5433/other_test?opt=1")


def test_inherited_live_url_is_replaced(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    live = "postgresql+asyncpg://edward:edward@localhost:5432/edward"
    assert safe_test_database_url(live).endswith("/edward_test")


def test_inherited_test_url_is_kept():
    url = "postgresql+asyncpg://edward:edward@localhost:5433/ci_test"
    assert safe_test_database_url(url) == url


def test_unset_url_falls_back_to_default_test_db(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    assert safe_test_database_url(None).endswith("/edward_test")


def test_conftest_redirected_this_process_to_a_test_db():
    """Whatever DATABASE_URL the runner inherited, by the time tests run
    the process is pointed at a *_test database."""
    import os
    assert is_test_db_url(os.environ.get("DATABASE_URL")), os.environ.get("DATABASE_URL")
    assert is_test_db_url(os.environ.get("TEST_DATABASE_URL"))
