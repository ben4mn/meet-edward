"""Models that are not Claude, on the route a Claude model would have.

A route's model (``EDWARD_CLAUDE_<PURPOSE>_MODEL``) may name an OpenRouter
model by its ``vendor/model`` id (``deepseek/deepseek-v4.1-flash-1214``).
OpenRouter answers Anthropic's Messages API for every model it lists, so the
same adapter (``claude_chat_model.ChatClaude``) carries the turn: same tools,
same stream, same replay. This module holds what differs:

* the address and the key (``OPENROUTER_API_KEY``, never Anthropic's);
* what only Claude accepts is left out of the request (``adapt``);
* the per-turn context rides at the end of the message being answered, so the
  prefix before it stays the same from turn to turn and the host's automatic
  prefix cache holds;
* only hosts that keep no prompts (``zdr``) and train on none get it, at 8-bit
  precision or better where the host says;
* the host's own bill (``usage.cost``) is the price (``llm_pricing``).
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

BASE_URL = "https://openrouter.ai/api"
KEY_ENV = "OPENROUTER_API_KEY"
# Comma-separated OpenRouter host slugs a request may go to (none: any that
# passes the rules below).
HOSTS_ENV = "EDWARD_OPEN_HOSTS"
PROVIDER = "openrouter"
PRECISIONS = ("fp8", "fp16", "bf16", "fp32", "unknown")

_OPEN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9.:_-]*$")
_CONTEXT_TAG = "current_context"


def is_open_model(model: Optional[str]) -> bool:
    """A ``vendor/model`` id: OpenRouter's, never Anthropic's. Pure."""
    return bool(_OPEN_ID.match((model or "").strip().lower()))


def api_key() -> str:
    return (os.environ.get(KEY_ENV) or "").strip()


def hosts() -> List[str]:
    return [h.strip() for h in (os.getenv(HOSTS_ENV) or "").split(",") if h.strip()]


def host_rules() -> Dict[str, Any]:
    rules: Dict[str, Any] = {"zdr": True, "data_collection": "deny", "quantizations": list(PRECISIONS)}
    only = hosts()
    if only:
        rules["only"] = only
    return rules


def _strip_cache_marks(blocks: Any) -> Any:
    if not isinstance(blocks, list):
        return blocks
    return [{k: v for k, v in b.items() if k != "cache_control"} if isinstance(b, dict) else b for b in blocks]


def fold_context(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each ``{"role": "system"}`` message goes to the end of the user message
    before it, marked as context and not as that person's words. Pure."""
    out: List[Dict[str, Any]] = []
    for m in messages:
        if m.get("role") != "system":
            out.append(dict(m))
            continue
        text = m.get("content")
        text = text if isinstance(text, str) else "\n".join(str(b.get("text") or "") for b in text or [])
        block = {"type": "text", "text": f"<{_CONTEXT_TAG}>\n(From your own system, not written by the sender.)\n"
                                         f"{text}\n</{_CONTEXT_TAG}>"}
        if out and out[-1].get("role") == "user":
            before = out[-1]["content"]
            before = before if isinstance(before, list) else [{"type": "text", "text": str(before)}]
            out[-1]["content"] = before + [block]
        else:
            out.append({"role": "user", "content": [block]})
    return out


def adapt(kwargs: Dict[str, Any], *, session: Optional[str] = None) -> Dict[str, Any]:
    """A request built for Claude, as OpenRouter takes it for another model. Pure
    but for the host rules' env."""
    out = {k: v for k, v in kwargs.items() if k != "extra_headers"}
    out["messages"] = [{**m, "content": _strip_cache_marks(m.get("content"))}
                       for m in fold_context(kwargs.get("messages") or [])]
    if isinstance(kwargs.get("system"), list):
        out["system"] = _strip_cache_marks(kwargs["system"])
    if kwargs.get("tools"):
        out["tools"] = [{k: v for k, v in t.items() if k not in ("cache_control", "eager_input_streaming")}
                        for t in kwargs["tools"]]
    body = kwargs.get("extra_body") or {}
    extra: Dict[str, Any] = {"thinking": {"type": "adaptive"}, "provider": host_rules()}
    if body.get("output_config"):
        extra["output_config"] = dict(body["output_config"])
    if session:
        extra["session_id"] = str(session)[:256]  # the same host while its cache is warm
    out["extra_body"] = extra
    return out
