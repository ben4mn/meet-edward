"""Pursuits — the I/O half. Logic is in ``pursuit_logic``.

A pursuit is a goal Edward works at over days: ``PursuitModel`` is the row,
``pursuit_logic`` decides the pacing, the stopping and the rendering, and this
module is the only place either touches the database.

The loop:

1. the ``*/5`` ``proactive_sweep`` calls :func:`sweep` — no model. It closes
   the pursuits that are out of deadline, budget or checks, and if any are due
   it asks for one ``pursuit`` wake for all of them;
2. that wake's pack carries each due pursuit with its whole log
   (``pursuit_logic.pack_lines``) — this is how he comes back to the thing
   rather than to a blank wake;
3. he works, then calls ``pursue(note=…, next_check_in_hours=…)`` or closes it.
   A pursuit he neither notes nor closes is simply asked again at its cadence,
   and :func:`note_check` has already counted the look, so a silent pursuit
   still burns toward its check limit.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func, select, update

from services import pursuit_logic as pl
from services.pursuit_logic import Pursuit, PursuitRefused
from services.owner import owner_name

# His own loops are his call (design decision);
# a number high enough never to be the reason he doesn't keep one.
MAX_ACTIVE = 100
WAKE_REASON = "pursuit"
CONVERSATION_ID = "edward-pursuits"


def _naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _utcnow() -> datetime:
    from services import timezone_utils  # the one clock

    return timezone_utils.now_utc()


def _notes(raw: Any) -> List[str]:
    try:
        out = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [str(n) for n in out] if isinstance(out, list) else []


def to_pursuit(row: Any) -> Pursuit:
    """A row as the pure layer sees it (aware UTC)."""
    return Pursuit(
        id=row.id,
        title=row.title,
        goal=row.goal,
        status=row.status,
        cadence_seconds=(pl.DEFAULT_CADENCE_SECONDS if row.cadence_seconds is None else int(row.cadence_seconds)),
        next_check_at=_aware(row.next_check_at),
        last_check_at=_aware(row.last_check_at),
        checks=int(row.checks or 0),
        max_checks=int(row.max_checks or pl.DEFAULT_MAX_CHECKS),
        budget_usd=float(row.budget_usd or pl.DEFAULT_BUDGET_USD),
        spent_usd=float(row.spent_usd or 0.0),
        deadline=_aware(row.deadline),
        notes=tuple(_notes(row.notes_json)),
        result=row.result,
        created_by=row.created_by or "owner",
        conversation_id=row.conversation_id,
        created_at=_aware(row.created_at),
        watch=_watch(getattr(row, "watch_json", None)),
        watch_churn=_churn(getattr(row, "watch_churn_json", None)),
        sources=tuple(pl.clean_sources(_json_list(getattr(row, "sources_json", None)))),
        counterparties=tuple(c for c in _json_list(getattr(row, "counterparties_json", None))
                             if isinstance(c, dict)),
        ceiling_usd=(None if getattr(row, "ceiling_usd", None) is None else float(row.ceiling_usd)),
        terms=getattr(row, "terms", None) or None,
        jobs=tuple(pl.clean_jobs(_json_list(getattr(row, "jobs_json", None)))),
        job_runs=_churn(getattr(row, "job_runs_json", None)),
        owner="edward" if getattr(row, "owner", None) == "edward" else "owner",
        closed_at=_aware(getattr(row, "closed_at", None)),
        finds=tuple(f for f in _json_list(getattr(row, "finds_json", None)) if isinstance(f, dict)),
        closed_by=getattr(row, "closed_by", None) or None,
        last_told_at=_aware(getattr(row, "last_told_at", None)),
        resume_at=_aware(getattr(row, "resume_at", None)),
        waiting_on_owner=_waiting(getattr(row, "waiting_json", None)),
        updates=getattr(row, "updates", None) or None,
        next_step=getattr(row, "next_step", None) or None,
    )


def _waiting(raw: Any) -> Optional[Dict[str, Any]]:
    """The open question, or None."""
    out = _churn(raw)
    return out if out and str(out.get("question") or "").strip() else None


def _json_list(raw: Any) -> list:
    try:
        out = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return out if isinstance(out, list) else []


def _watch(raw: Any) -> Optional[Dict[str, Any]]:
    from services.watch_logic import clean_watch

    return clean_watch(raw) if raw else None


def _churn(raw: Any) -> Optional[Dict[str, Any]]:
    try:
        out = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return out if isinstance(out, dict) else None


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso_z(dt: Optional[datetime]) -> Optional[str]:
    """Z-suffixed UTC, like the rest of the API — ``isoformat()`` on an aware
    datetime writes ``+00:00``, and the frontend and the Swift app both
    document Z (``lib/time.ts::parseIso``)."""
    if dt is None:
        return None
    return _aware(dt).astimezone(timezone.utc).replace(tzinfo=None).isoformat() + "Z"


def public(p: Pursuit, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The shape the API and the Swift app read."""
    now = now or _utcnow()
    card = pl.today_card(p, now)
    card.update({
        "created_by": p.created_by,
        "cadence_seconds": p.cadence_seconds,
        "notes": list(p.notes),
        "deadline": _iso_z(p.deadline),
        "next_check_at": _iso_z(p.next_check_at),
        "created_at": _iso_z(p.created_at),
        "watch": p.watch,
        # A goal-pursuit's errand; empty on a reply-watcher.
        "sources": list(p.sources),
        "counterparties": [dict(c) for c in p.counterparties],
        "ceiling_usd": p.ceiling_usd,
        "terms": p.terms,
        "jobs": list(p.jobs),
        "job_runs": dict(p.job_runs or {}),
        "owner": p.owner,
        "closed_at": _iso_z(p.closed_at),
        "last_check_at": _iso_z(p.last_check_at),
        # A hunt's finds, newest last; the owner's page shows them.
        "finds": [dict(f) for f in p.finds],
        # Who closed it and when the owner last heard.
        "closed_by": p.closed_by,
        "last_told_at": _iso_z(p.last_told_at),
        # A pause with an end: when the sweep resumes it.
        "resume_at": _iso_z(p.resume_at),
        # "paused_until" is on the card itself since .
        # How often the owner wants to hear; None when he said nothing.
        "updates": p.updates,
    })
    if p.status not in pl.OPEN_STATUSES:
        card["waiting_on_owner"] = None  # a closed task waits on nobody
    return card


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


async def list_pursuits(statuses: Sequence[str] = pl.OPEN_STATUSES,
                        limit: int = 50) -> List[Pursuit]:
    from services.database import PursuitModel, async_session

    async with async_session() as s:
        q = select(PursuitModel).order_by(PursuitModel.created_at.desc()).limit(max(1, limit))
        if statuses:
            q = q.where(PursuitModel.status.in_(tuple(statuses)))
        rows = (await s.execute(q)).scalars().all()
    return [to_pursuit(r) for r in rows]


async def recent_own_closed(days: int = 30, limit: int = 5,
                            now: Optional[datetime] = None) -> List[Pursuit]:
    """His own goals finished or given up in the last ``days``, newest
    first — "what you made lately" in a free wake's pack."""
    from services.database import PursuitModel, async_session

    since = _naive((now or _utcnow()) - timedelta(days=days))
    async with async_session() as s:
        rows = (await s.execute(
            select(PursuitModel).where(PursuitModel.owner == "edward",
                                       PursuitModel.status.in_(pl.CLOSED_STATUSES),
                                       PursuitModel.closed_at >= since)
            .order_by(PursuitModel.closed_at.desc()).limit(max(1, limit)))).scalars().all()
    return [to_pursuit(r) for r in rows]


async def recent_closed(days: int = 2, limit: int = 20, now: Optional[datetime] = None,
                        owner: Optional[str] = None) -> List[Pursuit]:
    """Pursuits finished or given up in the last ``days``, newest first;
    ``owner`` keeps only the owner's (``owner``) or his own (``edward``). Today's
    "What I did"."""
    from services.database import PursuitModel, async_session

    since = _naive((now or _utcnow()) - timedelta(days=days))
    async with async_session() as s:
        q = (select(PursuitModel).where(PursuitModel.status.in_(pl.CLOSED_STATUSES),
                                        PursuitModel.closed_at >= since)
             .order_by(PursuitModel.closed_at.desc()).limit(max(1, limit)))
        rows = (await s.execute(q)).scalars().all()
    out = [to_pursuit(r) for r in rows]
    if owner is not None:
        out = [p for p in out if p.owner == owner]
    return out


async def get(pursuit_id: str) -> Optional[Pursuit]:
    from services.database import PursuitModel, async_session

    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == str(pursuit_id)))).scalar_one_or_none()
    return to_pursuit(row) if row is not None else None


async def summary_line(now: Optional[datetime] = None) -> Optional[str]:
    """One line for a glanceable surface. Never raises."""
    try:
        return pl.summary_line(await list_pursuits(), now or _utcnow())
    except Exception as exc:  # noqa: BLE001 — a surface line is never worth a 500
        print(f"[pursuit] summary unavailable: {exc}")
        return None


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


async def start(*, title: str, goal: str, cadence_seconds: Any = None, budget_usd: Any = None,
                deadline: Optional[datetime] = None, created_by: str = "owner",
                conversation_id: Optional[str] = None, first_check_now: bool = True,
                watch: Any = None, sources: Any = None, ceiling_usd: Any = None,
                terms: Any = None, owner: str = "owner", updates: Any = None, next_step: Any = None,
                asked_at: Optional[datetime] = None) -> Pursuit:
    """Open a pursuit (``owner="edward"``: a goal of his own; ``asked_at``: when the owner asked for what
    the wake that opens it does, kept on its ledger row for ``errands``). Raises
    ``PursuitRefused`` for a missing title or goal, and when he already has ``MAX_ACTIVE`` running — a dozen half-watched
    things is how a pursuit stops meaning anything."""
    import uuid

    from services.database import PursuitModel, async_session

    clean = dict(title=pl.clean_title(title), goal=pl.clean_goal(goal))
    open_now = await list_pursuits(statuses=("active",), limit=MAX_ACTIVE + 1)
    if len(open_now) >= MAX_ACTIVE:
        raise PursuitRefused(
            f"you are already working on {len(open_now)} things ({MAX_ACTIVE} is the limit). "
            "Finish or give up on one first — `pursue(action=\"list\")` shows them.")
    from services.watch_logic import clean_watch

    watched = clean_watch(watch)
    # A loop that watches and names no cadence looks only when what it
    # watches arrives.
    no_cadence = watched is not None and cadence_seconds is None
    cadence = pl.NO_CADENCE if no_cadence else pl.clean_cadence(cadence_seconds)
    now = _utcnow()
    row = PursuitModel(
        id=str(uuid.uuid4()),
        created_at=_naive(now),
        created_by="edward" if str(created_by) == "edward" else "owner",
        title=clean["title"],
        goal=clean["goal"],
        status="active",
        cadence_seconds=cadence,
        # A new pursuit is looked at on the next sweep unless told otherwise:
        # The owner asking for something tracked wants the first number today.
        next_check_at=(None if no_cadence else
                       _naive(now if first_check_now else now + timedelta(seconds=cadence))),
        checks=0,
        max_checks=pl.DEFAULT_MAX_CHECKS,
        budget_usd=pl.clean_budget(budget_usd),
        spent_usd=0.0,
        deadline=_naive(deadline),
        notes_json="[]",
        conversation_id=conversation_id,
        watch_json=json.dumps(watched) if watched else None,
        sources_json=json.dumps(pl.clean_sources(sources)) if pl.clean_sources(sources) else None,
        ceiling_usd=pl.clean_ceiling(ceiling_usd),
        terms=pl.clean_terms(terms),
        owner="edward" if str(owner) == "edward" else "owner",
        updates=pl.clean_updates(updates),
        next_step=pl.clean_next_step(next_step),
    )
    async with async_session() as s:
        s.add(row)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    print(f"[pursuit] started {out.id} {out.title!r} "
          f"{'on what it watches' if no_cadence else f'every {cadence // 3600 or 1}h'}, ${out.budget_usd:.2f}")
    await _ledger("started", out, ("on what it watches" if no_cadence else f"every {cadence // 60}m")
                  + f", ${out.budget_usd:.2f}", asked_at=asked_at)
    await _snapshot()
    return out


async def set_watch(pursuit_id: str, watch: Any, *, now: Optional[datetime] = None) -> Pursuit:
    """Replace what a loop watches (an empty watch clears it)."""
    from services.database import PursuitModel, async_session
    from services.watch_logic import clean_watch

    now = now or _utcnow()
    watched = clean_watch(watch)
    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == str(pursuit_id)))).scalar_one_or_none()
        if row is None:
            raise PursuitRefused(f"no pursuit with id {pursuit_id}")
        row.watch_json = json.dumps(watched) if watched else None
        if not watched and int(row.cadence_seconds or 0) == pl.NO_CADENCE:
            # Nothing to watch and no cadence would never look again.
            row.cadence_seconds = pl.DEFAULT_CADENCE_SECONDS
            row.next_check_at = _naive(now + timedelta(seconds=pl.DEFAULT_CADENCE_SECONDS))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _snapshot()
    return out


async def _row(s: Any, pursuit_id: str) -> Any:
    from services.database import PursuitModel

    row = (await s.execute(select(PursuitModel).where(PursuitModel.id == str(pursuit_id)))).scalar_one_or_none()
    if row is None:
        raise PursuitRefused(f"no pursuit with id {pursuit_id}")
    return row


async def set_terms(pursuit_id: str, *, sources: Any = None, ceiling_usd: Any = None, terms: Any = None,
                    add_sources: Any = None, updates: Any = None, now: Optional[datetime] = None) -> Pursuit:
    """Change a goal-pursuit's sources (``sources`` replaces them as given;
    ``add_sources`` adds to them, ), the owner's ceiling or his terms.
    Whatever is not given is left alone; a change goes on the log with the
    whole list, because the log is what he reads next time."""
    from services.database import async_session

    now = now or _utcnow()
    changed: List[str] = []
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        if sources is not None or add_sources is not None:
            base = (pl.clean_sources(sources) if sources is not None
                    else pl.clean_sources(_json_list(row.sources_json)))
            got = pl.clean_sources(base + (pl.clean_sources(add_sources) if add_sources is not None else []))
            row.sources_json = json.dumps(got) if got else None
            changed.append("sources: " + ("; ".join(got) or "none"))
        if ceiling_usd is not None:
            row.ceiling_usd = pl.clean_ceiling(ceiling_usd)
            changed.append(f"ceiling: {'$%g' % row.ceiling_usd if row.ceiling_usd is not None else 'none'}")
        if terms is not None:
            row.terms = pl.clean_terms(terms)
            changed.append(f"terms: {row.terms or 'none'}")
        if updates is not None:
            # How often the owner wants to hear; "" clears it.
            row.updates = pl.clean_updates(updates)
            changed.append(f"updates: {row.updates or f'{owner_name()} did not say'}")
        if changed:
            row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), "(set) " + "; ".join(changed), now))
            row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    if changed:
        await _snapshot()
    return out


def _usd(v: float) -> str:
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"


async def extend(pursuit_id: str, *, budget_usd: Any = None, deadline: Optional[datetime] = None,
                 now: Optional[datetime] = None) -> tuple:
    """Raise (or set) the budget and move the deadline: extending is
    his call. Returns ``(pursuit, changes)``; each change also goes on the
    log as "(extended) …", so the next look and the owner's page see it. No cap
    on the budget."""
    from services.database import async_session

    now = now or _utcnow()
    changes: List[str] = []
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        if budget_usd is not None:
            before = float(row.budget_usd or pl.DEFAULT_BUDGET_USD)
            try:
                asked = float(budget_usd)
            except (TypeError, ValueError):
                asked = before
            after = pl.clean_budget(asked, default=before)
            if after != before:
                row.budget_usd = after
                changes.append(f"budget {_usd(before)} → {_usd(after)}")
        if deadline is not None:
            before_d = _aware(row.deadline)
            row.deadline = _naive(deadline)
            was = pl.day_label(before_d) if before_d else "none"
            changes.append(f"deadline {was} → {pl.day_label(deadline)}")
        if changes:
            row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json),
                                                       "(extended) " + "; ".join(changes), now))
            row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    if changes:
        await _snapshot()
    return out, changes


async def update_counterparty(pursuit_id: str, counterparty: Any, *,
                              now: Optional[datetime] = None) -> tuple:
    """Add or move one counterparty of an errand: who, the channel,
    the last offer, the state. Returns ``(pursuit, counterparty, log_line)``;
    the line also goes on the log. An offer over the owner's ceiling is recorded
    as over it — a fact for him, never a refusal."""
    from services.database import async_session

    now = now or _utcnow()
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        before = [c for c in _json_list(row.counterparties_json) if isinstance(c, dict)]
        after, line = pl.upsert_counterparty(before, counterparty, now, ceiling_usd=row.ceiling_usd)
        row.counterparties_json = json.dumps(after)
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), line, now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    name = str((counterparty or {}).get("name", "") if isinstance(counterparty, dict) else "").casefold()
    one = next((c for c in out.counterparties if str(c.get("name", "")).casefold() == name),
               out.counterparties[-1] if out.counterparties else {})
    await _snapshot()
    return out, one, line


async def link_contact(pursuit_id: str, counterparty: Dict[str, Any], line: str, *,
                       chats: Sequence[str] = (), email_from: Sequence[str] = (), who: Sequence[str] = (),
                       now: Optional[datetime] = None) -> Pursuit:
    """A call or a message he made for this pursuit: the counterparty
    upserted, one log line (his send, in parentheses so it never reads as a
    line of his own), and the recipient's chat or address added to the
    watch so the reply wakes it. One transaction. Refused on a closed one."""
    from services.database import async_session
    from services.watch_logic import clean_watch

    now = now or _utcnow()
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        if row.status in pl.CLOSED_STATUSES:
            raise PursuitRefused(f"[{row.id}] {row.title} is {row.status}")
        before = [c for c in _json_list(row.counterparties_json) if isinstance(c, dict)]
        after, _x = pl.upsert_counterparty(before, counterparty, now, ceiling_usd=row.ceiling_usd)
        row.counterparties_json = json.dumps(after)
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), line, now))
        if chats or email_from or who:
            watch = dict(_watch(getattr(row, "watch_json", None)) or {})
            for key, vals in (("chats", chats), ("email_from", email_from), ("who", who)):
                if vals:
                    watch[key] = list(watch.get(key) or []) + [str(v) for v in vals if v]
            cleaned = clean_watch(watch)
            if cleaned:
                row.watch_json = json.dumps(cleaned)
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _snapshot()
    return out


async def record_find(pursuit_id: str, find: Any, *, now: Optional[datetime] = None) -> tuple:
    """Put one find on a hunt: the owner's page shows it, the log
    gets its line, the pack shows it next time. The same link again updates
    it. Returns ``(pursuit, find, log_line, fresh)``."""
    from services.database import async_session

    now = now or _utcnow()
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        before = [f for f in _json_list(getattr(row, "finds_json", None)) if isinstance(f, dict)]
        after, line, fresh = pl.upsert_find(before, find, now, ceiling_usd=row.ceiling_usd)
        row.finds_json = json.dumps(after)
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), line, now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    key = pl.find_key(pl._web_url((find or {}).get("url")) if isinstance(find, dict) else None,
                      str((find or {}).get("title") or "") if isinstance(find, dict) else str(find or ""))
    one = next((f for f in out.finds if f.get("key") == key), out.finds[-1] if out.finds else {})
    await _snapshot()
    return out, one, line, fresh


async def set_find_state(pursuit_id: str, key: str, state: str, *, by: str = "owner",
                         now: Optional[datetime] = None) -> Pursuit:
    """The owner passes on a find (or takes the pass back): the state moves and the
    log says so — what he passes on is what the next look learns from."""
    from services.database import async_session

    now = now or _utcnow()
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        before = [f for f in _json_list(getattr(row, "finds_json", None)) if isinstance(f, dict)]
        after, f = pl.set_find_state(before, key, state, now)
        row.finds_json = json.dumps(after)
        who = f"{owner_name()}" if by == "owner" else "Edward"
        what = {"dismissed": f"{who} passed on", "new": f"{who} took back the pass on"}.get(f["state"],
                                                                                         f"{who} marked {f['state']}:")
        price = f" ({f['price']})" if f.get("price") else ""
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), f"{what} {f['title']}{price}", now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _snapshot()
    return out


async def attach_job(pursuit_id: str, job_id: str, *, now: Optional[datetime] = None) -> Pursuit:
    """Make a script job (``schedule(add, kind="script")``) this pursuit's
    own: its id goes on ``jobs_json`` and the job's ``loop`` points
    here, so what it prints lands on this log and wakes him with it."""
    from services.database import ScheduledEventModel, async_session

    now = now or _utcnow()
    job_id = str(job_id or "").strip()
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        ev = (await s.execute(select(ScheduledEventModel)
                              .where(ScheduledEventModel.id == job_id))).scalar_one_or_none()
        if ev is None:
            raise PursuitRefused(f"no scheduled job with id {job_id!r} — `schedule(action=\"list\")` shows them")
        try:
            meta = json.loads(ev.event_metadata or "{}")
        except (TypeError, ValueError):
            meta = {}
        meta = meta if isinstance(meta, dict) else {}
        if meta.get("type") != "script_job":
            raise PursuitRefused(
                f"event {job_id} is not a script job ({ev.description[:80]!r}); "
                "`schedule(action=\"add\", kind=\"script\", what=<command>, repeat=<cron>, loop=<id>)` makes one")
        if ev.status in ("cancelled", "completed", "failed"):
            raise PursuitRefused(f"script job {job_id} is {ev.status}; schedule a new one")
        jobs = pl.clean_jobs(_json_list(row.jobs_json))
        fresh = job_id not in jobs
        if meta.get("loop") != row.id:
            meta["loop"] = row.id
            ev.event_metadata = json.dumps(meta)
            ev.updated_at = _naive(now)
        if fresh:
            row.jobs_json = json.dumps(pl.clean_jobs(jobs + [job_id]))
            command = " ".join(str(meta.get("command") or ev.description or "").split())[:120]
            row.notes_json = json.dumps(pl.append_note(
                _notes(row.notes_json), f"(job attached) {job_id}: {command}", now))
            row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _snapshot()
    return out


async def live_jobs(p: Pursuit) -> List[Dict[str, Any]]:
    """The script jobs this pursuit owns that are still scheduled:
    ``{id, command, repeat}`` each."""
    from services.database import ScheduledEventModel, async_session

    if not p.jobs:
        return []
    async with async_session() as s:
        rows = (await s.execute(select(ScheduledEventModel).where(
            ScheduledEventModel.id.in_(list(p.jobs)),
            ScheduledEventModel.status.in_(["pending", "processing"])))).scalars().all()
    out = []
    for ev in rows:
        try:
            meta = json.loads(ev.event_metadata or "{}")
        except (TypeError, ValueError):
            meta = {}
        if (meta or {}).get("loop") != p.id:
            continue  # let go of when the task ended (``errands.stop``): on its own now
        command = " ".join(str((meta or {}).get("command") or ev.description or "").split())[:120]
        out.append({"id": ev.id, "command": command, "repeat": ev.recurrence_pattern})
    order = {j: i for i, j in enumerate(p.jobs)}
    return sorted(out, key=lambda j: order.get(j["id"], 0))


def jobs_phrase(jobs: Sequence[Dict[str, Any]]) -> str:
    return ", ".join(f"{j['id']} ({j['command']}" + (f", {j['repeat']}" if j.get("repeat") else "") + ")"
                     for j in jobs)


async def _close_jobs(p: Pursuit, *, stop: bool, now: datetime) -> Pursuit:
    """On a close: cancel the live owned jobs (``stop``) or leave them, and
    write which on the log either way. Never raises."""
    try:
        jobs = await live_jobs(p)
        if not jobs:
            return p
        if stop:
            from services import scheduled_events_service as ses

            stopped = [j for j in jobs if await ses.cancel_event(j["id"])]
            line = f"(jobs) stopped {jobs_phrase(stopped)}" if stopped else ""
        else:
            line = (f"(jobs) still running: {jobs_phrase(jobs)} — a change in what they print still wakes you; "
                    "`schedule(action=\"cancel\")` stops one")
        if line:
            return await append_line(p.id, line, now=now)
    except Exception as exc:  # noqa: BLE001 — the close itself already happened
        print(f"[pursuit] could not settle the jobs of {p.id}: {exc}")
    return p


async def record_job_run(pursuit_id: str, job_id: str, *, output: Any, exit_code: Any,
                         label: Any = None, now: Optional[datetime] = None) -> tuple:
    """One run of a script job this pursuit owns. Returns
    ``(pursuit, changed)``, or ``(None, False)`` when there is no such
    pursuit. Every run is counted (``pursuit_logic.record_job_run``); only a
    changed output goes on the log, and then an active pursuit is due at
    once. The job joins ``jobs_json`` if it was not on it."""
    from services.database import async_session

    now = now or _utcnow()
    async with async_session() as s:
        try:
            row = await _row(s, pursuit_id)
        except PursuitRefused:
            return None, False
        runs, changed = pl.record_job_run(_churn(row.job_runs_json), str(job_id), output=output,
                                          exit_code=exit_code, now=now, label=label)
        row.job_runs_json = json.dumps(runs)
        jobs = pl.clean_jobs(_json_list(row.jobs_json))
        if str(job_id) not in jobs:
            row.jobs_json = json.dumps(pl.clean_jobs(jobs + [str(job_id)]))
        if changed:
            first = " ".join(str(output or "").split())[:240] or "(no output)"
            row.notes_json = json.dumps(pl.append_note(
                _notes(row.notes_json), f"(job {job_id}, exit {runs[str(job_id)].get('exit', 0)}, changed) {first}",
                now))
            if row.status == "active":
                row.next_check_at = _naive(now)
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _snapshot()
    return out, changed


async def _snapshot() -> None:
    """Keep ``edward loops``' snapshot current. Never raises."""
    try:
        from services import spool_service

        await spool_service.write_snapshot()
    except Exception as exc:  # noqa: BLE001
        print(f"[pursuit] snapshot failed (non-fatal): {exc}")


# How long after a look the wake that looked may start its turn and still be
# charged to it: pack, lock and the first call take seconds, a wait behind
# another pursuit wake at most that wake's timeout (an hour).
WAKE_START_WINDOW = timedelta(hours=2)


async def _wake_cost(s: Any, since: Optional[datetime], until: datetime) -> float:
    """What the wake that followed a look at ``since`` cost: the ``llm_calls``
    rows of the first turn in the pursuits thread that began at or after
    ``since`` (and before ``until`` and the start window). 0.0 when no such
    turn ran — a wake that crashed before its turn spent nothing."""
    from sqlalchemy import text

    if since is None:
        return 0.0
    since = _naive(since)
    until = min(_naive(until), since + WAKE_START_WINDOW)
    if until <= since:
        return 0.0
    row = (await s.execute(text(
        "WITH turns AS ("
        "  SELECT turn_id, MIN(created_at) AS began FROM llm_calls"
        "  WHERE conversation_id = :cid AND turn_id IS NOT NULL AND created_at >= :since"
        "  GROUP BY turn_id)"
        " SELECT COALESCE(SUM(c.cost_usd), 0) FROM llm_calls c"
        " WHERE c.conversation_id = :cid AND c.turn_id = ("
        "   SELECT turn_id FROM turns WHERE began < :until ORDER BY began LIMIT 1)"),
        {"cid": CONVERSATION_ID, "since": since, "until": until})).first()
    return float(row[0] or 0.0) if row else 0.0


async def _settle(s: Any, row: Any, now: datetime) -> float:
    """This pursuit's share of the wake after its last look. Never raises:
    a ledger it cannot read charges nothing rather than losing the look."""
    try:
        cost = await _wake_cost(s, row.last_check_at, now)
    except Exception as exc:  # noqa: BLE001
        print(f"[pursuit] could not read the wake's cost for {row.id}: {exc}")
        return 0.0
    return pl.wake_share(cost, row.look_share)


async def note_check(pursuit_id: str, *, spent_usd: float = 0.0,
                     now: Optional[datetime] = None) -> None:
    """Count a look at this pursuit, before the wake runs. Counted up front
    on purpose: a wake that crashes, times out or says nothing has still
    spent a look, so a pursuit that never progresses runs out of checks
    instead of looping forever.

    The look also settles the previous one: this pursuit's share of
    what the wake after its last look cost, from ``llm_calls``, so callers
    pass nothing and the budget bites."""
    from services.database import PursuitModel, async_session

    now = now or _utcnow()
    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == str(pursuit_id)))).scalar_one_or_none()
        if row is None:
            return
        charged = await _settle(s, row, now)
        row.checks = int(row.checks or 0) + 1
        row.last_check_at = _naive(now)
        # The look moves the next one: a cadenced loop is next due at
        # its cadence, one with no cadence when what it watches brings
        # something in. A note he writes in the wake sets it again.
        row.next_check_at = _naive(pl.schedule_next(to_pursuit(row), now))
        row.spent_usd = float(row.spent_usd or 0.0) + max(0.0, float(spent_usd or 0.0)) + charged
        row.updated_at = _naive(now)
        await s.flush()
        # Every pursuit looked at in this wake carries the same stamp; each
        # one's share is how many there are (converges as the wake counts).
        await s.execute(
            update(PursuitModel).where(PursuitModel.last_check_at == _naive(now)).values(
                look_share=select(func.count()).select_from(PursuitModel)
                .where(PursuitModel.last_check_at == _naive(now)).scalar_subquery()))
        await s.commit()


async def add_note(pursuit_id: str, note: str, *, next_check_in_seconds: Any = None,
                   spent_usd: float = 0.0, now: Optional[datetime] = None, next_step: Any = None) -> Pursuit:
    """His own line on the log, and when to look again. ``next_step``:
    what he does next; "" clears it, None leaves it."""
    from services.database import PursuitModel, async_session

    now = now or _utcnow()
    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == str(pursuit_id)))).scalar_one_or_none()
        if row is None:
            raise PursuitRefused(f"no pursuit with id {pursuit_id}")
        notes = pl.append_note(_notes(row.notes_json), note, now)
        row.notes_json = json.dumps(notes)
        # What came in since he looked (a long job of his is over) made it due,
        # and no wake starts while this one runs: it stays due.
        # A look that only took longer than his cadence is no such thing.
        looked, due = row.last_check_at or row.created_at, row.next_check_at
        came_in = (due is not None and looked < due <= _naive(now)
                   and due != _naive(pl.schedule_next(to_pursuit(row), looked)))
        if int(row.cadence_seconds or 0) == pl.NO_CADENCE:
            # A loop with no cadence keeps none: a next look he names is one
            # look; otherwise it waits for what it watches, and a look already
            # booked for later stays booked (a note must not wipe
            # the look before a cancel-by date).
            nxt = (now + timedelta(seconds=pl.clean_cadence(next_check_in_seconds))
                   if next_check_in_seconds is not None else due if due is not None and due > _naive(now) else None)
        else:
            if next_check_in_seconds is not None:
                row.cadence_seconds = pl.clean_cadence(next_check_in_seconds, default=row.cadence_seconds)
            nxt = pl.schedule_next(to_pursuit(row), now, row.cadence_seconds)
        if not came_in:
            row.next_check_at = _naive(nxt)
        row.spent_usd = float(row.spent_usd or 0.0) + max(0.0, float(spent_usd or 0.0))
        if next_step is not None:
            row.next_step = pl.clean_next_step(next_step)
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _snapshot()
    return out


async def append_line(pursuit_id: str, line: str, *, look_now: bool = False,
                      now: Optional[datetime] = None, check_at: Optional[datetime] = None,
                      churn: Optional[Dict[str, Any]] = None, max_chars: int = pl.MAX_NOTE_CHARS) -> Pursuit:
    """A line on a loop's log that is not his own look — what a script of
    his logged, or evidence a watch brought in. His cadence is
    left alone; ``look_now`` makes the loop due at once, so the sweep wakes
    him on it; ``check_at`` makes it due no later than then (a watch's
    batched matches, ); ``churn`` replaces the watch's churn state;
    ``max_chars`` lets a coding session's answer in whole."""
    from services.database import PursuitModel, async_session

    now = now or _utcnow()
    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == str(pursuit_id)))).scalar_one_or_none()
        if row is None:
            raise PursuitRefused(f"no pursuit with id {pursuit_id}")
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), line, now, max_chars))
        if look_now and row.status == "active":
            row.next_check_at = _naive(now)
        elif check_at is not None and row.status == "active":
            due = _naive(check_at)
            row.next_check_at = due if row.next_check_at is None else min(row.next_check_at, due)
        if churn is not None:
            row.watch_churn_json = json.dumps(churn)
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _snapshot()
    return out


async def close(pursuit_id: str, *, status: str, result: Optional[str] = None,
                by: str = "edward", now: Optional[datetime] = None, jobs: Optional[str] = None) -> Pursuit:
    """Finish a pursuit. ``done`` (the goal is met) or ``given_up`` (it cannot
    be) — never a delete: the log is what he learns from.

    A wake may not close one of the owner's pursuits as ``done`` without a result
    to show for it; the owner's own close may say nothing.

    The script jobs it owns are his call, never a silent cancel or a
    silent orphan: ``jobs="stop"`` cancels the live ones, anything else
    leaves them running; either way the log says which (``live_jobs`` tells
    the caller)."""
    from services.database import PursuitModel, async_session

    if status not in pl.CLOSED_STATUSES and status not in ("active", "paused"):
        raise PursuitRefused(f"a pursuit is {' or '.join(pl.STATUSES)}, not {status!r}")
    now = now or _utcnow()
    text = " ".join(str(result or "").split())[:2_000]
    async with async_session() as s:
        row = (await s.execute(select(PursuitModel).where(PursuitModel.id == str(pursuit_id)))).scalar_one_or_none()
        if row is None:
            raise PursuitRefused(f"no pursuit with id {pursuit_id}")
        # The owner's pursuit (``owner``, the tool starts every one as
        # ``created_by="edward"``, so that column never said whose it was).
        if (status == "done" and by != "owner" and (getattr(row, "owner", None) or "owner") == "owner" and not text):
            raise PursuitRefused(
                "say what came of it: `pursue(action=\"done\", id=…, result=\"…\")`. "
                f"{owner_name()} asked for this one, so closing it silently tells them nothing.")
        if status in pl.CLOSED_STATUSES and row.status not in pl.CLOSED_STATUSES:
            # The wake after the last look is charged here, never again.
            row.spent_usd = float(row.spent_usd or 0.0) + await _settle(s, row, now)
        row.status = status
        if status in pl.CLOSED_STATUSES:
            row.closed_at = _naive(now)
            row.next_check_at = None
            asked, row.waiting_json = _waiting(row.waiting_json), None  # nothing waits on the owner any more
            # Who stopped it (/): the owner, a wake of his, or the sweep.
            row.closed_by = by if by in ("owner", "edward", "sweep") else "edward"
        elif status == "active":
            row.closed_by = None
            row.resume_at = None
            if row.next_check_at is None:
                row.next_check_at = _naive(now)
        if text:
            row.result = text
        if by == "owner" and status in pl.CLOSED_STATUSES:
            # The owner's word, on the log as his — never "I gave up".
            said = (f"{owner_name()}: {text}" if text else
                    f"{owner_name()} marked it done." if status == "done" else f"{owner_name()} stopped it.")
            row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), f"({status}) {said}", now))
        elif text:
            row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), f"({status}) {text}", now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    if status in pl.CLOSED_STATUSES and out.jobs:
        # The owner's stop stops its jobs unless he keeps them; his own
        # close is his call.
        flag = str(jobs or "").strip().lower()
        out = await _close_jobs(out, stop=flag == "stop" or (by == "owner" and flag != "keep"), now=now)
    if status in pl.CLOSED_STATUSES:
        from services import notes_service

        try:  # and its question leaves Today; not one the owner has just been left with the news that it ended
            if by == "owner":
                await notes_service.resolve_for_pursuit(out.id)
            elif asked:
                await notes_service.resolve_for_pursuit(out.id, notes_service.BY_EDWARD, question=asked["question"])
        except Exception as exc:  # noqa: BLE001 — the close itself already happened
            print(f"[pursuit] could not take the question off Today for {out.id}: {exc}")
    print(f"[pursuit] {status} {out.id} {out.title!r} by {by}: {text[:80] or '(no result)'}")
    await _ledger(status, out, text[:200], by=by)
    await _snapshot()
    return out


async def pause(pursuit_id: str, *, until: Optional[datetime] = None, by: str = "edward",
                now: Optional[datetime] = None) -> Pursuit:
    """Pause a pursuit, until a time or open-ended: ``resume_at`` is
    when the sweep makes it active again. The log says which."""
    from services.database import async_session

    now = now or _utcnow()
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        if row.status in pl.CLOSED_STATUSES:
            raise PursuitRefused(f"[{row.id}] {row.title} is {row.status}; `pursue(action=\"resume\")` first")
        row.status = "paused"
        row.resume_at = _naive(until)
        who = f"{owner_name()}: " if by == "owner" else ""
        line = f"(paused) {who}until {pl.day_label(until)}" if until else f"(paused) {who}until resumed"
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), line, now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _ledger("paused", out, line, by=by)
    await _snapshot()
    return out


async def resume_due(now: Optional[datetime] = None) -> List[Pursuit]:
    """The sweep's half of a pause with an end: each paused pursuit
    whose ``resume_at`` has come is active again and due now."""
    from services.database import PursuitModel, async_session

    now = now or _utcnow()
    out: List[Pursuit] = []
    async with async_session() as s:
        rows = (await s.execute(select(PursuitModel).where(
            PursuitModel.status == "paused", PursuitModel.resume_at.isnot(None),
            PursuitModel.resume_at <= _naive(now)))).scalars().all()
        for row in rows:
            was = pl.day_label(_aware(row.resume_at))
            row.status = "active"
            row.resume_at = None
            row.next_check_at = _naive(now)
            row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json),
                                                       f"(resumed) the pause until {was} is over", now))
            row.updated_at = _naive(now)
            out.append(row)
        await s.commit()
        out = [to_pursuit(r) for r in out]
    for p in out:
        print(f"[pursuit] resumed {p.id} {p.title!r}")
        await _ledger("resumed", p, "the pause is over")
    if out:
        await _snapshot()
    return out


async def _ledger(outcome: str, p: Pursuit, reason: str = "", by: Optional[str] = None,
                  asked_at: Optional[datetime] = None) -> None:
    try:
        from services.event_ledger import record_event_now

        detail = {"title": p.title, "checks": p.checks, "spent_usd": round(p.spent_usd, 4)}
        if by:
            detail["by"] = by  # who closed it (owner / edward / sweep)
        if asked_at:
            detail["asked_at"] = asked_at.isoformat()
        await record_event_now(kind="pursuit", source=p.created_by, outcome=outcome,
                               reason=reason or p.title, ref_id=p.id, detail=detail)
    except Exception as exc:  # noqa: BLE001 — a ledger row is never worth the write
        print(f"[pursuit] ledger row failed (non-fatal): {exc}")


# ---------------------------------------------------------------------------
# The sweep (no model)
# ---------------------------------------------------------------------------


async def sweep(now: Optional[datetime] = None) -> Dict[str, Any]:
    """One pursuit sweep, from the ``*/5`` ``proactive_sweep``. Code only.

    Closes what is out of deadline, budget or checks; leaves the floor's
    note for an automatic stop nobody told the owner about; then asks for
    one ``pursuit`` wake if anything is due or one of the owner's just ended on its
    own — its pack carries what ended (``untold_endings``). Never raises: the
    sweep's other parts must not fail because of this one.
    """
    now = now or _utcnow()
    out: Dict[str, Any] = {"due": 0, "closed": 0, "requested": False, "ended": [], "floor": 0}
    try:
        # A pause with an end is over: active again, due now.
        resumed = await resume_due(now)
        if resumed:
            out["resumed"] = len(resumed)
    except Exception as exc:  # noqa: BLE001
        print(f"[pursuit] could not resume paused pursuits: {exc}")
    try:
        pursuits = await list_pursuits(statuses=("active", "paused"))
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)[:200]}

    ended: List[tuple] = []
    for p, why in pl.exhausted(pursuits, now):
        try:
            await close(p.id, status="given_up", result=f"Stopped on its own: {why}.", by="sweep", now=now)
            out["closed"] += 1
            if not pl.is_own(p):
                # The owner's ends get a wake; his own goals keep their path.
                ended.append((p, why))
        except Exception as exc:  # noqa: BLE001
            print(f"[pursuit] could not close {p.id}: {exc}")
    out["ended"] = [p.id for p, _why in ended]

    # Past its budget: a fact for the owner, once per budget; it keeps going.
    for p in pursuits:
        if not pl.budget_passed(p):
            continue
        try:
            await _tell_budget_passed(p, now)
            out["budget_passed"] = out.get("budget_passed", 0) + 1
        except Exception as exc:  # noqa: BLE001
            print(f"[pursuit] could not say {p.id} passed its budget: {exc}")

    try:
        out["floor"] = await settle_endings(now)
    except Exception as exc:  # noqa: BLE001
        print(f"[pursuit] the floor could not run: {exc}")

    due = pl.due_pursuits([p for p in pursuits if p.status == "active"
                           and pl.stop_reason(p, now) is None], now)
    out["due"] = len(due)
    if not due and not ended:
        return out
    extra: List[str] = []
    if due:
        extra.append("You asked to be brought back to what you are working on. The pursuits below are due; "
                     "their logs are your own notes from last time.")
    if ended:
        extra.append("Ended on its own just now: " + "; ".join(f"{p.title} ({why})" for p, why in ended)
                     + f". Tell {owner_name()} what you did and why it stopped.")
    try:
        from services import mind_service

        # One wake for every due pursuit (request_wake coalesces by reason,
        # which is what we want here: the pack carries all of them).
        out["requested"] = bool(mind_service.request_wake(WAKE_REASON, delay_s=10.0, extra=" ".join(extra)))
        if out["requested"]:
            print(f"[pursuit] {len(due)} due, {len(ended)} ended — asked for a pursuit wake")
    except Exception as exc:  # noqa: BLE001
        out["error"] = repr(exc)[:200]
    return out


async def _tell_budget_passed(p: Pursuit, now: datetime) -> None:
    """One note to the owner (a fact, not a stop), and the mark on the log so it
    is never said twice for this budget."""
    from services import reach_service
    from services.database import async_session

    line = pl.budget_passed_note(p)
    await reach_service.tell_owner(line, title="A task passed its budget", urgent=False, pursuit_id=p.id,
                                 dedupe_key=f"pursuit-budget:{p.id}:{float(p.budget_usd):.2f}")
    async with async_session() as s:
        row = await _row(s, p.id)
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), line, now))
        row.updated_at = _naive(now)
        await s.commit()


# ---------------------------------------------------------------------------
# Endings the owner hears about
# ---------------------------------------------------------------------------
#
# The sweep closed two of the owner's pursuits in the judgement check and nothing
# reached him. Now its close asks for a wake whose pack carries the ending;
# if no reach to the owner names the pursuit within ``FLOOR_AFTER`` of the close,
# the next sweep leaves one plain note — the truth record, never a composer,
# never twice (``last_told_at`` is the mark).

FLOOR_AFTER = timedelta(hours=2)
# How far back an untold ending is looked for: older ones are history, and
# rows closed before this shipped carry no ``closed_by``.
ENDINGS_WINDOW = timedelta(days=7)


async def _reached_about(p: Pursuit, since: datetime) -> Optional[datetime]:
    """When a reach to the owner after ``since`` named this pursuit (a note on
    Today or a push from a reach), or None."""
    from services.database import EdwardNoteModel, PushLogModel, async_session

    since_n = _naive(since)
    hits: List[datetime] = []
    async with async_session() as s:
        notes = (await s.execute(select(EdwardNoteModel.created_at, EdwardNoteModel.title, EdwardNoteModel.body,
                                        EdwardNoteModel.url, EdwardNoteModel.pursuit_id)
                                 .where(EdwardNoteModel.created_at >= since_n))).all()
        pushes = (await s.execute(select(PushLogModel.sent_at, PushLogModel.title, PushLogModel.body,
                                         PushLogModel.url, PushLogModel.pursuit_id)
                                  .where(PushLogModel.sent_at >= since_n,
                                         PushLogModel.source.like("reach:%")))).all()
    for at, title, body, url, about in list(notes) + list(pushes):
        # an update carrying the pursuit names it, whatever its words.
        if at is not None and (about == p.id or pl.names_pursuit(f"{title or ''}\n{body or ''}\n{url or ''}", p)):
            hits.append(_aware(at))
    return min(hits) if hits else None


async def _endings(now: datetime) -> List[tuple]:
    """The owner's pursuits the sweep stopped in the window that the owner has not been
    marked told about since: ``(pursuit, reached_at or None)`` each."""
    from services.database import PursuitModel, async_session

    async with async_session() as s:
        rows = (await s.execute(select(PursuitModel).where(
            PursuitModel.closed_by == "sweep", PursuitModel.status.in_(pl.CLOSED_STATUSES),
            PursuitModel.closed_at >= _naive(now - ENDINGS_WINDOW))
            .order_by(PursuitModel.closed_at))).scalars().all()
    out = []
    for p in (to_pursuit(r) for r in rows):
        if pl.is_own(p) or p.closed_at is None:
            continue
        if p.last_told_at is not None and p.last_told_at >= p.closed_at:
            continue
        out.append((p, await _reached_about(p, p.closed_at)))
    return out


async def untold_endings(now: Optional[datetime] = None) -> List[Pursuit]:
    """What a ``pursuit`` wake's pack carries as "Ended on its own since
    your last look": the owner's automatic stops no reach has named yet."""
    now = now or _utcnow()
    return [p for p, reached in await _endings(now) if reached is None]


async def _mark_told(pursuit_id: str, at: datetime, line: Optional[str], now: datetime) -> None:
    from services.database import async_session

    async with async_session() as s:
        row = await _row(s, pursuit_id)
        row.last_told_at = _naive(at)
        if line:
            row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), line, now))
        row.updated_at = _naive(now)
        await s.commit()


async def settle_endings(now: Optional[datetime] = None) -> int:
    """The floor ((d)): for each of the owner's automatic stops, a reach
    that named it marks it told; with none ``FLOOR_AFTER`` past the close,
    one plain note ("Stopped: <title> (<why>). Last line: <log>.") goes on
    Today and marks it told. Returns how many notes it left. Never twice."""
    from services import notes_service

    now = now or _utcnow()
    left = 0
    for p, reached in await _endings(now):
        try:
            if reached is not None:
                await _mark_told(p.id, reached, None, now)
                continue
            if now - p.closed_at < FLOOR_AFTER:
                continue
            title, body = pl.floor_note(p)
            # Closing the loop: the chat the owner asked in hears it
            # too, and the note opens there.
            [p] = await with_origins([p])
            url = pl.update_link(p)
            note_id = await notes_service.leave_note(kind="mind", title=title, body=body, url=url)
            if note_id is None:
                continue
            if url.startswith("/chat?c="):
                from services.toolset import tell_owner

                await tell_owner._leave_in_chat(url, body)
            await _mark_told(p.id, now, f"(the floor) {owner_name()} heard nothing in {int(FLOOR_AFTER.total_seconds() // 3600)}h, "
                                        f"so a plain note went on Today: {body}", now)
            await _ledger("floor_note", p, body[:200])
            print(f"[pursuit] the floor told {owner_name()}: {title!r}")
            left += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[pursuit] could not settle the end of {p.id}: {exc}")
    if left:
        await _snapshot()
    return left


# ---------------------------------------------------------------------------
# Updates belong to the task
# ---------------------------------------------------------------------------


async def origin_of(conversation_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """Where the owner asked (``pursuit_logic.origin_label``) from the thread the
    pursuit was started in: his chat, or the ping behind a ping thread.
    None when unknown. Never raises."""
    if not conversation_id:
        return None
    try:
        from sqlalchemy import text as sql

        from services.database import ConversationModel, async_session

        async with async_session() as s:
            conv = (await s.execute(select(ConversationModel.source, ConversationModel.title)
                                    .where(ConversationModel.id == conversation_id))).first()
            ping = None
            if str(conversation_id).startswith("ping-"):
                r = (await s.execute(sql(
                    "SELECT kind, is_group, chat_name, chat_identifier, sender_label FROM pings "
                    "WHERE conversation_id = :cid ORDER BY id LIMIT 1"), {"cid": conversation_id})).first()
                ping = dict(r._mapping) if r is not None else None
        return pl.origin_label(conversation_id, source=conv.source if conv else None,
                               title=conv.title if conv else None, ping=ping)
    except Exception as exc:  # noqa: BLE001 — a pack line is never worth the wake
        print(f"[pursuit] could not read where {conversation_id} was asked: {exc}")
        return None


async def with_origins(pursuits: Sequence[Pursuit]) -> List[Pursuit]:
    """The same pursuits, each carrying where the owner asked (``origin``)."""
    import dataclasses

    cache: Dict[str, Optional[Dict[str, Any]]] = {}
    out: List[Pursuit] = []
    for p in pursuits:
        cid = p.conversation_id
        if cid and cid not in cache:
            cache[cid] = await origin_of(cid)
        out.append(dataclasses.replace(p, origin=cache.get(cid)) if cid else p)
    return out


async def record_update(pursuit_id: str, message: str, *, now: Optional[datetime] = None) -> Optional[Pursuit]:
    """A ``tell_owner(pursuit=…)`` reached the owner: stamp ``last_told_at`` and a
    "(told the owner) …" line on the log. None when the pursuit is gone."""
    from services.database import async_session

    now = now or _utcnow()
    async with async_session() as s:
        try:
            row = await _row(s, pursuit_id)
        except PursuitRefused:
            return None
        row.last_told_at = _naive(now)
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), pl.told_log_line(message), now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        return to_pursuit(row)


async def due_now(now: Optional[datetime] = None) -> tuple[List[Pursuit], List[Pursuit]]:
    """What a ``pursuit`` wake is handed: the due ones (each with where the owner
    asked, ), and what else is open. Used by the pack."""
    now = now or _utcnow()
    pursuits = await list_pursuits(statuses=("active", "paused"))
    due = pl.due_pursuits([p for p in pursuits if p.status == "active"
                           and pl.stop_reason(p, now) is None], now)
    due_ids = {p.id for p in due}
    return await with_origins(due), [p for p in pursuits if p.id not in due_ids]


async def count_the_look(now: Optional[datetime] = None) -> int:
    """Count a look on every pursuit this wake is about to be handed. Returns
    how many were counted."""
    now = now or _utcnow()
    due, _others = await due_now(now)
    for p in due:
        try:
            await note_check(p.id, now=now)
        except Exception as exc:  # noqa: BLE001
            print(f"[pursuit] could not count a look at {p.id}: {exc}")
    return len(due)


# ---------------------------------------------------------------------------
# Waiting on the owner
# ---------------------------------------------------------------------------
#
# One clear question, the rest keeps moving: ``ask`` records the question and
# when (the cadence is left alone). The owner's answer, whatever he touched, comes
# through ``question_service``: it lands on the log here as "the owner: …" and
# clears the wait, and his own turn starts on it at once. No code reminder:
# whether to remind once is his judgement, from the pack's line. Edward may
# settle one himself (``question_settled``).

# The turn his answer starts is at work on the task; the sweep
# comes back to it after that, in case the turn left it where it was. Due at
# once, a wake worked on the same answer beside the turn.
ANSWER_HEAD_START = timedelta(minutes=30)


async def ask(pursuit_id: str, question: Any, *, told: bool = False, card: Optional[Dict[str, Any]] = None,
              now: Optional[datetime] = None) -> Pursuit:
    """Put the one question that blocks a step on the pursuit. Refused on a
    closed one or an empty question. A new question replaces an open one.
    ``told``: it reached the owner, so ``last_told_at`` is now. ``card``:
    the choices, his pick and why (``question_card``), and the note's id."""
    from services.database import async_session

    now = now or _utcnow()
    q = pl.clean_question(question)
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        if row.status in pl.CLOSED_STATUSES:
            raise PursuitRefused(f"[{row.id}] {row.title} is {row.status}: nothing waits on {owner_name()}")
        row.waiting_json = json.dumps({"question": q, "asked_at": pl.iso_z(now), **(card or {})}, ensure_ascii=False)
        if told:
            row.last_told_at = _naive(now)
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), pl.asked_line(q, card), now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _ledger("asked", out, q[:200])
    await _snapshot()
    return out


async def answer(pursuit_id: str, text: Any, *, via: str = "app", only_if_waiting: bool = False,
                 now: Optional[datetime] = None) -> Optional[Pursuit]:
    """The owner's answer: "the owner: …" on the log, the wait cleared, a look soon after
    the turn it starts (a paused one stays paused), and the note that asked
    off Today; what else he asked about the task still stands there.
    ``only_if_waiting``: nothing when no question is open. None when it did
    nothing."""
    from services import notes_service
    from services.database import async_session

    now = now or _utcnow()
    said = pl.clean_answer(text)
    async with async_session() as s:
        row = await _row(s, pursuit_id)
        waiting = _waiting(getattr(row, "waiting_json", None))
        if only_if_waiting and waiting is None:
            return None
        row.waiting_json = None
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), pl.answer_line(said, waiting, via=via), now))
        if row.status == "active":
            row.next_check_at = _naive(now + ANSWER_HEAD_START)
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    try:
        if waiting:
            await notes_service.resolve_for_pursuit(out.id, question=waiting["question"])
    except Exception as exc:  # noqa: BLE001 — the answer is recorded; a stale card is not worth failing it
        print(f"[pursuit] could not take the question off Today for {out.id}: {exc}")
    await _ledger("answered", out, said[:200], by="owner")
    await _snapshot()
    print(f"[pursuit] {owner_name()} answered {out.id} {out.title!r} ({via})")
    return out


async def question_settled(question_id: str, outcome: str = "", *, now: Optional[datetime] = None) -> Optional[Pursuit]:
    """Edward took a question down himself (``tell_owner(resolve=…)``): the owner said
    it in words of his own, or it settled itself. The task that waits on it
    waits no more, and its log says what came of it. ``question_id``: its
    note's, whole or as short as the pack prints it. None when no task waits
    on it."""
    from services.database import PursuitModel, async_session
    from services.notes_service import MIN_PREFIX_LEN

    key = str(question_id or "").strip()
    if len(key) < MIN_PREFIX_LEN:
        return None
    now = now or _utcnow()
    said = " ".join(str(outcome or "").split())[:pl.MAX_ANSWER_CHARS]
    async with async_session() as s:
        rows = (await s.execute(select(PursuitModel).where(PursuitModel.waiting_json.is_not(None)))).scalars().all()
        row = next((r for r in rows if str((_waiting(r.waiting_json) or {}).get("id") or "").startswith(key)), None)
        if row is None:
            return None
        waiting, row.waiting_json = _waiting(row.waiting_json), None
        row.notes_json = json.dumps(pl.append_note(_notes(row.notes_json), pl.settled_line(said, waiting), now))
        row.updated_at = _naive(now)
        await s.commit()
        await s.refresh(row)
        out = to_pursuit(row)
    await _ledger("settled", out, said[:200], by="edward")
    await _snapshot()
    return out
