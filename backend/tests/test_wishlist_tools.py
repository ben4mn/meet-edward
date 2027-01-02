"""The toolset leaves the wishlist out: he files a wish with ``edward wish``."""

from __future__ import annotations


async def test_the_toolset_has_no_wishlist(monkeypatch):
    from services import tool_registry

    async def no_skills(force_refresh=False):
        return {}

    monkeypatch.setattr(tool_registry, "_get_skill_states", no_skills)
    names = {t.name for t in await tool_registry.get_available_tools()}
    assert not ({"wish_for_feature", "list_wishlist", "update_wish"} & names)
