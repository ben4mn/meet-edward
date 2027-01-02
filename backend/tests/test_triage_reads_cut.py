"""No live read of the old triage results."""

from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
GONE = ("TriageResultModel", "CoordinationCaseModel", "group_coordination_tracker", "act_queue", "decision_trail")


@pytest.mark.parametrize("rel", [
    "services/session_briefing_service.py",
    "services/display_service.py",
    "services/heartbeat/heartbeat_service.py",
    "routers/presence.py",
    "routers/heartbeat.py",
])
def test_no_live_module_reads_the_old_triage_tables(rel):
    text = (BACKEND / rel).read_text()
    hits = [name for name in GONE if name in text]
    assert not hits, f"{rel} still names {hits}"


def test_no_send_registers_a_listening_window():
    for rel in ("services/graph/tools.py", "services/toolset/messaging.py"):
        assert "register_listening_window" not in (BACKEND / rel).read_text(), rel
