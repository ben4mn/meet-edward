"""Edward's toolset: 18 tools, identical on every surface
(docs/architecture/tool-loop.md).

``build_toolset(skill_states)`` returns them in ``TOOL_ORDER``. Eleven are
this package's own (``messages``, ``send_message``, ``tell_owner``,
``memory``, ``schedule``, ``screen``, ``plan``, ``pursue``, ``call``,
``devices`` and ``react``); ``bash`` and the editor come from
``computer_tools`` and the web tools, the two browsers and ``look`` from
``web``, ``browsers`` and ``look``, each imported on its own: one whose
module will not import is logged and left out, and the rest of the toolset
stands. What a turn may do with them is ``TurnPolicy`` (``policy``), not a
shorter list.

Each tool's ``metadata``: ``timeout_s`` (its deadline in the loop),
``action_arg`` for action tools (the work rail's "{action}: {detail}"),
``parallel_safe`` for reads, and ``anthropic_tool`` (set by the computer
and web modules) for a native or server tool the Claude adapter binds as is.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any, Dict, List, Optional

from services.toolset.names import EXTERNAL_TOOLS, TOOL_ORDER, TOOLSET_NAMES

logger = logging.getLogger(__name__)


# Deadlines for this package's tools (the loop reads ``metadata.timeout_s``).
_OWN_METADATA: Dict[str, Dict[str, Any]] = {
    "messages": {"timeout_s": 60, "action_arg": "action", "parallel_safe": True},
    # Up to 30 s of osascript per send, plus attachments.
    "send_message": {"timeout_s": 150},
    "tell_owner": {"timeout_s": 60},
    "memory": {"timeout_s": 120, "action_arg": "action"},
    "schedule": {"timeout_s": 60, "action_arg": "action"},
    "screen": {"timeout_s": 90, "action_arg": "action"},
    "plan": {"timeout_s": 15},
    # Bookkeeping on his own long work: one row, never a model call.
    "pursue": {"timeout_s": 30, "action_arg": "action"},
    # One request to ElevenLabs (30 s) that returns as the phone rings.
    "call": {"timeout_s": 60},
    # A fresh fix waits up to 25 s on the phone.
    "devices": {"timeout_s": 45, "parallel_safe": True},
    "react": {"timeout_s": 20},
}
_EXTERNAL_METADATA: Dict[str, Dict[str, Any]] = {
    "bash": {"timeout_s": 195},
    "str_replace_based_edit_tool": {"timeout_s": 60},
    "web_search": {"timeout_s": 45, "parallel_safe": True},
    "web_fetch": {"timeout_s": 45, "parallel_safe": True},
    "browser": {"timeout_s": 45, "action_arg": "action"},
    "chrome": {"timeout_s": 90, "action_arg": "action"},
    "look": {"timeout_s": 60, "parallel_safe": True},
}


def _with_metadata(t: Any, defaults: Dict[str, Any]) -> Any:
    md = dict(getattr(t, "metadata", None) or {})
    changed = False
    for k, v in defaults.items():
        if k not in md:
            md[k] = v
            changed = True
    if changed:
        try:
            t.metadata = md
        except Exception:  # noqa: BLE001 — a frozen tool keeps its own
            pass
    return t


_own_cache: Dict[str, Any] = {}


def _own_tools() -> Dict[str, Any]:
    if not _own_cache:
        from services.toolset import call, devices, memory, messaging, plan, pursue, react, schedule, screen, tell_owner

        for t in (messaging.messages, messaging.send_message, tell_owner.tell_owner, memory.memory,
                  schedule.schedule, screen.screen, plan.plan, pursue.pursue, call.call,
                  devices.devices, react.react):
            _own_cache[t.name] = _with_metadata(t, _OWN_METADATA[t.name])
    return _own_cache


def _external_tool(name: str) -> Any:
    """The tool, or None when its module will not import (logged): one broken
    module must not take the toolset down."""
    module = EXTERNAL_TOOLS[name]
    try:
        t = getattr(importlib.import_module(f"services.toolset.{module}"), name)
    except Exception as exc:  # noqa: BLE001
        logger.error("toolset: %s left out, %s failed to import: %s", name, module, exc)
        return None
    return _with_metadata(t, _EXTERNAL_METADATA.get(name, {}))


def all_tools() -> Dict[str, Any]:
    """Every toolset tool by name, in ``TOOL_ORDER``."""
    own = _own_tools()
    tools = {name: (own[name] if name in own else _external_tool(name)) for name in TOOL_ORDER}
    return {name: t for name, t in tools.items() if t is not None}


def build_toolset(skill_states: Optional[Dict[str, bool]] = None) -> List[Any]:
    """The toolset for a turn: ``TOOL_ORDER``, minus the tools whose skill
    toggle is explicitly off (``skills.REGISTRY_SKILLS``)."""
    from services.toolset.skills import REGISTRY_SKILLS

    states = skill_states or {}
    out = []
    for name, t in all_tools().items():
        skill = REGISTRY_SKILLS.get(name)
        if skill and states.get(skill) is False:
            continue
        out.append(t)
    return out


__all__ = ["TOOL_ORDER", "TOOLSET_NAMES", "build_toolset", "all_tools"]
