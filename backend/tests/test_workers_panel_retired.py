"""The background workers are gone: the Sessions panel (``routers/agents.py``) shows coding work."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def _routes() -> set[tuple[str, str]]:
    from main import app

    out = set()
    for r in app.routes:
        for m in getattr(r, "methods", None) or ():
            out.add((m, getattr(r, "path", "")))
    return out


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/orchestrator/status"),
    ("GET", "/api/orchestrator/tasks"),
    ("GET", "/api/orchestrator/tasks/{task_id}"),
    ("GET", "/api/orchestrator/tasks/{task_id}/events"),
    ("POST", "/api/orchestrator/tasks/{task_id}/message"),
    ("POST", "/api/orchestrator/tasks/{task_id}/cancel"),
    ("GET", "/api/orchestrator/config"),
    ("PATCH", "/api/orchestrator/config"),
    ("GET", "/api/display/workers"),  # /api/display/working
])
def test_the_routes_only_the_workers_panel_read_are_gone(method, path):
    assert (method, path) not in _routes()


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/display/working"),
    ("GET", "/api/display/listening"),
])
def test_the_routes_a_live_surface_still_reads_stay(method, path):
    assert (method, path) in _routes()
