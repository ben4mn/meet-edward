"""
ToolRegistry: which tools a turn is given.

Every turn on every surface gets the same tools in one order
(``services/toolset``; docs/architecture/tool-loop.md), plus the tools of
custom MCP servers the owner installed. What a turn may do with them is its
``TurnPolicy``, enforced by the executor and the tools, not a shorter list.
"""

import asyncio
import logging
from typing import List, Any, Dict, Optional

logger = logging.getLogger(__name__)


# Skill-to-tool mapping: the tools each skill gates (``services/toolset/skills.py``).
SKILL_TOOL_MAPPING: Dict[str, List[str]] = {
    "imessage_applescript": ["messages", "send_message"],
    "shell_interpreter": ["bash", "str_replace_based_edit_tool"],
    "brave_search": ["web_search", "web_fetch"],
}

# Track initialized state
_initialized = False


async def initialize_registry() -> None:
    """
    Initialize the tool registry.

    Called at startup to ensure the registry is ready before handling requests.
    """
    global _initialized

    # Force a cache refresh on startup
    await _get_skill_states(force_refresh=True)
    _initialized = True
    print("Tool registry initialized")


async def refresh_registry() -> None:
    """
    Refresh the tool registry after skill changes.

    Called when skills are enabled/disabled or reloaded.
    """
    await _get_skill_states(force_refresh=True)
    print("Tool registry refreshed")


# Skill state cache. Skill toggles call refresh_registry() explicitly, so the
# TTL is just a safety net — 30s keeps cache misses infrequent in steady state.
_skill_cache: Dict[str, bool] = {}
_cache_timestamp: float = 0
_CACHE_TTL_SECONDS = 30

_SKILL_IDS = (
    "twilio_sms",
    "twilio_whatsapp",
    "imessage_applescript",
    "whatsapp_mcp",
    "brave_search",
    "code_interpreter",
    "javascript_interpreter",
    "sql_interpreter",
    "shell_interpreter",
    "contacts_lookup",
    "push_notifications",
    "apple_services",
    "html_hosting",
    "ios_widget",
    "alexa_outbound",
    "claude_session",
)


async def _get_skill_states(force_refresh: bool = False) -> Dict[str, bool]:
    """
    Get enabled state for all skills.

    Uses a short-lived cache to avoid DB queries on every request.
    On cache miss, all skill lookups are issued in parallel via asyncio.gather.
    """
    global _skill_cache, _cache_timestamp

    import time
    now = time.time()

    if not force_refresh and _skill_cache and (now - _cache_timestamp) < _CACHE_TTL_SECONDS:
        return _skill_cache

    from services.skills_service import is_skill_enabled

    results = await asyncio.gather(*(is_skill_enabled(skill_id) for skill_id in _SKILL_IDS))
    _skill_cache = dict(zip(_SKILL_IDS, results))
    _cache_timestamp = now

    return _skill_cache


def _tag_custom_mcp(tool: Any, server: str) -> Optional[Any]:
    """``metadata.custom_mcp`` (its server), ``tier: outward`` and the MCP
    call bound as its deadline. Nothing can tell what a custom tool does, so
    the rails treat every call as outward (``toolset.names.CUSTOM_MCP_TOOLS``).
    None when the tag doesn't hold: untagged, the tool would run with none
    of the rails, so it is not bound at all."""
    from services.mcp_session_holder import mcp_call_timeout_seconds
    from services.toolset.names import CUSTOM_MCP_KEY

    try:
        md = dict(getattr(tool, "metadata", None) or {})
        md.update({CUSTOM_MCP_KEY: server, "tier": "outward", "timeout_s": mcp_call_timeout_seconds()})
        tool.metadata = md
        kept = getattr(tool, "metadata", None)
        if isinstance(kept, dict) and kept.get(CUSTOM_MCP_KEY) == server:
            return tool
    except Exception:  # noqa: BLE001 — a frozen tool can't be tagged
        pass
    logger.warning("custom MCP tool %s (%s) could not be tagged; not bound",
                   getattr(tool, "name", "?"), server)
    return None


def _get_custom_mcp_tools() -> List[Any]:
    """Tools from the custom MCP servers the owner installed (opt-in; their
    environment is an allowlist), each tagged ``custom_mcp``: every string
    argument egress-scanned (``secret_scan.egress_args``). One that can't
    be tagged is left out."""
    try:
        from services.custom_mcp_service import get_all_custom_tools_by_server
        tagged = (_tag_custom_mcp(t, server) for server, t in get_all_custom_tools_by_server())
        return [t for t in tagged if t is not None]
    except Exception:
        return []


async def get_available_tools(message: Optional[str] = None) -> List[Any]:
    """The tools for a turn. ``message`` is accepted for old callers and
    ignored: nothing is gated on the words of the message any more.

    The toolset (``services.toolset.build_toolset``), the same on every
    surface, plus the owner-installed custom MCP tools."""
    skill_states = await _get_skill_states()
    from services.toolset import build_toolset

    tools = list(build_toolset(skill_states))
    out: List[Any] = []
    names_out: set = set()
    for t in tools:
        if t.name not in names_out:
            out.append(t)
            names_out.add(t.name)
    from services.toolset.names import note_custom_mcp

    for t in _get_custom_mcp_tools():
        if t.name not in names_out:
            out.append(t)
            names_out.add(t.name)
            # Counted only when bound: one named like a tool above is dropped.
            note_custom_mcp(t)
    return out


def get_tool_descriptions(tools: List[Any]) -> str:
    """
    The tool manual for the system prompt: the static ``tool_manual()``
    (``services/toolset/manual.py``), the same bytes on every surface.
    """
    from services.toolset.manual import tool_manual

    return tool_manual()


