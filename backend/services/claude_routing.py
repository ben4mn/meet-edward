"""Which model serves what. Every builder in ``services/llm_utils`` returns
``ChatClaude`` (``services/claude_chat_model``) with the (model, effort) of
the purpose it serves, from one table, read per call (no restart):

=========== ================== ======== ===== =====================================
purpose     model              effort   tail  used by
=========== ================== ======== ===== =====================================
chat        claude-sonnet-5-6  medium   5m    the owner's chat, ping replies, scheduled
                                              events, heartbeat replies —
                                              every chat-path turn not named below
mind        claude-sonnet-5-6  high     5m    wakes (``turn_source="mind"``): the
                                              speaker (``EDWARD_SPEAK_MODEL`` when
                                              set), the nightly, free time
legwork     (the mind's)       (its)    (its) his own errands: free time, a look at a
                                              pursuit, his scripts' wakes
                                              (``mind_service.is_legwork``)
pulse       claude-haiku-5-5   high     5m    the surfaces pulse (it composes screens)
background  claude-haiku-5-5   high     5m    enrichment: extraction, entities,
                                              the noticer
                                              (``EDWARD_NOTICE_MODEL`` when set),
                                              photo descriptions, tags
voice       claude-sonnet-5-6  low      1h    spoken turns: the app's live voice
                                              and the household hub's
                                              (``VOICE_TURN_SOURCES``)
judge       claude-opus-5-6    high     5m    ``build_background_llm(route="judge")``
=========== ================== ======== ===== =====================================

**One prefix per model.** Every route's shared static block — the owner's
prompt, the tool manual, the fixed directives — is the same bytes
(``streaming.compose_system_prompt``) and caches for an hour
(``static_ttl``); the route's own prompt and the conversation ride the
5-minute tail (``cache_ttl``). Chat (the owner's chat, pings, events) runs at
medium, since latency matters there, and the wakes at high. On one model they
read each other's block all the same; a cache belongs to one model, so move
the two together. Voice keeps low for latency.

The efforts and tiers are a benchmark's measured routes (on the 5.5 models;
the 5.6 ones have the same prices, limits and parameters): Sonnet at medium
tied Opus at medium on ping turns at under half the cost and twice the speed;
Haiku at high beat Sonnet at low on extraction and noticing. Never run an
agentic route at Sonnet low (the weakest agent tested). If the judgement
check fails on a route, ``EDWARD_CLAUDE_<PURPOSE>_MODEL=claude-sonnet-5-5``
puts it back a model; ``EDWARD_CLAUDE_MIND_MODEL=claude-opus-5-5`` with
``_EFFORT=low`` is the fallback after it.

``legwork`` is the mind's row, its overrides included, until it has its own.
On an open model (``services/open_models``) it does the reading and looking;
the mind's Claude makes any step that reaches a person, spends or commits,
inside the same turn (``graph/takeover.py``).

Each row is overridable: ``EDWARD_CLAUDE_<PURPOSE>_MODEL`` (a ``claude-*``
id), ``_EFFORT`` (low | medium | high | xhigh | max), ``_MAX_TOKENS``,
``_THINKING_DISPLAY`` (summarized | omitted), ``_CACHE_TTL`` (the tail: 5m |
1h | off) and ``_STATIC_TTL`` (the shared block: 1h by default). A bad override is ignored with one WARNING.

Model ids are fixed strings. A GPT id (an old ``settings.model``, a stale
checkpoint) and a retired Claude id never reach the API: only a current id
(``KNOWN_CLAUDE_MODELS`` or one a route is configured with) is honoured when
a caller names one, everything else gets the purpose's model.

While Claude's credit is out, people's turns run on ``backup_model()``
(``llm_utils.failover_for_turn``), when there is an ``OPENROUTER_API_KEY``.
"""

from __future__ import annotations

import contextvars
import logging
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Dict, Iterator, Optional

from services.open_models import is_open_model

logger = logging.getLogger(__name__)

# While Claude's credit is out, people's turns run on this open model
# (``llm_utils.failover_for_turn``).
BACKUP_ENV = "EDWARD_BACKUP_MODEL"
DEFAULT_BACKUP_MODEL = "deepseek/deepseek-v4.1-flash-1214"

EFFORTS = ("low", "medium", "high", "xhigh", "max")
THINKING_DISPLAYS = ("summarized", "omitted")
CACHE_TTLS = ("5m", "1h")
MIN_MAX_TOKENS = 1024
MAX_MAX_TOKENS = 128_000

# Current Claude models a caller may name. Anything else is mapped.
KNOWN_CLAUDE_MODELS = frozenset({
    "claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
    "claude-opus-5", "claude-sonnet-5",
})
_CLAUDE_ID = re.compile(r"^claude-[a-z0-9.-]+$")
_DATE_SUFFIX = re.compile(r"-\d{8}$")

_warned: set = set()


def _warn_once(key: str, text: str, *args) -> None:
    if key in _warned:
        return
    _warned.add(key)
    logger.warning(text, *args)


@dataclass(frozen=True)
class ClaudeRoute:
    purpose: str
    model: str
    effort: str
    max_tokens: int
    thinking_display: str = "summarized"
    # The tail's TTL (the conversation after the shared static block).
    cache_ttl: Optional[str] = "5m"
    # The shared static block's TTL (the owner's prompt, the tool manual, the
    # fixed directives): turns are 15-180 min apart, so an hour.
    static_ttl: Optional[str] = "1h"


# The defaults (see the table above).
# Thinking counts against max_tokens, so every row leaves room for it (callers'
# small values are reply sizes, not caps). Background calls are short-lived single shots: no summaries (nobody
# reads their reasoning).
DEFAULT_ROUTES: Dict[str, ClaudeRoute] = {
    "chat": ClaudeRoute("chat", "claude-sonnet-5-6", "medium", 32000, "summarized", "5m"),
    "mind": ClaudeRoute("mind", "claude-sonnet-5-6", "high", 32000, "summarized", "5m"),
    "legwork": ClaudeRoute("legwork", "claude-sonnet-5-6", "high", 32000, "summarized", "5m"),
    "pulse": ClaudeRoute("pulse", "claude-haiku-5-5", "high", 16000, "summarized", "5m"),
    "background": ClaudeRoute("background", "claude-haiku-5-5", "high", 16000, "omitted", "5m"),
    "voice": ClaudeRoute("voice", "claude-sonnet-5-6", "low", 8000, "summarized", "1h", "1h"),
    "judge": ClaudeRoute("judge", "claude-opus-5-6", "high", 16000, "omitted", "5m"),
}
PURPOSES = tuple(DEFAULT_ROUTES)

# Spoken turns: the owner's live voice in the app (``voice``) and the
# household hub's (``hub_voice``, 2026-10-11 — someone in the owner's home,
# not necessarily the owner; ``toolset.policy``). One route and the same latency rules for both;
# who may do what is the policy's business, never this table's.
VOICE_TURN_SOURCES = frozenset({"voice", "hub_voice"})


def model_family(model: Optional[str]) -> str:
    return _DATE_SUFFIX.sub("", (model or "").strip().lower())


def claude_route(purpose: str) -> ClaudeRoute:
    """The route for ``purpose`` (unknown purposes are chat), with its env
    overrides applied. Read per call."""
    key = (purpose or "chat").strip().lower()
    route = DEFAULT_ROUTES.get(key) or DEFAULT_ROUTES["chat"]
    if key == "legwork":
        route = replace(claude_route("mind"), purpose="legwork")
    prefix = f"EDWARD_CLAUDE_{route.purpose.upper()}_"
    updates: Dict[str, object] = {}

    model = (os.getenv(prefix + "MODEL") or "").strip().lower()
    if model:
        if _CLAUDE_ID.match(model) or is_open_model(model):  # vendor/model: OpenRouter's (services/open_models)
            updates["model"] = model
        else:
            _warn_once(f"{prefix}MODEL:{model}", "%sMODEL=%r is not a claude-* or vendor/model id; ignored",
                       prefix, model)
    effort = (os.getenv(prefix + "EFFORT") or "").strip().lower()
    if effort:
        if effort in EFFORTS:
            updates["effort"] = effort
        else:
            _warn_once(f"{prefix}EFFORT:{effort}", "%sEFFORT=%r is not one of %s; ignored", prefix, effort, EFFORTS)
    raw_max = (os.getenv(prefix + "MAX_TOKENS") or "").strip()
    if raw_max:
        try:
            value = int(raw_max)
            if not MIN_MAX_TOKENS <= value <= MAX_MAX_TOKENS:
                raise ValueError(raw_max)
            updates["max_tokens"] = value
        except ValueError:
            _warn_once(f"{prefix}MAX_TOKENS:{raw_max}", "%sMAX_TOKENS=%r is not a token count; ignored",
                       prefix, raw_max)
    display = (os.getenv(prefix + "THINKING_DISPLAY") or "").strip().lower()
    if display:
        if display in THINKING_DISPLAYS:
            updates["thinking_display"] = display
        else:
            _warn_once(f"{prefix}DISPLAY:{display}", "%sTHINKING_DISPLAY=%r ignored", prefix, display)
    for knob, field in (("CACHE_TTL", "cache_ttl"), ("STATIC_TTL", "static_ttl")):
        ttl = (os.getenv(prefix + knob) or "").strip().lower()
        if not ttl:
            continue
        if ttl in CACHE_TTLS:
            updates[field] = ttl
        elif ttl in ("off", "none", "0"):
            updates[field] = None
        else:
            _warn_once(f"{prefix}{knob}:{ttl}", "%s%s=%r ignored", prefix, knob, ttl)
    return replace(route, **updates) if updates else route


_SMALL_WINDOW = re.compile(r"-[34](-[0-5])?$")


def context_window(model: Optional[str]) -> int:
    """How many tokens one request to this Claude model can hold: 1M from
    4.6 on, 200K before (platform.claude.com, models overview)."""
    return 200_000 if _SMALL_WINDOW.search(model_family(model)) else 1_000_000


def known_claude_model(model: Optional[str]) -> bool:
    """A current Claude id a caller may name: a known one, or one a route
    is configured with."""
    family = model_family(model)
    if not family.startswith("claude-"):
        return False
    if family in KNOWN_CLAUDE_MODELS:
        return True
    return any(model_family(claude_route(p).model) == family for p in PURPOSES)


_legwork: contextvars.ContextVar[bool] = contextvars.ContextVar("edward_legwork", default=False)


@contextmanager
def legwork_scope(on: bool = True) -> Iterator[None]:
    """The ``mind`` turn made inside is legwork (``mind_service.is_legwork``)."""
    token = _legwork.set(on)
    try:
        yield
    finally:
        _legwork.reset(token)


def claude_for_people() -> str:
    """The Claude model that makes a step an open model may not: the mind's,
    or the table's when that route is on an open model too."""
    model = claude_route("mind").model
    return DEFAULT_ROUTES["mind"].model if is_open_model(model) else model


def backup_model() -> str:
    """The open model that answers while Claude's credit is out. Read per call."""
    raw = (os.getenv(BACKUP_ENV) or "").strip().lower()
    if raw and not is_open_model(raw):
        _warn_once(f"{BACKUP_ENV}:{raw}", "%s=%r is not a vendor/model id; using %s", BACKUP_ENV, raw,
                   DEFAULT_BACKUP_MODEL)
        raw = ""
    return raw or DEFAULT_BACKUP_MODEL


def purpose_for_turn(turn_source: Optional[str]) -> str:
    """The table row a turn uses: voice (either spoken source), mind and pulse
    by their turn source, everything else chat."""
    source = (turn_source or "").strip().lower()
    if source in VOICE_TURN_SOURCES:
        return "voice"
    if source == "mind" and _legwork.get():
        return "legwork"
    return source if source in ("mind", "pulse") else "chat"


def claude_model_for(purpose: str, requested: Optional[str] = None) -> str:
    """``requested`` when it is a current Claude id, else the purpose's model.
    A purpose routed to an open model runs on it whatever Claude the settings name."""
    routed = claude_route(purpose).model
    if is_open_model(routed):
        return routed
    if requested and known_claude_model(requested):
        return requested.strip()
    return routed


def build_claude_llm(purpose: str, *, model: Optional[str] = None, max_tokens: Optional[int] = None,
                     priority: str = "interactive", as_named: bool = False):
    """A ``ChatClaude`` for ``purpose``. ``as_named``: on ``model`` itself,
    whatever the route's. A caller's ``max_tokens`` larger than the route's is
    kept; a smaller one is not (it was sized for a reply with no thinking)."""
    from services.claude_chat_model import ChatClaude

    route = claude_route(purpose)
    cap = route.max_tokens
    if isinstance(max_tokens, int) and not isinstance(max_tokens, bool) and max_tokens > cap:
        cap = min(max_tokens, MAX_MAX_TOKENS)
    chosen = model if as_named and model else claude_model_for(route.purpose, model)
    return ChatClaude(
        model=chosen,
        effort=route.effort,
        max_tokens=cap,
        thinking_display=route.thinking_display,
        cache_ttl=route.static_ttl,
        tail_cache_ttl=route.cache_ttl,
        priority=priority,
    )
