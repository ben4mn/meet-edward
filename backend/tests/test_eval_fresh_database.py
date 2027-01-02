"""Tests for ``eval fresh database``."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


async def _count(table: str) -> int:
    from sqlalchemy import text

    from services import database

    async with database.engine.connect() as conn:
        return int((await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())


async def _leave_a_run_behind() -> None:
    """What a wake of an earlier run writes: a playbook document, a memory, a Today note, a commitment,
    a skill switched on."""
    from services import database
    from services.database import DocumentModel

    async with database.async_session() as session:
        session.add(DocumentModel(title="Edward: playbook", content="Trip: already handled."))
        await session.commit()
    from sqlalchemy import text

    async with database.engine.begin() as conn:
        await conn.execute(text(
            "INSERT INTO edward_notes (id, kind, title, body, created_at) VALUES ('n1', 'whisper', 'Trip', 'handled', now())"))


async def test_fresh_database_empties_what_an_earlier_run_left(clean_db):
    from services import database, eval_stores

    await _leave_a_run_behind()
    assert await _count("documents") == 1 and await _count("edward_notes") == 1

    line = await eval_stores.fresh_database(str(database.DATABASE_URL), who="test")

    assert await _count("documents") == 0
    assert await _count("edward_notes") == 0
    assert "fresh database" in line and database.DATABASE_URL.rsplit("/", 1)[-1] in line
    assert "tables emptied" in line


async def test_fresh_database_refuses_any_other_database(clean_db):
    """Given the run's own URL, a different database is refused before any write — the guard is
    ``require_test_engine``, unweakened."""
    from services import database, eval_stores

    await _leave_a_run_behind()
    other = str(database.DATABASE_URL).rsplit("/", 1)[0] + "/someone_elses_test"
    with pytest.raises(SystemExit):
        await eval_stores.fresh_database(other, who="test")
    assert await _count("documents") == 1


def test_fresh_database_keeps_the_checkpointers_migration_ledger():
    """Emptying ``checkpoint_migrations`` would make the next ``initialize_graph`` replay every
    LangGraph migration."""
    from services import eval_stores

    assert "checkpoint_migrations" in eval_stores.FRESH_KEEP


def _source_of(path: Path, func: str) -> str:
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func:
            return ast.get_source_segment(path.read_text(), node) or ""
    raise AssertionError(f"{func} not found in {path}")


@pytest.mark.parametrize("script,func", [
    ("scripts/judgement_eval.py", "main"),
    ("scripts/ping_eval.py", "main"),
    ("scripts/notice_eval.py", "main_async"),
])
def test_every_eval_run_starts_from_a_fresh_database(script, func):
    assert "fresh_database(" in _source_of(BACKEND / script, func), f"{script}: the run does not start fresh"


@pytest.mark.parametrize("module,func", [
    ("scripts/notice_eval.py", "_reset_tables"),  # Every notice case
])
def test_per_case_resets_empty_the_whole_database(module, func):
    """A per-case reset that listed tables missed what a new table held (``documents`` and
    ``edward_notes`` were absent from notice's list)."""
    assert "fresh_database(" in _source_of(BACKEND / module, func)


@pytest.mark.parametrize("script", ["scripts/judgement_eval.py", "scripts/ping_eval.py"])
def test_the_judgement_and_ping_checks_start_every_scenario_fresh(script):
    """Their scenarios are separate situations: one scenario's wake must not leave the next a document
    that says it is handled."""
    src = _source_of(BACKEND / script, "main")
    loop = src[src.index("for s in"):]
    assert "fresh_database(" in loop, f"{script}: scenarios share what earlier ones wrote"
