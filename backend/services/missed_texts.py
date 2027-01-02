"""The texts the owner missed, chosen by reading them.

"<name> needs a reply" for every new text is noise; what helps is the one the
owner really passed over, above all while they are texting other people back.

So Edward looks. The ``*/5`` sweep puts the chats with something new in front
of the ``background`` route, once, with the facts a person would go by: when
each line came, whether the owner has read or reacted to it, what he wrote there
since, and whom else he has been texting meanwhile. For each chat Edward says
``missed`` (Today shows it), ``later`` (it is too soon to say; he picks when to
look again) or ``fine``. No list of conditions and no fixed wait: the code
keeps the facts and remembers the answer.

The answer is a ``ledger_events`` row (kind ``missed_text``, ``ref_id`` the
chat). A chat is read again only when its time has come or something in it
changed, so most sweeps ask no model. ``current`` is what Today and /screen
show: the newest answer of each chat while the owner has not written there since.
``EDWARD_MISSED_TEXTS=off`` ends it (no text cards at all).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from services.owner import owner_name

KIND = "missed_text"
PURPOSE = "mind:missed-look"
TIMEOUT_S = 45.0
WINDOW = timedelta(hours=48)
MAX_CHATS = 12              # in one look; the rest wait for the next sweep
LINES = 12                  # of a chat
LINE_CHARS = 240
SAY_CHARS = 110
OWNER_ELSEWHERE = timedelta(hours=2)
AGAIN_MIN, AGAIN_MAX = 5, 24 * 60
RETRY_AFTER = timedelta(minutes=15)
DONE_BATCH = "owner:done"   # today_service.OWNER_DONE_BATCH_ID
VERDICTS = ("missed", "later", "fine")
_retry_at: Optional[datetime] = None

LOOK_PROMPT = f"""You are Edward, {owner_name()}'s assistant. You help them catch the texts they missed. Below are chats with something new in them. For each one, say whether {owner_name()} has missed something there that they would want to be shown.

{owner_name()} sees their own phone, and mostly answers within minutes. A text that just came in, or one in a conversation they are still in the middle of, is one they are about to get to; showing it is noise, and "later" costs nothing. What helps is the one that slipped by: a question they skipped while they answered something else in the same chat, somebody left waiting while they were busy texting other people, something they read, meant to come back to and did not. Weigh how long it has waited against what it is and how they and this person usually text, and whether they are at their phone right now and answering others.

A text that wants nothing from {owner_name()} is not missed, however unread: banter, a reaction, a thank-you, "ok", a photo or a joke that was only shared, a chat among others in a group, an automated message, a code, an advert. A question somebody has answered since, or that {owner_name()}'s later words settle, is not missed either; what they marked done they have seen, and the same ask is not shown twice. If you had to hunt for a reason to show it, it is fine.

Verdicts:
- "missed": show it now. "line" is the number of the text they missed; "say" is what the sender wants, in a few plain words that follow the sender's name, under 90 characters, like "asked if you can bring the chili on Sunday". Never repeat a password or a code.
- "later": it may turn out missed, but it is too soon to say. "again_min" is in how many minutes to look again.
- "fine": nothing is waiting on {owner_name()} there. You will see the chat again when something new comes.

Answer with one JSON object and nothing else, with every chat's number:
{{"chats": [{{"n": 1, "verdict": "missed", "line": 4, "say": "asked if you can bring the chili on Sunday"}}, {{"n": 2, "verdict": "later", "again_min": 30}}, {{"n": 3, "verdict": "fine"}}]}}"""


def enabled() -> bool:
    """``EDWARD_MISSED_TEXTS`` (default on). Read per call."""
    return (os.getenv("EDWARD_MISSED_TEXTS") or "on").strip().lower() not in ("off", "0", "false", "no")


# --------------------------------------------------------------- shapes --

@dataclass(frozen=True)
class Line:
    id: str
    at: datetime
    who: str
    text: str
    inbound: bool           # somebody wrote it to the owner (not the owner, not Edward)
    by_owner: bool = False
    read: Optional[bool] = None         # None: chat.db does not say
    read_at: Optional[datetime] = None
    reacted: bool = False
    done: bool = False      # The owner pressed Done on it


@dataclass(frozen=True)
class Answer:
    """What Edward last said about a chat."""
    verdict: str
    at: datetime
    seen: str = ""          # the newest line he saw
    seen_at: Optional[datetime] = None
    line: str = ""          # the one missed
    say: str = ""
    mark: str = ""          # that line's state when he said so
    again_at: Optional[datetime] = None


@dataclass
class Chat:
    chat: str
    name: str
    lines: List[Line]
    before: Optional[Answer] = None
    told: List[str] = field(default_factory=list)


def mark(line: Optional[Line]) -> str:
    """The part of a line's state that can change what he thinks of it. Pure."""
    if line is None:
        return ""
    return {True: "read", False: "unread", None: "unknown"}[line.read] + ("+reacted" if line.reacted else "")


def due(c: Chat, now: datetime) -> bool:
    """Is there something here he has not judged? Pure."""
    asks = [x for x in c.lines if x.inbound and not x.done]
    if not asks:
        return False
    b = c.before
    if b is None:
        return True
    if b.verdict == "later" and b.again_at is not None:
        return now >= b.again_at
    if b.seen_at is None or asks[-1].at > b.seen_at:
        return True
    if b.verdict != "missed":
        return False
    shown = next((x for x in asks if x.id == b.line), None)     # None: the owner pressed Done, or it is old
    return shown is not None and (mark(shown) != b.mark or c.lines[-1].id != b.seen)


# --------------------------------------------------------------- render --

def _ago(at: datetime, now: datetime) -> str:
    m = max(0, int((now - at).total_seconds() // 60))
    return "just now" if m < 1 else f"{m} min ago" if m < 90 else f"{round(m / 60)} h ago"


def _state(x: Line, now: datetime) -> str:
    out = []
    if x.read:
        out.append(f"{owner_name()} read it" + (f" {_ago(x.read_at, now)}" if x.read_at else ""))
    elif x.read is False:
        out.append("not read")
    if x.reacted:
        out.append(f"{owner_name()} reacted to it")
    if x.done:
        out.append(f"{owner_name()} marked it done")
    return f" [{', '.join(out)}]" if out else ""


def render(chats: Sequence[Chat], now: datetime, *, presence: str = "", elsewhere: Sequence[Tuple[str, str, datetime]] = (),
           runs: Sequence[str] = (), instructions: Sequence[str] = ()) -> str:
    """The look's message. ``elsewhere``: the owner's own recent texts as ``(chat id, chat name, when)``. Pure."""
    from services.timezone_utils import clock_words

    out = [f"Now: {clock_words(now, now)}." + (f" {presence}." if presence else "")]
    mine: Dict[str, List[datetime]] = {}
    names: Dict[str, str] = {}
    for chat, name, at in elsewhere:
        mine.setdefault(chat, []).append(at)
        names[chat] = name
    if mine:
        out += ["", f"Whom {owner_name()} has texted in the last two hours:"]
        out += [f"- {names[c]}: {len(ats)} text{'' if len(ats) == 1 else 's'}, the last {_ago(max(ats), now)}"
                for c, ats in sorted(mine.items(), key=lambda kv: max(kv[1]), reverse=True)]
    else:
        out += ["", f"{owner_name()} has texted nobody in the last two hours."]
    if instructions:
        out += ["", f"{owner_name()}'s standing instructions:", *(f"- {x}" for x in instructions)]
    if runs:
        out += ["", "Your other runs, now and in the last hour (each is you):", *runs[-40:]]
    for n, c in enumerate(chats, 1):
        out += ["", f"## Chat {n}: {c.name}"]
        for i, x in enumerate(c.lines, 1):
            out.append(f"{i}. {clock_words(x.at, now)} ({_ago(x.at, now)}) {x.who}: {x.text}"
                       + (_state(x, now) if x.inbound else ""))
        asks = [x for x in c.lines if x.inbound]
        if asks:
            others = [a for chat, ats in mine.items() if chat != c.chat for a in ats if a > asks[-1].at]
            if others:
                out.append(f"(Since the last text here {owner_name()} has sent {len(others)} in other chats.)")
        if c.before is not None:
            b = c.before
            done = any(x.id == b.line and x.done for x in c.lines)
            said = {"missed": f"they missed it, and {'they have since marked it done' if done else 'Today shows it'}: {b.say}",
                    "later": "too soon to say", "fine": "nothing was waiting"}[b.verdict]
            out.append(f"(You looked {_ago(b.at, now)}: {said}.)")
        out += [f"(You already told {owner_name()} about this chat: {t})" for t in c.told]
    return "\n".join(out)


def parse(text: Any, chats: Sequence[Chat]) -> Optional[Dict[int, Dict[str, Any]]]:
    """``{chat number: {"verdict", "line", "say", "again_min"}}``, or None when
    it is no answer. A ``missed`` that names no text somebody sent the owner is left
    out, like a chat he skipped. Pure."""
    from services.json_parsing import extract_json_payload

    try:
        payload = extract_json_payload(text, expected="object", subsystem="missed-texts")
    except Exception:  # noqa: BLE001
        return None
    rows = payload.get("chats") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    out: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        n = row.get("n") if isinstance(row, dict) else None
        verdict = str(row.get("verdict") or "").strip().lower() if isinstance(row, dict) else ""
        if not isinstance(n, int) or not 1 <= n <= len(chats) or verdict not in VERDICTS:
            continue
        got: Dict[str, Any] = {"verdict": verdict}
        if verdict == "missed":
            i = row.get("line")
            lines = chats[n - 1].lines
            if not isinstance(i, int) or not 1 <= i <= len(lines) or not lines[i - 1].inbound or lines[i - 1].done:
                continue
            got.update(line=i, say=" ".join(str(row.get("say") or "").split())[:SAY_CHARS])
        elif verdict == "later":
            try:
                got["again_min"] = min(AGAIN_MAX, max(AGAIN_MIN, int(float(row.get("again_min")))))
            except (TypeError, ValueError, OverflowError):
                got["again_min"] = 30
        out[n] = got
    return out or None


def answer_for(c: Chat, got: Optional[Dict[str, Any]], now: datetime) -> Answer:
    """What to remember. A chat he left out counts as fine: never asked every
    sweep. Pure."""
    got = got or {"verdict": "fine"}
    last = c.lines[-1]
    base = {"verdict": got["verdict"], "at": now, "seen": last.id, "seen_at": last.at}
    if got["verdict"] == "missed":
        x = c.lines[got["line"] - 1]
        return Answer(**base, line=x.id, say=got["say"], mark=mark(x))
    if got["verdict"] == "later":
        return Answer(**base, again_at=now + timedelta(minutes=got["again_min"]))
    return Answer(**base)


# ----------------------------------------------------------------- read --

def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    return None if dt is None else dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _when(value: Any) -> Optional[datetime]:
    try:
        return _utc(datetime.fromisoformat(str(value))) if value else None
    except ValueError:
        return None


async def answers(now: datetime) -> Dict[str, Answer]:
    """The newest answer of each chat."""
    from sqlalchemy import select

    from services.database import LedgerEventModel as L
    from services.database import async_session

    since = (now - WINDOW).astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        rows = (await s.execute(select(L.ref_id, L.outcome, L.created_at, L.reason, L.detail_json).where(
            L.kind == KIND, L.created_at >= since).order_by(L.id.asc()))).all()
    out: Dict[str, Answer] = {}
    for chat, verdict, at, say, detail in rows:
        try:
            d = json.loads(detail or "{}") or {}
        except (TypeError, ValueError):
            d = {}
        if chat and verdict in VERDICTS:
            out[chat] = Answer(verdict=verdict, at=_utc(at), seen=str(d.get("seen") or ""), seen_at=_when(d.get("seen_at")),
                               line=str(d.get("line") or ""), say=say or "", mark=str(d.get("mark") or ""),
                               again_at=_when(d.get("again_at")))
    return out


async def _events(now: datetime) -> List[Any]:
    from sqlalchemy import select

    from services.database import HeartbeatEventModel as E
    from services.database import async_session

    end = now.astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        return list((await s.execute(select(E).where(
            E.source == "imessage", E.chat_identifier.isnot(None), E.created_at >= end - WINDOW, E.created_at <= end)
            .order_by(E.created_at.asc()))).scalars().all())


async def _told(chats: Sequence[str], now: datetime) -> Dict[str, List[str]]:
    """What a note or a push already told the owner about these chats in the last day."""
    from sqlalchemy import select

    from services.database import NoticingModel as N
    from services.database import async_session

    since = (now - timedelta(hours=24)).astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        rows = (await s.execute(select(N.chat_identifier, N.claim).where(
            N.chat_identifier.in_(list(chats)), N.surfaced_at >= since, N.status == "spoken"))).all()
    out: Dict[str, List[str]] = {}
    for chat, claim in rows:
        out.setdefault(chat, []).append(" ".join(str(claim or "").split())[:200])
    return out


async def gather(now: datetime, before: Dict[str, Answer]) -> Tuple[List[Chat], List[Tuple[str, str, datetime]]]:
    """The chats with something he has not judged, oldest wait first, and
    whom the owner has been texting. Everything is as it stood at ``now``."""
    from services import imessage_read_state
    from services import noticing_service as ns

    rows = await _events(now)
    sends = await ns._recent_sends(now)
    by_chat: Dict[str, List[Any]] = {}
    names: Dict[str, str] = {}
    elsewhere: List[Tuple[str, str, datetime]] = []
    found: List[Chat] = []
    kept: Dict[str, List[Any]] = {}
    for r in rows:
        by_chat.setdefault(r.chat_identifier, []).append(r)
    ours: Dict[str, str] = {}       # event id -> who sent it from this side
    for chat, rs in by_chat.items():
        for r in rs:
            if ns._is_echo(r, sends):
                ours[r.id] = "Edward"
            elif r.is_from_user:
                ours[r.id] = f"{owner_name()}"
        people = list(dict.fromkeys(ns.speaker(r) for r in rs if r.id not in ours))
        names[chat] = next((r.chat_name for r in reversed(rs) if r.chat_name), None) or ", ".join(people[:3]) or "a chat"
        elsewhere += [(chat, names[chat], _utc(r.created_at)) for r in rs
                      if ours.get(r.id) == f"{owner_name()}" and _utc(r.created_at) > now - OWNER_ELSEWHERE]
        kept[chat] = [r for r in rs if ns.event_text(r).strip()][-LINES:]

    asked = [r for rs in kept.values() for r in rs if r.id not in ours]
    raw = {r.id: ns._raw(r) for r in asked}
    reads = await imessage_read_state.aread_state([d.get("rowid") for d in raw.values() if d.get("rowid") is not None])
    reacts = await imessage_read_state.areactions_to([d["guid"] for d in raw.values() if d.get("guid")])

    def line(r: Any) -> Line:
        who = ours.get(r.id) or ns.speaker(r)
        d = raw.get(r.id) or {}
        inbound = r.id not in ours and not ns.is_ping_event(r) and not ns._TAPBACK.match(ns.event_text(r).strip())
        st = reads.get(d["rowid"]) if isinstance(d.get("rowid"), int) else None
        read_at = (st or {}).get("read_at")
        read = None if st is None else bool(st["is_read"]) and (read_at is None or read_at <= now)
        return Line(id=str(r.id), at=_utc(r.created_at), who=who, text=ns._line(r, chars=LINE_CHARS, text=ns.safe_text(r)),
                    inbound=inbound, by_owner=who == f"{owner_name()}", read=read, read_at=read_at if read else None,
                    reacted=any(x["from_me"] and x["at"] and x["at"] <= now for x in reacts.get(d.get("guid"), ())),
                    done=r.notification_batch_id == DONE_BATCH)

    for chat, rs in kept.items():
        c = Chat(chat=chat, name=names[chat], lines=[line(r) for r in rs], before=before.get(chat))
        if due(c, now):
            found.append(c)
    found.sort(key=lambda c: next(x.at for x in c.lines if x.inbound and not x.done))
    return found[:MAX_CHATS], elsewhere


# ----------------------------------------------------------------- look --

async def ask(chats: Sequence[Chat], elsewhere: Sequence[Tuple[str, str, datetime]], now: datetime,
              **background: Any) -> Optional[Dict[int, Dict[str, Any]]]:
    from services import mind_service

    said = await mind_service.background_look(LOOK_PROMPT, render(chats, now, elsewhere=elsewhere, **background),
                                              purpose=PURPOSE, timeout_s=TIMEOUT_S)
    return parse(said, chats)


async def sweep(now: datetime) -> Dict[str, Any]:
    """One look at the chats that changed, when any did."""
    from services import mind_service, one_edward
    from services import noticing_service as ns
    from services.event_ledger import record_event_now

    global _retry_at
    if not enabled() or (_retry_at is not None and now < _retry_at):
        return {"missed": 0}
    chats, elsewhere = await gather(now, await answers(now))
    if not chats:
        return {"missed": 0}

    async def text(read: Any, empty: Any) -> Any:
        try:
            return await read or empty
        except Exception:  # noqa: BLE001 — background, never worth the look
            return empty

    told = await text(_told([c.chat for c in chats], now), {})
    for c in chats:
        c.told = told.get(c.chat, [])
    try:
        got = await ask(chats, elsewhere, now, presence=await ns._presence_line(),
                        runs=await text(one_edward.run_lines(), []),
                        instructions=await text(mind_service._instructions_source(now), []))
    except Exception as exc:  # noqa: BLE001 — what Today shows stands; asked again later
        print(f"[notice] missed-texts look failed ({type(exc).__name__}): asking again in a while")
        got = None
    if got is None:
        _retry_at = now + RETRY_AFTER
        return {"missed": 0}
    _retry_at = None
    missed = 0
    for n, c in enumerate(chats, 1):
        a = answer_for(c, got.get(n), now)
        missed += a.verdict == "missed"
        detail = {"seen": a.seen, "seen_at": a.seen_at.isoformat() if a.seen_at else None}
        if a.verdict == "missed":
            detail.update(line=a.line, mark=a.mark)
        if a.again_at:
            detail["again_at"] = a.again_at.isoformat()
        await record_event_now(kind=KIND, source="sweep", ref_id=c.chat, outcome=a.verdict, reason=a.say or None,
                               detail=detail)
    if missed or any(c.before and c.before.verdict == "missed" for c in chats):
        from services import today_service

        today_service.forget_needs_count()
    return {"missed": missed}


# ----------------------------------------------------------------- show --

async def current(now: datetime) -> List[Tuple[Any, str]]:
    """What he missed, as ``(the message's row, what they want)``: the newest
    answer of each chat while the owner has neither pressed Done nor written there
    since the look. Newest first."""
    from sqlalchemy import select

    from services import noticing_service as ns
    from services.database import HeartbeatEventModel as E
    from services.database import async_session

    if not enabled():
        return []
    shown = {chat: a for chat, a in (await answers(now)).items() if a.verdict == "missed" and a.line}
    if not shown:
        return []
    async with async_session() as s:
        rows = {r.id: r for r in (await s.execute(select(E).where(
            E.id.in_([a.line for a in shown.values()])))).scalars().all()}
        first = min(a.seen_at or a.at for a in shown.values()).replace(tzinfo=None)
        wrote = (await s.execute(select(E).where(
            E.chat_identifier.in_(list(shown)), E.is_from_user.is_(True), E.created_at > first))).scalars().all()
    sends = await ns._recent_sends(now)
    since: Dict[str, datetime] = {}
    for r in wrote:
        if not ns._is_echo(r, sends):
            since[r.chat_identifier] = max(_utc(r.created_at), since.get(r.chat_identifier) or _utc(r.created_at))
    out = []
    for chat, a in shown.items():
        r = rows.get(a.line)
        if r is None or r.notification_batch_id == DONE_BATCH or (chat in since and since[chat] > (a.seen_at or a.at)):
            continue
        out.append((r, a.say))
    return sorted(out, key=lambda x: _utc(x[0].created_at), reverse=True)
