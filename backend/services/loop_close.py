"""Closing the loop where something was asked.

A result somebody is waiting on — a phone call that ended, a coding session
that ended — wakes him once (``mind_wake``, ``from: call`` / ``agents``)
with the thread that asked: a ping's chat (``meta.ping``) or the owner's chat
(``meta.thread``). Whether they were told there must not
be left to chance. After that ``self`` wake
(``mind_service.wake`` → ``after_wake``):

1. Something reached that thread since the result came in (``since``): an
   iMessage send into that chat that went through (``imessage_outgoing_sends``
   — his own reply, or a ping turn answering "how did it go"), or a
   ``tell_owner`` left in that chat (a ``told`` ledger row, written by
   ``tell_owner._leave_in_chat``) → closed. A call's row is stamped
   (``reported_at``, ``report_via``).
2. A call placed in that wake for the same asker (a retry after a dropped
   transfer) carries the duty instead (``call_service.handed_on``).
3. Otherwise the same wake once more, told so (``NOT_TOLD``; a new
   ``mind_wake`` event, ``closing: 1``) — a real turn with the transcript,
   his own words.
4. If that one says nothing there either: one plain line by code
   (``call_service.fallback_line``), posted into the ping's chat through
   the pings' delivery (signed, deduped), or left in the owner's chat with a note
   on Today (a push when they asked by voice and the voice session is gone;
   said aloud when it is still open). Never twice.

**A call that came in** is owed to the owner themselves (``meta.readout``, ``kind: owner``), as is an
errand they gave on the phone: told is a ``tell_owner`` that reached them in that
wake or carried the call's link (a ``told`` row, ``tell_owner``), or, when the owner
rang, a text to them. The plain line carries ElevenLabs' own summary
and rings their phone, except at night when it isn't their own call. It is also
what they get at once while the Claude credit is out (the phone still answers;
the wake waits), and ``UNREPORTED_AFTER`` on when the wake died with the
process (``sweep_unreported``, the ``*/5`` sweep).

A wake that was re-armed (a ping turn was talking in that chat) or whose
retry is really on its way (``out["retrying"]``) is left to the next one. No
permission gate: it only checks that what he was asked to do got said where
he was asked.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from services.owner import owner_name

logger = logging.getLogger(__name__)

OWED_FROM = ("call", "agents", "ping")  # ping: a text whose time ran out (``runner.carry_on``)
AGENT_ENDED = ("done", "failed", "over_budget", "stopped", "gone")
MAX_ASKS = 1                 # silent wakes asked again before code's plain line
ASK_AGAIN_DELAY_S = 30
TOLD_KIND = "told"
NOT_TOLD = "Not told yet:"
PURPOSE = "loop_close"
# A readout nobody gave: its wake, the retry, the second ask and a busy thread
# are long done by the first; a day later it is old news.
UNREPORTED_AFTER = timedelta(hours=3)
UNREPORTED_UNTIL = timedelta(hours=24)
UNASKED_AFTER = timedelta(minutes=10)


@dataclass(frozen=True)
class Owed:
    kind: str                         # imessage | chat | owner
    key: str                          # the chat identifier, the owner's conversation id, or the call's id
    spellings: Tuple[str, ...]
    since: datetime                   # aware UTC
    ping: Optional[Dict[str, Any]] = None
    voice: bool = False
    waiting: bool = False             # kind owner: he rang himself, and expects an answer


def _since(meta: Dict[str, Any]) -> Optional[datetime]:
    raw = meta.get("since")
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def owed(meta: Any) -> Optional[Owed]:
    """The thread a result is owed in, or None (nobody asked in a thread,
    a session that is only blocked, an event from before this). Pure."""
    if not isinstance(meta, dict) or meta.get("from") not in OWED_FROM:
        return None
    if meta.get("from") == "agents":
        states = meta.get("states") or {}
        if not states or any(v not in AGENT_ENDED for v in states.values()):
            return None
    since = _since(meta)
    if since is None:
        return None
    ping = meta.get("ping")
    if isinstance(ping, dict) and ping.get("chat_identifier"):
        spell = tuple(dict.fromkeys(str(x) for x in (ping["chat_identifier"], ping.get("chat_guid")) if x))
        return Owed("imessage", str(ping["chat_identifier"]), spell, since, ping=ping)
    if meta.get("thread"):
        cid = str(meta["thread"])
        return Owed("chat", cid, (cid,), since, voice=bool(meta.get("voice")))
    if meta.get("readout") and meta.get("call_id"):
        cid = str(meta["call_id"])
        return Owed("owner", cid, (cid,), since, waiting=bool(meta.get("requested_by_owner")))
    return None


def _naive(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _tail10(handle: str) -> Optional[str]:
    digits = "".join(c for c in handle if c.isdigit())
    return digits[-10:] if len(digits) >= 10 and "chat" not in handle.lower() else None


async def note_told(kind: str, key: str, *, outcome: str = "left") -> None:
    """A ``told`` ledger row: something was left for them in that thread
    (``ref_id`` = the conversation or chat). Never raises."""
    try:
        from services import event_ledger

        await event_ledger.record_event_now(kind=TOLD_KIND, source=kind, outcome=outcome, ref_id=key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("loop close: could not record a told row for %s: %s", key, exc)


async def reported_since(o: Owed) -> bool:
    """Did anything reach that thread since the result came in?"""
    from sqlalchemy import text

    from services.database import async_session

    async with async_session() as s:
        told = (await s.execute(text(
            "SELECT 1 FROM ledger_events WHERE kind = :k AND ref_id = ANY(:refs) AND created_at >= :since LIMIT 1"),
            {"k": TOLD_KIND, "refs": list(o.spellings), "since": _naive(o.since)})).first()
        if told is not None:
            return True
        if o.kind != "imessage" and not o.waiting:
            return False
        rows = (await s.execute(text(
            "SELECT chat_identifier, chat_guid FROM imessage_outgoing_sends WHERE ok AND sent_at >= :since "
            "AND COALESCE(purpose, '') <> 'ack'"),  # his first words on a ping tell nobody how it went
            {"since": o.since})).all()
    if o.waiting:
        from routers.webhooks import is_owner_handle, owner_handles

        his = await owner_handles()
        return any(is_owner_handle(v, his) for chat, guid in rows for v in (chat, guid) if v)
    want = {x.lower() for x in o.spellings}
    tails = {t for t in (_tail10(x) for x in o.spellings) if t}
    for chat, guid in rows:
        for v in (chat, guid):
            if not v:
                continue
            if v.lower() in want or (tails and _tail10(v) in tails):
                return True
    return False


async def _ask_again(meta: Dict[str, Any], o: Owed) -> Optional[str]:
    from services import scheduled_events_service as ses

    if o.kind == "owner":
        why = (f"{NOT_TOLD} your last wake on this call ended without a word to {owner_name()}. "
               f"{'They are waiting for it' if o.waiting else 'They want a readout of every call you get'}: `tell_owner` "
               "now, once, in your own words.\n\n" + str(meta.get("why") or ""))
    else:
        where = (f"the chat {o.ping.get('chat_name') or o.key}" if o.kind == "imessage"
                 else f"{owner_name()}'s chat (/chat?c={o.key}: `tell_owner` with that link)")
        why = (f"{NOT_TOLD} your last wake on this ended without a word to them in {where}. They are waiting: "
               "tell them now, once, in your own words.\n\n" + str(meta.get("why") or ""))
    new = {**meta, "closing": int(meta.get("closing") or 0) + 1, "why": why}
    what = f"call {str(meta.get('call_id'))[:8]}" if meta.get("call_id") else str(meta.get("from"))
    event = await ses.create_event(
        description=f"[mind wake] {what}: not told yet",
        scheduled_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=ASK_AGAIN_DELAY_S),
        conversation_id="edward-mind", delivery_channel="chat", created_by="edward", event_metadata=new)
    return str(getattr(event, "id", "") or "") or None


def _agents_line(meta: Dict[str, Any]) -> str:
    if meta.get("from") == "ping":
        return "I couldn't finish that one, sorry. Ask me again and I'll start over."
    states = meta.get("states") or {}
    parts = [f"{ref} {state.replace('_', ' ')}" for ref, state in states.items()]
    return (f"The coding session {', '.join(parts) or '?'}; I couldn't write it up: its log is in "
            "Settings → Work → Sessions.")


async def _say_in_voice(cid: str, text: str) -> bool:
    try:
        from routers import voice_ws

        return await voice_ws.say_in_session(cid, text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("loop close: could not say it in the voice session: %s", exc)
        return False


async def _deliver(o: Owed, text: str) -> bool:
    """Code's plain line, in that thread. Never raises."""
    try:
        if o.kind == "imessage":
            from services.pings import delivery

            ping = {"id": o.ping.get("ping_id"), "chat_identifier": o.key, "chat_guid": o.ping.get("chat_guid"),
                    "chat_name": o.ping.get("chat_name"), "from_owner": not o.ping.get("third_party")}
            return bool((await delivery.deliver(ping, text, purpose=PURPOSE)).ok)
        from services import reach_service

        if o.kind == "owner":
            from services.live_activity import in_quiet_hours

            out = await reach_service.tell_owner(text, "Edward", o.waiting or not in_quiet_hours(),
                                               f"/settings/calls?call={o.key}", origin="fallback",
                                               dedupe_key=f"loop close {o.key}")
            return not str(out or "").startswith("Tool error:")
        from services.toolset import tell_owner

        left = await tell_owner._append_to_thread(o.key, text)
        if await _say_in_voice(o.key, text):
            return True
        out = await reach_service.tell_owner(text, "Edward", o.voice, f"/chat?c={o.key}",
                                           dedupe_key=f"loop close {o.key} {text}")
        return bool(left) or not str(out or "").startswith("Tool error:")
    except Exception as exc:  # noqa: BLE001
        logger.error("loop close: the plain line to %s failed: %s", o.key, exc)
        return False


async def _say_plainly(o: Owed, text: str, call_id: Optional[str] = None) -> bool:
    """Code's line, on the ledger and the call's row, whether or not it landed."""
    from services import call_service as cs

    ok = await _deliver(o, text)
    await note_told("fallback", o.key, outcome="fallback" if ok else "failed")
    if call_id is not None:
        await cs.mark_reported(call_id, "fallback" if ok else "fallback_failed")
    print(f"[loop close] plain line to {o.key}: {'sent' if ok else 'FAILED'}")
    return ok


async def while_credit_is_out(meta: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    """A call came in while the Claude credit is out: ElevenLabs runs that
    agent, so the phone still answers, but the wake that reads it out waits for
    the credit (``scheduler_service``). The owner gets the plain line now; the wake
    still does what was promised. Its fields, told so. Never raises."""
    from services import call_service as cs, llm_spend

    o = owed(meta)
    if o is None or not llm_spend.credit_out():
        return meta
    try:
        if await _say_plainly(o, cs.fallback_line(row), str(row["id"])):
            return {**meta, "why": str(meta.get("why") or "") + f"\n{owner_name()} was sent the phone's own summary when it ended "
                    "(your Claude credit was out): tell them only what came of it since, or what they must decide."}
    except Exception as exc:  # noqa: BLE001 — the wake still has it
        logger.error("loop close: the plain line on call %s failed: %s", row.get("id"), exc)
    return meta


async def sweep_unreported(now: Optional[datetime] = None) -> Dict[str, int]:
    """The backstop (the ``*/5`` sweep, no model) for a call that came in, or
    one the owner asked for by phone, whose wake died with the process: one that was
    never asked for is asked for now (as is any call's that was waiting for a
    look-up, ``call_ask.after_looking``); one that ended ``UNREPORTED_AFTER`` ago
    and never reached them gets the plain line."""
    from sqlalchemy import or_, select

    from services import call_answer, call_service as cs
    from services.database import CallModel, async_session

    now = now or cs._utcnow()
    out = {"asked": 0, "said": 0}
    async with async_session() as s:
        found: List[Any] = (await s.execute(
            select(CallModel).where(or_(CallModel.direction == cs.INBOUND, CallModel.asked_json.is_not(None),
                                        CallModel.asks_json.is_not(None)),
                                    CallModel.status.in_(("done", "failed")), CallModel.reported_at.is_(None),
                                    CallModel.ended_at >= now - UNREPORTED_UNTIL,
                                    CallModel.ended_at <= now - UNASKED_AFTER)
            .order_by(CallModel.ended_at).limit(50))).scalars().all()
        rows = [cs._row_dict(r) for r in found]
    for row in rows:
        waiting = row.get("source") == call_answer.SOURCE_OWNER or bool(cs.asked_by_phone(row))
        held = row.get("asks_json") and not row.get("followup_event_id")
        if row.get("followup_event_id") == call_answer.HEARD_NOTHING or not (call_answer.is_inbound(row) or waiting
                                                                             or held):
            continue
        cid = str(row["id"])
        if not row.get("followup_event_id"):
            out["asked"] += bool(await cs.request_followup(cid))
        elif row["ended_at"] <= now - UNREPORTED_AFTER:
            o = Owed("owner", cid, (cid,), row["created_at"].replace(tzinfo=timezone.utc), waiting=waiting)
            nxt = await cs.handed_on(row)
            if await reported_since(o):  # it told him, then died
                await cs.mark_reported(cid, "owner")
            elif nxt:
                await cs.mark_reported(cid, f"next call {nxt[:8]}")
            else:
                await _say_plainly(o, cs.fallback_line(row), cid)
                out["said"] += 1
    return out


async def after_wake(meta: Any, out: Any) -> str:
    """After a ``self`` wake on a result somebody waits for: ``none`` (not
    owed), ``pending`` (re-armed), ``retrying`` (a retry of the wake is
    coming), ``reported``, ``handed_on`` (a call placed in it carries the
    duty), ``asked_again`` or ``fallback`` / ``fallback_failed``."""
    o = owed(meta)
    if o is None:
        return "none"
    out = out if isinstance(out, dict) else {}
    if out.get("called_off"):  # The owner stopped it: nobody waits for it any more
        return "none"
    if out.get("rearmed"):
        return "pending"
    if out.get("retrying"):
        return "retrying"
    from services import call_service as cs

    row = None
    if meta.get("from") == "call":
        row = await cs.get_row(str(meta.get("call_id") or ""))
        if row is None:
            return "none"
        if row.get("reported_at"):
            return "reported"
    if await reported_since(o):
        if row is not None:
            await cs.mark_reported(row["id"], "owner" if o.kind == "owner" else "thread")
        return "reported"
    if row is not None:
        nxt = await cs.handed_on(row)
        if nxt:
            await cs.mark_reported(row["id"], f"next call {nxt[:8]}")
            return "handed_on"
    if int(meta.get("closing") or 0) < MAX_ASKS:
        event_id = await _ask_again(meta, o)
        print(f"[loop close] nothing reached {o.key} after the wake; asked again ({event_id})")
        return "asked_again"
    if row is not None:
        ok = await _say_plainly(o, cs.fallback_line(row), row["id"])
    else:
        ok = await _say_plainly(o, _agents_line(meta))
    return "fallback" if ok else "fallback_failed"
