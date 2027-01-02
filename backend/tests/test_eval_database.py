"""The deploy gates run on a database nothing else truncates."""
import inspect
import os

import pytest

from services import sandbox_env


def test_a_check_gets_a_database_of_its_own_never_the_one_pytest_truncates(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    url = sandbox_env.eval_database_url(None, "judgement")
    assert url.endswith(":5433/judgement_test"), url
    assert not url.endswith("/edward_test")
    # The live URL in the environment is never used, and never falls back to the shared database either.
    live = "postgresql+asyncpg://edward:edward@localhost:5432/edward"
    assert sandbox_env.eval_database_url(live, "ping").endswith(":5433/ping_test")


def test_an_explicit_test_database_is_still_honoured(monkeypatch):
    explicit = "postgresql+asyncpg://edward:edward@localhost:5433/bench_test"
    monkeypatch.setenv("TEST_DATABASE_URL", explicit)
    assert sandbox_env.eval_database_url(None, "judgement") == explicit
    monkeypatch.delenv("TEST_DATABASE_URL")
    assert sandbox_env.eval_database_url(explicit, "judgement") == explicit


def test_the_shared_database_is_refused_even_when_asked_for_by_the_environment(monkeypatch):
    # With-test-db-lock.sh exports TEST_DATABASE_URL=…/edward_test by default; a check started under it must
    # still not sit on the database pytest wipes.
    shared = sandbox_env.DEFAULT_TEST_DATABASE_URL
    monkeypatch.setenv("TEST_DATABASE_URL", shared)
    assert sandbox_env.eval_database_url(shared, "judgement").endswith("/judgement_test")


def test_the_lock_is_the_one_the_test_wrapper_takes(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox_env, "TEST_DB_LOCK_DIR", str(tmp_path))
    monkeypatch.delenv("EDWARD_TEST_DB_LOCK", raising=False)
    url = "postgresql+asyncpg://edward:edward@localhost:5433/judgement_test"
    path = tmp_path / "edward-test-db.judgement_test.lock"
    with sandbox_env.hold_test_db_lock(url, wait_s=1) as held:
        assert held is True and path.is_dir()
        # A second taker (a pytest pointed at the same database) waits and gives up rather than running
        # under the check.
        with pytest.raises(TimeoutError):
            with sandbox_env.hold_test_db_lock(url, wait_s=0.2):
                pass
    assert not path.exists()


def test_a_check_started_under_the_wrapper_does_not_wait_on_its_own_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox_env, "TEST_DB_LOCK_DIR", str(tmp_path))
    url = "postgresql+asyncpg://edward:edward@localhost:5433/bench_test"
    path = tmp_path / "edward-test-db.bench_test.lock"
    path.mkdir()
    monkeypatch.setenv("EDWARD_TEST_DB_LOCK", str(path))
    with sandbox_env.hold_test_db_lock(url, wait_s=0.2) as held:
        assert held is False  # The wrapper holds it for us
    assert path.is_dir()  # And it is the wrapper's to release


def test_both_gates_ask_for_their_own_database_and_hold_the_lock():
    import importlib.util

    here = os.path.dirname(os.path.abspath(__file__))
    for script, name in (("judgement_eval.py", '"judgement"'), ("ping_eval.py", '"ping"')):
        src = open(os.path.join(here, os.pardir, "scripts", script)).read()
        assert f"eval_database_url(os.environ.get(\"DATABASE_URL\"), {name})" in src, script
        assert "take_test_db_lock(url)" in src, script
        assert "safe_test_database_url(" not in src, f"{script} must not fall back to the shared database"


@pytest.mark.asyncio
async def test_a_wiped_skills_table_is_noticed_and_named(clean_db):
    from sqlalchemy import text

    from services import database, judgement_eval as je

    await je.enable_eval_skills()
    assert await je.eval_skills_lost() == []
    # What a concurrent test run's clean_db does.
    async with database.async_session() as session:
        await session.execute(text("DELETE FROM skills"))
        await session.commit()
    lost = await je.eval_skills_lost()
    assert "imessage_applescript" in lost and "brave_search" in lost
    # Put right, the toolset has its tools back.
    await je.enable_eval_skills()
    assert await je.eval_skills_lost() == []
    from services.tool_registry import get_available_tools

    names = {t.name for t in await get_available_tools()}
    assert {"send_message", "messages"} <= names, names
