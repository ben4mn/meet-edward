"""``devices`` — every surface Edward is on: whose, what, when last seen, and
where when it shares that (``services/device_service.py``). A read."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import tool

from services.owner import owner_doc, owner_text
from services.toolset import policy as policy_mod
from services.toolset.result import ToolFailure

REFUSAL = owner_text("where these devices are is {OWNER}'s own: this turn is somebody else's ask")


async def devices_impl(who: str = "", fresh: Any = False) -> str:
    from services import device_service

    policy = policy_mod.current_policy()
    if policy_mod._guarded() and not (policy.owner_asked or policy_mod.own_turn(policy)):
        raise ToolFailure(REFUSAL)
    return await device_service.look(who, fresh=fresh in (True, "true", "True", 1, "1"))


@tool
@owner_doc
async def devices(who: str = "", fresh: bool = False) -> str:
    """Every device you're on: whose it is, in use or idle, the account signed in there (not proof of who is at it),
    when last seen, and where it is if shared, with when that was recorded.
    So also where {OWNER} is. who: owner, house, or part of a name; empty for all.
    fresh=true asks a phone for its place now (up to 25 s)."""
    return await devices_impl(who=who, fresh=fresh)
