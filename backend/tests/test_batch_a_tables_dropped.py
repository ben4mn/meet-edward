"""The heartbeat sub-engine tables are dropped."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import inspect, text

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent

DROPPED = (
    "heartbeat_service_interaction_profiles",
    "heartbeat_chat_backoffs",
    "coordination_thread_state",
    "live_conversation_sessions",
    "coordination_context_state",
    "action_episode_tracker",
    "communication_preference_records",
    "heartbeat_reply_expectation_profiles",
    "heartbeat_interaction_style_profiles",
    "heartbeat_conversational_archetype_profiles",
    "heartbeat_engagement_profiles",
    "coordination_cases",
    "admin_obligation_state",
    "conversation_momentum_records",
    "communication_style_profiles",
    "heartbeat_chat_signals",
    "heartbeat_chat_triage_feedback",
    "triage_results",
    "triage_decisions",
    "heartbeat_contact_triage_calibration",
    "heartbeat_false_dismissal_signals",
    "heartbeat_contact_exemplars",
    "heartbeat_contact_topic_affinity",
    "heartbeat_contact_affinity",
    "heartbeat_dismiss_calibration_profiles",
    "heartbeat_adaptive_dismissal_counters",
    "heartbeat_sender_reply_after_dismiss",
    "heartbeat_reciprocity_style_profiles",
    "heartbeat_contact_shorthand_profiles",
)

# Live code: nothing here may name a dropped table (database.py names them once, in the drop list).
LIVE_DIRS = ("services", "routers", "scripts")


def _live_files():
    for d in LIVE_DIRS:
        yield from (BACKEND / d).rglob("*.py")
        yield from (BACKEND / d).rglob("*.sh")
    yield BACKEND / "main.py"
    yield from (REPO / "scripts").rglob("*.sh")
    yield from (REPO / "scripts").rglob("*.py")


def test_the_drop_list_is_pinned():
    from services import database

    assert tuple(database.BATCH_A_DROPPED_TABLES) == DROPPED


def test_the_dropped_tables_have_no_models():
    from services import database

    left = [t for t in DROPPED if t in database.Base.metadata.tables]
    assert not left, left


def test_no_live_code_names_a_dropped_table():
    word = re.compile(r"\b(" + "|".join(DROPPED) + r")\b")
    hits = []
    for path in _live_files():
        src = path.read_text(errors="replace")
        if path.name == "database.py" and path.parent.name == "services":
            # Only inside the BATCH_A_DROPPED_TABLES tuple.
            m = re.search(r"BATCH_A_DROPPED_TABLES\s*=\s*\((.*?)\)\n", src, re.S)
            assert m, "BATCH_A_DROPPED_TABLES moved"
            src = src.replace(m.group(0), "")
        for line_no, line in enumerate(src.splitlines(), 1):
            if word.search(line):
                hits.append(f"{path.relative_to(REPO)}:{line_no}: {line.strip()[:100]}")
    assert not hits, hits


@pytest.mark.integration
async def test_init_db_drops_them_twice_cleanly(clean_db):
    from services import database

    async with database.engine.begin() as conn:
        for table in DROPPED:
            await conn.execute(text(f"CREATE TABLE IF NOT EXISTS {table} (id varchar PRIMARY KEY)"))
            await conn.execute(text(f"INSERT INTO {table} (id) VALUES ('old') ON CONFLICT DO NOTHING"))
    await database.init_db()
    await database.init_db()
    async with database.engine.connect() as conn:
        names = set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
    assert not names & set(DROPPED), sorted(names & set(DROPPED))
    for kept in ("heartbeat_events", "heartbeat_config", "heartbeat_feedback", "contact_identity_aliases",
                 "chat_standdowns", "imessage_outgoing_sends", "open_loops"):
        assert kept in names, kept
