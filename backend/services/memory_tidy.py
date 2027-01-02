"""The night's tidy: what he wrote down today becomes what he knows.

A store goes bad in two ways, both in how rows arrive and neither in what he
can recall:

* extraction sees one turn at a time, so one order can become nine rows,
  each true when written and none holding the whole of it. Below 0.75
  similarity a row is simply added; the old nightly fold compared at 0.92,
  the line the store already reinforces at, and finds nothing;
* unless something reads a row twice, so a wrong relation ("Nate, a friend" for a
  brother) would stay for months beside the right one.

So sleep reads them. Each night the rows nobody has read twice
(``reviewed_at`` is null), with the older rows closest to them, go to the
model a subject at a time together with the page about the owner; it keeps, rewords,
merges or retires each. A few rows whose last look is oldest come along, so the
whole store is read again over some weeks and a fact that went stale is caught.

Any row may be reworded, merged or retired: the owner's own words, their instructions
and pins too, or a finished ask would stand as a rule for good. What
makes that safe is the way back, not a refusal: nothing is deleted. A retired
row gets ``valid_until`` (the pass's one stamp), and every change is a row in
``memory_changes`` with what was there before: ``memory(action="undo")`` puts
one row back, ``run_memory_decay.py --revert-stamp <stamp>`` a whole pass.

``EDWARD_NIGHTLY_TIDY=off`` turns it off.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from services.owner import owner_name

# New rows read in one night; the rest wait for the next (a busy day writes ~120).
NEW_ROWS = 160
# Rows read again each night, those looked at longest ago first.
REVISIT_ROWS = 40
REVISIT_AFTER_DAYS = 30
# How many older rows come along with each new one, and how close they must be.
NEIGHBOURS = 5
NEIGHBOUR_SIMILARITY = 0.55
# Rows this close are one subject and are judged together.
SUBJECT_SIMILARITY = 0.55
# One question to the model: at most this many rows to sort, and characters.
BATCH_ROWS = 40
BATCH_CHARS = 24_000
MAX_TEXT_CHARS = 700
MIN_TEXT_CHARS = 8

DOS = ("keep", "fix", "merge", "retire")
LASTING = ("timeless", "evolving")
TYPES = ("fact", "preference", "context", "instruction", "intention")
ABOUTS = ("owner", "contact", "self", "world")
BY_TIDY = "tidy"

RULES = f"""You are Edward, asleep: sorting what you wrote down today into what you will know tomorrow.

A row is worth keeping when you would want to find it again in a month. Most of a day is not: your day's record, your ledger, the mail, the calendar and the messages themselves already keep what happened.

For each row to sort, choose one:
- keep: leave it out of your answer.
- fix: worth keeping, but wrong or badly put: a wrong name or relation, "today" or "tomorrow" without its date, "they" without who, something that has changed since. Give the whole new text.
- merge: another row is about the same thing. One subject, one row: an order, a trip, an appointment, someone's job, an app. Choose the row that stays, give it a new text holding everything still true in all of them ("fix"), and merge the others into it.
- retire: what you looked at, decided or left alone; what a page, a screen or the mail showed at one moment; a plan that is over; what another row or the page below already says; anything false.

Every row is yours to change, the older ones shown for comparison too. Nothing is lost: what a row said before is kept, and you can put it back.
"{owner_name()} said" is the best evidence there is. An ask of theirs that is done, or a day that is over, can go; what they still want stays. When you reword them, keep what they meant and that they said it, and merge what you thought or read into their row rather than theirs into yours. "Pinned" is something they confirmed themselves: change it only when you know it has changed.
A new text is one or two plain sentences that stand alone: who (the full name, and who they are to {owner_name()}), what, and the date when it can change ("as of Dec 21, 2026"). Never write what no row says. Where rows disagree, {owner_name()}'s own words win, then the newer row; if you cannot tell, keep both.
"lasts" is "always" (who someone is, a birthday, an allergy), "until it changes" (a job, an address, a taste, how a thing is done), or the date, YYYY-MM-DD, after which it is worth nothing.

Answer with only a JSON array, [] when every row stays as it is:
[{{"id": "3f2a9c1d", "do": "fix", "text": "…", "lasts": "until it changes", "kind": "fact", "why": "a few words"}},
 {{"id": "77b0e4aa", "do": "merge", "into": "3f2a9c1d", "why": "same order"}},
 {{"id": "c19d02fe", "do": "retire", "why": "a look that found nothing"}}]
"kind" is fact, preference, context or instruction, and is only needed when it changes."""


# ---------------------------------------------------------------- pure --

def enabled() -> bool:
    return (os.getenv("EDWARD_NIGHTLY_TIDY", "on") or "on").strip().lower() != "off"


def _naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def row_of(m: Any) -> Dict[str, Any]:
    """A stored memory as the plain dict everything here works on. Pure."""
    from services.provenance_service import parse_source_ref

    return {
        "id": str(m.id), "content": m.content or "", "memory_type": m.memory_type or "context",
        "origin": m.origin or "heard", "about": m.about or "owner",
        "temporal_nature": m.temporal_nature or "timeless", "importance": float(m.importance or 0.5),
        "confidence": float(m.confidence if m.confidence is not None else 0.5),
        "valid_until": m.valid_until, "created_at": m.created_at, "source_ref": m.source_ref,
        "pinned": parse_source_ref(m.source_ref).get("kind") == "owner_confirmed",
    }


def shown_line(row: Dict[str, Any]) -> str:
    """One row as the model reads it. Pure."""
    who = {"owner": f"about {owner_name()}", "contact": "about someone else", "self": "about you", "world": "about the world"}
    how = {"heard": f"{owner_name()} said", "read": "you read", "thought": "you thought", "did": "you did"}
    when = row.get("created_at")
    bits = [how.get(row["origin"], row["origin"]), who.get(row["about"], row["about"]), row["memory_type"]]
    if when is not None:
        bits.append(f"{when:%b} {when.day}, {when.year}")
    until = row.get("valid_until")
    if until is not None:
        bits.append(f"until {until:%b} {until.day}, {until.year}")
    if row.get("pinned"):
        bits.append("pinned")
    return f"[{row['id'][:8]}] ({' · '.join(bits)}) {' '.join(row['content'].split())}"


def batch_prompt(rows: Sequence[Dict[str, Any]], around: Sequence[Dict[str, Any]], *, page: str = "",
                 today: str = "") -> str:
    """The question for one batch. Pure."""
    parts = [RULES]
    if today:
        parts.append(f"Today is {today}.")
    if page.strip():
        parts.append(f"## Your page about {owner_name()} (rows that only repeat it can go; what {owner_name()} said since wins over it)\n"
                     + page.strip())
    parts.append("## Rows to sort\n" + "\n".join(shown_line(r) for r in rows))
    if around:
        parts.append("## Older rows on the same subjects\n" + "\n".join(shown_line(r) for r in around))
    return "\n\n".join(parts)


def until_from(value: Any, now: datetime) -> Optional[datetime]:
    """The end of the day ``YYYY-MM-DD`` in the owner's zone, naive UTC; None when it
    is not a date still to come. Pure but for the zone."""
    from services.timezone_utils import get_user_tz

    try:
        day = datetime.strptime(str(value or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    end = datetime.combine(day, time(23, 59, 59), tzinfo=get_user_tz())
    end = _naive(end)
    return end if end > (_naive(now) or now) else None


def _lifetime(verdict: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """``temporal_nature``/``valid_until`` a verdict asks for (``lasts``, or
    the audit's ``nature``/``until``); empty when it says nothing. Pure."""
    lasts = str(verdict.get("lasts") or "").strip().lower()
    nature = str(verdict.get("nature") or "").strip().lower()
    nature = {"always": "timeless", "until it changes": "evolving"}.get(lasts) or \
        (nature if nature in (*LASTING, "temporary") and not lasts else "")
    until = until_from(verdict.get("until") or lasts, now)
    if until is not None:
        return {"temporal_nature": nature or "temporary", "valid_until": until}
    if nature in LASTING:
        return {"temporal_nature": nature, "valid_until": None}
    return {"temporal_nature": nature} if nature else {}


def plan_changes(verdicts: Iterable[Any], rows: Sequence[Dict[str, Any]], *, now: datetime,
                 trusted: bool = False) -> Tuple[List[Dict[str, Any]], List[str]]:
    """What the verdicts come to: ``(changes, refused)``, a refusal being an
    answer that means nothing (an unknown id, a merge into nowhere), never a
    row he may not touch. ``trusted`` is an audit, which may also set an
    importance or make an intention. A change is ``{"id", "do", "set", "into", "why"}`` with ``set``
    the columns to write. A merge resolves to the row that finally stays; one
    that leads nowhere (a cycle, a row that goes itself, an unknown id) is
    refused, and the row is kept. Pure."""
    by_id = {r["id"]: r for r in rows}
    by_short: Dict[str, List[str]] = {}
    for rid in by_id:
        by_short.setdefault(rid[:8], []).append(rid)
    refused: List[str] = []

    def find(raw: Any) -> Optional[str]:
        raw = str(raw or "").strip().strip("[]")
        if raw in by_id:
            return raw
        hits = by_short.get(raw[:8], []) if len(raw) >= 8 else []
        return hits[0] if len(hits) == 1 else None

    asked: Dict[str, Dict[str, Any]] = {}
    for v in verdicts:
        if not isinstance(v, dict):
            refused.append("not an object")
            continue
        do = str(v.get("do") or "").strip().lower()
        rid = find(v.get("id"))
        if rid is None:
            refused.append(f"{v.get('id')}: no such row here")
        elif do not in DOS:
            refused.append(f"{rid[:8]}: what is {do!r}")
        elif rid in asked and do != "keep":
            refused.append(f"{rid[:8]}: judged twice")
        elif do != "keep":
            asked[rid] = {**v, "do": do}
        elif any(v.get(k) for k in ("nature", "lasts", "type", "kind", "about", "until")):
            asked.setdefault(rid, {**v, "do": "fix", "text": ""})

    def stays(rid: str) -> Optional[str]:
        seen = set()
        while rid in asked and asked[rid]["do"] in ("merge", "retire"):
            if asked[rid]["do"] == "retire" or rid in seen:
                return None
            seen.add(rid)
            rid = find(asked[rid].get("into")) or ""
        return rid if rid in by_id else None

    changes: List[Dict[str, Any]] = []
    taken: Dict[str, List[str]] = {}
    for rid, v in asked.items():
        why = " ".join(str(v.get("why") or "").split())[:200]
        if v["do"] == "retire":
            changes.append({"id": rid, "do": "retire", "set": {}, "into": None, "why": why})
        elif v["do"] == "merge":
            into = stays(rid)
            if into is None or into == rid:
                refused.append(f"{rid[:8]}: nothing to merge into")
            else:
                taken.setdefault(into, []).append(rid)
                changes.append({"id": rid, "do": "merge", "set": {}, "into": into, "why": why})

    for rid in dict.fromkeys([r for r, v in asked.items() if v["do"] == "fix"] + list(taken)):
        row, v = by_id[rid], asked.get(rid) or {}
        if v and v["do"] != "fix":
            continue
        new: Dict[str, Any] = {}
        text = " ".join(str(v.get("text") or "").split())
        if text and text != row["content"]:
            if MIN_TEXT_CHARS <= len(text) <= MAX_TEXT_CHARS:
                new["content"] = text
            else:
                refused.append(f"{rid[:8]}: a text of {len(text)} characters")
        kind = str(v.get("kind") or v.get("type") or "").strip().lower()
        if kind in TYPES and (trusted or kind != "intention"):
            new["memory_type"] = kind
        if v.get("about") in ABOUTS:
            new["about"] = v["about"]
        if trusted and isinstance(v.get("imp"), (int, float)):
            new["importance"] = max(0.0, min(1.0, float(v["imp"])))
        new.update(_lifetime(v, now))
        absorbed = [by_id[a] for a in taken.get(rid, [])]
        if absorbed:
            new.setdefault("importance", max([row["importance"]] + [a["importance"] for a in absorbed]))
            new["confidence"] = max([row["confidence"]] + [a["confidence"] for a in absorbed])
            if "temporal_nature" not in new and row["temporal_nature"] == "temporary":
                lasting = [a for a in absorbed if a["temporal_nature"] in LASTING and a["valid_until"] is None]
                if lasting:
                    new.update(temporal_nature=lasting[0]["temporal_nature"], valid_until=None)
        # Lasting knowledge of the owner and his people is a fact: a ``context`` row
        # fades after its horizon whatever its nature says (memory_decay_service).
        kind, nature = new.get("memory_type", row["memory_type"]), new.get("temporal_nature", row["temporal_nature"])
        if kind == "context" and nature in LASTING and "temporal_nature" in new \
                and new.get("about", row["about"]) in ("owner", "contact"):
            new["memory_type"] = "fact"
        new = {k: val for k, val in new.items() if val != row.get(k)}
        if new:
            changes.append({"id": rid, "do": "fix", "set": new, "into": None,
                            "why": " ".join(str(v.get("why") or "").split())[:200]})
    return changes, refused


# ------------------------------------------------------------- the store --

async def apply_changes(changes: Sequence[Dict[str, Any]], rows: Sequence[Dict[str, Any]], *, stamp: datetime,
                        by: str = BY_TIDY, reviewed: Iterable[str] = ()) -> Dict[str, Any]:
    """Write a plan. One transaction: a row whose words changed since it was
    read is left as it is (and is not marked read). ``reviewed`` are the ids
    that were judged, changed or not. Returns the counts and what was skipped."""
    from sqlalchemy import select, text as sql

    from services.change_history import row_state
    from services.database import MemoryChangeModel, MemoryModel, async_session
    from services.memory_service import get_embedding
    from services.provenance_service import dump_source_ref, merge_source_ref, parse_source_ref

    read_as = {r["id"]: r for r in rows}
    embeddings = {c["id"]: get_embedding(c["set"]["content"]) for c in changes if c["set"].get("content")}
    out: Dict[str, Any] = {"fixed": 0, "merged": 0, "retired": 0, "skipped": []}
    async with async_session() as session:
        ids = {c["id"] for c in changes} | {c["into"] for c in changes if c.get("into")} | set(reviewed)
        found = {m.id: m for m in (await session.execute(
            select(MemoryModel).where(MemoryModel.id.in_(ids)).with_for_update())).scalars().all()} if ids else {}

        def moved(rid: str) -> bool:
            m, was = found.get(rid), read_as.get(rid)
            return m is None or was is None or m.content != was["content"] \
                or (m.valid_until is not None and m.valid_until <= stamp)

        gone = {rid for rid in ids if moved(rid)}  # before anything here is written
        for c in changes:
            rid, into = c["id"], c.get("into")
            if rid in gone or into in gone:
                out["skipped"].append(rid)
                continue
            m = found[rid]
            session.add(MemoryChangeModel(stamp=stamp, memory_id=rid, action=c["do"], into_id=into, by=by,
                                          why=c.get("why") or None, before_json=json.dumps(row_state(m), ensure_ascii=False),
                                          after=c["set"].get("content")))
            if c["do"] == "fix":
                for column, value in c["set"].items():
                    setattr(m, column, value)
                if rid in embeddings:
                    m.embedding = embeddings[rid]
                out["fixed"] += 1
                continue
            m.valid_until = stamp
            ref = parse_source_ref(m.source_ref)
            ref["tidied"] = {"stamp": stamp.isoformat(), "do": c["do"], "by": by, **({"into": into} if into else {})}
            m.source_ref = dump_source_ref(ref)
            if into:
                stays = found[into]
                stays.source_ref = merge_source_ref(stays.source_ref, _source_of(m.source_ref))
                # The people a row was about are found through the row that stays.
                await session.execute(sql(
                    "INSERT INTO entity_mentions (id, entity_id, memory_id, conversation_id, relationship, "
                    "context_snippet) SELECT gen_random_uuid()::text, e.entity_id, CAST(:into AS VARCHAR), "
                    "e.conversation_id, "
                    "e.relationship, e.context_snippet FROM entity_mentions e WHERE e.memory_id = :gone "
                    "AND NOT EXISTS (SELECT 1 FROM entity_mentions k WHERE k.memory_id = CAST(:into AS VARCHAR) "
                    "AND k.entity_id = e.entity_id)"), {"into": into, "gone": rid})
                out["merged"] += 1
            else:
                out["retired"] += 1
        skipped = set(out["skipped"])
        for rid in set(reviewed) | {c["id"] for c in changes}:
            if rid in found and rid not in skipped:
                found[rid].reviewed_at = stamp
        await session.commit()
    return out


def _source_of(source_ref: Optional[str]) -> Optional[str]:
    """A merged row's source without the note about its merging. Pure."""
    from services.provenance_service import dump_source_ref, parse_source_ref

    ref = parse_source_ref(source_ref)
    ref.pop("tidied", None)
    return dump_source_ref(ref)


async def revert(stamp: datetime) -> int:
    """Put back what one pass changed: a retired row lives again (with the
    horizon it had), a reworded one gets its old words unless someone reworded
    it since. Returns how many rows."""
    from sqlalchemy import select

    from services.database import MemoryChangeModel, MemoryModel, async_session
    from services.memory_service import get_embedding

    stamp = _naive(stamp)
    back = 0
    async with async_session() as session:
        changes = (await session.execute(select(MemoryChangeModel).where(MemoryChangeModel.stamp == stamp)
                                         .order_by(MemoryChangeModel.id.desc()))).scalars().all()
        for c in changes:
            m = await session.get(MemoryModel, c.memory_id)
            if m is None:
                continue
            was = json.loads(c.before_json)
            until = datetime.fromisoformat(was["valid_until"]) if was.get("valid_until") else None
            if c.action == "fix":
                if c.after is not None and m.content != c.after:
                    continue
                if c.after is not None:
                    m.content = was["content"]
                    m.embedding = get_embedding(was["content"])
                for column in ("memory_type", "temporal_nature", "origin", "about", "importance", "confidence"):
                    setattr(m, column, was[column])
                m.valid_until = until
            elif m.valid_until == stamp:
                m.valid_until = until
            else:
                continue
            m.reviewed_at = None
            await session.delete(c)
            back += 1
        await session.commit()
    return back


# ------------------------------------------------------------- the night --

async def load_rows(now: datetime, *, new_rows: int = NEW_ROWS, revisit: int = REVISIT_ROWS):
    """``(to_sort, around)``: the live rows nobody has read twice (oldest
    first), then those read longest ago, and for each the older live rows
    closest to it. Every row carries its ``embedding``."""
    from sqlalchemy import or_, select, text as sql

    from services.database import MemoryModel, async_session

    naive = _naive(now)
    live = or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > naive)
    kinds = MemoryModel.memory_type != "intention"
    async with async_session() as session:
        base = select(MemoryModel).where(live, kinds, MemoryModel.embedding.isnot(None))
        fresh = (await session.execute(base.where(MemoryModel.reviewed_at.is_(None))
                                       .order_by(MemoryModel.created_at).limit(new_rows))).scalars().all()
        again = (await session.execute(
            base.where(MemoryModel.reviewed_at < naive - timedelta(days=REVISIT_AFTER_DAYS))
            .order_by(MemoryModel.reviewed_at, MemoryModel.id).limit(revisit))).scalars().all() if revisit else []
        chosen = {m.id: {**row_of(m), "embedding": m.embedding} for m in list(fresh) + list(again)}
        near: Dict[str, List[str]] = {}
        for rid in chosen:
            hits = (await session.execute(sql(
                "SELECT m.id, 1 - (m.embedding <=> n.embedding) AS sim FROM memories m, memories n "
                "WHERE n.id = :rid AND m.id <> n.id AND m.embedding IS NOT NULL AND m.memory_type <> 'intention' "
                "AND (m.valid_until IS NULL OR m.valid_until > :now) ORDER BY sim DESC LIMIT :k"),
                {"rid": rid, "now": naive, "k": NEIGHBOURS})).all()
            near[rid] = [i for i, sim in hits if sim >= NEIGHBOUR_SIMILARITY]
        extra = {i for hits in near.values() for i in hits} - set(chosen)
        others = {m.id: {**row_of(m), "embedding": m.embedding} for m in (await session.execute(
            select(MemoryModel).where(MemoryModel.id.in_(extra)))).scalars().all()} if extra else {}
    return chosen, others, near


def batches(chosen: Dict[str, Dict[str, Any]], others: Dict[str, Dict[str, Any]], near: Dict[str, List[str]],
            *, max_rows: int = BATCH_ROWS, max_chars: int = BATCH_CHARS):
    """Rows to sort grouped by subject and packed into questions: ``[(rows,
    around)]``. Two rows are one subject when they are close, or share an
    older neighbour. A subject bigger than a question is split. Pure."""
    import numpy as np

    ids = list(chosen)
    parent = {i: i for i in ids}

    def root(i: str) -> str:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    if ids:
        m = np.array([np.asarray(chosen[i]["embedding"], dtype="float32") for i in ids])
        m /= np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)
        for a, b in zip(*np.where(np.triu(m @ m.T, 1) >= SUBJECT_SIMILARITY)):
            parent[root(ids[a])] = root(ids[b])
    owner: Dict[str, str] = {}
    for i in ids:
        for n in near.get(i, []):
            if n in chosen:
                parent[root(i)] = root(n)
            elif n in owner:
                parent[root(i)] = root(owner[n])
            else:
                owner[n] = i
    subjects: Dict[str, List[str]] = {}
    for i in ids:
        subjects.setdefault(root(i), []).append(i)

    out: List[Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]] = []
    rows: List[str] = []
    along: Dict[str, None] = {}

    def size(row_ids: Iterable[str]) -> int:
        return sum(len((chosen.get(i) or others[i])["content"]) + 80 for i in row_ids)

    def flush() -> None:
        if rows:
            out.append(([chosen[i] for i in rows], [others[i] for i in along]))
        rows.clear()
        along.clear()

    for subject in sorted(subjects.values(), key=lambda s: chosen[s[0]]["created_at"] or datetime.min):
        for start in range(0, len(subject), max_rows):
            part = subject[start:start + max_rows]
            brings = [n for i in part for n in near.get(i, []) if n in others]
            if rows and (len(rows) + len(part) > max_rows
                         or size(rows) + size(along) + size(part) + size(dict.fromkeys(brings)) > max_chars):
                flush()
            rows.extend(part)
            along.update(dict.fromkeys(brings))
    flush()
    return out


async def tidy(*, now: Optional[datetime] = None, llm: Any = None) -> Dict[str, Any]:
    """The night's pass. Returns ``{"looked", "fixed", "merged", "retired",
    "stamp"}`` for the nightly's ledger row (``detail.tidy``), empty when there
    was nothing to read. A question the model does not answer in shape leaves
    its rows unread for the next night. Never raises."""
    from services import about_owner, timezone_utils
    from services.json_parsing import parse_json_payload
    from services.message_text import content_text

    if not enabled():
        return {}
    now = now or timezone_utils.now_utc()
    try:
        chosen, others, near = await load_rows(now)
        if not chosen:
            return {}
        page = await about_owner.load_about_owner_page()
        if llm is None:
            from services import llm_utils

            # Judging what is true of the owner is the mind's work, not the cheap tier's.
            llm = llm_utils.build_background_llm(max_tokens=8000, route="mind")
    except Exception as exc:  # noqa: BLE001 — sleep goes on without it
        print(f"[tidy] could not start: {type(exc).__name__}: {exc}")
        return {}
    stamp = _naive(now)
    out: Dict[str, Any] = {"looked": 0, "fixed": 0, "merged": 0, "retired": 0, "refused": 0, "unanswered": 0}
    today = timezone_utils.format_local(now, "%A, %B %d, %Y")
    for rows, around in batches(chosen, others, near):
        try:
            answer = await llm.ainvoke(batch_prompt(rows, around, page=getattr(page, "content", "") or "", today=today))
            verdicts = parse_json_payload(content_text(getattr(answer, "content", answer)), expected="array",
                                          subsystem="memory_tidy")
            if verdicts is None:
                out["unanswered"] += len(rows)
                continue
            changes, refused = plan_changes(verdicts, [*rows, *around], now=now)
            done = await apply_changes(changes, [*rows, *around], stamp=stamp, reviewed=[r["id"] for r in rows])
        except Exception as exc:  # noqa: BLE001 — one question lost is not the night
            print(f"[tidy] a batch of {len(rows)} failed: {type(exc).__name__}: {exc}")
            out["unanswered"] += len(rows)
            continue
        out["looked"] += len(rows)
        out["refused"] += len(refused)
        for k in ("fixed", "merged", "retired"):
            out[k] += done[k]
        if refused:
            print(f"[tidy] refused: {'; '.join(refused[:12])}")
    out["stamp"] = stamp.isoformat() if out["fixed"] or out["merged"] or out["retired"] else None
    print(f"[tidy] {out}")
    return {k: v for k, v in out.items() if v or k not in ("refused", "unanswered")}
