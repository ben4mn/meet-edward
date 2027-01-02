"""The suite runs on its own Postgres cluster (:5433, ``scripts/test-pg-cluster.sh``), and nothing
here will use :5432."""

import os

import pytest

from services.sandbox_env import (
    DEFAULT_TEST_DATABASE_URL,
    PRODUCTION_PG_PORT,
    TEST_PG_PORT,
    db_port,
    is_test_db_url,
    refuse_production_cluster,
    safe_test_database_url,
)


def test_the_test_cluster_is_not_the_production_port():
    assert TEST_PG_PORT == 5433
    assert PRODUCTION_PG_PORT == 5432
    assert db_port(DEFAULT_TEST_DATABASE_URL) == TEST_PG_PORT


def test_a_url_without_a_port_is_the_production_port():
    assert db_port("postgresql://x:y@localhost/edward_test") == 5432
    assert db_port("postgresql+asyncpg://edward:edward@localhost:5433/edward_test") == 5433


def test_a_test_database_on_the_production_cluster_is_not_a_test_url():
    assert not is_test_db_url("postgresql+asyncpg://edward:edward@localhost:5432/edward_test")
    assert not is_test_db_url("postgresql://x:y@localhost/other_test")
    assert is_test_db_url("postgresql+asyncpg://edward:edward@localhost:5433/edward_test")


def test_an_inherited_production_cluster_test_url_is_moved_to_the_test_cluster(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    url = safe_test_database_url("postgresql+asyncpg://edward:edward@localhost:5432/edward_test")
    assert db_port(url) == TEST_PG_PORT
    assert url.endswith("/edward_test")


def test_refuse_production_cluster_raises_for_5432():
    with pytest.raises(RuntimeError, match="5433"):
        refuse_production_cluster("postgresql+asyncpg://edward:edward@localhost:5432/edward_test")
    refuse_production_cluster("postgresql+asyncpg://edward:edward@localhost:5433/edward_test")


def test_this_process_runs_on_the_test_cluster():
    assert db_port(os.environ["DATABASE_URL"]) == TEST_PG_PORT
    assert db_port(os.environ["TEST_DATABASE_URL"]) == TEST_PG_PORT


def test_the_app_engine_points_at_the_test_cluster():
    from services import database

    assert db_port(str(database.DATABASE_URL)) == TEST_PG_PORT


@pytest.mark.asyncio
async def test_clean_db_builds_the_schema_once_per_session(clean_db):
    from tests import conftest

    assert conftest.INIT_DB_RUNS == 1


@pytest.mark.asyncio
async def test_a_second_clean_db_does_not_rebuild_the_schema(clean_db):
    from tests import conftest

    assert conftest.INIT_DB_RUNS == 1
