"""The "Edward: about the owner" profile document.

``Edward: state`` is operational — what Edward is doing and watching — and
holds no address, partner, pets, job or family; those facts would otherwise
live only as scattered memory rows, most of them ``read`` and due to lapse at
the horizon (``memory_decay_service``).

This page is the durable picture: home & household, people, work and
standing preferences. The nightly wake keeps it (``mind_service.nightly_lines``
shows it with the top durable identity rows); every turn's Active State
carries it second, after ``Edward: state`` (``graph/streaming``), and the
noticer's pack carries it too (``noticing_service``) — so chats, pings,
wakes and the noticer all see the same facts. It is never deleted
(``mind_service.PROTECTED_DOC_TITLES``, verified forget). A turn somebody
else started does not carry it (``document_service.get_state_documents``);
money, health, accounts and security stay in memory all the same, never on
the page (``is_private``).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence
from services.owner import owner_name

ABOUT_OWNER_DOC_TITLE = f"Edward: about {owner_name()}"
# ``state`` so it rides Active State (``document_service.get_state_documents``
# also finds it by title, whatever its tags).
ABOUT_OWNER_DOC_TAGS = "state,profile"
ABOUT_OWNER_DOC_MAX_CHARS = 2500
SECTIONS = ("Home & household", "People", "Work", "Standing preferences")
# The nightly pack's durable rows, and how much of each.
MAX_ROWS_IN_PACK = 30
ROW_CHARS_IN_PACK = 180
DEDUP_JACCARD = 0.7
# Rows read for the draft and the pack: the owner's world, about them or their people.
_CANDIDATE_TYPES = ("fact", "preference", "context", "instruction")

# What never goes on a page every prompt carries (friends' pings
# included): money, health, accounts, credentials and security.
_PRIVATE_RE = re.compile(
    r"\b(?:bank\w*|accounts?\b|cards?\b|credit\b|loans?\b|debts?\b|salary|bonus\w*|paycheck|payments?\b|bills?\b|"
    r"zelle|venmo|ssn|social security|password\w*|passcode\w*|pin\b|login|verification|security code|"
    r"diagnos\w*|therap\w*|psychiatr\w*|medication\w*|meds\b|prescri\w*|surger\w*|hospital\w*|doctor\w*|"
    r"anxiety|depress\w*|insurance)",
    re.I)
_KIND_RANK = {"address": 6, "relation": 5, "work": 4, "birthday": 3, "contact": 2, "pet": 1}


def is_private(content: Optional[str]) -> bool:
    """Money, health, accounts or security in the text. Pure."""
    return bool(_PRIVATE_RE.search(content or ""))


def _priority(memory: Any) -> tuple:
    """Best first: an identity fact (an address, a partner, a job), then
    the owner's pin, then his word, then what is about him, then cited, then
    newest."""
    from services.memory_decay_service import OWNER_CONFIRMED_KIND, _source_ref, identity_kind

    pinned = _source_ref(memory).get("kind") == OWNER_CONFIRMED_KIND
    heard = (getattr(memory, "origin", None) or "heard") == "heard"
    owner = (getattr(memory, "about", None) or "owner") == "owner"
    fact = getattr(memory, "memory_type", None) in ("fact", "context")
    created = getattr(memory, "created_at", None) or datetime.min
    rank = _KIND_RANK.get(identity_kind(getattr(memory, "content", None)) or "", 0) if fact else 0
    return (owner and rank, rank, pinned, heard, owner, int(getattr(memory, "used_count", 0) or 0), created)


def _tokens(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _near_duplicate(a: set, b: set) -> bool:
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= DEDUP_JACCARD


def profile_rows(rows: Sequence[Any]) -> List[Any]:
    """The rows a profile may draw on: durable identity knowledge
    (``is_durable_identity``) or what the owner said about himself, never
    private, deduplicated with the newest kept. Best first. Pure."""
    from services.memory_decay_service import is_durable_identity

    keep = []
    for r in rows or []:
        if getattr(r, "valid_until", None) is not None:
            continue
        content = getattr(r, "content", None) or ""
        if not content.strip() or is_private(content):
            continue
        heard_owner = (getattr(r, "origin", None) == "heard"
                       and getattr(r, "memory_type", None) in ("fact", "preference", "instruction"))
        if not (is_durable_identity(r) or heard_owner):
            continue
        keep.append(r)
    newest_first = sorted(keep, key=lambda r: getattr(r, "created_at", None) or datetime.min, reverse=True)
    deduped: List[Any] = []
    seen: List[set] = []
    for r in newest_first:
        toks = _tokens(r.content)
        if any(_near_duplicate(toks, s) for s in seen):
            continue
        seen.append(toks)
        deduped.append(r)
    return sorted(deduped, key=_priority, reverse=True)


def pack_lines(rows: Sequence[Any]) -> List[str]:
    """The nightly pack's durable rows, ``MAX_ROWS_IN_PACK`` of them. Pure."""
    out = []
    for r in profile_rows(rows)[:MAX_ROWS_IN_PACK]:
        text = " ".join((r.content or "").split())
        if len(text) > ROW_CHARS_IN_PACK:
            text = text[:ROW_CHARS_IN_PACK - 1] + "…"
        out.append(f"- [{getattr(r, 'origin', '?')}/{getattr(r, 'about', '?')}] {text} (memory_id: {r.id})")
    return out


async def durable_rows() -> List[Any]:
    """Live rows of the owner's world about them or their people (read-only)."""
    from sqlalchemy import select

    from services.database import MemoryModel, async_session

    async with async_session() as session:
        result = await session.execute(
            select(MemoryModel.id, MemoryModel.content, MemoryModel.origin, MemoryModel.about,
                   MemoryModel.memory_type, MemoryModel.temporal_nature, MemoryModel.source_ref,
                   MemoryModel.valid_until, MemoryModel.used_count, MemoryModel.created_at)
            .where(MemoryModel.valid_until.is_(None), MemoryModel.origin.in_(("heard", "read")),
                   MemoryModel.about.in_(("owner", "contact")), MemoryModel.memory_type.in_(_CANDIDATE_TYPES)))
        return list(result.all())


async def load_about_owner() -> Optional[str]:
    """The profile's body, or None when there is none."""
    from services.document_service import get_document_by_title

    doc = await get_document_by_title(ABOUT_OWNER_DOC_TITLE)
    return doc.content if doc is not None else None


def clip(text: Optional[str], limit: int) -> str:
    """At most ``limit`` chars, cut on a word boundary. Pure."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip() + " …"


# ---------------------------------------------------------------------------
# kept current every night
# ---------------------------------------------------------------------------
#
# The page can go stale while ``Edward: state`` and the
# playbook are rewritten nightly. The nightly once showed the 30 *best* durable
# rows (``pack_lines``: identity facts, pins, heard … newest last), so the
# rows read about the owner and their people since then never reached it, and
# the ask said to rewrite only when a fact changed. Now the pack also names
# when the page was written and what is new since (``new_rows_since``) and
# what is in flight for the owner (``in_flight_lines``); and when the nightly turn
# still leaves the page alone while there is something new, sleep has the
# background model rewrite it from the same facts (``refresh_profile``).

IN_FLIGHT_HEADING = f"In flight for {owner_name()}"
NEW_ROWS_IN_PACK = 25
IN_FLIGHT_MAX_LINES = 8
# A commitment older than this is the janitor's, not "in flight".
IN_FLIGHT_COMMITMENT_DAYS = 30
IN_FLIGHT_CHARS = 140
_LIVE_PURSUITS = ("active", "paused")


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _pack_line(r: Any) -> str:
    text = " ".join((getattr(r, "content", None) or "").split())
    if len(text) > ROW_CHARS_IN_PACK:
        text = text[:ROW_CHARS_IN_PACK - 1] + "…"
    return f"- [{getattr(r, 'origin', '?')}/{getattr(r, 'about', '?')}] {text} (memory_id: {r.id})"


def new_rows_since(rows: Sequence[Any], since: Optional[datetime], limit: int = NEW_ROWS_IN_PACK) -> List[str]:
    """What was heard or read about the owner and his people after ``since`` (the
    page's last write), newest first, never private, near-duplicates once.
    Pure."""
    since = _naive_utc(since)
    fresh = []
    for r in rows or []:
        created = _naive_utc(getattr(r, "created_at", None))
        if since is not None and (created is None or created <= since):
            continue
        if getattr(r, "valid_until", None) is not None:
            continue
        content = getattr(r, "content", None) or ""
        if not content.strip() or is_private(content):
            continue
        fresh.append(r)
    fresh.sort(key=lambda r: _naive_utc(getattr(r, "created_at", None)) or datetime.min, reverse=True)
    out: List[str] = []
    seen: List[set] = []
    for r in fresh:
        toks = _tokens(r.content)
        if any(_near_duplicate(toks, s) for s in seen):
            continue
        seen.append(toks)
        out.append(_pack_line(r))
        if len(out) >= limit:
            break
    return out


def _cut(text: Any, limit: int = IN_FLIGHT_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def in_flight_lines(pursuits: Sequence[Any], commitments: Sequence[Dict[str, Any]], *,
                    now: Optional[datetime] = None) -> List[str]:
    """What is under way for the owner: his open pursuits (Edward's goals worked
    over days), then the owner's and Edward's open commitments from the last
    ``IN_FLIGHT_COMMITMENT_DAYS``, newest first; never private; at most
    ``IN_FLIGHT_MAX_LINES``. Pure."""
    from services import timezone_utils  # the one clock

    now = _naive_utc(now) or timezone_utils.utcnow_naive()
    out: List[str] = []
    for p in pursuits or []:
        if (getattr(p, "status", None) or "active") not in _LIVE_PURSUITS:
            continue
        line = f"- Pursuit: {_cut(getattr(p, 'title', ''), 80)} — {_cut(getattr(p, 'goal', ''), 100)}"
        if not is_private(line):
            out.append(line)
    cutoff = now - timedelta(days=IN_FLIGHT_COMMITMENT_DAYS)
    recent = [c for c in commitments or []
              if (c.get("owner") in ("owner", "edward"))
              and (_naive_utc(c.get("created_at")) or datetime.min) >= cutoff
              and not is_private(c.get("what"))]
    recent.sort(key=lambda c: _naive_utc(c.get("created_at")) or datetime.min, reverse=True)
    for c in recent:
        due = _naive_utc(c.get("due"))
        who = f"{owner_name()}" if c.get("owner") == "owner" else f"Edward, for {owner_name()}"
        out.append(f"- {who}: {_cut(c.get('what'))}" + (f" (due {due.date().isoformat()})" if due else ""))
    return out[:IN_FLIGHT_MAX_LINES]


async def in_flight_now(now: Optional[datetime] = None) -> List[str]:
    """``in_flight_lines`` from the live pursuits and commitments."""
    from services import commitment_service, pursuit_service

    pursuits = await pursuit_service.list_pursuits(statuses=_LIVE_PURSUITS)
    commitments = await commitment_service.list_commitments(status="open", limit=200)
    return in_flight_lines(pursuits, commitments, now=now)


async def load_about_owner_page() -> Any:
    """The profile document itself (with ``updated_at``), or None."""
    from services.document_service import get_document_by_title

    return await get_document_by_title(ABOUT_OWNER_DOC_TITLE)


REFRESH_PROMPT = (
    f"You are Edward, {owner_name()}'s assistant, keeping your one-page profile of {owner_name()} (\"" + ABOUT_OWNER_DOC_TITLE + "\") "
    "current. Rewrite the whole page from the facts below, the newest word winning: keep what still holds, fold "
    "in what is new, drop what is superseded. Sections, in this order, as markdown headings: "
    + ", ".join(f"## {h}" for h in SECTIONS) + f", ## {IN_FLIGHT_HEADING} (what is under way for them now — "
    "at most five short lines). Facts only, short bullets. The page rides every turn, friends' pings included: "
    "no money, health, account or security details. At most " + f"{ABOUT_OWNER_DOC_MAX_CHARS:,}" + " characters. "
    "Answer with the page only."
)


def _page_from(answer: Any) -> Optional[str]:
    """The page in the model's answer, or None when it is not one. Pure."""
    content = getattr(answer, "content", answer)
    if isinstance(content, list):
        content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    text = str(content or "").strip()
    fenced = re.match(r"^```(?:markdown|md)?\s*\n(.*?)\n```\s*$", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    if text.count("## ") < 2 or len(text) < 120:
        return None
    return clip(text, ABOUT_OWNER_DOC_MAX_CHARS) + "\n"


async def refresh_profile(*, started: Optional[datetime] = None, now: Optional[datetime] = None,
                          llm: Any = None) -> Dict[str, Any]:
    """Sleep's backstop for the page: when the nightly turn that began at
    ``started`` left it untouched and something is new since it was written
    (rows heard or read about the owner and his people), or something is in
    flight the page has no section for, the background model rewrites it
    from those facts. Never deletes, never touches a memory row. Never
    raises. Returns ``{"refreshed": bool, ...}``."""
    from services import timezone_utils  # the one clock

    now = _naive_utc(now) or timezone_utils.utcnow_naive()
    started = _naive_utc(started) or (now - timedelta(hours=2))
    try:
        doc = await load_about_owner_page()
        if doc is None:
            return {"refreshed": False, "why": "no page yet"}
        written = _naive_utc(doc.updated_at)
        if written is not None and written >= started:
            return {"refreshed": False, "why": "the nightly rewrote it"}
        rows = await durable_rows()
        new = new_rows_since(rows, written)
        in_flight = await in_flight_now(now)
        has_section = f"## {IN_FLIGHT_HEADING}".lower() in (doc.content or "").lower()
        if not new and not (in_flight and not has_section):
            return {"refreshed": False, "why": "nothing new"}
        prompt = "\n\n".join([
            REFRESH_PROMPT,
            f"## The page now (last written {written.isoformat(timespec='minutes') if written else '?'} UTC):\n"
            f"{doc.content or '(empty)'}",
            "## New since then (newest first):\n" + ("\n".join(new) or "(nothing)"),
            "## What you know that lasts (best first):\n" + ("\n".join(pack_lines(rows)) or "(nothing)"),
            f"## {IN_FLIGHT_HEADING} — facts:\n" + ("\n".join(in_flight) or "(nothing under way)"),
        ])
        if llm is None:
            from services import llm_utils

            llm = llm_utils.build_background_llm(max_tokens=1500)
        page = _page_from(await llm.ainvoke(prompt))
        if page is None:
            return {"refreshed": False, "why": "the answer was not a page"}
        from services.document_service import update_document

        await update_document(doc.id, content=page)
        return {"refreshed": True, "new_rows": len(new), "in_flight": len(in_flight), "chars": len(page)}
    except Exception as exc:  # noqa: BLE001 — sleep goes on without it
        print(f"[about_owner] nightly refresh failed: {type(exc).__name__}: {exc}")
        return {"refreshed": False, "why": f"failed: {type(exc).__name__}"}
