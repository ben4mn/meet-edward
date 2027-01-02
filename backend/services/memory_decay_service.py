"""Forgetting for Edward's long-term memory, down to its rule.

A memory lapses — ``valid_until`` stamped, never deleted — when it is past
its horizon (``HORIZON_DAYS`` by ``temporal_nature``, counted from creation)
unless it is what the owner said (``heard``), a rule they pinned
(``owner_confirmed``), sensitive content in their world
(``_held_as_sensitive``: pets, health, family, money, distress — the owner's
call), used in the last ``CITED_WINDOW_DAYS`` (``last_used_at``: an answer
drew on it, or it entered a turn's final context — never as an echo of the
owner's words in their own turns), an open intention (it lives until
``close_intention`` or an explicit ``valid_until``), or durable knowledge of
the owner and their people (``is_durable_identity``: a fact or lasting
preference about them or a contact, or a context row ``identity_kind`` reads
as an address, a partner, a job…). Everything else is episodic and
short-lived.

Every row one pass retires carries the same
stamp; ``scripts/run_memory_decay.py --revert-stamp`` undoes exactly it.
"""

from __future__ import annotations

import functools
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Collection, Optional
from services.owner import household, owner_name_pattern, owner_names

# Days from creation after which an uncited record lapses.
HORIZON_DAYS: dict[str, int] = {"temporary": 30, "evolving": 60, "timeless": 180}
# A memory used within this window lives on: an answer drew on it, or
# it entered a turn's final context other than as an echo of
# his own words (``memory_service.mark_memories_used``). Nothing ranks by
# ``last_used_at``, so this keeps rows in use alive without the display
# entrenchment of counting every showing (``used_count`` stays citation).
CITED_WINDOW_DAYS = 30
# A row the night's tidy (or an audit) read again and kept was judged worth
# keeping, which says more than its age (``memory_tidy``). The
# tidy comes back to every row in about a month; should it stop, age counts
# again after this.
REVIEWED_WINDOW_DAYS = 60

OWNER_CONFIRMED_KIND = "owner_confirmed"
# Turn sources where the speaker is the owner (``owner_ping``: their own
# ``@Edward`` text from iMessage; ``ping_owner``: their self-chat ping turn;
# memory_service.OWNER_SPEAKS_SOURCES, pinned equal by a test).
OWNERS_TURN_SOURCES = frozenset({"chat", "voice", "widget", "alexa", "ping_owner", "owner_ping"})
# Turns that are never the owner's own word, even in a conversation of
# theirs: the household hub's live voice runs in a ``user`` conversation (it
# shows in the owner's sidebar), but whoever is at the panel is not
# necessarily the owner.
NOT_OWNERS_TURN_SOURCES = frozenset({"hub_voice"})

# Sensitive content is never auto-retired : pets and their meds, health, family, money — and
# someone in distress ("#sad", "I'm struggling", "I need a friend"), which
# is held for the owner too. A wrong forget costs most here, and
# retiring one is the owner's line-item call. Word ends on the short words
# so "moment", "pillow" and "veteran" are not family, pills and vets.
# Matching errs toward keeping — but a match that never ends is a row
# never retired, so what matches chatter is
# left out: "motherboard", "diagnostics", and the bare affect words
# ("<a friend> was worried they could become a scapegoat", "in BIOS and
# needed help", "a pain in the neck"). Pain is kept where it is a body's
# ("her ear hurts", "in a lot of pain", a migraine).
#
# The words are generic; the names are the household's own: pets, family
# and anyone else whose mentions should be held, from
# ``EDWARD_SENSITIVE_NAMES`` (comma-separated, e.g. ``Biscuit,Maple,Grandma
# June``) plus the people in ``EDWARD_HOUSEHOLD`` other than the owner
# (``_sensitive_names_re``). The owner's own name is never one: nearly every
# row names them.
_SENSITIVE_RE = re.compile(
    r"\b(?:vets?\b|veterinar\w*|medications?\b|"
    r"meds\b|medicine\w*|dos(?:e|es|ed|ing)\b|pills?\b|pilled|pilling|insulin|surger\w*|renal|"
    r"carprofen|steroids?\b|allerg\w*|diagnos(?:is|es|ed)\b|hospital\w*|doctors?\b|"
    r"(?:ear|eye|nose|nasal) drops\b|physician\w*|clinic\w*|pregnan\w*|grandm\w*|grandpa\w*|grandfather\w*|grandparent\w*|"
    r"mothers?\b|fathers?\b|sisters?\b|brothers?\b|moms?\b|dads?\b|parents?\b|funeral\w*|therap\w*|"
    r"prescri\w*|illness\w*|sick\w*|injur\w*|insomnia|depress\w*|anxiety|panic|sober\w*|"
    r"sobriety|rehab\w*|vulnerable|bloodwork|mri\b|zelle|loans?\b|debts?\b|rent\b|salary|"
    r"bonus\w*|layoff\w*|sad\b|struggl\w*|crying|cried|lonely|needs? a friend|needed a friend|"
    r"not doing well|headaches?\b|migraines?\b|in (?:so much |a lot of )?pain\b|"
    r"(?:ears?|head|back|stomach|tummy|tooth|teeth|chest|knees?|hips?|neck|throat|legs?|feet|foot|arms?|"
    r"shoulders?|wrists?|ankles?)\s+(?:hurts?|hurting|aches?|aching|pain)\b)",
    re.IGNORECASE,
)


def sensitive_names() -> tuple:
    """The names whose mention holds a row: ``EDWARD_SENSITIVE_NAMES`` plus
    the household (``EDWARD_HOUSEHOLD``) other than the owner. Read per call."""
    raw = os.getenv("EDWARD_SENSITIVE_NAMES") or ""
    names = [n.strip() for n in raw.split(",") if n.strip()]
    if (os.getenv("EDWARD_HOUSEHOLD") or "").strip():
        own = owner_names()
        names += [p for p in household() if p.strip().lower() not in own]
    seen, out = set(), []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return tuple(out)


@functools.lru_cache(maxsize=8)
def _compile_names(names: tuple) -> Optional[re.Pattern]:
    if not names:
        return None
    alternation = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(r"(?<!\w)(?:" + alternation + r")(?!\w)", re.IGNORECASE)


def _sensitive_names_re() -> Optional[re.Pattern]:
    return _compile_names(sensitive_names())


def is_sensitive(content: Optional[str]) -> bool:
    """Pets, health, family or money in the text, or a name the household
    holds (``sensitive_names``). Pure but for the environment."""
    content = content or ""
    if _SENSITIVE_RE.search(content):
        return True
    names_re = _sensitive_names_re()
    return bool(names_re and names_re.search(content))


# Whose record the hold keeps: what the owner said (``heard``,
# the default) or what Edward read about their world (``read``). Edward's own ``thought`` and ``did``
# rows, and every intention, are his notes to himself and decay like
# any other: held for every row, an intention that mentions a dose would never
# age out once its event had fired. An intention has its own hygiene: it is open until closed or given an end
# (``is_protected``); ``protected_ids`` (a pending event) is kept for callers.
_OWNERS_WORLD_ORIGINS = frozenset({"heard", "read"})


def _held_as_sensitive(memory: Any) -> bool:
    if getattr(memory, "memory_type", None) == "intention":
        return False
    if (getattr(memory, "origin", None) or "heard") not in _OWNERS_WORLD_ORIGINS:
        return False
    return is_sensitive(getattr(memory, "content", None))


# Durable knowledge of the owner and their people is not an episode. The
# one-rule horizon alone would lapse a home address, a partner, a job,
# because nearly everything Edward knows about the owner he *read* (a
# message, a page) rather than heard, and read was taken for episodic.
# What a row says about who someone is — a fact or a lasting preference
# about the owner or a contact, or a context row that is really an identity fact
# (``identity_kind``) — survives the horizon. It can still be corrected
# (``correction_service``), updated or forgotten on purpose. Edward's own
# thoughts and actions about the owner stay his notes and age as before (a
# nightly "belief" a day would otherwise pile up for good), and a one-off
# fact or preference (``temporary``) still lapses unless it is identity.
DURABLE_TYPES = frozenset({"fact", "preference"})
DURABLE_ABOUT = frozenset({"owner", "contact"})

_REL = (r"girlfriend|boyfriend|partner|wife|husband|fianc[eé]e?|spouse|best friend|friend|colleague|"
        r"co-?worker|boss|manager|mother|father|mom|dad|sister|brother|son|daughter|cousin|aunt|uncle|"
        r"niece|nephew|grandmother|grandfather|roommate|neighbou?r|in-law|ex")
# Each kind is a sentence shape that names a lasting fact, not a word that
# may sit in an episode: "lives at", not "home"; "can be reached at", not a
# bare phone number (an episode carries one in brackets after a name).
_OWNER = rf"(?:the owner|{owner_name_pattern()})"
_IDENTITY_RES: tuple[tuple[str, "re.Pattern[str]"], ...] = (
    ("address", re.compile(
        r"\b(?:home |current |mailing |street |previous )?address(?:es)? (?:is|was|are)\b|"
        fr"\blives? (?:at|in|with)\b|\bshares? (?:his|her|their|{_OWNER}['’]s) (?:address|home|house)\b|"
        r"\b\d{2,6} [A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+)? (?:Ln|Lane|St|Street|Dr|Drive|Ave|Avenue|Rd|Road|Blvd|"
        r"Boulevard|Way|Ct|Court|Cir|Circle|Pl|Place|Trl|Trail|Pkwy|Parkway)\b", re.I)),
    ("relation", re.compile(
        rf"\bis (?:{_OWNER}['’]s|his|her|their) (?:\w+ ){{0,2}}(?:{_REL})s?\b|"
        rf"\b{_OWNER}['’]s (?:\w+ )?(?:girlfriend|boyfriend|partner|wife|husband|fianc[eé]e?|spouse)\b|"
        r"\b(?:his|her) (?:girlfriend|boyfriend|partner|wife|husband|fianc[eé]e?|spouse)(?:,| is\b| named\b)|"
        fr"\b(?:is|are) (?:married|engaged|dating)\b|\bclose (?:personal )?(?:contact|friend)s? of {_OWNER}\b",
        re.I)),
    ("work", re.compile(
        r"(?<!\bit )\bworks? (?:at|for|as an?)\b|"
        r"\b(?:job|role|title|position) (?:is|at)\b|\bemployed (?:at|by)\b", re.I)),
    ("birthday", re.compile(r"\bbirthday (?:is|on|falls)\b|\bborn (?:on|in)\b|\bbirthday\b.{0,20}\b(?:January|"
                            r"February|March|April|May|June|July|August|September|October|November|December)\b",
                            re.I)),
    ("pet", re.compile(r"\b(?:cat|dog|kitten|puppy|pet)s? (?:named|called)\b|"
                       fr"\bis (?:a|an|{_OWNER}['’]s|their|his|her) (?:\w+ )?(?:cat|dog|kitten|puppy|pet)\b|"
                       r"\bpets? (?:are|is|include)\b", re.I)),
    ("contact", re.compile(
        r"\bcan be reached\b|\b(?:phone|cell|mobile|iMessage) number (?:is|for)\b|"
        r"\bemail(?: address)? (?:is|for)\b|\buses the email\b|\bbelongs to\b|"
        r"\bassociated with (?:the )?(?:phone )?number\b", re.I)),
)
# An episode ("On September 27, Alex texted…", "was planning to…
# tonight") mentions a partner or a job in passing; a street address is
# the one kind an episode cannot fake.
_EPISODE_RE = re.compile(
    r"^(?:On |As of |During |After |Before |Earlier |Today |Tonight |Yesterday |This (?:morning|evening|week) )|"
    r"\b(?:today|tonight|yesterday|this morning|this evening|was planning|were planning|is waiting on|"
    r"plans? to|reported|texted|asked|said (?:she|he|they) (?:would|will|may|needs?))\b", re.I)


def identity_kind(content: Optional[str]) -> Optional[str]:
    """The kind of lasting identity fact the text states — ``address``,
    ``relation``, ``work``, ``birthday``, ``pet``, ``contact`` — or None.
    Pure, regex only; errs toward None on an episode."""
    text = " ".join((content or "").split())
    if not text:
        return None
    episode = bool(_EPISODE_RE.search(text))
    for kind, rx in _IDENTITY_RES:
        m = rx.search(text)
        if m is None:
            continue
        if episode and not (kind == "address" and re.search(r"\d", m.group(0))):
            continue
        return kind
    return None


def is_durable_identity(memory: Any) -> bool:
    """Lasting knowledge of the owner or one of his people, in his world (heard or
    read). Pure."""
    if (getattr(memory, "origin", None) or "heard") not in _OWNERS_WORLD_ORIGINS:
        return False
    if (getattr(memory, "about", None) or "owner") not in DURABLE_ABOUT:
        return False
    memory_type = getattr(memory, "memory_type", None)
    if memory_type not in DURABLE_TYPES and memory_type != "context":
        return False
    if memory_type in DURABLE_TYPES and (getattr(memory, "temporal_nature", None) or "timeless") != "temporary":
        return True
    return identity_kind(getattr(memory, "content", None)) is not None


def _source_ref(memory: Any) -> dict:
    import json

    raw = getattr(memory, "source_ref", None)
    if not raw:
        return {}
    try:
        ref = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return {}
    return ref if isinstance(ref, dict) else {}


def owners_own_word(memory: Any, conversation_source: Optional[str] = None) -> bool:
    """Confirmed by the owner, or something the owner said in their own
    chat (a ``user`` conversation, or a chat/voice turn by its provenance).
    Pure.

    ``conversation_source`` is the source of the row's conversation; the
    decay pass's rows carry it from their join as an attribute. The one
    rule for "the owner's own word". A row whose ref names a turn that is never his
    (``NOT_OWNERS_TURN_SOURCES``: the household hub's voice) is not, whatever
    its conversation."""
    ref = _source_ref(memory)
    if ref.get("kind") == OWNER_CONFIRMED_KIND:
        return True
    if (getattr(memory, "origin", None) or "heard") != "heard":
        return False
    if ref.get("turn_source") in NOT_OWNERS_TURN_SOURCES:
        return False
    source = conversation_source or getattr(memory, "conversation_source", None)
    return source == "user" or ref.get("turn_source") in OWNERS_TURN_SOURCES


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_protected(memory: Any, protected_ids: Optional[Collection[str]] = None,
                 now: Optional[datetime] = None) -> bool:
    """Never lapses at any age: the owner's word, his pin, sensitive content in
    his world, durable knowledge of the owner or his people
    (``is_durable_identity``), or an intention — it lives until
    he closes it or gives it an end (the pass reads only rows
    with no ``valid_until``, so a named end still ends it). Pure."""
    if (getattr(memory, "origin", None) or "heard") == "heard":
        return True
    if _source_ref(memory).get("kind") == OWNER_CONFIRMED_KIND:
        return True
    if _held_as_sensitive(memory) or is_durable_identity(memory):
        return True
    return getattr(memory, "memory_type", None) == "intention"


def retire_reason(memory: Any, now: Optional[datetime] = None,
                  protected_ids: Optional[Collection[str]] = None) -> Optional[str]:
    """``"horizon"`` when the pass would lapse this row, else None. Pure."""
    now = _aware(now) or datetime.now(timezone.utc)
    if getattr(memory, "valid_until", None) is not None or is_protected(memory, protected_ids, now):
        return None
    created = _aware(getattr(memory, "created_at", None))
    if created is None:
        return None
    cited = _aware(getattr(memory, "last_used_at", None))
    if cited is not None and now - cited < timedelta(days=CITED_WINDOW_DAYS):
        return None
    reviewed = _aware(getattr(memory, "reviewed_at", None))
    if (reviewed is not None and now - reviewed < timedelta(days=REVIEWED_WINDOW_DAYS)
            and getattr(memory, "temporal_nature", None) != "temporary"):
        return None
    horizon = HORIZON_DAYS.get(getattr(memory, "temporal_nature", None) or "timeless", HORIZON_DAYS["timeless"])
    return "horizon" if now - created >= timedelta(days=horizon) else None


def should_retire(memory: Any, now: Optional[datetime] = None,
                  protected_ids: Optional[Collection[str]] = None) -> bool:
    return retire_reason(memory, now=now, protected_ids=protected_ids) is not None


async def pending_intention_ids() -> set[str]:
    """Intention memories a pending or in-flight scheduled event links to."""
    from sqlalchemy import select

    from services.database import ScheduledEventModel, async_session
    from services.scheduled_events_service import linked_memory_id

    async with async_session() as session:
        rows = (await session.execute(
            select(ScheduledEventModel.event_metadata).where(
                ScheduledEventModel.status.in_(("pending", "processing")),
                ScheduledEventModel.event_metadata.isnot(None),
            )
        )).scalars().all()
    out: set[str] = set()
    for meta in rows:
        mid = linked_memory_id(meta)
        if mid:
            out.add(mid)
    return out


async def decay_stale_memories(dry_run: bool = True, limit: Optional[int] = None,
                               now: Optional[datetime] = None) -> dict:
    """Run the pass over live memories. Dry run by default — a wrong forget
    is invisible, so the caller opts in. Returns counts, ``by_rule``,
    ``retired_ids`` and ``stamp`` (the one ``valid_until`` this pass wrote,
    None when nothing was)."""
    from sqlalchemy import text

    from services.database import async_session

    now = _aware(now) or datetime.now(timezone.utc)
    async with async_session() as session:
        rows = (await session.execute(text(
            "SELECT id, content, memory_type, temporal_nature, source_type, origin, about, source_ref, "
            "created_at, last_used_at, valid_until, reviewed_at FROM memories WHERE valid_until IS NULL "
            "ORDER BY created_at"))).fetchall()
    try:
        protected_ids = await pending_intention_ids()
    except Exception as exc:  # noqa: BLE001
        print(f"[decay] could not read pending intentions; holding none: {exc}")
        protected_ids = set()
    doomed = [r for r in rows if retire_reason(r, now=now, protected_ids=protected_ids)]
    if limit is not None:
        doomed = doomed[:limit]
    breakdown: dict[str, int] = {}
    for row in doomed:
        key = f"{row.origin or 'heard'}/{row.temporal_nature or 'timeless'}"
        breakdown[key] = breakdown.get(key, 0) + 1

    retired_ids: list = []
    stamp = None
    if not dry_run and doomed:
        stamp = now.astimezone(timezone.utc).replace(tzinfo=None)
        async with async_session() as session:
            result = await session.execute(text(
                "UPDATE memories SET valid_until = :now WHERE id = ANY(:ids) AND valid_until IS NULL RETURNING id"),
                {"ids": [r.id for r in doomed], "now": stamp})
            retired_ids = [row[0] for row in result.fetchall()]
            await session.commit()
    return {
        "scanned": len(rows), "candidates": len(doomed), "retired": len(retired_ids),
        "retired_ids": retired_ids, "stamp": stamp.isoformat() if retired_ids else None, "dry_run": dry_run,
        "breakdown": breakdown, "by_rule": {"horizon": len(doomed)} if doomed else {},
        "sample": [r.content[:100] for r in doomed[:10]],
    }
