"""``clean_db`` is bounded and loud."""

from __future__ import annotations

import asyncio
import os
import time

import asyncpg
import pytest

from tests import conftest

pytestmark = pytest.mark.integration


EVENT = "INSERT INTO ledger_events (kind, source, outcome) VALUES ('probe', 'test', 'ok') RETURNING id"


def _dsn() -> str:
    return conftest.TEST_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")


async def _sessions(conn, state: str) -> int:
    return int(await conn.fetchval(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND state = $1 "
        "AND pid <> pg_backend_pid()", state))


async def test_a_lock_held_elsewhere_bounds_the_truncate_and_names_the_holder(clean_db, monkeypatch, capsys):
    from sqlalchemy import text

    from services import database

    # The holder it ends must be gone within the second wait.
    monkeypatch.setattr(conftest, "CLEAN_DB_LOCK_TIMEOUT_S", 5.0, raising=False)
    blocker = await asyncpg.connect(_dsn())
    try:
        tx = blocker.transaction()
        await tx.start()
        await blocker.execute(EVENT)  # Never committed: its row and its lock are there all the same
        pid = blocker.get_server_pid()
        started = time.monotonic()
        await asyncio.wait_for(conftest._truncate_all(database, text), timeout=20)
        assert time.monotonic() - started < 15
    finally:
        if not blocker.is_closed():
            blocker.terminate()
    err = capsys.readouterr().err
    assert "clean_db" in err and str(pid) in err, err


async def test_leftover_tasks_release_their_connections_before_the_pool_goes(clean_db):
    """A test's background task still inside a transaction at teardown (the listener's ``on_stored``) is
    cancelled and finished first, so no connection is left open in a transaction."""
    from sqlalchemy import text

    from services import database

    async def hold():
        async with database.async_session() as s:
            await s.execute(text("SELECT count(*) FROM pings"))
            await asyncio.sleep(60)

    task = asyncio.get_running_loop().create_task(hold())
    await asyncio.sleep(0.3)
    await conftest._settle_tasks(timeout_s=5)
    assert task.done()
    probe = await asyncpg.connect(_dsn())
    try:
        assert await _sessions(probe, "idle in transaction") == 0
    finally:
        await probe.close()


async def _empty_again() -> None:
    from sqlalchemy import text

    from services import database

    await conftest._truncate_all(database, text)


async def test_a_table_nobody_wrote_keeps_its_files(clean_db):
    files = "SELECT relname, relfilenode FROM pg_class WHERE relname IN ('memories', 'settings', 'settings_pkey')"
    probe = await asyncpg.connect(_dsn())
    try:
        before = await probe.fetch(files)
        assert len(before) == 3
        await _empty_again()
        assert await probe.fetch(files) == before
    finally:
        await probe.close()


async def test_a_written_row_is_gone_and_ids_restart_at_1(clean_db):
    probe = await asyncpg.connect(_dsn())
    try:
        assert [await probe.fetchval(EVENT) for _ in range(2)] == [1, 2]
        await _empty_again()
        assert await probe.fetchval("SELECT count(*) FROM ledger_events") == 0
        assert await probe.fetchval(EVENT) == 1
        # An id used without a row (a flush rolled back) counts as written too.
        await _empty_again()
        await probe.fetchval("SELECT nextval('ledger_events_id_seq')")
        await _empty_again()
        assert await probe.fetchval(EVENT) == 1
    finally:
        await probe.close()


async def test_a_table_that_references_an_emptied_one_is_emptied_with_it(clean_db):
    """What CASCADE reaches, though only the referencing table was written."""
    probe = await asyncpg.connect(_dsn())
    try:
        await probe.execute("CREATE TABLE clean_db_probe (id serial, conversation_id varchar "
                            "REFERENCES conversations (id)); INSERT INTO clean_db_probe DEFAULT VALUES")
        await _empty_again()
        assert await probe.fetchval("SELECT count(*) FROM clean_db_probe") == 0
    finally:
        await probe.execute("DROP TABLE IF EXISTS clean_db_probe")
        await probe.close()
