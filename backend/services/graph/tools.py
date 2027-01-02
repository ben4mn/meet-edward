"""
The tool bodies behind Edward's toolset: memory, messages and contacts,
plans, scheduled events, pushes and notes, documents, the widget and the
screens. The toolset (``services/toolset``) is what a turn is given; its
tools call these. The old registry that bound them directly
(``EDWARD_TOOLSET=legacy``) was removed on 2026-12-28.
"""

import asyncio
import contextvars

from typing import Any, Callable, Optional, List, Dict
from langchain_core.tools import tool
from services import host_config
from services.owner import (
    owner_doc,
    owner_handles as _env_owner_handles,
    owner_name,
    owner_names,
)
from services.toolset.names import MAC_SCREEN_NAMES


def _owner_screen_doc(fn):
    """``@owner_doc`` plus this host's ``/screen`` address (``{SCREEN_URL}``,
    from ``host_config.public_screen_url``) — innermost, like ``@owner_doc``."""
    fn = owner_doc(fn)
    if fn.__doc__:
        fn.__doc__ = fn.__doc__.replace("{SCREEN_URL}", host_config.public_screen_url())
    return fn


def _turn_now_naive():
    """The one clock as naive UTC: a scenario's "the future" is the
    scenario's, not the host's."""
    from services import timezone_utils

    return timezone_utils.utcnow_naive()


# The extraction profile a turn's own ``remember`` runs under. The pulse is
# a surfaces wake and gets the mind's; a fired event gets its own
# (2026-09-27, H1): in none of them is the owner speaking, so ``heard`` becomes
# ``read``/``thought``, and a wake's or the pulse's intention lapses.
_REMEMBER_PROFILES = {"mind": "mind", "pulse": "mind", "scheduled_event": "scheduled_event"}


def _remember_profile() -> str:
    """The profile for the current turn (``_REMEMBER_PROFILES``), else
    ``chat``: only a wake's intentions lapse by default."""
    try:
        from services.turn_ledger import current_turn

        rec = current_turn()
    except Exception:  # noqa: BLE001 — a missing turn is an ordinary chat write
        return "chat"
    return _REMEMBER_PROFILES.get(rec.source, "chat") if rec is not None else "chat"


@tool
@owner_doc
async def remember(
    content: str,
    memory_type: str = "context",
    about: str = "self",
    origin: str = "thought",
    importance: float = 0.5,
    valid_until: Optional[str] = None,
    confidence: Optional[float] = None,
) -> str:
    """
    Write a memory of your own: something you decided, noticed, learned from
    what you read, or did and what came of it.

    Until the mind rebuild you could not create a memory from inside a turn;
    creation was post-turn extraction only, and it ignored what you said.
    This is how a decision survives to the next wake.

    Args:
        content: The memory, self-contained ("Watching ACME for {OWNER}'s bonus;
            tell them if it moves more than 3%").
        memory_type: fact, preference, context, instruction, or intention
            (a thing you decided to do or watch).
        about: self (your own decisions, lessons), owner ({OWNER}), contact
            (someone else), world (a price, the weather, a product).
        origin: thought (you concluded or decided it), read (you read it in
            a message, page, or screen), did (an action you took and its
            outcome), heard ({OWNER} said it — rare here; extraction handles that).
        importance: 0-1.
        valid_until: ISO-8601 when the memory stops applying (an
            intention's horizon); a time without a zone is {OWNER}'s local
            time, as in remember_update. Omit for open-ended: an intention
            then stays open until you `close_intention` it. A
            preference or instruction written as a thought is temporary,
            and those lapse after 30 days.
        confidence: 0-1; defaults by origin (did 0.9, read 0.7, thought 0.6).

    Returns:
        "ok (memory_id: ...)" — the id to update or retire later.
    """

    from services.memory_service import (
        VALID_ABOUTS,
        VALID_MEMORY_TYPES,
        VALID_ORIGINS,
        Memory,
        default_valid_until,
        store_memories_with_conflict_detection,
    )

    text = (content or "").strip()
    if not text:
        return "Tool error: content is empty."
    if memory_type not in VALID_MEMORY_TYPES:
        return f"Tool error: memory_type must be one of {', '.join(VALID_MEMORY_TYPES)}."
    if about not in VALID_ABOUTS:
        return f"Tool error: about must be one of {', '.join(VALID_ABOUTS)}."
    if origin not in VALID_ORIGINS:
        return f"Tool error: origin must be one of {', '.join(VALID_ORIGINS)}."

    horizon = None
    if valid_until not in (None, ""):
        # A zone-less time is the owner's, as in remember_update, wake_me and
        # schedule_event (review of batch A1, 2026-09-27: read as UTC here,
        # the same string lapsed five hours earlier than through
        # remember_update).
        horizon = _parse_user_time(valid_until)
        if horizon is None or horizon <= _turn_now_naive():
            return ("Tool error: valid_until must be an ISO-8601 time in the future "
                    f"(2026-10-01T09:00:00; no zone = {owner_name()}'s local time).")

    source_type = {"did": "tool_derived", "read": "tool_derived", "heard": "user_stated"}.get(origin, "inferred")
    default_conf = {"did": 0.9, "read": 0.7, "heard": 0.9}.get(origin, 0.6)
    conf = default_conf if confidence is None else max(0.0, min(1.0, float(confidence)))
    from services.memory_service import coerce_extracted_fields, current_turn_source
    from services.provenance_service import turn_source_ref

    # The same hygiene extraction applies: what Edward did is a
    # record, never an intention; a wake's intention with no horizon lapses
    # after MIND_INTENTION_DEFAULT_HOURS; a thought about the owner is capped.
    fields, _misses = coerce_extracted_fields(
        {"memory_type": memory_type, "origin": origin, "about": about, "source_type": source_type,
         "confidence": conf, "importance": importance,
         "valid_until": f"{horizon.isoformat()}Z" if horizon is not None else None},
        profile=_remember_profile(), turn_source=current_turn_source(),
    )

    # A temporary instruction or preference with no horizon lapses
    # (docs/architecture/memory.md; preferences) — set here so
    # the reply below can say when.
    lapses_at = default_valid_until(fields["memory_type"], fields["temporal_nature"], fields["valid_until"],
                                    content=text)
    memory = Memory(
        id=None,
        content=text,
        memory_type=fields["memory_type"],
        importance=fields["importance"],
        temporal_nature=fields["temporal_nature"],
        source_type=fields["source_type"],
        confidence=fields["confidence"],
        source_conversation_id=get_current_conversation_id(),
        valid_until=lapses_at,
        origin=fields["origin"],
        about=fields["about"],
        source_ref=turn_source_ref("remember", conversation_id=get_current_conversation_id()),
    )
    try:
        stored = await store_memories_with_conflict_detection([memory])
    except Exception as exc:  # noqa: BLE001
        return f"Tool error: could not store the memory ({type(exc).__name__}: {exc})"
    if not stored:
        return "Tool error: the memory was not stored."
    # The lapse said is the kept row's: conflict detection may
    # keep an existing row and its lifetime — an echo, a reinforcement, a
    # MERGE — and "it lapses <date>" of a row that never lapses misleads.
    kept = stored[0]
    kept_until = getattr(kept, "valid_until", None)
    kept_type = getattr(kept, "memory_type", None) or fields["memory_type"]
    if horizon is None and kept_type == "intention" and kept_until is not None:
        # The wake's default horizon, said out loud.
        lapses = kept_until.strftime("%Y-%m-%d %H:%M UTC")
        return (f"ok (memory_id: {kept.id}) — this intention lapses {lapses} unless you give it a "
                "valid_until or link it to a scheduled wake.")
    if horizon is None and kept_type in ("instruction", "preference") and kept_until is not None:
        lapses = kept_until.strftime("%Y-%m-%d %H:%M UTC")
        return (f"ok (memory_id: {kept.id}) — a temporary {kept_type}; it lapses {lapses} "
                "unless you give it a valid_until.")
    return f"ok (memory_id: {kept.id})"


def _parse_user_time(value: str):
    """ISO-8601 → naive UTC. A time without a zone is the owner's local time (the
    zone in settings, not the host's — ``timezone_utils.local_naive_to_utc``);
    ``Z`` or an offset is honoured. None when it does not parse."""
    from datetime import datetime

    from services.timezone_utils import local_naive_to_utc

    raw = (value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return local_naive_to_utc(dt).replace(tzinfo=None)


def _owners_row_refusal(existing, change: str) -> Optional[str]:
    """Why this turn may not ``change`` ("change" or "forget") ``existing``,
    in Edward's words — or None when it may.

    What the owner said changes only in their own turn: from a wake, the
    pulse, a fired event, a heartbeat reply, a worker or a Twilio text these
    tools would rewrite, retire or hard-delete rules the owner pinned. Refused there: a ``heard``/
    ``owner`` row, and a ``owner_confirmed`` pin whatever its labels.
    Intentions stay Edward's to tidy (``close_intention`` closes one from a
    wake either way), and so do his own rows and what he read. With no
    turn on record the chat profile counts as the owner's
    (``memory_service.is_owners_own_turn``), as it does for extraction.
    With ``EDWARD_GUARDRAILS=off`` never: any turn may change
    or forget any row, his judgement."""
    from services.guardrails import guardrails_on

    if not guardrails_on():
        return None
    from services.memory_service import (
        _is_owners_row,
        current_turn_source,
        is_owner_confirmed,
        is_owners_own_turn,
    )

    if is_owners_own_turn(current_turn_source(), _remember_profile()):
        return None
    pinned = is_owner_confirmed(existing)
    if not pinned and (not _is_owners_row(existing) or existing.memory_type == "intention"):
        return None
    owner = owner_name()
    whose = f"{owner} confirmed that rule themselves" if pinned else f"{owner} told me that themselves"
    verb = "change it" if change == "change" else "have me forget it"
    return (f"Tool error: {whose}, so only they can {verb}, in their own chat with me — not from here. "
            "I've left it exactly as it is; if it looks wrong or out of date, the thing to do is ask them.")


@tool
@owner_doc
async def remember_update(memory_id: str, new_content: Optional[str] = None,
                          valid_until: Optional[str] = None) -> str:
    """
    Update an existing memory: correct what it says, or change when it stops
    applying.

    Use this when the user provides updated information that should replace
    or modify an existing memory. The memory's embedding will be regenerated.
    To close one of your intentions, with what came of it, use
    close_intention instead. What {OWNER} told you themselves changes only in
    their own chat with you: from a wake or anyone else's thread this refuses it.

    Args:
        memory_id: The ID of the memory to update (from the memory context)
        new_content: The new content for this memory (omit to keep it)
        valid_until: When it stops applying, ISO-8601 (2026-10-01T09:00:00);
            a time without a zone is {OWNER}'s local time. Now or earlier
            retires it — it stays on record, out of retrieval.

    Returns:
        Confirmation message
    """
    from services.memory_service import update_memory, get_memory_by_id

    content = (new_content or "").strip() or None
    horizon = None
    if valid_until not in (None, ""):
        horizon = _parse_user_time(valid_until)
        if horizon is None:
            return "Tool error: valid_until must be an ISO-8601 datetime like 2026-10-01T09:00:00."
    if content is None and horizon is None:
        return "Tool error: give new_content, valid_until, or both."

    # Verify memory exists
    existing = await get_memory_by_id(memory_id)
    if not existing:
        return f"Memory with ID {memory_id} not found. Cannot update."
    refused = _owners_row_refusal(existing, "change")
    if refused:
        return refused

    # 2026-09-27 (M4): the pack and the research trigger told Edward to close
    # an intention "with a past valid_until" — a parameter this tool did not
    # have.
    updated = await update_memory(memory_id=memory_id, content=content, valid_until=horizon)
    if not updated:
        return "Failed to update memory."
    if horizon is None:
        return "ok"

    state = "retired as of" if horizon <= _turn_now_naive() else "valid until"
    return f"ok ({state} {horizon:%Y-%m-%d %H:%M} UTC)"


@tool
@owner_doc
async def close_intention(memory_id: str, outcome: str) -> str:
    """
    Close one of your intentions: it is done, dropped, or no longer matters.

    It leaves "Open intentions" and research at once. The row stays, with
    what came of it appended, so how_do_i_know and the Memory room keep the
    story — remember_forget would delete that history, and changing the
    text with remember_update does not retire it.

    Args:
        memory_id: The intention's id (from "Open intentions" in your pack,
            or remember_search).
        outcome: What came of it, in a line ("Sent Parker the notes on Friday",
            "Dropped — {OWNER} handled it themselves").

    Returns:
        "ok (memory_id: … closed)" or "Tool error: …".
    """
    from services.memory_service import close_intention as _close

    closed, refused = await _close(memory_id, outcome)
    if refused:
        return f"Tool error: {refused}"
    reply = f"ok (memory_id: {closed.id} closed; the outcome is kept on the row)"
    try:
        # A wake Edward set for it still fires; say so rather than cancel
        # what may be a reminder for the owner.
        from sqlalchemy import select

        from services.database import ScheduledEventModel, async_session
        from services.scheduled_events_service import linked_memory_id

        async with async_session() as session:
            events = (await session.execute(
                select(ScheduledEventModel).where(
                    ScheduledEventModel.status.in_(("pending", "processing")),
                    ScheduledEventModel.event_metadata.isnot(None),
                )
            )).scalars().all()
        waiting = [e for e in events if linked_memory_id(e.event_metadata) == closed.id]
        if waiting:
            e = waiting[0]
            when = f" at {e.next_fire_at:%Y-%m-%d %H:%M} UTC" if e.next_fire_at else ""
            reply += (f" — scheduled event {e.id}{when} is still set for it; cancel_scheduled_event it if it "
                      "no longer matters.")
    except Exception:  # noqa: BLE001 — the close already happened
        pass
    return reply


# N2: per-conversation cache for remember_search results. The LLM often
# searches for the same entity multiple times in one turn (mid-reasoning,
# again to verify). Each call is ~50ms of pgvector + BM25 — caching by
# (conversation_id, query, memory_type) cuts repeats to ~10us.
import time as _time

_MEMORY_SEARCH_CACHE_TTL_SECONDS = 300  # 5 min — short enough to stay fresh
_MEMORY_SEARCH_CACHE_MAX = 256
_memory_search_cache: Dict[tuple, tuple[float, str]] = {}


def _clear_memory_search_cache() -> None:
    """Test hook — drops all cached entries."""
    _memory_search_cache.clear()


@tool
async def remember_search(query: str, memory_type: Optional[str] = None) -> str:
    """
    Search through memories for specific information.

    Use this to find memories related to a topic, or to check what
    information is stored about something specific.

    Args:
        query: Search query describing what to find
        memory_type: Optional filter: 'fact', 'preference', 'context', or 'instruction'

    Returns:
        List of matching memories with their IDs
    """
    from services.memory_service import search_memories

    # N2: cache lookup. Only cache when we have a conversation_id —
    # other callers (workers, scheduled turns) bypass the cache.
    conversation_id = get_current_conversation_id()
    cache_key = None
    if conversation_id:
        cache_key = (conversation_id, query, memory_type)
        cached = _memory_search_cache.get(cache_key)
        if cached is not None:
            ts, formatted = cached
            if _time.time() - ts < _MEMORY_SEARCH_CACHE_TTL_SECONDS:
                return formatted
            else:
                _memory_search_cache.pop(cache_key, None)

    memories, total = await search_memories(
        query=query,
        memory_type=memory_type,
        limit=10,
        live_only=True,
    )

    if not memories:
        formatted = f"No memories found matching '{query}'."
    else:
        results = [f"Found {total} memories matching '{query}':\n"]
        for m in memories[:10]:
            score_str = f" (score: {m.score:.2f})" if m.score > 0 else ""
            tn = getattr(m, 'temporal_nature', 'timeless') or 'timeless'
            tn_tag = f" [{tn}]" if tn != "timeless" else ""
            results.append(f"- [{m.memory_type}] {m.content}{tn_tag} (ID: {m.id}){score_str}")
        formatted = "\n".join(results)

    if cache_key is not None:
        # Bound cache size — drop oldest if over the cap
        if len(_memory_search_cache) >= _MEMORY_SEARCH_CACHE_MAX:
            try:
                oldest_key = min(_memory_search_cache.items(), key=lambda kv: kv[1][0])[0]
                _memory_search_cache.pop(oldest_key, None)
            except ValueError:
                pass
        _memory_search_cache[cache_key] = (_time.time(), formatted)

    return formatted


@tool
@owner_doc
async def update_memory_confidence(
    memory_id: str,
    new_confidence: float,
    reason: Optional[str] = None,
) -> str:
    """
    Lower (or raise) the confidence on an existing memory.

    Use this when the user contradicts a stored memory — for example, they
    say "I don't drink coffee anymore" and the memory "{OWNER} drinks coffee
    every morning" is now unreliable. Prefer this over ``remember_forget``
    when the memory might still be partially true or historically relevant:
    retrieval multiplies scores by confidence, so a low-confidence memory
    is deprioritised without being erased.

    Confidence is clamped to [0, 1]. 0 means "essentially false", 0.5 is
    the default "unsure", 1 is "verified".

    Args:
        memory_id: The ID of the memory to update.
        new_confidence: The new confidence value. Clamped to [0, 1].
        reason: Optional short explanation for the change (for logging).

    Returns:
        ``"ok"`` on success, descriptive string on failure.
    """
    from services.memory_service import get_memory_by_id, update_memory

    existing = await get_memory_by_id(memory_id)
    if not existing:
        return f"Memory with ID {memory_id} not found. Cannot update confidence."

    clamped = max(0.0, min(1.0, float(new_confidence)))
    updated = await update_memory(memory_id=memory_id, confidence=clamped)
    if not updated:
        return "Failed to update memory confidence."

    if reason:
        print(
            f"[memory] confidence({memory_id}) -> {clamped:.2f} "
            f"reason={reason!r}"
        )
    return "ok"


# ============================================================================
# MESSAGING TOOLS
# ============================================================================

# ---- send guards ---------------------------------------------------------
#
# Two things must hold before the mind may message people on its own (the
# mind_enabled gaps):
#   * A stand-down binds the send tools themselves. The old heartbeat path
#     stripped the messaging tools from a stood-down chat's turn; the mind
#     path binds send_imessage for every wake, so the tools check. It binds
#     autonomous turns — the owner asking in a chat or voice turn still goes
#     through — and a fresh @edward mention in the chat releases it.
#   * A send is idempotent. A wake that times out keeps what it sent (an
#     osascript send cannot be taken back) but loses its turn, and the next
#     wake is handed the same escalation: the same text to the same
#     recipient within ten minutes is answered "Already sent", not sent.
# Both apply inside a turn, which is the only place the tool loop runs them.

import re as _re
from collections import deque as _deque
from datetime import datetime as _dt, timezone as _tz

SEND_DEDUPE_WINDOW_SECONDS = 600
_SEND_HISTORY: "_deque[tuple[str, str, _dt]]" = _deque(maxlen=200)


def _chat_keys(target: Optional[str]) -> set:
    """Every spelling a chat or handle can come in: as given, the tail of an
    AppleScript GUID ("iMessage;+;chat123" → "chat123"), and a phone
    number's last ten digits."""
    t = (target or "").strip()
    if not t:
        return set()
    keys = {t.lower()}
    if ";" in t:
        tail = t.rsplit(";", 1)[1].strip()
        if tail:
            keys.add(tail.lower())
    for k in list(keys):
        digits = _re.sub(r"\D", "", k)
        if len(digits) >= 7 and _re.fullmatch(r"[0-9+()\-.\s]+", k):
            keys.add("p:" + digits[-10:])
    return keys


def same_chat(a: Optional[str], b: Optional[str]) -> bool:
    """Do two chat identifiers / handles name the same chat? Pure."""
    return bool(_chat_keys(a) & _chat_keys(b))


def send_key(target: Optional[str]) -> str:
    """One canonical key per recipient for the dedupe ledger. Pure."""
    keys = _chat_keys(target)
    phones = sorted(k for k in keys if k.startswith("p:"))
    if phones:
        return phones[0]
    t = (target or "").strip()
    if ";" in t:
        return t.rsplit(";", 1)[1].strip().lower()
    return t.lower()


def normalize_send_text(text: Optional[str]) -> str:
    """The text two sends are compared on: no signature, whitespace
    collapsed, case folded. Pure."""
    from utils.message_signature import _SIGNATURE_PATTERNS

    t = str(text or "").rstrip()
    for p in _SIGNATURE_PATTERNS:
        t = _re.sub(p, "", t, flags=_re.IGNORECASE).rstrip()
    return " ".join(t.split()).casefold()


def duplicate_send_at(history, recipient_key: str, text_key: str, now: _dt,
                      window_s: float = SEND_DEDUPE_WINDOW_SECONDS) -> Optional[_dt]:
    """When the same text last went to the same recipient within the
    window, or None. Pure."""
    for rk, tk, at in reversed(list(history)):
        if rk == recipient_key and tk == text_key and 0 <= (now - at).total_seconds() <= window_s:
            return at
    return None


def _current_turn():
    try:
        from services import turn_ledger
        return turn_ledger.current_turn()
    except Exception:  # noqa: BLE001
        return None


async def _active_standdown_for(target: Optional[str]):
    """The live ``chat_standdowns`` row covering ``target``, or None. Fails
    open, like the old path's lookup: a DB hiccup must not wedge a turn."""
    if not target:
        return None
    try:
        from sqlalchemy import select

        from services.database import ChatStanddownModel, async_session

        async with async_session() as session:
            rows = (await session.execute(
                select(ChatStanddownModel).where(ChatStanddownModel.released_at.is_(None))
            )).scalars().all()
    except Exception as exc:  # noqa: BLE001
        print(f"[send] stand-down lookup failed (sending anyway): {exc}")
        return None
    now = _dt.now(_tz.utc)
    for row in rows:
        expires = row.expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=_tz.utc)
        if expires is not None and expires <= now:
            continue
        if same_chat(target, row.chat_identifier):
            return row
    return None


def _clock(at: _dt) -> str:
    try:
        from services.timezone_utils import utc_to_local
        return utc_to_local(at).strftime("%-I:%M %p")
    except Exception:  # noqa: BLE001
        return at.strftime("%H:%M UTC")


# ---- a wake never texts the owner --------------------------------------
#
# A wake reaches the owner by a push (a thread, the push
# ledger, quiet hours) or a note on Today; a text skips all of that, and
# iMessage goes out from the owner's own number. So in a turn nobody asked
# for, a send addressed to the owner — by name, whole, or by one of their own
# handles — is refused (``toolset/messaging.py``). The owner asking in chat or
# voice ("text me the address") is untouched, and so is a reply to the
# owner's own ping in their self-chat (owner_direct): that is answering them
# where they asked — in that chat only.

# How the model names the person it works for in a target without using a
# name: "me"/"myself", and — since the prompts say "the owner" when
# EDWARD_OWNER_NAME is unset — "owner"/"the owner".
OWNER_SELF_WORDS = frozenset({"me", "myself", "owner", "the owner"})


def owner_target_names() -> frozenset:
    """The names a send target may use for the owner, lowercased: every name
    from ``EDWARD_OWNER_NAME`` / ``_FULL_NAME`` / ``_ALIASES``
    (``owner.owner_names``) plus ``OWNER_SELF_WORDS``. Whole names only: a
    longer name that starts with the owner's ("Samantha" for "Sam") or a
    namesake with another surname is someone else. Read per call."""
    return owner_names() | OWNER_SELF_WORDS
# How far back a ping from the owner may still be waiting for its answer.
OWNER_PING_LOOKBACK_HOURS = 24
# A phone number inside a target ("tel:+1…", "Sam (+1…)"): digits and phone
# punctuation, not glued to a letter or digit on either side — "chat512…",
# a group chat's id, is not a phone — and at least ten digits.
_HANDLE_SCHEMES = ("tel:", "sms:", "whatsapp:", "imessage:", "mailto:")
_PHONE_RUN = _re.compile(r"(?<![A-Za-z0-9])\+?\d[\d\s().\-]*\d(?![A-Za-z0-9])")
MIN_PHONE_DIGITS = 10


def _bare_handle(target: Optional[str]) -> str:
    """A target without a URL-style scheme ("tel:", "whatsapp:", …). Pure."""
    t = str(target or "").strip()
    low = t.casefold()
    for scheme in _HANDLE_SCHEMES:
        if low.startswith(scheme):
            return t[len(scheme):].strip()
    return t


def phone_keys(target: Optional[str]) -> set:
    """The last ten digits of each phone number a target spells — "+1 (201)
    555-0100", "tel:+1…", "whatsapp:+1…", "Sam (+1…)" — and none for a run
    shorter than ten digits or glued to letters. Pure. (twilio_service.
    normalize_phone_number reads "chat2015550100" as a phone, so a group
    chat's id could name the owner; it is not used here.)"""
    keys = set()
    for run in _PHONE_RUN.findall(str(target or "")):
        digits = _re.sub(r"\D", "", run)
        if len(digits) >= MIN_PHONE_DIGITS:
            keys.add(digits[-10:])
    return keys


def same_handle(a: Optional[str], b: Optional[str]) -> bool:
    """Do two targets reach the same person or chat: ``same_chat`` on their
    spellings without a scheme, or a phone number in common? Pure."""
    a, b = _bare_handle(a), _bare_handle(b)
    if not a or not b:
        return False
    return same_chat(a, b) or bool(phone_keys(a) & phone_keys(b))


def names_owner(target: Optional[str], owner_handles=()) -> bool:
    """Does a send's target name the owner: one of their names, whole
    (``owner_target_names``), or one of their own handles — those passed in
    plus ``EDWARD_OWNER_HANDLES`` (a phone on its last ten digits wherever
    it sits in the target, an email, a chat GUID's tail)? Pure but for the
    environment it reads."""
    if not str(target or "").strip():
        return False
    if " ".join(str(target).split()).casefold().strip(" \"'.,;:!?") in owner_target_names():
        return True
    handles = list(owner_handles or ()) + list(_env_owner_handles())
    return any(same_handle(target, h) for h in handles if str(h or "").strip())


async def _owner_handles() -> List[str]:
    """The owner's own iMessage handles: ``heartbeat_config.
    imessage_owner_handles`` (the same list the listener and the interrupt
    ladder read), then any from ``EDWARD_OWNER_HANDLES`` not already there;
    [] when neither is set. Never raises."""
    import json

    env_handles = [str(h) for h in _env_owner_handles() if str(h or "").strip()]
    try:
        from sqlalchemy import select

        from services.database import HeartbeatConfigModel, async_session

        async with async_session() as session:
            raw = (await session.execute(
                select(HeartbeatConfigModel.imessage_owner_handles).where(HeartbeatConfigModel.id == "default")
            )).scalar_one_or_none()
        parsed = json.loads(raw) if raw else []
    except Exception as exc:  # noqa: BLE001
        print(f"[send] owner handles lookup failed (matching the owner by name and env handles only): {exc}")
        return env_handles
    if not isinstance(parsed, list):
        parsed = []
    handles = [str(h) for h in parsed if str(h or "").strip()]
    seen = {h.lower() for h in handles}
    return handles + [h for h in env_handles if h.lower() not in seen]


async def _owner_all_handles() -> List[str]:
    """Every handle that is the owner: their iMessage handles
    (``_owner_handles``) and their email addresses
    (``mail_service.owner_addresses``: GMAIL_ACCOUNT, the connected Gmail,
    the addresses they send from in Mail.app). Never raises."""
    handles = [str(h) for h in await _owner_handles()]
    try:
        from services import mail_service

        seen = {h.lower() for h in handles}
        handles += [a for a in await mail_service.owner_addresses() if a.lower() not in seen]
    except Exception:  # noqa: BLE001 — their iMessage handles still count
        pass
    return handles


async def _chats_where_owner_is_waiting() -> List[str]:
    """The chats where a ping from the owner themselves (``owner_direct``:
    their self-chat) is still waiting for its answer — escalated, not yet
    considered by a wake, from the last ``OWNER_PING_LOOKBACK_HOURS`` by the
    database's clock (created_at is its now(), in UTC). A text
    to them there is the reply; anywhere else it is not. Fails closed:
    unreadable means none."""
    from datetime import timedelta

    try:
        from sqlalchemy import DateTime, func, select

        from services.database import HeartbeatEventModel, async_session
        from services.heartbeat.mind_path import _is_owner_direct

        since = func.timezone("UTC", func.now(), type_=DateTime) - timedelta(hours=OWNER_PING_LOOKBACK_HOURS)
        async with async_session() as session:
            rows = (await session.execute(
                select(HeartbeatEventModel).where(
                    HeartbeatEventModel.is_from_user.is_(True),
                    HeartbeatEventModel.triage_status == "escalated",
                    HeartbeatEventModel.notified_at.is_(None),
                    HeartbeatEventModel.created_at >= since,
                ).order_by(HeartbeatEventModel.created_at.desc()).limit(50)
            )).scalars().all()
    except Exception as exc:  # noqa: BLE001
        print(f"[send] owner ping lookup failed (treating the owner as not waiting): {exc}")
        return []
    chats: List[str] = []
    for row in rows:
        chat = str(row.chat_identifier or row.sender or "").strip()
        if chat and chat not in chats and _is_owner_direct(row):
            chats.append(chat)
    return chats


# The household hub's voice: whoever is at the panel is not necessarily the owner.
HUB_VOICE_SOURCE = "hub_voice"


def _note_sent(target: Optional[str], message: str) -> None:
    if _current_turn() is not None:
        _SEND_HISTORY.append((send_key(target), normalize_send_text(message), _dt.now(_tz.utc)))


async def _send_and_note(target: Optional[str], message: str, send: Any,
                         delivered: Callable[[Any], bool] = lambda _result: True) -> Any:
    """Await ``send`` (the transport) and note a delivered send as one unit
    that a cancellation does not split. The chat router
    cancels the step in flight when the owner leaves; osascript runs on in its
    worker thread, so the text went out while ``_note_sent`` was skipped
    and a re-ask sent it again; a Twilio request cut mid-flight may or may
    not have gone out. The send finishes and is recorded before the
    cancellation goes on — the thread stays held until it has, so the next
    turn sees "Already sent". A transport error propagates as before."""

    async def _unit() -> Any:
        result = await send
        if delivered(result):
            _note_sent(target, message)
        return result

    task = asyncio.ensure_future(_unit())
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await asyncio.shield(task)
        except Exception:  # noqa: BLE001 — the turn is going away; the send's error has no reader
            pass
        raise


@tool
@owner_doc
async def stand_down(chat_id: str, requested_by: Optional[str] = None) -> str:
    """
    Record a binding stand-down for a chat: you will stop messaging this
    chat until the person @edward-mentions you again (or 24h passes).

    Call this when someone in a chat tells you to stay out, stop replying,
    or says they were talking to {OWNER} — right after (or instead of) your
    brief acknowledgment. Once recorded it is ENFORCED: your messaging
    tools are disabled for this chat's autonomous turns, and anything that
    needs attention there (including safety concerns) routes to {OWNER} via
    push notification instead.

    Args:
        chat_id: The chat identifier (phone number for 1:1, chat GUID for groups)
        requested_by: Who asked you to stand down (contact name), if known
    """
    from services.heartbeat.standdown import record_standdown

    try:
        await record_standdown(chat_id, requested_by=requested_by)
    except Exception as e:
        return f"Failed to record stand-down: {e}"
    return (
        f"Stood down in {chat_id}. You will not message this chat again until "
        "you are @edward-mentioned there or 24 hours pass; route anything "
        f"important to {owner_name()} via push."
    )


@tool
async def get_recent_messages(contact: Optional[str] = None, hours: int = 24) -> str:
    """
    Get recent iMessage conversations.

    Use this to check the user's recent messages or conversations with a
    specific contact.

    Args:
        contact: Optional - specific contact name or number to filter by
        hours: How many hours back to look (default 24)

    Returns:
        Formatted message history
    """
    from pathlib import Path as _Path

    from services.heartbeat import listener_imessage as _listener
    from services.heartbeat.listener_imessage import (
        CHAT_DB_PATH,
        get_recent_messages_across_chats,
        _resolve_contact_name,
    )
    from services.imessage_service import looks_like_imessage_handle

    # Distinguish "can't read the message store" from "nobody texted". Both come
    # back as an empty list, and conflating them is how a broken reader passes
    # for a quiet inbox.
    if not _Path(CHAT_DB_PATH).exists():
        return (
            "iMessage history unavailable — no readable chat.db at "
            f"{CHAT_DB_PATH}. This works on macOS with Messages.app configured "
            "and Full Disk Access granted."
        )

    # A name is a person: their phones and emails from the owner's contacts
    # (their 1:1, their Apple-ID chat, their lines in groups), plus the loose match that
    # finds a group by its name. A handle passes straight through.
    contact = (contact or "").strip() or None
    handles: list = []
    if contact and looks_like_imessage_handle(contact):
        handles = [contact]
    elif contact:
        try:
            from services import contacts_service

            # Never the AppleScript fallback here: with no readable store
            # (Full Disk Access lost) it woke Contacts.app for up to 30 s of
            # messages' 60 s; the loose match below still finds a group.
            found = await asyncio.to_thread(lambda: contacts_service.lookup_contact(contact, applescript=False))
        except Exception:
            found = None
        for person in (found or {}).get("matches") or []:
            handles += list(person.get("phones") or []) + list(person.get("emails") or [])

    try:
        messages = await asyncio.to_thread(
            lambda: get_recent_messages_across_chats(hours or 24, contact, 40, handles=handles)
        )
    except Exception as e:
        return f"Failed to get messages: {e}"

    if not messages:
        window = f"the last {hours or 24}h"
        if contact:
            return (
                f"No messages found for \"{contact}\" in {window}. "
                f"A name is looked up in {owner_name()}'s contacts and matched against group names; "
                f"a number or email against chats and senders — try one, or widen `hours`."
            )
        return f"No messages found in {window}."

    cache = _listener._contact_name_cache
    for msg in messages:
        for handle in (msg.get("sender"), None if msg.get("is_group") else msg.get("chat_identifier")):
            if handle and handle != "me" and handle not in cache:
                try:
                    await _resolve_contact_name(handle)
                except Exception:
                    pass

    from services.timezone_utils import utc_to_local

    # One block per chat, the chat with the newest message first; each
    # block's lines stay in time order (the reader hands them back that way).
    by_chat: dict = {}
    for msg in messages:
        by_chat.setdefault(msg.get("chat_identifier"), []).append(msg)
    ordered = sorted(by_chat.items(), key=lambda kv: max(m["timestamp"] for m in kv[1]), reverse=True)

    from services.imessage_read_state import arrival_notes

    arrived = arrival_notes(messages)
    lines = [f"Recent messages ({len(messages)} in the last {hours or 24}h):"]
    for chat_key, chat_messages in ordered:
        label = chat_messages[0].get("chat_name") or cache.get(chat_key) or chat_key or "unknown chat"
        lines.append(f"\n[{label}] chat_id={chat_key}" if chat_key else f"\n[{label}]")
        for msg in chat_messages:
            who = "You" if msg["is_from_me"] else (cache.get(msg["sender"]) or msg["sender"])
            clock = utc_to_local(msg["timestamp"]).strftime("%b %-d %-I:%M %p")
            lines.append(f"  {clock} — {who}: {msg['text']}{arrived.get(msg.get('rowid'), '')}")
    return "\n".join(lines)


def _canonical_chat(given: str) -> str:
    """The chat's ``chat_identifier`` however it was spelled: chat.db's own
    answer (``chat_info`` takes ``chat123``, ``any;+;chat123``, a guid, a
    phone), else the id with its service prefix stripped (``any;+;``,
    ``iMessage;-;``, ``iMessage;+;``, ``SMS;-;``). The thread and roster
    queries match ``chat_identifier`` exactly."""
    from services import imessage_service

    text = str(given or "").strip()
    try:
        info = imessage_service.chat_info(text)
    except Exception:
        info = None
    if isinstance(info, dict) and info.get("chat_identifier"):
        return str(info["chat_identifier"])
    return imessage_service._tail(text)


@tool
async def read_imessage_thread(
    chat_identifier: str,
    limit: int = 50,
    before_rowid: Optional[int] = None,
) -> str:
    """Read further back into an iMessage chat thread.

    Use this when the auto-injected thread context in a heartbeat trigger
    isn't enough — e.g. a group chat has been active for hours and you
    need to scroll back to understand what people are referencing.

    Args:
        chat_identifier: The iMessage chat identifier (phone number for 1:1,
            chat-id GUID for groups). Available in the trigger's "Chat ID:"
            line or from prior tool calls.
        limit: How many recent messages to return (default 50). The pagination
            walks backward from ``before_rowid`` if provided, otherwise from
            the most recent message in the chat.
        before_rowid: Optional. Return only messages with ROWID strictly less
            than this value. Use the ``oldest_rowid=`` value from a previous
            call to scroll further back.

    Returns:
        A formatted thread block with chronological messages plus a footer
        line containing ``oldest_rowid=<N>`` / ``newest_rowid=<N>`` /
        ``returned=<N>`` so the next call can paginate.
    """
    import asyncio
    from services.heartbeat.listener_imessage import (
        get_chat_thread,
        format_chat_thread,
        _contact_name_cache,
        _resolve_contact_name,
    )

    if not chat_identifier:
        return "read_imessage_thread: chat_identifier is required"

    canonical = await asyncio.to_thread(_canonical_chat, chat_identifier)
    try:
        messages = await asyncio.to_thread(
            get_chat_thread, canonical, limit, before_rowid
        )
    except Exception as exc:
        return f"read_imessage_thread: failed to read chat — {exc}"

    if not messages:
        # Match get_chat_thread's notion of "a real bound" exactly. Using plain
        # truthiness here while the data layer used "is not None" is what hid the
        # before_rowid=0 bug: the query applied the bound, the message denied it.
        if before_rowid is not None and before_rowid > 0:
            return (
                f"read_imessage_thread: no messages found in {chat_identifier} "
                f"before rowid {before_rowid} (you've reached the start of the chat)."
            )
        return f"read_imessage_thread: no messages found for {chat_identifier}."

    # Resolve unknown contact names (best-effort) so the formatted output
    # carries human labels instead of raw phone numbers.
    for msg in messages:
        sender = msg.get("sender")
        if sender and sender != "me" and sender not in _contact_name_cache:
            try:
                await _resolve_contact_name(sender)
            except Exception:
                pass

    body = format_chat_thread(messages, contact_cache=_contact_name_cache)
    rowids = [m["rowid"] for m in messages if "rowid" in m]
    if rowids:
        footer = (
            f"\n[meta] returned={len(messages)} "
            f"oldest_rowid={min(rowids)} newest_rowid={max(rowids)}"
        )
    else:
        footer = f"\n[meta] returned={len(messages)}"
    return body + footer


@tool
async def list_chat_participants(chat_identifier: str) -> str:
    """List the full participant roster of an iMessage chat.

    Use this when you need to know *who's in* a group chat — not just
    who's spoken recently. Critical for poll-style workflows where you
    need to track which members haven't responded yet. Reads
    ``chat_handle_join`` for the roster and resolves each handle through
    Contacts.app to surface friendly names where saved.

    Args:
        chat_identifier: The iMessage chat identifier (phone number for 1:1,
            chat-id GUID for groups). Same value used by ``send_imessage``
            and ``read_imessage_thread``.

    Returns:
        Formatted participant list with resolved names where available
        and raw handles for anyone not in Contacts.
    """
    import asyncio
    from services.heartbeat.listener_imessage import get_chat_participants

    if not chat_identifier:
        return "list_chat_participants: chat_identifier is required"

    canonical = await asyncio.to_thread(_canonical_chat, chat_identifier)
    try:
        participants = await asyncio.to_thread(get_chat_participants, canonical)
    except Exception as exc:
        return f"list_chat_participants: failed to read chat — {exc}"

    if not participants:
        return (
            f"list_chat_participants: no participants found for {chat_identifier}. "
            f"(Either the chat doesn't exist or it's a 1:1 with only you.)"
        )

    # Resolve each handle (a phone or an Apple ID email) through the owner's
    # address book in a worker thread.
    def resolve(handle: str) -> Optional[str]:
        # Import inside the function and alias it. A module-level
        # "from services.contacts_service import lookup_phone" is rebound further
        # down this file by the @tool of the same name, which returns a formatted
        # string — resolving the bare name here crashed on .get() for every chat.
        from services.contacts_service import lookup_handle as contacts_lookup_handle

        try:
            result = contacts_lookup_handle(handle)
        except Exception:
            return None
        if not isinstance(result, dict) or not result.get("success"):
            return None
        matches = result.get("matches") or []
        if matches:
            return matches[0].get("name")
        return None

    resolved = await asyncio.gather(
        *(asyncio.to_thread(resolve, p["handle"]) for p in participants)
    )

    lines = [f"Participants in {canonical} ({len(participants)} total):"]
    for participant, name in zip(participants, resolved):
        handle = participant["handle"]
        if name:
            lines.append(f"  • {name} ({handle})")
        else:
            lines.append(f"  • {handle} (no Contacts match)")
    return "\n".join(lines)


# ============================================================================
# CONTACTS TOOLS
# ============================================================================

def _contact_lines(matches: list) -> list:
    """One block per person: name, nickname, organisation, phones, emails."""
    out = []
    for m in matches:
        out.append(f"- **{m['name']}**")
        for label, key in (("Nickname", "nickname"), ("Organization", "organization")):
            if m.get(key):
                out.append(f"  {label}: {m[key]}")
        if m.get("phones"):
            out.append(f"  Phones: {', '.join(m['phones'])}")
        if m.get("emails"):
            out.append(f"  Emails: {', '.join(m['emails'])}")
        out.append("")
    return out


@tool
@owner_doc
def lookup_contact(query: str) -> str:
    """
    Look up a contact in {OWNER}'s address book by name.

    Use this before sending messages to resolve nicknames, partial names,
    or informal names to phone numbers. Example: lookup_contact("jo park")
    finds "Joanna (Jo) Park" with the phone number.

    Args:
        query: Name or partial name to search for (case-insensitive)

    Returns:
        JSON with matching contacts including names, phone numbers, and emails
    """
    from services.contacts_service import lookup_contact as contacts_lookup

    try:
        result = contacts_lookup(query)
        if result["success"]:
            matches = result.get("matches", [])
            if not matches:
                return f"No contacts found matching '{query}'."

            output = [f"Found {len(matches)} contact(s) matching '{query}':\n", *_contact_lines(matches)]
            return "\n".join(output)
        else:
            return f"Failed to search contacts: {result.get('error', 'Unknown error')}"
    except Exception as e:
        return f"Failed to search contacts: {str(e)}"


@tool
def lookup_phone(phone_number: str) -> str:
    """
    Reverse lookup a contact by phone number.

    Use this when you have a phone number (e.g. from an iMessage sender) and need
    to find who it belongs to. Returns the contact name, phone numbers, and emails.

    Args:
        phone_number: Phone number to search for (any format, e.g. +15555550172)

    Returns:
        Matching contact info or 'no match' message
    """
    from services.contacts_service import lookup_phone as contacts_lookup_phone

    try:
        result = contacts_lookup_phone(phone_number)
        if result["success"]:
            matches = result.get("matches", [])
            if not matches:
                return f"No contacts found with phone number '{phone_number}'."

            output = [f"Found {len(matches)} contact(s) matching '{phone_number}':\n", *_contact_lines(matches)]
            return "\n".join(output)
        else:
            return f"Failed to search contacts: {result.get('error', 'Unknown error')}"
    except Exception as e:
        return f"Failed to search contacts: {str(e)}"


# ============================================================================
# THE TURN'S CONVERSATION (read by tools that need it)
# ============================================================================

# Context variable for current conversation_id — safe for concurrent workers
_current_conversation_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    '_current_conversation_id', default=None
)


def set_current_conversation_id(conversation_id: str) -> None:
    """Set the current conversation ID for code execution context."""
    _current_conversation_id.set(conversation_id)


def get_current_conversation_id() -> Optional[str]:
    """Get the current conversation ID for code execution context."""
    return _current_conversation_id.get()


# ============================================================================
# PLAN TOOLS
# ============================================================================

# Module-level plan state, keyed by conversation_id
_active_plans: Dict[str, List[dict]] = {}

# Tracks plan events emitted by tools so streaming layer can pick them up
_pending_plan_events: Dict[str, List[dict]] = {}


def get_active_plan(conversation_id: str) -> Optional[List[dict]]:
    """Get the active plan for a conversation."""
    return _active_plans.get(conversation_id)


def get_pending_plan_events(conversation_id: str) -> List[dict]:
    """Get and clear pending plan events for a conversation."""
    events = _pending_plan_events.pop(conversation_id, [])
    return events


def _emit_plan_event(conversation_id: str, event: dict) -> None:
    """Queue a plan event for the streaming layer to pick up."""
    if conversation_id not in _pending_plan_events:
        _pending_plan_events[conversation_id] = []
    _pending_plan_events[conversation_id].append(event)


PLAN_TOOL_NAMES = {"create_plan", "update_plan_step", "edit_plan", "complete_plan"}


# ============================================================================
# SCHEDULED EVENT TOOLS
# ============================================================================

@tool
async def list_scheduled_events(status: Optional[str] = None, query: Optional[str] = None) -> str:
    """
    List scheduled events.

    Use this when the user asks about their reminders, scheduled events,
    or upcoming tasks.

    Args:
        status: "pending" (the default: what is still to come, soonest
            first), "completed", "cancelled", "failed", or "all" (newest
            first).
        query: Only events whose description contains this text.

    Returns:
        Formatted list of events
    """
    from services.scheduled_events_service import _format_local, list_events

    # This returned the 20 oldest events of any status and had
    # no search, so a runaway pending job was invisible to him.
    st = (status or "pending").strip().lower()
    search = (query or "").strip() or None
    events = await list_events(
        status=None if st == "all" else st,
        conversation_id=None,  # every conversation's events
        limit=500 if st == "pending" else 50,
        sort_order="asc" if st == "pending" else "desc",
        search=search,
    )
    if st == "pending":
        far = _dt.max.replace(tzinfo=None)
        events.sort(key=lambda e: (e.next_fire_at or e.scheduled_at or far).replace(tzinfo=None))

    if not events:
        filter_desc = f" with status '{st}'" + (f" matching '{search}'" if search else "")
        return f"No scheduled events found{filter_desc}."

    shown = events[:50]
    lines = [f"Found {len(events)} {st if st != 'all' else ''} event(s)".replace("  ", " ")
             + (f" matching '{search}'" if search else "") + (f"; the first {len(shown)}" if len(events) > 50 else "")
             + ":\n"]
    for e in shown:
        fire_time = _format_local(e.next_fire_at, '%b %d, %Y %I:%M %p') if e.next_fire_at else "N/A"
        recurrence = f" [recurring: {e.recurrence_pattern}]" if e.recurrence_pattern else ""
        lines.append(f"- [{e.status}] {e.description} — fires: {fire_time}{recurrence} (ID: {e.id})")

    return "\n".join(lines)


@tool
async def cancel_scheduled_event(event_id: str) -> str:
    """
    Cancel a scheduled event.

    Use this when the user wants to cancel a reminder or scheduled action.

    Args:
        event_id: The ID of the event to cancel

    Returns:
        Confirmation message
    """
    from services.scheduled_events_service import cancel_event

    success = await cancel_event(event_id)
    if success:
        return f"Event {event_id} cancelled."
    return f"Could not cancel event {event_id}. It may already be completed or cancelled."


# ============================================================================
# PUSH NOTIFICATION TOOLS
# ============================================================================

def _reach_routes_this_turn() -> bool:
    """Is this a wake (a ``mind:*`` purpose), the speaker (a speak scope) or
    the household hub's voice (``hub_voice``, which may not text the owner)?
    Then a note or a push to the owner goes through ``reach_service.tell_owner`` —
    the origin rules, quiet hours, the lint, one follow-up, the nightly's
    one note, the gate's ceiling. Anywhere else: as before."""
    try:
        from services import reach_service

        if reach_service.current_scope() is not None:
            return True
    except Exception:  # noqa: BLE001
        return False
    turn = _current_turn()
    if turn is not None and (getattr(turn, "source", "") or "") == HUB_VOICE_SOURCE:
        return True
    try:
        from services.call_purpose import current_purpose

        return str(current_purpose() or "").startswith("mind:")
    except Exception:  # noqa: BLE001
        return False


@tool
@owner_doc
async def send_push_notification(
    title: str,
    body: str,
    url: Optional[str] = None,
    urgency: str = "normal",
) -> str:
    """
    Send a push notification to the user's devices.

    Use this when you need to proactively alert the user about something
    important, even when they're not actively using the app. Push notifications
    appear on the user's phone or computer.

    Best used for:
    - Urgent alerts that need immediate attention
    - Reminders when the user might not be checking the app
    - Important status updates

    Args:
        title: Short notification title (keep under 50 chars)
        body: Notification body text (keep under 100 chars for best display)
        url: Optional URL to open when notification is clicked
        urgency: kept for older callers; every push goes straight to the phone.

    Returns:
        Confirmation with delivery status
    """
    if _reach_routes_this_turn():
        from services import reach_service

        return await reach_service.tell_owner(body or title, title=title, urgent=True, link=url)

    from services.push_service import send_push_notification as send_push, is_configured
    from services.conversation_service import mark_user_notified
    from services.push_safety_gate import classify_high_risk_push_label_text

    if not is_configured():
        return "Push notifications not configured. VAPID keys are not set."

    # Safety, not taste: a push whose text carries self-harm or extreme
    # violence content is refused here; the mind is told to reply or note.
    risk = classify_high_risk_push_label_text(f"{title} {body}")
    if risk:
        return (f"Tool error: this push would carry high-risk content ({risk}); a phone banner is the wrong "
                f"place for it. Reply directly to the person, or leave {owner_name()} a note, instead.")

    # Where the tap goes. A push from a wake opens the journal entry that wake
    # is writing — not its raw thread of packs — and opening the entry acks
    # it (thought journal). Anywhere else: the current
    # conversation when no URL was given.
    from services import thought_journal

    thread_id = get_current_conversation_id()
    entry_id = thought_journal.current_entry_id()
    conversation_id = entry_id or thread_id
    url = thought_journal.entry_url(url, thread_id, entry_id)
    if not url and conversation_id:
        url = f"/chat?c={conversation_id}"

    def _linked(result: str) -> str:
        if entry_id:
            thought_journal.note_linked("send_push_notification",
                                        {"title": title, "body": body, "urgency": urgency}, result)
        return result

    try:
        result = await send_push(
            title=title,
            body=body,
            url=url or "/chat",
            tag="edward-proactive",
            source="tool",
            conversation_id=conversation_id,
        )

        if result.get("error"):
            return f"Push notification failed: {result['error']}"

        sent = result.get("sent", 0)
        failed = result.get("failed", 0)
        total = result.get("total", 0)

        if total == 0:
            return "No active push subscriptions. User has not enabled notifications."

        if sent > 0:
            # Mark this conversation as having notified the user (for filtering)
            if conversation_id:
                await mark_user_notified(conversation_id)
            return _linked(f"Push notification sent to {sent} device(s).")
        else:
            return f"Push notification failed to deliver to {failed} device(s)."

    except Exception as e:
        return f"Push notification error: {str(e)}"


# ============================================================================
# DOCUMENT STORE TOOLS
# ============================================================================

@tool
async def save_document(title: str, content: str, tags: Optional[str] = None) -> str:
    """
    Save a new document to the persistent document store.

    Use this when the user wants to store a full document for long-term reference,
    such as recipes, meeting notes, reference guides, pet records, instructions,
    or any text that's too large or structured for a simple memory.

    Args:
        title: A descriptive title for the document
        content: The full document content (markdown supported)
        tags: Optional comma-separated tags for categorization (e.g. "recipe,cooking,italian")

    Returns:
        Confirmation with the document ID
    """
    from services.document_service import save_document as _save, Document

    conversation_id = get_current_conversation_id()

    doc = Document(
        id=None,
        title=title,
        content=content,
        tags=tags,
        source_conversation_id=conversation_id,
    )

    saved = await _save(doc)
    tag_info = f" (tags: {tags})" if tags else ""
    return f"Document saved: \"{saved.title}\"{tag_info} (ID: {saved.id})"


@tool
async def read_document(document_id: str) -> str:
    """
    Read the full content of a document from the store.

    Use this when you see a relevant document title in your context and need
    to read the full content. Also use when the user asks to see a stored document.

    Args:
        document_id: The document ID

    Returns:
        Full document content with title and tags
    """
    from services.document_service import get_document_by_id

    doc = await get_document_by_id(document_id)
    if not doc:
        return f"Document {document_id} not found."

    parts = [f"# {doc.title}"]
    if doc.tags:
        parts.append(f"Tags: {doc.tags}")
    parts.append("")
    parts.append(doc.content)
    return "\n".join(parts)


@tool
async def edit_document(
    document_id: str,
    title: Optional[str] = None,
    content: Optional[str] = None,
    tags: Optional[str] = None,
) -> str:
    """
    Edit an existing document. Only provide fields you want to change.

    Use this when the user wants to update a stored document's content, title, or tags.

    Args:
        document_id: The document ID to edit
        title: New title (optional)
        content: New content (optional)
        tags: New tags, comma-separated (optional)

    Returns:
        Confirmation message
    """
    from services.document_service import update_document

    updated = await update_document(
        document_id=document_id,
        title=title,
        content=content,
        tags=tags,
    )

    if not updated:
        return f"Document {document_id} not found."

    return f"Document updated: \"{updated.title}\" (ID: {updated.id})"


@tool
async def search_documents(query: str, tags: Optional[str] = None) -> str:
    """
    Search for documents by semantic similarity and keywords.

    Use this when looking for stored documents on a topic, or when the user
    asks about documents they've saved.

    Args:
        query: Search query describing what to find
        tags: Optional comma-separated tags to filter by

    Returns:
        List of matching documents with titles and IDs
    """
    from services.document_service import search_documents as _search

    docs, total = await _search(query=query, tags=tags, limit=10)

    if not docs:
        return f"No documents found matching '{query}'."

    lines = [f"Found {total} document(s) matching '{query}':\n"]
    for d in docs:
        tag_info = f" [{d.tags}]" if d.tags else ""
        score_info = f" (score: {d.score:.2f})" if d.score > 0 else ""
        preview = d.content[:100].replace("\n", " ") + ("..." if len(d.content) > 100 else "")
        lines.append(f"- **{d.title}**{tag_info}{score_info} (ID: {d.id})")
        lines.append(f"  {preview}")

    return "\n".join(lines)


@tool
async def list_documents(tags: Optional[str] = None) -> str:
    """
    List all documents in the store.

    Use this when the user wants to see what documents are saved,
    or to browse by tag.

    Args:
        tags: Optional comma-separated tags to filter by

    Returns:
        List of all documents with titles, tags, and IDs
    """
    from services.document_service import list_documents as _list

    docs, total = await _list(limit=20, tags=tags)

    if not docs:
        filter_info = f" with tags '{tags}'" if tags else ""
        return f"No documents found{filter_info}."

    lines = [f"Found {total} document(s):\n"]
    for d in docs:
        tag_info = f" [{d.tags}]" if d.tags else ""
        date_info = d.updated_at.strftime("%b %d, %Y") if d.updated_at else "N/A"
        lines.append(f"- **{d.title}**{tag_info} — updated {date_info} (ID: {d.id})")

    return "\n".join(lines)


# ============================================================================
# iOS WIDGET TOOLS
# ============================================================================

@tool
async def update_widget(
    sections: List[Dict],
    title: Optional[str] = None,
    subtitle: Optional[str] = None,
    background_color: Optional[str] = None,
    text_color: Optional[str] = None,
    secondary_text_color: Optional[str] = None,
    accent_color: Optional[str] = None,
) -> str:
    """
    Update the user's iOS home screen widget content.

    This saves structured data to the database. The Edward widget on their
    iPhone fetches this data and displays it. You are NOT generating code or
    modifying the renderer — you can only use the section types listed below.
    It replaces any picture set before.

    Widget sizes in points (width × height) on a typical iPhone:
      - small: ~170 × 170, medium: ~338 × 170, large: ~338 × 354
    The large widget is compact — roughly full screen width by half screen height.

    Available section types (these are ALL you can use — no custom UI):
    - header: {type, title, icon?} — icon: named ("calendar","star","bell","clock","check","pin","heart","fire","brain","rocket","memo","chart","flag","bolt","target") or any emoji
    - text: {type, content} — plain text, max 3 lines displayed
    - list: {type, items: [{label, detail?, icon?}]} — max 3 items shown
    - stat: {type, label, value, icon?}
    - stats_row: {type, stats: [{label, value}]} — horizontal stat columns
    - progress: {type, label, value} — value 0.0-1.0, shows percentage + bar
    - countdown: {type, label, target_date} — "YYYY-MM-DD", auto-calculates days remaining
    - divider: {type} — horizontal line
    - spacer: {type} — small vertical gap

    Args:
        sections: List of section dicts to display (only the types above are supported)
        title: Widget title (default: "Edward")
        subtitle: Subtitle text below title (hidden on small widgets)
        background_color: Hex color for background (e.g. "#1a1a2e"). No transparency.
        text_color: Hex color for primary text (e.g. "#ffffff")
        secondary_text_color: Hex color for secondary text (e.g. "#a0a0a0")
        accent_color: Hex color for accents and highlights (e.g. "#00d4aa")

    Returns:
        Confirmation message
    """
    from services.widget_service import update_widget_state

    theme = None
    if any([background_color, text_color, secondary_text_color, accent_color]):
        theme = {}
        if background_color:
            theme["backgroundColor"] = background_color
        if text_color:
            theme["textColor"] = text_color
        if secondary_text_color:
            theme["secondaryTextColor"] = secondary_text_color
        if accent_color:
            theme["accentColor"] = accent_color

    try:
        state = await update_widget_state(
            sections=sections,
            title=title,
            subtitle=subtitle,
            theme=theme,
        )
        section_count = len(state.get("sections", []))
        return f"Widget updated with {section_count} section(s). Title: \"{state['title']}\""
    except Exception as e:
        return f"Failed to update widget: {str(e)}"


# ============================================================================
# Edward's screens — the household hub and the host Mac's monitor
# ============================================================================


def _which_screen(screen: Optional[str]) -> str:
    s = (screen or "house").strip().lower()
    return "mac" if s in MAC_SCREEN_NAMES else "house"


def _screen_actor() -> str:
    """Whose change this is on the host Mac's screen: "owner" in the owner's
    own turn (their ask holds the screen), else "edward" (refused while it
    holds)."""
    from services import screen_service
    return "owner" if screen_service.is_owners_turn() else "edward"


def _held_reply(exc: Any) -> str:
    from services import screen_service
    return (f"Not changed: {owner_name()} asked for what is on your screen, and it holds until "
            f"{screen_service.clock(exc.until)}. say_on_screen still works.")


@tool
@owner_doc
async def show_on_screen(
    kind: str,
    body: Optional[str] = None,
    source: Optional[str] = None,
    title: Optional[str] = None,
    seconds: int = 0,
    screen: str = "house",
) -> str:
    """
    Put something you made on one of your two screens, over what is there.
    Use it whenever showing beats telling. For a website, a stream or a
    video you want playing on this Mac, do not use this — open it in
    {OWNER}'s Chrome with browser_open(url, fullscreen=True) instead.

    screen:
      - "house": the household hub's touchscreen. Shared — anyone in the
        house sees it. A tap dismisses whatever is showing.
      - "mac": YOUR screen — the monitor on this Mac at {OWNER}'s desk. The
        /screen tab in their Chrome shows your stage (compose_screen); what you
        put up here is drawn over it.

    kind:
      - "alert": big, attention-grabbing text (body). For anything urgent or time-bound.
      - "text": a calm note or thought (body).
      - "image": a picture. source = https:// URL or a local /api/hub/photos/<name> path.
      - "video": a YouTube URL (embedded) or a direct https .mp4 URL (source). On
        "mac", prefer browser_open(url, fullscreen=True) — the real player, full screen.
      - "html": a self-contained HTML/CSS/JS scene (body, max 60k chars, sandboxed, no network).

    seconds: how long it stays up (0 = until you clear it or someone dismisses it; max 12h).

    Returns: confirmation with what is showing.
    """
    from services import hub_canvas_service, screen_service

    if kind == "web":
        return (f"Websites are not drawn on the screen any more. Open the page in {owner_name()}'s Chrome instead: "
                "chrome(action=\"open\", url=…, fullscreen=true) puts it on this Mac's monitor full screen; "
                "chrome(action=\"done\") brings your /screen tab back when you are finished.")
    target = _which_screen(screen)
    if target == "house":
        if kind not in hub_canvas_service.KINDS:
            return f"Could not show that: unknown kind {kind!r}. kind must be one of {', '.join(hub_canvas_service.KINDS)}."
        try:
            shown = await hub_canvas_service.show(kind=kind, title=title, source=source, body=body, seconds=seconds)
        except ValueError as exc:
            return f"Could not show that: {exc}. kind must be one of {', '.join(hub_canvas_service.KINDS)}."
        until = shown.get("expires_at") or "cleared"
        return f"Showing {shown['kind']} on the household screen" + (f" ('{shown['title']}')" if shown.get("title") else "") + f" until {until}."

    if kind not in screen_service.SHOW_KINDS:
        return f"Could not show that: unknown kind {kind!r}. kind must be one of {', '.join(screen_service.SHOW_KINDS)}."
    try:
        shown = await screen_service.show(kind=kind, title=title, source=source, body=body, seconds=seconds,
                                          by=_screen_actor())
    except screen_service.ScreenHeld as exc:
        return _held_reply(exc)
    except ValueError as exc:
        return f"Could not show that: {exc}."
    from services import screen_window_service
    screen_window_service.ensure_in_background()  # find or open the /screen tab in the owner's Chrome
    until = shown.get("expires_at") or "you clear it"
    return f"Showing {screen_service.describe_show(shown)} on your screen on this Mac until {until}."


@tool
async def clear_screen(screen: str = "house") -> str:
    """Take down whatever you put on a screen with show_on_screen. screen =
    "house" (the household hub's touchscreen returns to its normal pages) or
    "mac" (your screen on this Mac returns to your stage). A page you
    opened in Chrome is closed with browser_done, not this."""
    from services import hub_canvas_service, screen_service

    if _which_screen(screen) == "mac":
        try:
            had = await screen_service.clear(by=_screen_actor())
        except screen_service.ScreenHeld as exc:
            return _held_reply(exc)
        return ("Screen cleared on this Mac; it is back on your scene." if had
                else "Nothing was showing on your screen on this Mac.")
    had = await hub_canvas_service.clear(by="edward")
    return "Screen cleared." if had else "Nothing was showing."


@tool
@owner_doc
async def compose_screen(pieces: List[Dict], me: Optional[Dict] = None, why: str = "", hold_minutes: int = 0) -> str:
    """
    Set the scene on your screen on this Mac. It is your stage, not a grid: a
    24×12 space where you place up to 8 pieces freely, and you are on it
    too. Arrange it however suits the moment (a calm evening, a busy
    morning, a joke, a picture you like) and change it when the day changes
    shape. reset_screen_layout brings back the stock scene.

    Each piece: "kind", optional "id" (a short name to stand on or look
    at), "place", "size", "enter" ("fade", "rise", "type") and "title".
      Yours: "words" (text, ≤200 — big display type), "note" (body, title),
      "list" (items: strings or {label, detail}), "stat" (value, title,
      detail), "countdown" (target: ISO datetime), "timer" (seconds, or
      until: ISO datetime), "image" (source: https URL or
      /api/hub/photos/<name>), "video" (source: YouTube or an https .mp4),
      "html" (body: a self-contained scene, sandboxed).
      Live (they update themselves): "clock", "calendar", "pets" (today's
      feeding and meds), "alerts", "heartbeat" (recent messages), "recents"
      (what you did lately), "working_on" (your calls, coding sessions and
      tasks), "vitals", "memory_ticker".
    place: "top-left", "top", "top-right", "left", "center", "right",
    "bottom-left", "bottom", "bottom-right", or {"x", "y"} / {"x", "y",
    "w", "h"} in cells. size: "xs", "s", "m", "l", "xl". A piece that is
    in the way moves to the nearest free spot or shrinks; what cannot fit
    is left off and reported back.

    me — where you stand: {"at": "floor"} (default; "x" 0–23 to move
    along it), {"on": "<piece id>"} (standing on top of a piece), {"at":
    "corner"} or {"at": "edge"} (peeking in; "side": "left"/"right"), and
    "look": a piece id or "owner".

    why: one line on why this scene — shown small on the screen as your
    receipt. Your thinking shows on the screen by itself while you work;
    no need to narrate it. Use say_on_screen to say something there.

    The screen is yours, and change is welcome: when your scene has been
    up a while and you have something new, change it. Composing never
    moves a window, so it is fine while {OWNER} is at the desk (they often
    watch). What {OWNER} asks for holds the screen: it stays until it
    lapses, and your own changes are refused until then. hold_minutes only
    matters in {OWNER}'s own turn (how long their ask holds; default 120, at
    most 720).
    """
    from services import screen_service

    by = _screen_actor()
    try:
        result = await screen_service.compose(pieces, me=me, why=why, hold_minutes=hold_minutes, by=by)
    except screen_service.ScreenHeld as exc:
        return _held_reply(exc)
    except ValueError as exc:
        return f"Not changed: {exc}"
    out = f"Your screen now: {screen_service.describe_placed(result['pieces'], result['me'])}."
    if result.get("held_until"):
        out += f" It holds until {screen_service.clock(result['held_until'])} because {owner_name()} asked."
    if result.get("warnings"):
        out += " Notes: " + "; ".join(result["warnings"]) + "."
    return out


@tool
@owner_doc
async def say_on_screen(line: str, aloud: bool = False) -> str:
    """Say one short line on your screen on this Mac: it appears beside you in
    large type, the newest line under your last. aloud=True also speaks it
    in your voice (never in quiet hours, when it is only
    shown, and never in free time). Keep it to a sentence or two (240
    characters at most). A hold on the screen from {OWNER} never stops a line."""
    from services import screen_service

    try:
        said = await screen_service.say(line, aloud=aloud, by=_screen_actor())
    except ValueError as exc:
        return f"Not said: {exc}."
    at = screen_service.clock(_dt.fromisoformat(said["line"]["at"]))
    if said.get("quiet_why") == "surplus":
        return f"Said on your screen at {at} (quietly — what you do in free time is shown, never spoken)."
    if said.get("quiet"):
        return f"Said on your screen at {at} (quietly — it's quiet hours)."
    return f"Said {'aloud ' if said['line'].get('aloud') else ''}on your screen at {at}."


@tool
@owner_doc
async def reset_screen_layout() -> str:
    """Put your screen on this Mac back to the stock scene (the clock, today's
    calendar, the pets, and you on the floor). In {OWNER}'s own turn it also
    ends their hold on the screen."""
    from services import screen_service

    try:
        had = await screen_service.reset_scene(by=_screen_actor())
    except screen_service.ScreenHeld as exc:
        return _held_reply(exc)
    return "Screen reset to the stock scene." if had else "The screen was already on the stock scene."


def _hands_off_reply() -> str:
    """The hands are switched off (``EDWARD_CHROME_HANDS`` is not on): the
    same words the ``chrome`` tool answers with."""
    from services.browser_ext_service import HANDS_OFF
    from services.toolset.result import ToolFailure, failure_text

    return failure_text(ToolFailure(HANDS_OFF))


@tool
@_owner_screen_doc
async def bring_up_screen() -> str:
    """Bring your screen up on this Mac: if Chrome already has a tab on
    {SCREEN_URL} it is brought forward and sized to the display,
    otherwise a new tab is opened there (Chrome is launched if it is not
    running). Never a separate window or a fullscreen Space — {OWNER} works
    on that desktop with a mouse. browser_done also returns to this tab
    after you have used Chrome."""
    from services import browser_hands, screen_window_service

    if not browser_hands.enabled():
        return _hands_off_reply()
    res = await screen_window_service.ensure_screen_tab()
    if res.get("off"):
        return _hands_off_reply()
    if res.get("ok"):
        return "Your screen is up in Chrome" + (" (opened a new tab)." if res.get("opened") else " (found the tab).")
    return f"Could not bring the screen up: {res.get('error')}"


# ============================================================================
# NOTES
# ============================================================================

@tool
@owner_doc
async def leave_note(title: str, body: str, needs_you: bool = False, url: Optional[str] = None) -> str:
    """
    Leave a note for {OWNER} on Today — the quiet way to surface something.

    A note is not a push: it waits on the Today page (as a need when
    ``needs_you`` is true, in the digest otherwise) and in your next wake's
    pack, then expires. Use it for "worth knowing, not worth a buzz".

    Args:
        title: A few words.
        body: One or two sentences, specific.
        needs_you: True when {OWNER} has to do something about it.
        url: Where a tap should go (a chat, a settings room). Optional.
    """
    from services import thought_journal
    from services.notes_service import leave_note as _leave

    if not (title or "").strip() or not (body or "").strip():
        return "Tool error: a note needs a title and a body."
    if _reach_routes_this_turn():
        # A wake's or the speaker's note: the reach rules apply.
        from services import reach_service

        return await reach_service.tell_owner(body.strip(), title=title.strip(), urgent=False, link=url)
    # A note from a wake opens the journal entry that wake is writing, unless
    # Edward pointed it somewhere else (thought journal).
    entry_id = thought_journal.current_entry_id()
    url = thought_journal.entry_url(url, get_current_conversation_id(), entry_id)
    note_id = await _leave(kind="mind", title=title.strip()[:200], body=body.strip(), url=url,
                           needs_you=bool(needs_you))
    if not note_id:
        return "Tool error: the note could not be written."
    if entry_id and url == f"/chat?c={entry_id}":
        thought_journal.note_linked("leave_note", {"title": title, "body": body, "needs_you": needs_you}, "ok")
    return "ok"


# ============================================================================
# OWNER'S GOALS, PROVENANCE, VERIFIED FORGET, IDEAS
# ============================================================================
# Goals and Ideas, and two places assistants fail outright: misexplaining
# where they read a user's texts, and a "forget" that is only best effort.
# Each tool is a thin shell over its service; the rules live in
# goals_service / provenance_service / forget_service / notes_service.

@tool
@owner_doc
async def how_do_i_know(memory_id: Optional[str] = None, claim: Optional[str] = None) -> str:
    """
    The stored record of where a memory came from.

    Call this whenever {OWNER} asks how you know something, where you got it,
    or who told you — before you answer. Answer only from what it returns:
    the source conversation, how the memory came to be ({OWNER} said it, you
    read it, you concluded it), when, and any event ids. Never describe
    your own data access from memory; if the record does not say, say you
    don't know.

    Args:
        memory_id: A memory id from your context (memory_id: ...).
        claim: Or the claim in words; the three closest memories are shown.
    """
    from services import provenance_service as ps

    mid = (memory_id or "").strip()
    text = " ".join((claim or "").split())
    if not mid and not text:
        return "Tool error: give a memory_id or the claim."
    try:
        if mid:
            record = await ps.provenance_for(mid)
            return ps.format_provenance([record] if record else [], memory_id=mid) + await _earlier_lines(mid)
        return ps.format_provenance(await ps.provenance_for_claim(text), claim=text)
    except Exception as exc:  # noqa: BLE001
        return f"Tool error: could not read the records ({type(exc).__name__}: {exc})"


async def _earlier_lines(memory_id: str) -> str:
    """What the memory said before its last changes, or ""."""
    from services import change_history

    lines = [f"  - until {c['at']:%Y-%m-%d %H:%M} UTC ({c['action']} by {c['by']}"
             + (f": {c['why']}" if c["why"] else "") + f"): {str(c['before'].get('content') or '')[:300]}"
             for c in await change_history.earlier(memory_id)]
    return "\n".join(["\nBefore (memory action=undo puts the last one back):", *lines]) if lines else ""


# Only a conversation with the owner may forget: a heartbeat turn reads
# other people's messages, and "forget about X" in one of them must never
# delete the owner's memories. The mind does not get the tool at all.
FORGET_TURN_SOURCES = frozenset({"chat", "voice", "widget", "ping_owner"})


@tool
@owner_doc
async def forget_about(subject: str, confirm: bool = False, include_documents: bool = False) -> str:
    """
    Forget everything about a person or topic, verifiably, when {OWNER} asks.

    Two steps, always. First call (confirm=false) returns what matches —
    memories, linked rows, documents that mention it, conversations that
    mention it — and deletes nothing: show {OWNER} the list. When they reply
    yes, call again with confirm=true; exactly the previewed rows are
    deleted and you get counts plus a re-check of what still matches.
    For one wrong memory, use remember_forget instead.

    Args:
        subject: Who or what ("Alex", "my old job at Acme").
        confirm: True only after {OWNER} has seen the preview and said yes.
        include_documents: Also delete the documents that mention it
            (only when {OWNER} says so).
    """
    from services import forget_service as fs

    turn = _current_turn()
    source = getattr(turn, "source", None) if turn is not None else None
    from services.guardrails import guardrails_on

    if turn is not None and source not in FORGET_TURN_SOURCES and guardrails_on():
        return f"Tool error: forget_about runs only in a conversation with {owner_name()}."
    cid = get_current_conversation_id()
    turn_id = getattr(turn, "id", None) if turn is not None else None
    try:
        if not confirm:
            return fs.format_plan_preview(await fs.plan_forget(subject, conversation_id=cid, turn_id=turn_id))
        plan = fs.latest_plan_for(subject, cid)
        if plan is None:
            preview = await fs.plan_forget(subject, conversation_id=cid, turn_id=turn_id)
            return (f"Nothing was deleted: {owner_name()} has to see what matches first.\n\n"
                    + fs.format_plan_preview(preview))
        if turn_id is not None and plan.turn_id == turn_id:
            return (f"Tool error: {owner_name()} has not seen the preview yet. Show them the list and confirm on "
                    "their reply; nothing was deleted.")
        result = await fs.apply_forget(plan_id=plan.id, include_documents=bool(include_documents),
                                       source=source or "chat")
    except ValueError as exc:
        return f"Tool error: {exc}"
    return fs.format_result(result)
