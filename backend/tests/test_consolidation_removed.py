"""The consolidation loop is gone."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect, text

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent

REMOVED_FILES = (
    "backend/services/consolidation_service.py",
    "backend/services/consolidation_models.py",
    "backend/services/contradiction_triage_service.py",
    "backend/routers/consolidation.py",
    "backend/scripts/prune_memory_connections.py",
    "frontend/components/settings/DreamsPanel.tsx",
)
RETIRED_TABLES = ("memory_connections", "memory_flags", "consolidation_cycles", "consolidation_config")
GONE_NAMES = ("consolidation_service", "contradiction_triage_service", "consolidation_models",
              "MemoryConnectionModel", "MemoryFlagModel", "ConsolidationCycleModel", "ConsolidationConfigModel")


def test_consolidation_files_are_gone():
    left = [p for p in REMOVED_FILES if (REPO / p).exists()]
    assert not left, left


def test_nothing_names_the_loop():
    live = (list((BACKEND / "services").rglob("*.py")) + list((BACKEND / "routers").rglob("*.py"))
            + list((BACKEND / "scripts").rglob("*.py")) + [BACKEND / "main.py"])
    for path in live:
        src = path.read_text()
        for name in GONE_NAMES:
            assert name not in src, f"{path.relative_to(BACKEND)} still names {name}"


def test_the_tables_have_no_models():
    from services import database

    for table in RETIRED_TABLES:
        assert table not in database.Base.metadata.tables, table


def test_no_consolidation_routes():
    from main import app

    paths = [getattr(r, "path", "") for r in app.routes]
    assert not [p for p in paths if p.startswith("/api/consolidation")]


def test_the_frontend_no_longer_calls_it():
    for rel in ("frontend/lib/api.ts", "frontend/components/today/todayModel.ts",
                "frontend/components/settings/settingsIndex.ts", "frontend/components/settings/settingsRooms.ts"):
        assert "/consolidation" not in (REPO / rel).read_text(), rel


@pytest.mark.integration
async def test_init_db_drops_the_tables(clean_db):
    from services import database

    async with database.engine.begin() as conn:
        for table in RETIRED_TABLES:
            await conn.execute(text(f"CREATE TABLE IF NOT EXISTS {table} (id varchar PRIMARY KEY)"))
    await database.init_db()
    async with database.engine.connect() as conn:
        names = set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
    assert not names & set(RETIRED_TABLES), names & set(RETIRED_TABLES)
