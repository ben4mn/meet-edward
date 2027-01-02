"""The two builders every model call goes through, and the backup model.

``build_background_llm``: memory extraction, triage, reflection, deep
retrieval, search tags, photo descriptions. ``build_chat_llm``: the turns.
Both return ``ChatClaude`` with the (model, effort) that
``services/claude_routing`` gives the purpose; never import
``langchain_anthropic`` in application code.
"""

import logging
from typing import Optional

from langchain_core.messages import SystemMessage

from services.open_models import is_open_model

logger = logging.getLogger(__name__)


# ---- the backup model --------------------------------------------------
# While the Claude credit is out (``llm_spend.credit_out``), the turns someone
# is waiting on run on ``claude_routing.backup_model``, which OpenRouter bills;
# Edward's own work keeps waiting on the hourly probe. Only with an
# ``OPENROUTER_API_KEY``; ``EDWARD_LLM_FAILOVER=off`` turns it off.
FAILOVER_TURN_SOURCES = frozenset({"chat", "voice", "widget", "alexa", "ping_owner", "owner_ping", "ping",
                                   "hub_voice", "phone"})
_failover_logged: set = set()


def _is_persons(turn_source: Optional[str]) -> bool:
    return (turn_source or "").strip().lower() in FAILOVER_TURN_SOURCES


def _failing_over() -> bool:
    """Do people's turns go to the backup right now? Whose spend a turn is does
    not matter: a friend's ping counts as Edward's own (``pings/scope``), and
    somebody is waiting for it all the same."""
    try:
        from services import llm_spend

        mode = llm_spend.failover_mode()
        return mode == "force" or (mode != "off" and llm_spend.credit_out())
    except Exception:  # noqa: BLE001 — the failover must never break a turn
        return False


def failover_for_turn(turn_source: Optional[str]) -> bool:
    """Does a turn of this source that starts now run on the backup model?"""
    return _is_persons(turn_source) and _failing_over()


def _failover_background() -> bool:
    """Background work done for a person's turn (its extraction, a look):
    on the backup too while such turns are."""
    if not _failing_over():
        return False
    from services import llm_spend

    return llm_spend.in_owners_turn() or _is_persons(llm_spend.call_context().get("turn_source"))


def on_backup(model: Optional[str], turn_source: Optional[str]) -> bool:
    """Did this person's turn begin on the backup? By its model, so it holds
    to the turn's end: an open model that is not the one its route names."""
    from services import claude_routing

    return (_is_persons(turn_source) and is_open_model(model)
            and model != claude_routing.claude_route(claude_routing.purpose_for_turn(turn_source)).model)


def _note_failover(model: str, turn_source: Optional[str]) -> None:
    key = f"{turn_source}:{model}"
    if key not in _failover_logged:
        _failover_logged.add(key)
        from services import llm_spend

        why = "the credit is out" if llm_spend.credit_out() else f"{llm_spend.FAILOVER_ENV}=force"
        logger.warning("CLAUDE_FAILOVER %s: %s turns run on the backup model %s", why, turn_source or "?", model)


def turn_model_for(model: Optional[str], turn_source: Optional[str] = None) -> str:
    """The model a turn records and builds with, chosen once at its start: the
    table's for the turn's purpose, or ``model`` when it is a current Claude id
    (a GPT id from an old settings row or checkpoint never reaches the API).
    While the credit is out a person's turn takes the backup model."""
    from services import claude_routing

    if failover_for_turn(turn_source):
        backup = claude_routing.backup_model()
        _note_failover(backup, turn_source)
        return backup
    return claude_routing.claude_model_for(claude_routing.purpose_for_turn(turn_source), model)


def background_model() -> str:
    """What background work runs on right now."""
    from services.claude_routing import claude_route

    return claude_route("background").model


def voice_model() -> str:
    """What spoken turns run on right now."""
    from services.claude_routing import claude_route

    return claude_route("voice").model


def build_background_llm(
    max_tokens: int = 512,
    priority: str = "background",
    model: str | None = None,
    route: str | None = None,
):
    """An LLM for work outside a turn's own loop (memory, triage, etc.).

    The ``background`` row of ``claude_routing`` decides model and effort
    (``route`` picks another row, e.g. ``"judge"``); a current ``claude-*``
    ``model`` is honoured. While the credit is out, work for a person's turn
    runs on the backup model.

    ``priority="background"`` waits while the credit is out and keeps its
    distance from other background calls (``llm_rate_gate``);
    ``"interactive"`` (a look at a photo the owner asked about, the greeting) and
    ``"triage"`` never do.
    """
    from services.claude_routing import backup_model, build_claude_llm

    failover = _failover_background()
    if failover and not is_open_model(model):
        model = backup_model()
    llm = build_claude_llm(route or "background", model=model, max_tokens=max_tokens, priority=priority,
                           as_named=failover)
    try:
        from services.event_ledger import caller_label

        llm.purpose = caller_label()  # the job's name in the spend ledger
    except Exception:  # noqa: BLE001
        pass
    return llm


def build_chat_llm(
    model: Optional[str] = None,
    max_tokens: int = 16384,
    turn_source: Optional[str] = None,
    takeover: bool = False,
):
    """An LLM for one turn. Its purpose (``turn_source``: voice, mind, pulse,
    else chat) picks the table row, so a stale ``state["model"]`` from an old
    checkpoint never fails a turn.

    An open ``model`` is built as named: a turn that began on it (the backup
    while the credit is out, ``turn_model_for``) stays on it whatever comes
    back meanwhile. ``takeover``: Claude ``model`` as named, on the mind's
    row, for the rest of a turn an open model began (``graph/takeover.py``).
    """
    from services import claude_routing

    purpose = "mind" if takeover else claude_routing.purpose_for_turn(turn_source)
    return claude_routing.build_claude_llm(purpose, model=model, max_tokens=max_tokens,
                                           as_named=takeover or is_open_model(model))


def make_background_system_message(content: str) -> SystemMessage:
    """Build a SystemMessage for background tasks."""
    return SystemMessage(content=content)
