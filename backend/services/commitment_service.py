"""The commitment ledger.

A commitment is something the owner owes or is owed — a concrete action someone
agreed to, promised, or is expected to take. Its owner is ``owner``, ``edward``
(Edward's own task) or ``other``; an open near-duplicate of the same owner is
never written twice. It is the real unit of noticing:
the integrity check runs *between two commitment rows* (a deadline at risk,
a thing promised but not done, a booking missing its return leg), not between
two paraphrased memory rows the way contradictions are found.

The ledger is **additive and side-effect-free toward the owner**:

* ``shadow_extract_commitments`` runs alongside the existing memory extraction
  (hooked in ``memory_service.extract_and_store_memories``) and writes
  commitment rows + one ``ledger_events`` row. It never pushes, notes or
  reaches anyone — log-only.
* ``run_integrity_check`` is a pure check over the open rows that **only
  logs** what it would surface.
* Closing one is Edward's own act, in a turn or the nightly (the janitor below).

Kill switches: ``EDWARD_COMMITMENT_LEDGER=off`` disables the shadow extraction
and the integrity check. Undo of the whole table is
``DROP TABLE commitments``.
"""

import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select, update

from services import event_ledger
from services.database import CommitmentModel, async_session
from services.owner import owner_name

# His one durable notes-spine document.
STATE_DOC_TITLE = "Edward: state"

# How many open commitments the spine renders, and how far the integrity
# "deadline at risk" window reaches.
SPINE_COMMITMENT_LIMIT = 20
DEADLINE_AT_RISK_HOURS = 24

# Travel words that make a commitment look like a booking leg, for the pure
# "booking missing a return leg" two-row check.
_BOOKING_RE = re.compile(r"\b(book|booking|flight|fly|trip|travel|trains?|hotel)\b", re.I)
_OUTBOUND_RE = re.compile(r"\bto\b", re.I)
_RETURN_RE = re.compile(r"\b(return|back|round[\s-]?trip|home|outbound and|both ways)\b", re.I)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _utcnow_naive() -> datetime:
    from services import timezone_utils  # the one clock

    return timezone_utils.utcnow_naive()


def _naive(dt: Optional[datetime]) -> Optional[datetime]:
    """A datetime as naive UTC (the column convention). Pure."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _ledger_enabled() -> bool:
    return (os.getenv("EDWARD_COMMITMENT_LEDGER", "on") or "on").strip().lower() != "off"


def _background_llm(max_tokens: int = 1024):
    """The background model, looked up late so a test's monkeypatch on
    ``services.llm_utils.build_background_llm`` (or an injected ``llm=``) takes
    effect. Never called when a caller injects its own ``llm``."""
    from services import llm_utils

    return llm_utils.build_background_llm(max_tokens=max_tokens)


def _row_to_dict(row: CommitmentModel) -> Dict[str, Any]:
    return {
        "id": row.id,
        "what": row.what,
        "owner": row.owner,
        "due": row.due,
        "source_ref": row.source_ref,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "closed_reason": getattr(row, "closed_reason", None),
        "closed_at": getattr(row, "closed_at", None),
    }


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

# Owners: the owner, Edward himself, or
# someone else. The shadow extraction used to force "me"/"self" to ``owner``
# and had no way to say Edward owes it.
OWNERS = ("owner", "edward", "other")
_OWNER_WORDS = frozenset({"owner", "owner", "me", "user", "the user"})
_EDWARD_WORDS = frozenset({"edward", "assistant", "the assistant", "ai", "bot"})
# Edward is the actor: "Remind the owner to…", "Tell the assistant to…",
# "Edward will/should/to …", "the assistant will …".
_EDWARD_ACTS_RE = re.compile(
    r"^\s*(?:remind owner\b|(?:edward|the assistant|assistant)\s+(?:will|should|to|needs? to|is to|must)\b)"
    r"|\b(?:tell|ask|have)\s+(?:the\s+)?(?:assistant|edward)\s+to\b", re.I)
# A near-duplicate open commitment (same owner) is not written again.
COMMITMENT_DUP_THRESHOLD = 0.9


def normalize_owner(raw: Any, what: str = "") -> str:
    """``owner``, ``edward`` or ``other`` for a commitment. Edward's own tasks
    are his whatever the model labelled them. Pure."""
    if _EDWARD_ACTS_RE.search(what or ""):
        return "edward"
    word = str(raw or "").strip().lower()
    if not word or word in _OWNER_WORDS:
        return "owner"
    if word in _EDWARD_WORDS:
        return "edward"
    return "other"


def _cosine(a: List[float], b: List[float]) -> float:
    import math

    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


async def find_duplicate(what: str, owner: str) -> Optional[str]:
    """The id of an open commitment of this owner whose text is a
    near-duplicate (embedding cosine >= ``COMMITMENT_DUP_THRESHOLD``), else
    None. Embeddings are computed here — the table has none, and it holds a
    few dozen open rows."""
    from services import memory_service

    openc = await list_commitments(status="open", owner=owner, limit=200)
    if not openc:
        return None
    target = memory_service.get_embedding(what)
    for c in openc:
        if _cosine(target, memory_service.get_embedding(c.get("what") or "")) >= COMMITMENT_DUP_THRESHOLD:
            return c["id"]
    return None


async def create_commitment(what: str, *, owner: str = "owner", due: Optional[datetime] = None,
                            source_ref: Optional[Dict[str, Any]] = None, dedup: bool = True) -> Optional[str]:
    """Insert one open commitment; return its id. None on failure, or when
    an open near-duplicate of the same owner exists (``dedup``)."""
    what = (what or "").strip()
    if not what:
        return None
    owner = owner if owner in OWNERS else normalize_owner(owner, what)
    if dedup:
        try:
            dup = await find_duplicate(what, owner)
        except Exception as exc:  # noqa: BLE001 — a dedup that cannot run writes the row
            print(f"[commitment] dedup check failed: {exc}")
            dup = None
        if dup:
            print(f"[commitment] skipped a near-duplicate of {dup}: {what[:80]}")
            return None
    cid = str(uuid.uuid4())
    try:
        async with async_session() as s:
            s.add(CommitmentModel(
                id=cid, what=what[:2000], owner=owner, due=_naive(due),
                source_ref=source_ref if isinstance(source_ref, dict) else None, status="open"))
            await s.commit()
        return cid
    except Exception as exc:  # noqa: BLE001 — log-only, never costs the caller
        print(f"[commitment] create failed: {exc}")
        return None


async def list_commitments(*, status: Optional[str] = "open", owner: Optional[str] = None,
                           limit: int = 100) -> List[Dict[str, Any]]:
    """Commitments as dicts, newest first. ``status=None`` lists every status."""
    try:
        async with async_session() as s:
            stmt = select(CommitmentModel)
            if status is not None:
                stmt = stmt.where(CommitmentModel.status == status)
            if owner is not None:
                stmt = stmt.where(CommitmentModel.owner == owner)
            stmt = stmt.order_by(CommitmentModel.created_at.desc()).limit(limit)
            rows = (await s.execute(stmt)).scalars().all()
        return [_row_to_dict(r) for r in rows]
    except Exception as exc:  # noqa: BLE001
        print(f"[commitment] list failed: {exc}")
        return []


async def close_commitment(commitment_id: str, outcome: str = "done", *, reason: Optional[str] = None) -> bool:
    """Move a commitment to ``done`` (default) or ``dropped``, keeping why
    (``closed_reason``) and when (``closed_at``) on the row. Never deletes.
    Returns True when a row changed."""
    status = "dropped" if outcome == "dropped" else "done"
    now = _utcnow_naive()
    values: Dict[str, Any] = {"status": status, "updated_at": now, "closed_at": now}
    if reason:
        values["closed_reason"] = str(reason)[:2000]
    try:
        async with async_session() as s:
            res = await s.execute(
                update(CommitmentModel)
                .where(CommitmentModel.id == commitment_id, CommitmentModel.status == "open")
                .values(**values))
            await s.commit()
            return (res.rowcount or 0) > 0
    except Exception as exc:  # noqa: BLE001
        print(f"[commitment] close failed: {exc}")
        return False


async def reword_commitment(commitment_id: str, what: str) -> bool:
    """New words for a commitment; the old ones are kept in
    ``source_ref.reworded``. Returns True when a row changed."""
    async with async_session() as s:
        row = (await s.execute(select(CommitmentModel).where(CommitmentModel.id == commitment_id))).scalar_one_or_none()
        if row is None:
            return False
        ref = dict(row.source_ref) if isinstance(row.source_ref, dict) else {}
        ref["reworded"] = [*(ref.get("reworded") or [])[-9:], {"from": row.what, "at": _utcnow_naive().isoformat()}]
        row.source_ref, row.what, row.updated_at = ref, what, _utcnow_naive()
        await s.commit()
        return True


async def reopen_commitment(commitment_id: str) -> bool:
    """A closed commitment is open again; why it was closed stays in
    ``source_ref.reopened``. Returns True when a row changed."""
    async with async_session() as s:
        row = (await s.execute(select(CommitmentModel).where(
            CommitmentModel.id == commitment_id, CommitmentModel.status != "open"))).scalar_one_or_none()
        if row is None:
            return False
        ref = dict(row.source_ref) if isinstance(row.source_ref, dict) else {}
        ref["reopened"] = [*(ref.get("reopened") or [])[-9:],
                           {"was": row.status, "why": row.closed_reason, "at": _utcnow_naive().isoformat()}]
        row.source_ref, row.status = ref, "open"
        row.closed_at, row.closed_reason, row.updated_at = None, None, _utcnow_naive()
        await s.commit()
        return True


async def redate_commitment(commitment_id: str, due: Optional[datetime], *, reason: Optional[str] = None) -> bool:
    """Give an open commitment a new due time (naive UTC; None clears it).
    The old due is kept in ``source_ref.redated`` so the history stays on
    the row. Returns True when a row changed."""
    try:
        async with async_session() as s:
            row = (await s.execute(select(CommitmentModel).where(
                CommitmentModel.id == commitment_id, CommitmentModel.status == "open"))).scalar_one_or_none()
            if row is None:
                return False
            ref = dict(row.source_ref) if isinstance(row.source_ref, dict) else {}
            history = list(ref.get("redated") or [])[-9:]
            history.append({"from": row.due.isoformat() if row.due else None, "at": _utcnow_naive().isoformat(),
                            "why": (reason or "")[:300] or None})
            ref["redated"] = history
            row.source_ref = ref
            row.due = _naive(due)
            row.updated_at = _utcnow_naive()
            await s.commit()
            return True
    except Exception as exc:  # noqa: BLE001
        print(f"[commitment] redate failed: {exc}")
        return False


async def get_commitments(ids: List[str]) -> List[Dict[str, Any]]:
    """The commitments with these ids (any status), as dicts. [] on failure."""
    ids = [i for i in (ids or []) if i]
    if not ids:
        return []
    try:
        async with async_session() as s:
            rows = (await s.execute(select(CommitmentModel).where(CommitmentModel.id.in_(ids)))).scalars().all()
        return [_row_to_dict(r) for r in rows]
    except Exception as exc:  # noqa: BLE001
        print(f"[commitment] lookup failed: {exc}")
        return []


# ---------------------------------------------------------------------------
# the spine render (streaming.build_memory_context passes this in)
# ---------------------------------------------------------------------------

def render_commitment_line(c: Dict[str, Any]) -> str:
    """One open commitment as one prompt line. Pure."""
    who = c.get("owner") or "owner"
    due = _naive(c.get("due"))
    when = f" — due {due.date().isoformat()}" if due else ""
    return f"- [{who}] {c.get('what', '').strip()}{when}"


async def render_open_commitments(*, limit: int = SPINE_COMMITMENT_LIMIT) -> List[str]:
    """Rendered lines for the open commitments, for the top of the prompt's
    memory context (the notes spine). Empty list on any failure — a render
    problem must never cost a turn."""
    rows = await list_commitments(status="open", limit=limit)
    return [render_commitment_line(c) for c in rows]


# ---------------------------------------------------------------------------
# shadow extraction (log-only)
# ---------------------------------------------------------------------------

_EXTRACTION_SYSTEM = (
    "You read a short conversation and list concrete commitments in it — things "
    "someone agreed to do, promised, or is clearly expected to do, each a specific "
    f"action (not a vague intention). The owner is who does it: \"owner\" for {owner_name()} (the user), "
    f"\"edward\" for the assistant (something {owner_name()} asked the assistant to do, or it promised — "
    "a reminder it will send, a message it will write, something it will look up), "
    "\"other\" for anyone else, only when clearly stated. Return ONLY a JSON array; "
    "each item {\"what\": str, \"owner\": \"owner\"|\"edward\"|\"other\", \"due\": \"YYYY-MM-DD\" or null}. "
    "Return [] when there are none."
)


def _parse_due(raw: Any) -> Optional[datetime]:
    if not raw or not isinstance(raw, str):
        return None
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def _parse_items(text: str) -> List[Dict[str, Any]]:
    """Pull a JSON array of commitment items out of the model's text. Tolerant
    of a dict wrapper or prose around the array. Pure."""
    if not text:
        return []
    candidates: List[Any] = []
    try:
        candidates.append(json.loads(text))
    except (TypeError, ValueError):
        pass
    if not candidates:
        m = re.search(r"\[.*\]", text, re.S)
        if m:
            try:
                candidates.append(json.loads(m.group(0)))
            except (TypeError, ValueError):
                return []
    out: List[Dict[str, Any]] = []
    for cand in candidates:
        if isinstance(cand, dict):
            cand = cand.get("commitments") or cand.get("items") or []
        if isinstance(cand, list):
            out = [it for it in cand if isinstance(it, dict)]
            break
    return out


def _conversation_text(messages: List[dict]) -> str:
    # Text only, capped (inline images' base64 rode into this
    # prompt; services/message_text.py).
    from services.message_text import format_conversation
    return format_conversation(messages, 10, skip_empty=True)


async def _extract_commitments_llm(messages: List[dict], llm: Any) -> List[Dict[str, Any]]:
    convo = _conversation_text(messages)
    if not convo.strip():
        return []
    llm = llm or _background_llm(max_tokens=1024)
    prompt = f"{_EXTRACTION_SYSTEM}\n\nConversation:\n{convo}"
    resp = await llm.ainvoke(prompt)
    content = getattr(resp, "content", resp)
    if isinstance(content, list):  # some adapters return content blocks
        content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return _parse_items(str(content or ""))


def _build_source_ref(source_ref: Any, conversation_id: Optional[str]) -> Dict[str, Any]:
    """The provenance dict a shadow-extracted commitment carries. Reuses the
    turn's own ``source_ref`` when memory extraction passed one; otherwise a
    minimal ref. Marks ``kind="shadow"`` so the row's origin is legible."""
    ref: Dict[str, Any] = {}
    if isinstance(source_ref, dict):
        ref.update(source_ref)
    elif isinstance(source_ref, str) and source_ref.strip():
        try:
            parsed = json.loads(source_ref)
            if isinstance(parsed, dict):
                ref.update(parsed)
        except (TypeError, ValueError):
            pass
    ref.setdefault("conversation_id", conversation_id)
    ref.setdefault("kind", "shadow")
    return ref


async def shadow_extract_commitments(messages: List[dict], conversation_id: Optional[str], *,
                                     source_ref: Any = None, llm: Any = None) -> List[str]:
    """Detect commitments in a turn and write them — log-only. No push, no
    note, no reach. Returns the created ids. Never raises."""
    if not _ledger_enabled():
        return []
    try:
        items = await _extract_commitments_llm(messages, llm)
    except Exception as exc:  # noqa: BLE001 — a background learner, never fatal
        print(f"[commitment] shadow extraction failed: {type(exc).__name__}: {exc}")
        return []
    ref = _build_source_ref(source_ref, conversation_id)
    created: List[str] = []
    for it in items:
        what = str(it.get("what") or "").strip()
        if not what:
            continue
        owner = normalize_owner(it.get("owner"), what)
        cid = await create_commitment(what, owner=owner, due=_parse_due(it.get("due")), source_ref=dict(ref))
        if cid:
            created.append(cid)
    if created:
        await event_ledger.record_event_now(
            kind="commitment", source="shadow", outcome="ok",
            reason=f"extracted {len(created)} commitment(s)",
            ref_id=conversation_id,
            detail={"ids": created[:20], "count": len(created)})
    return created


# ---------------------------------------------------------------------------
# the integrity check (pure findings + a log-only runner)
# ---------------------------------------------------------------------------

def integrity_findings(commitments: List[Dict[str, Any]], *, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """What the open commitments would have Edward surface — computed, never
    sent. Pure. Three checks:

    * ``promised_not_done`` — an open commitment whose ``due`` is already past.
    * ``deadline_at_risk`` — an open commitment due within the next
      ``DEADLINE_AT_RISK_HOURS``.
    * ``booking_missing_return`` — a two-row check: an open booking/travel
      commitment with an outbound leg while no open commitment carries a
      return leg.
    """
    now = _naive(now) or _utcnow_naive()
    openc = [c for c in commitments if (c.get("status") or "open") == "open"]
    findings: List[Dict[str, Any]] = []

    for c in openc:
        due = _naive(c.get("due"))
        if due is None:
            continue
        if due < now:
            findings.append({"kind": "promised_not_done", "commitment_id": c.get("id"),
                             "what": c.get("what"), "due": due.isoformat()})
        elif due <= now + timedelta(hours=DEADLINE_AT_RISK_HOURS):
            findings.append({"kind": "deadline_at_risk", "commitment_id": c.get("id"),
                             "what": c.get("what"), "due": due.isoformat()})

    # booking missing a return leg — a relationship between two rows.
    has_return = any(_RETURN_RE.search(c.get("what") or "") for c in openc)
    if not has_return:
        for c in openc:
            what = c.get("what") or ""
            if _BOOKING_RE.search(what) and _OUTBOUND_RE.search(what):
                findings.append({"kind": "booking_missing_return", "commitment_id": c.get("id"),
                                 "what": what})
                break

    return findings


async def run_integrity_check(*, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Compute the integrity findings over the open commitments and **only
    log** them (one ``ledger_events`` row). Returns the findings. Never
    raises, never reaches anyone."""
    if not _ledger_enabled():
        return []
    try:
        openc = await list_commitments(status="open", limit=200)
        findings = integrity_findings(openc, now=now)
        if findings:
            await event_ledger.record_event_now(
                kind="commitment", source="integrity", outcome="would_surface",
                reason=f"{len(findings)} finding(s) (log-only)",
                detail={"findings": findings[:20], "count": len(findings)})
        return findings
    except Exception as exc:  # noqa: BLE001
        print(f"[commitment] integrity check failed: {type(exc).__name__}: {exc}")
        return []


# ---------------------------------------------------------------------------
# the nightly janitor
# ---------------------------------------------------------------------------
#
# Left alone, open commitments pile up by the hundred, many from event threads
# whose event was cancelled or completed long ago, and wake after wake
# rediscovers them as stale.
#
# Judgement over rules: code hands the nightly the facts
# — what is old, where it came from, what became of that source, when the
# thread last moved — in a bounded batch, and Edward closes (history kept),
# re-dates or re-asks each. Code closes only what is true by itself: a row
# whose source object (its scheduled event, its pursuit) was deleted is
# ``dropped`` with ``source_gone``. A ``owner_confirmed`` commitment is the owner's
# and is never listed. Nothing is deleted.

JANITOR_AGE_DAYS = 30
# A promise for a day ("take out the recycling at 7", "do the car stuff
# tonight") is over once that day is well past, however young the row is.
# It joins the batch this many days after its due time.
JANITOR_PAST_DUE_DAYS = 2
# How many the nightly is handed at once: the backlog drains over nights,
# never in one turn.
JANITOR_BATCH = 30
JANITOR_WHAT_CHARS = 160
# Event statuses that mean the loop that made the commitment has ended.
DEAD_EVENT_STATUSES = ("cancelled", "completed", "failed")
LIVE_PURSUIT_STATUSES = ("active", "paused")
SOURCE_GONE = "source_gone"
_OWNER_ORDER = {"edward": 0, "other": 1, "owner": 2}
# Edward's own wake threads (``mind_service``'s ids; kept literal here so the
# janitor does not import the mind).
_OWN_THREAD_PREFIX = "edward-"


def _janitor_batch() -> int:
    try:
        return max(1, int(os.getenv("EDWARD_JANITOR_BATCH", "") or JANITOR_BATCH))
    except ValueError:
        return JANITOR_BATCH


def _ref(c: Dict[str, Any]) -> Dict[str, Any]:
    ref = c.get("source_ref")
    return ref if isinstance(ref, dict) else {}


def _event_id_of(c: Dict[str, Any]) -> Optional[str]:
    """The scheduled event whose thread made this commitment, or None. Pure."""
    conv = str(_ref(c).get("conversation_id") or "")
    return (conv[len("event-"):] or None) if conv.startswith("event-") else None


def _days(dt: Optional[datetime], now: datetime) -> Optional[int]:
    dt = _naive(dt)
    return None if dt is None else max(0, (now - dt).days)


def _short(text: Any, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def source_facts(c: Dict[str, Any], *, events: Dict[str, Any], pursuits: Dict[str, Any],
                 conversations: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """Where a commitment came from and what became of that source. Pure.

    ``events``/``pursuits``/``conversations`` map ids to rows (anything with
    the attributes used) for the ones that exist. Returns ``{"text": str,
    "dead": bool, "gone": str | None}`` — ``gone`` is the reason code closes
    it (its event or pursuit row was deleted), ``dead`` that its loop ended."""
    ref = _ref(c)
    conv_id = str(ref.get("conversation_id") or "")
    parts: List[str] = []
    dead = False
    gone: Optional[str] = None

    pursuit_id = ref.get("pursuit_id")
    if pursuit_id:
        p = pursuits.get(pursuit_id)
        if p is None:
            gone = f"{SOURCE_GONE}: its pursuit {pursuit_id} no longer exists"
        else:
            status = getattr(p, "status", None) or "?"
            parts.append(f"for the pursuit \"{_short(getattr(p, 'title', ''), 60)}\" ({status})")
            dead = dead or status not in LIVE_PURSUIT_STATUSES

    event_id = _event_id_of(c)
    if event_id:
        ev = events.get(event_id)
        if ev is None:
            gone = gone or f"{SOURCE_GONE}: the scheduled task {event_id} that made it was deleted"
        else:
            status = getattr(ev, "status", None) or "?"
            when = ""
            if status in DEAD_EVENT_STATUSES:
                ago = _days(getattr(ev, "updated_at", None), now)
                when = f" {ago} days ago" if ago is not None else ""
                dead = True
            parts.append(f"made by the scheduled task \"{_short(getattr(ev, 'description', ''), 60)}\" — "
                         f"{status}{when}")
    elif conv_id:
        conv = conversations.get(conv_id)
        title = _short(getattr(conv, "title", None) or "", 50) if conv is not None else ""
        if conv_id.startswith(_OWN_THREAD_PREFIX):
            where = f"made in your own wake thread {conv_id}"
        elif conv_id.startswith("ping-"):
            where = f"made in a ping ({conv_id}{': ' + title if title else ''})"
        elif conv is None:
            where = f"made in a chat that is no longer there ({conv_id[:8]})"
        else:
            where = f"made in the chat \"{title or conv_id[:8]}\""
        moved = _days(getattr(conv, "updated_at", None), now) if conv is not None else None
        if moved is not None and not conv_id.startswith(_OWN_THREAD_PREFIX):
            where += f", last active {moved} days ago"
        parts.append(where)
    return {"text": "; ".join(parts) or "no source recorded", "dead": dead, "gone": gone}


def janitor_line(c: Dict[str, Any], facts: Dict[str, Any], now: datetime) -> str:
    """One candidate as one pack line: owner, id, what, age, due, source. Pure."""
    age = _days(c.get("created_at"), now)
    due = _naive(c.get("due"))
    bits = [f"{age} days old" if age is not None else "age unknown"]
    if due is not None:
        bits.append(f"due {due.date().isoformat()}" + (" (past)" if due < now else ""))
    bits.append(facts.get("text") or "no source recorded")
    return f"- [{c.get('owner') or 'owner'}] {c.get('id')}: {_short(c.get('what'), JANITOR_WHAT_CHARS)} — " \
           + "; ".join(bits)


def janitor_order(item: Dict[str, Any]) -> tuple:
    """Dead loops first, then his own, then others', then the owner's; oldest
    first within each. Pure."""
    c = item["commitment"]
    created = _naive(c.get("created_at")) or datetime.max
    return (0 if item["facts"].get("dead") else 1, _OWNER_ORDER.get(c.get("owner") or "owner", 3), created)


def janitor_lines(items: List[Dict[str, Any]], *, total: int, now: datetime) -> List[str]:
    """The pack's lines for one night's batch. Pure."""
    lines = [janitor_line(it["commitment"], it["facts"], now) for it in items]
    rest = total - len(items)
    if rest > 0:
        lines.append(f"  ({rest} more wait for the next nights.)")
    return lines


async def _load_sources(openc: List[Dict[str, Any]]):
    from services.database import ConversationModel, PursuitModel, ScheduledEventModel

    event_ids = {e for e in (_event_id_of(c) for c in openc) if e}
    pursuit_ids = {str(_ref(c).get("pursuit_id")) for c in openc if _ref(c).get("pursuit_id")}
    conv_ids = {str(_ref(c).get("conversation_id")) for c in openc
                if _ref(c).get("conversation_id") and not _event_id_of(c)}
    events: Dict[str, Any] = {}
    pursuits: Dict[str, Any] = {}
    conversations: Dict[str, Any] = {}
    async with async_session() as s:
        if event_ids:
            for row in (await s.execute(select(ScheduledEventModel.id, ScheduledEventModel.status,
                                               ScheduledEventModel.description, ScheduledEventModel.updated_at)
                                        .where(ScheduledEventModel.id.in_(event_ids)))).all():
                events[row.id] = row
        if pursuit_ids:
            for row in (await s.execute(select(PursuitModel.id, PursuitModel.status, PursuitModel.title)
                                        .where(PursuitModel.id.in_(pursuit_ids)))).all():
                pursuits[row.id] = row
        if conv_ids:
            for row in (await s.execute(select(ConversationModel.id, ConversationModel.title,
                                               ConversationModel.updated_at)
                                        .where(ConversationModel.id.in_(conv_ids)))).all():
                conversations[row.id] = row
    return events, pursuits, conversations


async def janitor_review(*, now: Optional[datetime] = None, batch: Optional[int] = None) -> Dict[str, Any]:
    """The nightly's look at old commitments and dead loops.

    Closes (``dropped``, reason ``source_gone: …``) the open rows whose event
    or pursuit row was deleted — the only close code makes on its own — and
    returns the candidates for Edward's judgement: every open commitment
    older than ``JANITOR_AGE_DAYS``, every one ``JANITOR_PAST_DUE_DAYS``
    past its day and every one whose loop ended (its event cancelled or
    completed, its pursuit closed), at most ``batch`` of them, dead loops
    and his own first. ``owner_confirmed`` rows are
    the owner's and never listed. Never raises.

    Returns ``{"lines": [...], "total": int, "shown": int,
    "closed_source_gone": [ids]}``."""
    now = _naive(now) or _utcnow_naive()
    batch = batch or _janitor_batch()
    out: Dict[str, Any] = {"lines": [], "total": 0, "shown": 0, "closed_source_gone": []}
    try:
        openc = [c for c in await list_commitments(status="open", limit=2000)
                 if _ref(c).get("kind") != "owner_confirmed"]
        if not openc:
            return out
        events, pursuits, conversations = await _load_sources(openc)
        cutoff = now - timedelta(days=JANITOR_AGE_DAYS)
        past_due = now - timedelta(days=JANITOR_PAST_DUE_DAYS)
        items: List[Dict[str, Any]] = []
        for c in openc:
            facts = source_facts(c, events=events, pursuits=pursuits, conversations=conversations, now=now)
            if facts["gone"]:
                if await close_commitment(c["id"], "dropped", reason=facts["gone"]):
                    out["closed_source_gone"].append(c["id"])
                continue
            created, due = _naive(c.get("created_at")), _naive(c.get("due"))
            if facts["dead"] or (created is not None and created < cutoff) or (due is not None and due < past_due):
                items.append({"commitment": c, "facts": facts})
        items.sort(key=janitor_order)
        shown = items[:batch]
        out.update(lines=janitor_lines(shown, total=len(items), now=now), total=len(items), shown=len(shown))
        if out["closed_source_gone"]:
            await event_ledger.record_event_now(
                kind="commitment", source="janitor", outcome="ok",
                reason=f"closed {len(out['closed_source_gone'])} whose source was deleted",
                detail={"closed": out["closed_source_gone"][:50], "reason": SOURCE_GONE})
    except Exception as exc:  # noqa: BLE001 — the nightly runs without its janitor rather than not at all
        print(f"[commitment] janitor review failed: {type(exc).__name__}: {exc}")
    return out
