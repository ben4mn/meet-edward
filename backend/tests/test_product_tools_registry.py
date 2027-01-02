"""Provenance and forget: ``memory(why)`` and ``memory(forget)``, and the bodies behind them."""

from __future__ import annotations

import pytest

PRODUCT = {"how_do_i_know", "forget_about"}


@pytest.mark.integration
async def test_no_bound_tool_imports_a_module_that_is_gone(clean_db):
    """A tool that imports a deleted service at call time fails only when
    the model calls it; catch it here instead."""
    import importlib.util
    import inspect
    import re

    from services import tool_registry

    tools = await tool_registry.get_available_tools("tell me a joke")
    missing = set()
    for t in tools:
        fn = getattr(t, "coroutine", None) or getattr(t, "func", None)
        if fn is None:
            continue
        try:
            src = inspect.getsource(fn)
        except (OSError, TypeError):
            continue
        mods = set(re.findall(r"from services\.(\w+)(?:\.\w+)* import", src))
        mods |= set(re.findall(r"from services import ([\w, ]+)", src) and
                    [m.strip().split(" as ")[0] for grp in re.findall(r"from services import ([\w, ]+)", src)
                     for m in grp.split(",")])
        for m in mods:
            if m and importlib.util.find_spec(f"services.{m}") is None:
                missing.add((t.name, m))
    assert not missing, sorted(missing)


def test_tool_docstrings_say_when_to_use_them():
    from services.graph.tools import forget_about, how_do_i_know

    assert "how you know" in how_do_i_know.description and "Never describe" in how_do_i_know.description
    assert "confirm=true" in forget_about.description or "confirm=True" in forget_about.description


def test_routes_are_mounted():
    from main import app

    paths = {getattr(r, "path", "") for r in app.routes}
    # The goal and idea routes are gone.
    for p in ("/api/memories/{memory_id}/provenance", "/api/memories/forget"):
        assert p in paths, p


@pytest.mark.integration
async def test_under_the_toolset_why_and_forget_are_memory_actions(clean_db, monkeypatch):
    """v2: provenance and forget are ``memory(why)`` and
    ``memory(forget)``; goals and ideas left the toolset (0 goals, 1 idea)."""
    from services import tool_registry

    names = {t.name for t in await tool_registry.get_available_tools()}
    assert "memory" in names and not (PRODUCT & names)
    memory = next(t for t in await tool_registry.get_available_tools() if t.name == "memory")
    assert "why" in memory.description and "forget" in memory.description
