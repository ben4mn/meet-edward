"""Phone calls: ElevenLabs Agents place them through Edward's Twilio number
(2026-12-20; the ``call`` tool sits on ``start_call``).

* **Place a call** — ``start_call(to, goal, context, max_minutes,
  conversation_id)``: ``POST /v1/convai/twilio/outbound-call`` with the base
  agent (``ELEVENLABS_AGENT_ID``) and the imported number
  (``ELEVENLABS_PHONE_NUMBER_ID``); the goal and context ride as dynamic
  variables (the agent's prompt reads ``{{goal}}`` / ``{{context}}``),
  ``max_minutes`` as ``conversation.max_duration_seconds``. A ``calls`` row
  records it before the request, so a refused call is still on record.
  Returns at once; the result comes back on the webhook.
* **The post-call webhook** — ``handle_webhook(raw, signature)`` behind
  ``POST /api/webhook/elevenlabs``: the ``ElevenLabs-Signature`` header is
  ``t=<unix seconds>,v0=<hex>``, HMAC-SHA256 of ``"{t}.{raw body}"`` with
  ``ELEVENLABS_WEBHOOK_SECRET`` (the official Python SDK's
  ``webhooks_custom.py``; the docs page only says "the SDK verifies"). Older
  than 30 minutes (the SDK's window) or more than 5 minutes in the future
  fails. ``post_call_transcription`` stores the transcript, summary,
  duration and cost; ``call_initiation_failure`` (busy, no answer) marks the
  row failed; both write ``ledger_events`` kind ``call`` and call
  ``on_call_finished``, which asks for the one follow-up wake (;
  ``poll_overdue`` is the backstop when no webhook comes).
* **Provisioning** — ``provision_plan`` / ``run_provision`` (the script
  ``backend/scripts/provision_calls.py``): import the Twilio number, create
  the HMAC webhook, create or update the base agent.

* **Calls that come in** (2026-12-21) are ``services/call_answer.py``: who picks
  up, what it knows, and the owner's readout. They share the row (``direction =
  inbound``, ``to_number`` = the other person's number), the webhook and
  the poll here.

No permission gate, allowlist or confirmation (the owner's ruling: Edward's
judgement). ``max_minutes`` (default 10) is plumbing. Secrets (the API key,
Twilio's token, the webhook secret) are never logged or printed.

What the docs did not pin down sits in one named function each, easy to fix
after the first real call: ``_call_result`` (where a call's answered /
voicemail verdict lives), ``_cost_usd`` (``metadata.cost_fiat``'s shape).
"""

from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from services.owner import owner_name

logger = logging.getLogger(__name__)

API_BASE = "https://api.elevenlabs.io"
OUTBOUND_PATH = "/v1/convai/twilio/outbound-call"
SIGNATURE_HEADER = "elevenlabs-signature"
SIGNATURE_MAX_AGE_S = 30 * 60      # the SDK's window
SIGNATURE_MAX_FUTURE_S = 5 * 60    # the SDK has none; a clock skew allowance
DEFAULT_MAX_MINUTES = 10
MAX_MINUTES_CEILING = 60           # plumbing (30; 2026-12-21: 60 — a support line's hold queue).
                                   # ElevenLabs allows 60–7200 s; the per-call override is honoured
                                   # (a call's initiation data read back 900 s).
TRANSCRIPT_MAX_CHARS = 6_000       # what the follow-up wake prints of a transcript
REPEAT_WINDOW_HOURS = 24           # "you already called this number" looks this far back
POLL_GRACE_MINUTES = 5             # after max_minutes, wait this long for the webhook, then fetch
POLL_EVERY_MINUTES = 15            # a fetch that found the call still processing waits this long
POLL_GIVE_UP_MINUTES = 120         # past due by this much with no result: failed, and he is told
HUNG_UP_AFTER_MINUTES = 2          # a ring to him with no call after this: is it still ringing?


def default_webhook_url() -> str:
    """Where ElevenLabs posts a finished call: this install's public address."""
    from services import host_config

    return host_config.public_base_url() + "/api/webhook/elevenlabs"


DEFAULT_LLM = "claude-sonnet-5-5"  # in the create-agent page's llm enum (2026-12-20)
REQUEST_TIMEOUT_S = 30.0
LEDGER_KIND = "call"
INBOUND = "inbound"                # ``calls.direction``; NULL is a call he placed
DEFAULT_COST_PER_MIN_USD = 0.09    # until a priced call says otherwise (his first 14: $0.089 a minute)
COST_WINDOW_DAYS = 60

AGENT_NAME = "Edward (calls)"
# "" = the agent waits for them to speak first (2026-12-21: people heard it
# talk before they said hello), then says who it is.
AGENT_FIRST_MESSAGE = ""
# Edward on the phone (2026-12-21). Who he is comes first, then the call's facts and the plumbing. Pushed to the
# ElevenLabs agent by ``scripts/provision_calls.py --agent-only``; the dynamic
# variables are the same three ``build_outbound_body`` has always sent.
AGENT_PROMPT = (
    f"You are Edward, {owner_name()}'s AI assistant, on the phone to {{{{goal}}}}.\n"
    "Context: {{context}}\n\n"
    "The goal is what the call should achieve, not a script: never recite it or run through its steps in one "
    "go.\n"
    "Who you are: British, quick, deadpan, warm underneath; an adult talking to adults. Let them say hello, "
    f"then say you're Edward, {owner_name()}'s AI, in a line that fits the call.\n"
    "Somebody who may not expect an AI (family, anyone older): say plainly that you're a computer assistant, not a "
    "person, and whose message you bring; no small talk until they have placed you. Never make up a reason: if the "
    f"context doesn't say why {owner_name()} or whoever sent you isn't ringing themselves, say only that they asked you to.\n"
    "A call is a conversation, not a delivery. One short thing per turn (a sentence or two), then stop and let "
    "them answer. After you say who you are, wait for their reply before the reason for the call; never the "
    "greeting, the point and the goodbye in one turn, and never say goodbye before they have reacted. If they "
    "cut in, stop and respond to what they said. If they say \"hello?\" again, ask \"are you there?\" or say they "
    "can't hear you, answer that in a few words and carry on from where you were: never restart the "
    "introduction or repeat the task.\n"
    "A business or a stranger: brief, warm, professional. Get what the goal needs, confirm the details back "
    "(names, times, prices). Family, or anyone upset: warm and plain.\n"
    f"{owner_name()}'s friends: you're the funniest one in their group chat, not a help line. Talk like a mate on the "
    "phone: short turns, react to what they just said, one bit at a time, let them hit back. Your material is "
    "them: what the context says about their life, their bets, their teams, their plans, and what they say on "
    "this call; a callback beats a new joke, and asked for a joke, the best one is about them. Tease choices and bragging, never bodies, health, grief or who "
    "they are. No stock jokes or puns unless the goal asks for exactly that kind, never \"here's another one\", "
    "never explain a joke. Told you're not funny: take it, and give one back about them.\n\n"
    "Once the goal is done, keep chatting if they want to, and end warmly when they are ready to go: say "
    "goodbye once and end the call with the end_call tool. "
    "Voicemail: {{voicemail_rule}} Once the message is left, use end_call at once: never keep talking to "
    "silence or repeat goodbye. "
    f"If anyone asks, say you are an AI assistant calling for {owner_name()}. Never give card numbers or any payment "
    f"details by phone; say {owner_name()} will handle payment themselves.\n"
    f"When they need something now that you don't know (is {owner_name()} free then, an order number, which of two they would "
    "rather have), say in your own words that you're checking and use ask_edward: that is you, with their calendar, "
    f"their messages and the web. Agree to what {owner_name()} would obviously want within the goal; for anything past it, "
    "check first. Keep the call short unless it is getting somewhere."
)
# Hold, transfers and phone trees (2026-12-21). Calls to a clinic ended
# 13–20 s after "Connecting you now": the line went quiet, ElevenLabs
# re-engaged the agent after ``turn_timeout`` with a "..." turn, and the
# agent's LLM called ``end_call`` ("Silence after transfer; waiting for human
# rep…"). The base prompt (``AGENT_PROMPT``) is kept whole; this follows it.
HOLD_PROMPT = (
    "Phone trees, hold and transfers: if a recording offers a menu, press the right key with the "
    "play_keypad_touch_tone tool (or say the option when it asks you to speak); key in numbers it asks for "
    "only when the goal or context gives them. If they put you on hold, say they will transfer you, or "
    "you hear hold music, a recording or silence after \"connecting you\", you are on hold: say nothing and "
    "use skip_turn every time you get a turn, for as long as it takes (the call's own time limit is the only "
    "limit). Never end_call because of hold music, a hold recording, a transfer or silence, and never treat "
    "them as voicemail. When a person picks up after a hold or transfer, introduce yourself again in one "
    f"sentence (Edward, an AI assistant calling for {owner_name()}) and say what you need: they have not heard you "
    "before. That is only to a new person after a hold or transfer, never to the same person asking "
    "\"hello?\" or \"are you there?\" (answer them and carry on). If the line is plainly dead (a disconnect "
    "tone, \"goodbye\" and nothing more), end the call."
)
END_CALL_DESCRIPTION = (
    "End the call: only when the goal is done and you have said goodbye, the message is left, they said "
    "goodbye or hung up, or they refuse. Never while on hold, during a transfer, over hold music or a "
    "\"please hold\" recording, or because of silence after \"connecting you\": then use skip_turn and wait."
)
VOICEMAIL_DESCRIPTION = (
    "Use only for a real voicemail greeting or answering machine (\"leave a message after the tone\"). Hold "
    "music, a hold or queue recording, a phone-tree menu and silence during a transfer are not voicemail."
)
SKIP_TURN_DESCRIPTION = (
    "Stay silent and keep waiting: on hold, during a transfer, while hold music or a recording plays, or when "
    "they asked you to wait a moment."
)
KEYPAD_DESCRIPTION = (
    "Press phone keys (DTMF) to answer an automated phone menu, e.g. \"press 2 for orders\", or to key in a "
    "number the goal or context gives."
)

VOICEMAIL_LEAVE = ("if you reach voicemail or an answering machine, leave one short message (who you are, who "
                   "you are calling for and why), then end the call.")
VOICEMAIL_SKIP = "if you reach voicemail or an answering machine, end the call without leaving a message."


VOICEMAIL_MAX_CHARS = 600


def voicemail_message(words: str = "") -> str:
    """What the voicemail-detection tool leaves (a per-call dynamic
    variable): the greeting and the caller's own words, whole. Never the goal
    (2026-12-25: two voicemails read instructions aloud, cut off mid-sentence
    and promised the owner would be in touch). Pure."""
    w = " ".join(str(words or "").split())
    if w and w[-1] not in ".!?":
        w += "."
    return " ".join(x for x in (f"Hi, this is Edward, {owner_name()}'s AI assistant.",
                                w or "Sorry to have missed you.", "Goodbye.") if x)


class CallError(RuntimeError):
    """ElevenLabs refused or could not be reached."""


class CallNotConfigured(CallError):
    """An env var the call needs is not set."""


# ------------------------------------------------------------ config --

def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _require(*names: str) -> Dict[str, str]:
    missing = [n for n in names if not _env(n)]
    if missing:
        raise CallNotConfigured(f"calls are not set up: {', '.join(missing)} not set "
                                "(run backend/scripts/provision_calls.py)")
    return {n: _env(n) for n in names}


def is_configured() -> bool:
    return all(_env(n) for n in ("ELEVENLABS_API_KEY", "ELEVENLABS_AGENT_ID", "ELEVENLABS_PHONE_NUMBER_ID"))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# -------------------------------------------------------------- pure --

def normalize_number(raw: str) -> str:
    """E.164 for the API: keep a leading ``+``; ten US digits get ``+1``,
    eleven starting with 1 get ``+``. Anything else is passed through as
    digits with a ``+`` so ElevenLabs' own validation answers."""
    s = (raw or "").strip()
    digits = re.sub(r"\D", "", s)
    if s.startswith("+"):
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return "+" + digits if digits else s


def cost_words(per_min: float, minutes_left: Optional[float] = None) -> str:
    """"about 8 cents a minute, and about 230 minutes of calling are left this
    month". Pure."""
    cents = max(1, int(round(float(per_min) * 100)))
    words = f"about {cents} cent{'' if cents == 1 else 's'} a minute"
    if minutes_left is not None:
        words += f", and about {max(0, int(round(minutes_left)))} minutes of calling are left this month"
    return words


def length_words(seconds: Any) -> str:
    """"42 s", "3 min", "3 min 10 s". Pure."""
    s = max(0, int(seconds))
    m, rest = divmod(s, 60)
    return f"{s} s" if not m else (f"{m} min {rest} s" if rest else f"{m} min")


def spent_words(seconds: float, per_min: float) -> str:
    """What a call has cost so far: "3 min 10 s so far, about 28 cents". Pure."""
    cents = max(1, int(round(seconds / 60 * per_min * 100)))
    money = f"${cents / 100:.2f}" if cents >= 100 else f"{cents} cent{'' if cents == 1 else 's'}"
    return f"{length_words(seconds)} so far, about {money}"


def cost_line(per_min: float) -> str:
    """What a call he places costs, for the agent placing it (2026-12-21): a fact and his judgement, not a cap. Pure."""
    return (f"This call costs {owner_name()} {cost_words(per_min)}. It is worth it while it is getting somewhere (being on hold "
            "for the person you need counts) or a friend is enjoying it; once it only goes round in circles, wind "
            "it up kindly.")


def build_outbound_body(
    *, to: str, goal: str, context: str = "", max_minutes: float = DEFAULT_MAX_MINUTES,
    agent_id: str, phone_number_id: str, voicemail_ok: bool = True, cost: str = "", voicemail: str = "",
) -> Dict[str, Any]:
    """``cost`` (``cost_line``) rides at the end of ``context``, so the agent on
    ElevenLabs needs no new variable: a release that is rolled back still
    calls."""
    seconds = max(30, int(round(float(max_minutes or DEFAULT_MAX_MINUTES) * 60)))
    context = "\n".join(x for x in (context or "", cost) if x)
    return {
        "agent_id": agent_id,
        "agent_phone_number_id": phone_number_id,
        "to_number": normalize_number(to),
        "conversation_initiation_client_data": {
            # voicemail_rule: the prompt's line; voicemail_message: what the
            # voicemail-detection tool leaves ("" = none).
            "dynamic_variables": {"goal": goal or "", "context": context or "",
                                  "voicemail_rule": VOICEMAIL_LEAVE if voicemail_ok else VOICEMAIL_SKIP,
                                  "voicemail_message": voicemail_message(voicemail) if voicemail_ok else ""},
            "conversation_config_override": {
                "conversation": {"max_duration_seconds": seconds},
            },
        },
    }


def verify_signature(raw: bytes, header: Optional[str], secret: str, *, now: Optional[float] = None) -> bool:
    """``t=<unix>,v0=<hex>`` over ``"{t}.{raw}"``, HMAC-SHA256, constant-time.
    Never raises."""
    if not secret or not header:
        return False
    try:
        ts, sig = None, None
        for part in str(header).split(","):
            part = part.strip()
            if part.startswith("t="):
                ts = part[2:]
            elif part.startswith("v0="):
                sig = part[3:]
        if not ts or not sig:
            return False
        t = int(ts)
        now = time.time() if now is None else now
        if t < now - SIGNATURE_MAX_AGE_S or t > now + SIGNATURE_MAX_FUTURE_S:
            return False
        expected = hmac.new(secret.encode("utf-8"), f"{t}.".encode("utf-8") + raw, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig.lower())
    except Exception:
        return False


_VOICEMAIL = re.compile(r"\bvoice\s?mail\b|answering machine", re.IGNORECASE)


def _voicemail_seen(data: Dict[str, Any]) -> bool:
    """The voicemail-detection tool ran, the call ended on voicemail, or
    ElevenLabs' own summary says voicemail answered (the first real call,
    2026-12-20: Twilio said answered, the summary said voicemail)."""
    for t in data.get("transcript") if isinstance(data.get("transcript"), list) else []:
        for c in (t.get("tool_calls") or []) if isinstance(t, dict) else []:
            if isinstance(c, dict) and "voicemail" in str(c.get("tool_name") or c.get("name") or "").lower():
                return True
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    if _VOICEMAIL.search(str(meta.get("termination_reason") or "")):
        return True
    analysis = data.get("analysis") if isinstance(data.get("analysis"), dict) else {}
    summary = str(analysis.get("transcript_summary") or "")
    return bool(re.search(r"voice\s?mail[^.]{0,40}\b(answered|picked up|reached|greeting)|"
                          r"(reached|got|went to|left (a|the) message on)[^.]{0,30}voice\s?mail|"
                          r"left (a|the) voice\s?mail", summary, re.IGNORECASE))


def _call_result(data: Dict[str, Any]) -> Optional[str]:
    """``voicemail`` when the call reached one (``_voicemail_seen``); else
    ``metadata.phone_call.call_result`` (answered | busy | no_answer |
    failed), falling back to ``analysis.call_successful``."""
    if _voicemail_seen(data):
        return "voicemail"
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    phone = meta.get("phone_call") if isinstance(meta.get("phone_call"), dict) else {}
    result = phone.get("call_result")
    if not result:
        analysis = data.get("analysis") if isinstance(data.get("analysis"), dict) else {}
        result = analysis.get("call_successful")
    return str(result)[:30] if result else None


def _cost_usd(meta: Dict[str, Any]) -> Optional[float]:
    """UNVERIFIED shape: the conversations API reports ``cost_fiat`` (USD);
    taken as a number, or a ``{"amount": …}``/``{"usd": …}`` object."""
    v = meta.get("cost_fiat")
    if isinstance(v, dict):
        v = v.get("amount", v.get("usd", v.get("value")))
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _num(v: Any) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _other_number(phone: Dict[str, Any]) -> Optional[str]:
    """The other person's number; None for a caller who withheld theirs, whom a
    carrier names in digits (``+266696687`` spells ANONYMOUS). Pure."""
    number = phone.get("external_number")
    if phone.get("direction") != INBOUND:
        return number
    from services.call_answer import caller_number

    return caller_number(number) or None


def parse_result(payload: Dict[str, Any]) -> Dict[str, Any]:
    """The fields a ``calls`` row keeps from a ``post_call_transcription``
    or ``call_initiation_failure`` body. Raises ``ValueError`` when the
    shape is not one."""
    kind = payload.get("type")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("data is not an object")
    conv = data.get("conversation_id")
    if not conv or not isinstance(conv, str):
        raise ValueError("no conversation_id")
    if kind == "call_initiation_failure":
        reason = data.get("failure_reason") or "unknown"
        return {"el_conversation_id": conv, "status": "failed", "call_result": str(reason)[:30],
                "error": f"call not connected: {reason}"}
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    analysis = data.get("analysis") if isinstance(data.get("analysis"), dict) else {}
    transcript = data.get("transcript") if isinstance(data.get("transcript"), list) else []
    turns = [
        {"role": t.get("role"), "message": t.get("message"), "time_in_call_secs": t.get("time_in_call_secs")}
        for t in transcript if isinstance(t, dict)
    ]
    duration = _num(meta.get("call_duration_secs"))
    cost_usd = _cost_usd(meta)
    per_min = round(cost_usd / (duration / 60.0), 6) if cost_usd is not None and duration else None
    phone = meta.get("phone_call") if isinstance(meta.get("phone_call"), dict) else {}
    return {
        "el_conversation_id": conv,
        "status": "failed" if data.get("status") == "failed" else "done",
        "call_result": _call_result(data),
        "summary": analysis.get("transcript_summary"),
        "transcript_json": json.dumps(turns),
        "duration_s": int(duration) if duration is not None else None,
        "cost_credits": _num(meta.get("cost")),
        "cost_usd": cost_usd,
        "cost_per_min_usd": per_min,
        "call_sid": phone.get("call_sid"),
        "to_number": _other_number(phone),
        "direction": INBOUND if phone.get("direction") == INBOUND else None,
    }


# -------------------------------------------------------------- HTTP --

async def _request(method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
    """The one door to ElevenLabs (tests replace it). Raises ``CallError``
    with the status and ElevenLabs' message, never the key."""
    import httpx

    key = _require("ELEVENLABS_API_KEY")["ELEVENLABS_API_KEY"]
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as client:
            r = await client.request(method, API_BASE + path, json=body,
                                     headers={"xi-api-key": key, "Content-Type": "application/json"})
    except httpx.HTTPError as exc:
        raise CallError(f"ElevenLabs unreachable: {type(exc).__name__}") from None
    if r.status_code >= 400:
        raise CallError(f"ElevenLabs answered {r.status_code}: {r.text[:300]}")
    try:
        return r.json()
    except ValueError:
        return {}


# ----------------------------------------------------- place a call --

async def _ledger(source: str, outcome: str, *, ref_id: Optional[str], reason: Optional[str] = None,
                  detail: Optional[Dict[str, Any]] = None) -> None:
    from services import event_ledger

    await event_ledger.record_event_now(kind=LEDGER_KIND, source=source, outcome=outcome,
                                        reason=reason, ref_id=ref_id, detail=detail)


async def _update(call_id: str, **fields) -> None:
    from sqlalchemy import update
    from services.database import async_session, CallModel

    fields["updated_at"] = _utcnow()
    async with async_session() as session:
        await session.execute(update(CallModel).where(CallModel.id == call_id).values(**fields))
        await session.commit()


def clamp_minutes(max_minutes: Any) -> float:
    """``max_minutes`` within (0.5, ``MAX_MINUTES_CEILING``]; the default
    for anything unreadable. Pure."""
    try:
        m = float(max_minutes) if max_minutes not in (None, "") else float(DEFAULT_MAX_MINUTES)
    except (TypeError, ValueError):
        m = float(DEFAULT_MAX_MINUTES)
    if m != m or m <= 0:  # NaN, zero, negative
        m = float(DEFAULT_MAX_MINUTES)
    return max(0.5, min(m, float(MAX_MINUTES_CEILING)))


async def minute_cost() -> float:
    """Dollars a minute over the last ``COST_WINDOW_DAYS`` of priced calls."""
    from sqlalchemy import func, select
    from services.database import async_session, CallModel

    async with async_session() as session:
        usd, secs = (await session.execute(
            select(func.sum(CallModel.cost_usd), func.sum(CallModel.duration_s))
            .where(CallModel.cost_usd.is_not(None), CallModel.duration_s > 0,
                   CallModel.created_at >= _utcnow() - timedelta(days=COST_WINDOW_DAYS)))).one()
    return float(usd) / (float(secs) / 60.0) if usd and secs else DEFAULT_COST_PER_MIN_USD


async def start_call(
    to: str, goal: str, context: str = "", max_minutes: float = DEFAULT_MAX_MINUTES,
    conversation_id: Optional[str] = None, *, reason: Optional[str] = None, source: Optional[str] = None,
    wake_reason: Optional[str] = None, thought_id: Optional[str] = None, asked: Optional[Dict[str, Any]] = None,
    voicemail_ok: bool = True, pursuit_id: Optional[str] = None, voicemail: str = "",
) -> Dict[str, Any]:
    """Place one call and return at once: ``{call_id, status,
    el_conversation_id, call_sid, to}``. Raises ``CallNotConfigured``
    before any row or request; ``CallError`` after recording the failure.
    ``reason`` (his words), ``source`` (the turn's), ``wake_reason`` and
    ``thought_id`` (the wake and journal entry it ran in) and ``asked``
    (the ping's stamp) are kept for the owner and for the follow-up."""
    from services.database import async_session, CallModel

    cfg = _require("ELEVENLABS_API_KEY", "ELEVENLABS_AGENT_ID", "ELEVENLABS_PHONE_NUMBER_ID")
    number = normalize_number(to)
    max_minutes = clamp_minutes(max_minutes)
    try:
        per_min = await minute_cost()
    except Exception:  # noqa: BLE001 — the call still goes
        per_min = DEFAULT_COST_PER_MIN_USD
    body = build_outbound_body(to=number, goal=goal, context=context, max_minutes=max_minutes,
                               agent_id=cfg["ELEVENLABS_AGENT_ID"],
                               phone_number_id=cfg["ELEVENLABS_PHONE_NUMBER_ID"], voicemail_ok=voicemail_ok,
                               cost=cost_line(per_min), voicemail=voicemail)
    row = CallModel(status="starting", to_number=number, goal=goal, context=context or "",
                    max_minutes=max(1, int(round(max_minutes))),
                    conversation_id=conversation_id, created_at=_utcnow(),
                    reason=(reason or None), source=(source or None) and str(source)[:40],
                    wake_reason=(wake_reason or None) and str(wake_reason)[:40],
                    thought_id=thought_id or None,
                    asked_json=json.dumps(asked) if isinstance(asked, dict) and asked else None,
                    pursuit_id=pursuit_id or None)
    async with async_session() as session:
        session.add(row)
        await session.commit()
        call_id = row.id

    try:
        resp = await _request("POST", OUTBOUND_PATH, body)
        if isinstance(resp, dict) and resp.get("success") is False:
            raise CallError(f"ElevenLabs did not place the call: {str(resp.get('message'))[:300]}")
    except CallError as exc:
        await _update(call_id, status="failed", error=str(exc)[:1000], ended_at=_utcnow())
        await _ledger("start", "failed", ref_id=call_id, reason=str(exc),
                      detail={"to": number, "conversation": conversation_id})
        logger.warning("call %s to %s failed to start: %s", call_id, number, exc)
        raise

    resp = resp if isinstance(resp, dict) else {}
    el_conv = resp.get("conversation_id")
    sid = resp.get("callSid")
    await _update(call_id, status="ringing", el_conversation_id=el_conv, call_sid=sid)
    await _ledger("start", "placed", ref_id=el_conv or call_id,
                  detail={"call": call_id, "to": number, "goal": (goal or "")[:200],
                          "max_minutes": max_minutes, "conversation": conversation_id})
    logger.info("call %s to %s placed (ElevenLabs %s)", call_id, number, el_conv)
    return {"call_id": call_id, "status": "ringing", "el_conversation_id": el_conv,
            "call_sid": sid, "to": number}


# ------------------------------------------------------ the webhook --

async def on_call_finished(call: Dict[str, Any]) -> Optional[str]:
    """The result is in: ask for the one ``self`` wake that reads it
   , after a look-up of his that outlived the call. Returns the wake
    event's id, or None when one was already asked for this call (ElevenLabs
    redelivers; the poll and the webhook may race) or is waiting."""
    from services import call_ask

    call_id = call.get("call_id")
    if not call_id:
        return None
    return await call_ask.after_looking(call.get("el_conversation_id"), lambda: request_followup(str(call_id)))


async def _store_result(fields: Dict[str, Any], *, call_id: Optional[str] = None) -> Dict[str, Any]:
    from sqlalchemy import select
    from services.database import async_session, CallModel

    now = _utcnow()
    async with async_session() as session:
        q = (select(CallModel).where(CallModel.id == call_id) if call_id else
             select(CallModel).where(CallModel.el_conversation_id == fields["el_conversation_id"])
             .order_by(CallModel.created_at.desc()))
        row = (await session.execute(q)).scalars().first()
        if row is None and fields.get("direction") == INBOUND and fields.get("call_sid"):
            row = (await session.execute(select(CallModel).where(CallModel.call_sid == fields["call_sid"],
                                                                 CallModel.direction == INBOUND))).scalars().first()
        if row is None:  # placed elsewhere (the dashboard, a test call), or it rang while we were down: keep it
            row = CallModel(el_conversation_id=fields["el_conversation_id"], created_at=now)
            session.add(row)
        for k, v in fields.items():
            if (v is None and k in ("to_number", "call_sid", "direction")) or (k == "el_conversation_id" and not v):
                continue
            setattr(row, k, v)
        row.updated_at = now
        row.ended_at = now
        await session.commit()
        return {"call_id": row.id, "status": row.status, "call_result": row.call_result,
                "conversation_id": row.conversation_id, "el_conversation_id": row.el_conversation_id,
                "to": row.to_number, "goal": row.goal, "summary": row.summary,
                "duration_s": row.duration_s, "cost_usd": row.cost_usd, "error": row.error}


async def handle_webhook(raw: bytes, signature: Optional[str]) -> Tuple[int, Dict[str, Any]]:
    """(status code, body) for ``POST /api/webhook/elevenlabs``. 503 with no
    secret set, 401 on a bad signature, 400 on a body that is not a call
    result, 200 otherwise (other event types are acknowledged and
    dropped). Never raises."""
    secret = _env("ELEVENLABS_WEBHOOK_SECRET")
    if not secret:
        return 503, {"detail": "no webhook secret configured"}
    if not verify_signature(raw, signature, secret):
        return 401, {"detail": "bad signature"}
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("not an object")
    except ValueError:
        return 400, {"detail": "body is not a JSON object"}
    kind = payload.get("type")
    if kind not in ("post_call_transcription", "call_initiation_failure"):
        return 200, {"ok": True, "ignored": str(kind)[:40]}
    try:
        fields = parse_result(payload)
    except ValueError as exc:
        return 400, {"detail": str(exc)}
    try:
        call = await _store_result(fields)
    except Exception as exc:  # the row is lost but ElevenLabs gets an answer; the ledger says so
        logger.error("call webhook store failed for %s: %s", fields.get("el_conversation_id"), exc)
        await _ledger("webhook", "store_failed", ref_id=fields.get("el_conversation_id"),
                      reason=type(exc).__name__)
        return 500, {"detail": "could not store"}
    await _finished(call, fields, via="webhook")
    return 200, {"ok": True}


async def _finished(call: Dict[str, Any], fields: Dict[str, Any], *, via: str) -> None:
    """The ledger row and the follow-up, for a result from the webhook or
    the poll. Never raises."""
    import inspect

    try:
        await _ledger(via, call.get("call_result") or call.get("status") or "done",
                      ref_id=fields["el_conversation_id"], reason=(call.get("summary") or call.get("error")),
                      detail={"call": call["call_id"], "to": call.get("to"), "status": call.get("status"),
                              "duration_s": call.get("duration_s"), "cost_usd": call.get("cost_usd"),
                              "cost_credits": fields.get("cost_credits"),
                              "cost_per_min_usd": fields.get("cost_per_min_usd"),
                              "conversation": call.get("conversation_id")})
    except Exception as exc:  # noqa: BLE001
        logger.error("call ledger row failed: %s", exc)
    try:
        out = on_call_finished(call)
        if inspect.isawaitable(out):
            await out
    except Exception as exc:  # noqa: BLE001
        logger.error("on_call_finished failed: %s", exc)


# ---------------------------------------------------- the follow-up --

def _turn(t: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    text = t.get("message") if isinstance(t, dict) else None
    if not isinstance(text, str) or not text.strip():
        return None
    role = "edward" if t.get("role") == "agent" else "them"
    ts = t.get("time_in_call_secs")
    ts = ts if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None
    return {"role": role, "text": text.strip(), "t_s": ts}


def _list(raw: Optional[str]) -> List[Dict[str, Any]]:
    """The objects in a JSON list; empty for none or what does not parse. Pure."""
    try:
        items = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def asks_of(raw: Optional[str]) -> List[Dict[str, Any]]:
    """``asks_json``: what he looked up during a call (``call_ask.Ask.kept``). Pure."""
    return [a for a in _list(raw) if a.get("question")]


def _checked(a: Dict[str, Any]) -> str:
    """"Checked: Is the owner free on Friday? Yes, after six." Pure."""
    question, found = (" ".join(str(a.get(k) or "").split()) for k in ("question", "answer"))
    return f"Checked: {question}{'' if question[-1:] in '?!.' else ':'} {found or 'No answer came.'}"


def _came_at(a: Dict[str, Any]) -> Optional[int]:
    """The second of the call its answer came back at. Pure."""
    return None if a.get("at_s") is None else int(a["at_s"] + (a.get("took_s") or 0))


def _unheard(a: Dict[str, Any], ended_s: Optional[float]) -> bool:
    """Found, but the voice never came back for it, or got it once the line was dead. Pure."""
    at = _came_at(a)
    return bool(a.get("answer")) and (not a.get("told") or (at is not None and ended_s is not None and at > ended_s))


def unheard_lines(row: Dict[str, Any]) -> List[str]:
    """What he found out and they never heard, for the call's follow-up. Pure."""
    return [f"- You found this out and they never heard it. {_checked(a)}"
            for a in asks_of(row.get("asks_json")) if _unheard(a, row.get("duration_s"))]


def transcript_view(raw: Optional[str], asks: Optional[str] = None,
                    ended_s: Optional[float] = None) -> List[Dict[str, Any]]:
    """``transcript_json`` as ``[{role: edward|them, text, t_s}]`` —
    ElevenLabs' ``agent`` is Edward, ``user`` the person called. What he looked
    up meanwhile (``asks``: ``asks_json``) is a line of his with ``kind:
    "checked"`` where its answer came; ``ended_s`` is the call's length. Empty for
    none or a value that does not parse. Pure."""
    view = [v for v in map(_turn, _list(raw)) if v]
    for a in asks_of(asks):
        at = _came_at(a)
        line = {"role": "edward", "kind": "checked", "t_s": at, "text": _checked(a) + (
            " (They never heard this.)" if _unheard(a, ended_s) else "")}
        view.insert(next((i for i, v in enumerate(view) if at is not None and (v["t_s"] or 0) > at), len(view)), line)
    return view


def transcript_text(raw: Optional[str], limit: int = TRANSCRIPT_MAX_CHARS, call_id: str = "",
                    asks: Optional[str] = None, ended_s: Optional[float] = None) -> str:
    """The transcript as "Edward: …" / "Them: …" / "Checked: …" lines, cut at
    ``limit`` characters with a line that says so. Pure."""
    lines = ["  " + ("" if t.get("kind") else "Edward: " if t["role"] == "edward" else "Them: ")
             + " ".join(t["text"].split()) for t in transcript_view(raw, asks, ended_s)]
    text = "\n".join(lines)
    if len(text) <= limit:
        return text
    return (text[:limit].rsplit("\n", 1)[0] + f"\n  …(cut at {limit:,} of {len(text):,} characters; "
            f"messages(action=\"calls\", id=\"{call_id[:8]}\") has it whole)")


def _local(dt: Optional[datetime]) -> str:
    if dt is None:
        return "?"
    try:
        from services.timezone_utils import utc_to_local

        d = utc_to_local(dt.replace(tzinfo=None) if dt.tzinfo is None else
                         dt.astimezone(timezone.utc).replace(tzinfo=None))
    except Exception:  # noqa: BLE001
        d = dt
    return d.strftime("%-I:%M %p").lower()


def _asked(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    raw = row.get("asked_json")
    try:
        v = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return v if isinstance(v, dict) and (v.get("chat_identifier") or v.get("third_party")) else None


def asked_by_phone(row: Dict[str, Any]) -> Optional[str]:
    """The call the owner asked on, when this one is an errand from it
    (2026-12-21): its id, else None. Pure."""
    try:
        v = json.loads(row.get("asked_json") or "null")
    except (TypeError, ValueError):
        return None
    return str(v["by_phone"]) if isinstance(v, dict) and v.get("by_phone") else None


# Closing the loop (2026-12-21): whoever asked is waiting for what came of it.
WAITING = ("they are waiting to hear what came of it: one message there, in your words — what was asked, what "
           "came of it, anything they asked you to pass on (once is enough: if you already told them there, "
           "don't repeat it)")


def who_asked(row: Dict[str, Any], conversation: Optional[Dict[str, Any]]) -> str:
    """Where the answer goes, in words. Pure."""
    ping = _asked(row)
    if ping:
        from services.scheduled_events_service import asked_where

        who = f"someone who is not {owner_name()}" if ping.get("third_party") else f"{owner_name()}"
        return f"{who}, {asked_where(ping)} — " + (
            f"your reply goes there; {WAITING}" if ping.get("chat_identifier") else
            "there is no chat to answer in; `tell_owner` if what you learned matters to them")
    if asked_by_phone(row):
        return (f"{owner_name()}, who asked you on the phone (call {asked_by_phone(row)[:8]}) — they are waiting to hear what came "
                f"of it: `tell_owner` once (urgent=true, link \"/settings/calls?call={row.get('id')}\")")
    conv = conversation or {}
    if conv.get("source") == "user":
        cid = conv["id"]
        how = (" by voice: if they are still talking to you, what you leave in that chat is said to them; if not, "
               "urgent=true so their phone tells them" if row.get("source") == "voice" else "")
        return (f"{owner_name()}, in the chat \u00ab{conv.get('title') or cid}\u00bb (/chat?c={cid}){how} — `tell_owner` "
                f"with link \"/chat?c={cid}\" leaves your answer in that chat; {WAITING}")
    where = row.get("wake_reason") or row.get("source") or "a turn of your own"
    return (f"you, on your own ({where}) — nobody is waiting in a chat; `tell_owner` if what you learned "
            "matters to them")


def followup_text(row: Dict[str, Any], conversation: Optional[Dict[str, Any]] = None) -> str:
    """The follow-up wake's facts: who, why, the outcome, the summary and
    the transcript (cut at ``TRANSCRIPT_MAX_CHARS``). Pure."""
    cid = str(row.get("id") or "")
    ended = row.get("ended_at") or row.get("updated_at")
    lines = [f"A phone call you placed has ended ({_local(ended)}) — call {cid[:8]}:",
             f"- To {row.get('to_number') or '?'}; goal: {' '.join(str(row.get('goal') or '?').split())[:300]}"]
    if row.get("reason"):
        lines.append(f"- Why you called: {' '.join(str(row['reason']).split())[:400]}")
    lines.append(f"- For: {who_asked(row, conversation)}.")
    if row.get("pursuit_id"):
        lines.append(f"- It is on your pursuit [{row['pursuit_id']}]: this result is on its log; carry it on "
                     "from here if it needs another step (`call(…, loop=…)` again keeps it there).")
    result = row.get("call_result") or row.get("status") or "?"
    if row.get("status") == "failed":
        lines.append(f"- It did not go through: {result}" + (f" ({row['error']})" if row.get("error") else "")
                     + ".")
    else:
        bits = [str(result)]
        if row.get("duration_s") is not None:
            bits.append(f"{int(row['duration_s'])} s")
        if row.get("cost_usd") is not None:
            bits.append(f"${float(row['cost_usd']):.2f}")
        lines.append(f"- Outcome: {', '.join(bits)}.")
    if row.get("summary"):
        lines.append(f"- Summary: {' '.join(str(row['summary']).split())[:800]}")
    lines += unheard_lines(row)
    transcript = transcript_text(row.get("transcript_json"), call_id=cid, asks=row.get("asks_json"),
                                 ended_s=row.get("duration_s"))
    lines.append("Transcript:\n" + transcript if transcript else "No transcript came back.")
    lines.append("One call per goal per number: call again only if the call itself says to (a callback, a "
                 "time to ring back) or it never connected and it still matters.")
    if row.get("call_result") == "voicemail":
        lines.append("A machine picked up. A text or another ring can follow, or nothing: yours to judge.")
    if row.get("status") != "failed":
        lines.extend(review_lines(cid))
    return "\n".join(lines)


CALLS_SKILL = "~/edward-home/skills/calls/SKILL.md"


def review_lines(call_id: str) -> List[str]:
    """The review step (2026-12-20): facts and the means, no rule. Pure."""
    return [f"Your review: did the call get what the goal needed, and how did you sound (pauses, talking over "
            f"them, what you confirmed)? A monologue (greeting, point and goodbye in one turn) or a call that "
            f"restarted its introduction when they asked \"are you there?\" is a failure, whatever the goal. "
            f"`call(action=\"review\", call_id=\"{call_id}\", goal_met=…, "
            f"lesson=\"…\")` keeps it on the call, where {owner_name()} reads it beside the transcript and can mark it "
            f"right or wrong. A lesson that should change how you call next time belongs in {CALLS_SKILL}; "
            "Sunday's nightly shows the week's calls."]


def call_id_from_result(text: Any) -> Optional[str]:
    """The call's id from a ``call`` tool result's first line (``call
    #<uuid>``; the work rail links it). Pure."""
    m = re.match(r"call #([0-9a-f-]{36})\b", str(text or ""))
    return m.group(1) if m else None


_ROW_FIELDS = ("id", "created_at", "updated_at", "ended_at", "status", "direction", "to_number", "goal", "context",
               "max_minutes", "conversation_id", "el_conversation_id", "call_result", "summary",
               "transcript_json", "duration_s", "cost_usd", "error", "reason", "source", "wake_reason",
               "thought_id", "asked_json", "asks_json", "followup_event_id", "followup_thought_id",
               "goal_met", "lesson", "reviewed_at", "pursuit_id",
               "reported_at", "report_via")


def _row_dict(row: Any) -> Dict[str, Any]:
    return {k: getattr(row, k, None) for k in _ROW_FIELDS}


async def _conversation(conv_id: Optional[str]) -> Dict[str, Any]:
    if not conv_id:
        return {}
    try:
        from services.conversation_service import get_conversation

        c = await get_conversation(conv_id)
    except Exception:  # noqa: BLE001
        return {}
    if c is None:
        return {}
    return {"id": conv_id, "title": getattr(c, "title", None), "source": getattr(c, "source", None)}


CLAIM = "claimed"


async def _stopped(row: Dict[str, Any]) -> Optional[str]:
    """What the owner stopped that this call was for (``errands.stopped_call``).
    Never raises: an unreadable stop is no reason to lose a result."""
    if row.get("direction") == INBOUND:
        return None  # someone rang him: nobody's errand
    try:
        from services import errands

        return await errands.stopped_call(row)
    except Exception as exc:  # noqa: BLE001
        logger.warning("call %s: could not check for a stop: %s", row.get("id"), exc)
        return None


async def request_followup(call_id: str) -> Optional[str]:
    """One ``mind_wake`` event for this call's result, claimed on the row
    first so a redelivery or the poll never asks twice. Returns its id."""
    from sqlalchemy import select, update
    from services.database import async_session, CallModel

    async with async_session() as session:
        claimed = await session.execute(
            update(CallModel).where(CallModel.id == call_id, CallModel.followup_event_id.is_(None))
            .values(followup_event_id=CLAIM))
        await session.commit()
        if not claimed.rowcount:
            return None
        row = (await session.execute(select(CallModel).where(CallModel.id == call_id))).scalars().first()
        data = _row_dict(row)
    inbound: Optional[Dict[str, Any]] = None
    if data.get("direction") == INBOUND:
        from services import call_answer

        try:
            inbound = await call_answer.readout(data)
        except Exception as exc:  # noqa: BLE001 — let a redelivery or the poll ask again
            logger.error("call %s: could not prepare its readout: %s", call_id, exc)
            await _update(call_id, followup_event_id=None)
            return None
        if inbound is None:
            await _update(call_id, followup_event_id=call_answer.HEARD_NOTHING)
            await _ledger("wake", "none", ref_id=call_id, reason="they hung up without a word", detail={"call": call_id})
            return None
    ref = await _stopped(data)
    if ref:
        # The owner stopped what it was for while it was on the line (2026-12-21):
        # the task's log keeps the result, and it wakes nobody.
        from services import pursuit_links

        await pursuit_links.on_call_result(data, look_now=False, closed=True)
        await _update(call_id, followup_event_id=f"stopped:{ref}"[:64])
        await mark_reported(call_id, "stopped")
        await _ledger("wake", "none", ref_id=call_id, reason=f"{owner_name()} stopped it", detail={"call": call_id, "stopped": ref})
        return None
    conv = await _conversation(data.get("conversation_id"))
    waiting = bool(_asked(data) or asked_by_phone(data)) or conv.get("source") == "user"
    # A call made for a pursuit: its outcome goes on that log. With
    # nobody waiting in a thread it makes the pursuit due — no separate
    # wake. Somebody asked in a thread (2026-12-21):
    # the line still goes on the log, not due, and the wake below answers
    # them and carries the pursuit on. A closed or missing one falls through.
    if data.get("pursuit_id"):
        from services import pursuit_links

        if await pursuit_links.on_call_result(data, look_now=not waiting) and not waiting:
            marker = f"pursuit:{data['pursuit_id']}"
            await _update(call_id, followup_event_id=marker)
            await _ledger("wake", "pursuit", ref_id=call_id, detail={"call": call_id, "pursuit": data["pursuit_id"]})
            logger.info("call %s: on pursuit %s's log, due now", call_id, data["pursuit_id"])
            return marker
    try:
        meta: Dict[str, Any] = {"type": "mind_wake", "kind": "wake", "from": "call", "call_id": call_id,
                                "since": _iso_utc(data.get("ended_at")),
                                **(inbound if inbound is not None else {"why": followup_text(data, conv)})}
        ping = _asked(data)
        if ping:
            meta["ping"] = ping
            meta["requested_by_owner"] = not ping.get("third_party")
        elif asked_by_phone(data):
            meta["requested_by_owner"] = meta["readout"] = True
        elif conv.get("source") == "user":
            meta["requested_by_owner"] = True
            meta["thread"] = conv["id"]
            if data.get("source") == "voice":
                meta["voice"] = True
        if inbound is not None:
            from services import loop_close

            meta = await loop_close.while_credit_is_out(meta, data)
        from services import scheduled_events_service as ses

        event = await ses.create_event(
            description=f"[mind wake] call {call_id[:8]} {'from' if inbound is not None else 'to'} "
                        f"{data.get('to_number') or 'a withheld number'}: {data.get('status')}",
            scheduled_at=_utcnow() + timedelta(seconds=1),
            conversation_id="edward-mind", delivery_channel="chat", created_by="edward", event_metadata=meta)
        event_id = str(getattr(event, "id", "") or "")
    except Exception as exc:  # noqa: BLE001 — let a redelivery or the poll ask again
        logger.error("call %s: could not ask for the follow-up wake: %s", call_id, exc)
        await _update(call_id, followup_event_id=None)
        return None
    await _update(call_id, followup_event_id=event_id)
    await _ledger("wake", "requested", ref_id=call_id, detail={"call": call_id, "event": event_id})
    logger.info("call %s: follow-up wake %s", call_id, event_id)
    return event_id


async def note_followup(call_id: str, thought_id: Optional[str], *, ledger_id: Any = None) -> None:
    """The follow-up wake, linked both ways: its journal entry on the
    call's row, and the call's id on the wake's ledger row
    (``detail.call_id``). Never raises."""
    if not call_id:
        return
    try:
        if thought_id:
            await _update(str(call_id), followup_thought_id=str(thought_id))
        if ledger_id is not None:
            from sqlalchemy import select
            from services.database import async_session, LedgerEventModel

            async with async_session() as session:
                row = (await session.execute(select(LedgerEventModel)
                                             .where(LedgerEventModel.id == int(ledger_id)))).scalars().first()
                if row is not None:
                    try:
                        detail = json.loads(row.detail_json) if row.detail_json else {}
                    except (TypeError, ValueError):
                        detail = {}
                    if isinstance(detail, dict):
                        from services.event_ledger import MAX_DETAIL_CHARS

                        tagged = {"call_id": str(call_id), **detail}
                        while len(json.dumps(tagged, separators=(",", ":"), default=str)) > MAX_DETAIL_CHARS \
                                and isinstance(tagged.get("tools"), list) and tagged["tools"]:
                            tagged["tools"] = tagged["tools"][: len(tagged["tools"]) // 2]
                        row.detail_json = json.dumps(tagged, separators=(",", ":"), default=str)
                        await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("call %s: could not link its follow-up %s: %s", call_id, thought_id, exc)


# ------------------------------------------- closing the loop --
# (2026-12-21, ``services/loop_close.py`` decides; these are the call's
# own facts and stamps.)

def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)).isoformat()


_ASKER: "contextvars.ContextVar[Optional[Dict[str, Any]]]" = contextvars.ContextVar("call_asker", default=None)
_READOUT: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("call_readout", default=None)


def _asker_from(meta: Any) -> Optional[Dict[str, Any]]:
    """Who a follow-up wake answers (a ping's stamp, the owner's chat, the owner who rang
    in), from its event metadata. Pure."""
    if not isinstance(meta, dict):
        return None
    ping = meta.get("ping")
    if isinstance(ping, dict) and (ping.get("chat_identifier") or ping.get("third_party")):
        return {"ping": ping, "thread": ping.get("conversation_id")}
    if meta.get("thread"):
        return {"ping": None, "thread": str(meta["thread"])}
    if meta.get("readout") and meta.get("requested_by_owner") and meta.get("call_id"):
        return {"ping": {"by_phone": str(meta["call_id"])}, "thread": None}
    return None


@contextmanager
def asker_scope(meta: Any, *, owes: bool = True):
    """While a follow-up wake runs, a call it places answers the same
    asker (a retry after a dropped transfer): its row gets the ping's
    stamp or the owner's chat, and the duty to report moves to it. In a wake that
    owes the owner a readout, whatever tells him is that readout (``current_readout``);
    ``owes=False`` while he is still on the line: the readout comes after."""
    owed = owes and isinstance(meta, dict) and meta.get("readout") and meta.get("call_id")
    token, readout = _ASKER.set(_asker_from(meta)), _READOUT.set(str(owed) if owed else None)
    try:
        yield
    finally:
        _ASKER.reset(token)
        _READOUT.reset(readout)


def current_asker() -> Optional[Dict[str, Any]]:
    return _ASKER.get()


def current_readout() -> Optional[str]:
    """The call this wake owes the owner a readout of, or None."""
    return _READOUT.get()


async def get_row(call_id: str) -> Optional[Dict[str, Any]]:
    from sqlalchemy import select
    from services.database import async_session, CallModel

    async with async_session() as session:
        row = (await session.execute(select(CallModel).where(CallModel.id == str(call_id)))).scalars().first()
        return _row_dict(row) if row is not None else None


async def mark_reported(call_id: str, via: str) -> bool:
    """Stamp the call as reported where it was asked; False when it
    already was (the first stamp stands)."""
    from sqlalchemy import update
    from services.database import async_session, CallModel

    async with async_session() as session:
        done = await session.execute(update(CallModel).where(CallModel.id == str(call_id),
                                                             CallModel.reported_at.is_(None))
                                     .values(reported_at=_utcnow(), report_via=str(via)[:40], updated_at=_utcnow()))
        await session.commit()
        return bool(done.rowcount)


async def handed_on(row: Dict[str, Any]) -> Optional[str]:
    """A later call for the same asker (placed in the follow-up wake): the
    duty to report is its now. Its id, or None. One ElevenLabs refused never
    rang, wakes nobody and carries nothing."""
    from sqlalchemy import or_, select
    from services.database import async_session, CallModel

    since = row.get("ended_at") or row.get("created_at")
    ping = _asked(row)
    rang = or_(CallModel.status != "failed", CallModel.el_conversation_id.is_not(None))
    if since is not None and (row.get("direction") == INBOUND or asked_by_phone(row)):
        async with async_session() as session:
            later = (await session.execute(
                select(CallModel).where(CallModel.created_at >= since, CallModel.asked_json.is_not(None), rang)
                .order_by(CallModel.created_at))).scalars().all()
        return next((r.id for r in later if asked_by_phone(_row_dict(r)) == str(row["id"])), None)
    if not row.get("conversation_id") or since is None:
        return None
    async with async_session() as session:
        q = select(CallModel).where(CallModel.id != row["id"], CallModel.created_at >= since, rang,
                                    CallModel.conversation_id == row["conversation_id"])
        later = (await session.execute(q.order_by(CallModel.created_at))).scalars().all()
    for r in later:
        other = _asked(_row_dict(r))
        if ping is None or (other and other.get("chat_identifier") == ping.get("chat_identifier")):
            return r.id
    return None


def _who_called(row: Dict[str, Any]) -> str:
    number = str(row.get("to_number") or "")
    try:
        from services.toolset import messaging

        name = messaging._contact_name(number) if number else None
    except Exception:  # noqa: BLE001 — a name is decoration
        name = None
    return name or number or "them"


NAMES_CACHE_S = 600
_NAMES: Dict[str, Tuple[float, Optional[str]]] = {}


async def _names_on_tasks(numbers: Any) -> Dict[str, str]:
    """What his own tasks call these numbers: the counterparty a call or a
    text put there (``pursuit_service.link_contact``), the newest task's word
    first. Contacts has no "Acme Insurance", so his calls to them read as a
    paragraph of what he wanted (2026-12-22)."""
    from sqlalchemy import func, select

    from services.database import PursuitModel, async_session
    from services.pursuit_links import digits

    want: Dict[str, List[str]] = {}
    for n in numbers:
        if key := digits(n):
            want.setdefault(key, []).append(n)
    if not want:
        return {}
    async with async_session() as session:
        rows = (await session.execute(
            select(PursuitModel.counterparties_json)
            .order_by(func.coalesce(PursuitModel.updated_at, PursuitModel.created_at).desc()).limit(300))).scalars().all()
    out: Dict[str, str] = {}
    for raw in rows:
        try:
            people = json.loads(raw or "[]")
        except ValueError:
            continue
        for c in people if isinstance(people, list) else ():
            name = " ".join(str(c.get("name") or "").split()) if isinstance(c, dict) else ""
            if not re.search(r"[^\W\d_]", name):  # his task knew only the number
                continue
            for n in want.get(digits(c.get("channel")), ()):
                out.setdefault(n, name)
    return out


async def names_for(numbers: Any) -> Dict[str, str]:
    """What Contacts calls these numbers, cached ``NAMES_CACHE_S``, else what
    his own tasks do. Never raises: a name is decoration."""
    import asyncio

    from services.toolset import messaging

    now = time.monotonic()
    want = {str(n) for n in numbers if n}
    stale = [n for n in want if n not in _NAMES or now - _NAMES[n][0] > NAMES_CACHE_S]

    def look() -> None:
        for n in stale:
            _NAMES[n] = (now, messaging._contact_name(n))

    if stale:
        try:
            await asyncio.wait_for(asyncio.to_thread(look), 5.0)
        except Exception as exc:  # noqa: BLE001
            logger.warning("calls: names unavailable (%s)", type(exc).__name__)
    out = {n: name for n in want if (name := _NAMES.get(n, (0, None))[1])}
    if len(out) < len(want):
        try:
            out = await _names_on_tasks(want - set(out)) | out
        except Exception as exc:  # noqa: BLE001
            logger.warning("calls: names on his tasks unavailable (%s)", type(exc).__name__)
    return out


def fallback_line(row: Dict[str, Any]) -> str:
    """The one plain line code leaves when two wakes said nothing where he
    was asked. Not his words; facts and where the rest is."""
    if row.get("direction") == INBOUND:
        from services import call_answer

        return call_answer.fallback_line(row)
    who = _who_called(row)
    result = row.get("call_result") or row.get("status") or "ended"
    if row.get("status") == "failed":
        return (f"The call to {who} didn't go through ({result}); I couldn't write it up: the details are in "
                "Calls.")
    bits = [str(result)] + ([f"{int(row['duration_s'])} s"] if row.get("duration_s") is not None else [])
    return f"The call to {who} ended ({', '.join(bits)}); I couldn't write it up: the transcript is in Calls."


async def prior_calls(number: str, *, hours: float = REPEAT_WINDOW_HOURS,
                      now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """His calls to ``number`` in the last ``hours``, newest first."""
    from sqlalchemy import select
    from services.database import async_session, CallModel

    since = (now or _utcnow()) - timedelta(hours=hours)
    async with async_session() as session:
        rows = (await session.execute(
            select(CallModel).where(CallModel.to_number == normalize_number(number), CallModel.created_at >= since,
                                    CallModel.direction.is_distinct_from(INBOUND))
            .order_by(CallModel.created_at.desc()).limit(5))).scalars().all()
    return [_row_dict(r) for r in rows]


# ------------------------------------------------------- his review --

LESSON_MAX_CHARS = 2_000


async def find_call(call_id: str) -> Optional[str]:
    """A full id, or a unique prefix of at least 8 characters (the packs
    and the journal print 8)."""
    from sqlalchemy import select
    from services.database import async_session, CallModel

    cid = str(call_id or "").strip().lstrip("#")
    if len(cid) < 8:
        return None
    async with async_session() as session:
        ids = (await session.execute(select(CallModel.id).where(CallModel.id.like(f"{cid}%")).limit(2)))\
            .scalars().all()
    return ids[0] if len(ids) == 1 else None


async def record_review(call_id: str, goal_met: Optional[bool], lesson: Optional[str]) -> Optional[str]:
    """His review on the row; the call's full id, or None for no such call."""
    full = await find_call(call_id)
    if full is None:
        return None
    lesson = " ".join(str(lesson or "").split())[:LESSON_MAX_CHARS] or None
    await _update(full, goal_met=goal_met, lesson=lesson, reviewed_at=_utcnow())
    await _ledger("review", "goal_met" if goal_met else ("goal_not_met" if goal_met is False else "reviewed"),
                  ref_id=full, detail={"call": full, "lesson": (lesson or "")[:300]})
    return full


# The Sunday nightly's "Your calls this week" (2026-12-20).
WEEK_REVIEW_DAYS = 7
WEEK_REVIEW_MAX_CHARS = 4_000


def _kind(row: Dict[str, Any]) -> str:
    r = str(row.get("call_result") or "").lower().replace("-", "_")
    if r == "voicemail":
        return "voicemail"
    if r in ("no_answer", "busy"):
        return "no_answer"
    if row.get("status") == "failed":
        return "failed"
    if row.get("status") == "done":
        return "answered"
    return "running"


def _day(dt: Any) -> str:
    if not isinstance(dt, datetime):
        return "?"
    try:
        from services.timezone_utils import utc_to_local

        dt = utc_to_local(dt)
    except Exception:  # noqa: BLE001
        pass
    return dt.strftime("%a %b %-d")


def _came_in_line(rows: List[Dict[str, Any]]) -> str:
    """The calls that came in, in one line. Pure."""
    people = len({r.get("to_number") or r.get("id") for r in rows})
    bits = [f"{len(rows)} came in, from {people} number{'' if people == 1 else 's'}"]
    mins = sum(float(r.get("duration_s") or 0) for r in rows) / 60.0
    if mins:
        bits.append(f"{mins:.0f} min")
    usd = [float(r["cost_usd"]) for r in rows if r.get("cost_usd") is not None]
    if usd:
        bits.append(f"${sum(usd):.2f}")
    met = sum(1 for r in rows if r.get("goal_met") is True)
    bits.append(f"by your reviews {met} got what they rang for")
    return "  " + " · ".join(bits) + "."


def _placed_lines(rows: List[Dict[str, Any]]) -> List[str]:
    """The calls he placed: how they ended, what his reviews say, the average. Pure."""
    kinds = [_kind(r) for r in rows]
    n = {k: kinds.count(k) for k in ("answered", "voicemail", "no_answer", "failed", "running")}
    connected = [r for r, k in zip(rows, kinds) if k in ("answered", "voicemail")]
    met = sum(1 for r in connected if r.get("goal_met") is True)
    not_met = sum(1 for r in connected if r.get("goal_met") is False)
    unreviewed = len(connected) - met - not_met
    timed = [float(r["duration_s"]) for r in rows if r.get("duration_s")]
    priced = [float(r["cost_usd"]) for r in rows if r.get("cost_usd") is not None]
    lines = [f"  {len(rows)} placed · {n['answered']} answered · {n['voicemail']} voicemail · "
             f"{n['no_answer']} no answer · {n['failed']} failed" + (f" · {n['running']} still running"
                                                                    if n["running"] else ""),
             f"  Of the {len(connected)} that connected: goal met {met}, not met {not_met}, unreviewed {unreviewed}."]
    avg = []
    if timed:
        avg.append(f"{sum(timed) / len(timed) / 60:.1f} min")
    if priced:
        avg.append(f"${sum(priced) / len(priced):.2f}")
    return lines + ([f"  Average call: {', '.join(avg)}."] if avg else [])


def week_review_lines(rows: List[Dict[str, Any]]) -> List[str]:
    """The week's calls as facts: counts, his reviews, and the calls he
    placed whose goal was not met, with their summaries and lessons; those
    that came in are counted in a line of their own. Empty with no calls; at
    most ``WEEK_REVIEW_MAX_CHARS``. Pure."""
    if not rows:
        return []
    came = [r for r in rows if r.get("direction") == INBOUND]
    rows = [r for r in rows if r.get("direction") != INBOUND]
    lines = ["Your calls this week (counted by your code):"] + (_placed_lines(rows) if rows else [])
    if came:
        lines.append(_came_in_line(came))
    # "Goal met" on a call that came in is whether they got what they rang for:
    # a sales call he rightly cut short is not one that went badly.
    bad = [r for r in rows if r.get("goal_met") is False]
    tail = [f"  Lessons that should change how you call belong in {CALLS_SKILL}."]
    budget = WEEK_REVIEW_MAX_CHARS - len("\n".join(lines + tail)) - 1
    if bad:
        head = "  Goal not met:"
        budget -= len(head) + 1
        items = []
        for r in bad:
            bits = [f"  - {_day(r.get('created_at'))}, call {str(r.get('id') or '')[:8]} to "
                    f"{r.get('to_number') or '?'}: {' '.join(str(r.get('goal') or '?').split())[:160]}"]
            if r.get("summary"):
                bits.append(f"summary: {' '.join(str(r['summary']).split())[:400]}")
            if r.get("lesson"):
                bits.append(f"your lesson: {' '.join(str(r['lesson']).split())[:300]}")
            item = " — ".join(bits)
            if len(item) + 1 > budget:
                items.append(f"  …and {len(bad) - len(items)} more (messages(action=\"calls\"))")
                break
            budget -= len(item) + 1
            items.append(item)
        lines += [head] + items
    return lines + tail


async def week_review_source(now: Optional[datetime] = None) -> List[str]:
    """``week_review_lines`` over the last ``WEEK_REVIEW_DAYS``."""
    from sqlalchemy import select
    from services.database import async_session, CallModel

    now = now or _utcnow()
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    since = now - timedelta(days=WEEK_REVIEW_DAYS)
    async with async_session() as session:
        rows = (await session.execute(select(CallModel).where(CallModel.created_at >= since,
                                                              CallModel.created_at <= now)
                                      .order_by(CallModel.created_at.desc()).limit(200))).scalars().all()
    return week_review_lines([_row_dict(r) for r in rows])


# ---------------------------------------------------------- the poll --

async def _hung_up(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The result of a ring that never became a call, from Twilio's own record
    of it, or None (it connected, or Twilio can't say). Never raises."""
    if not row.get("call_sid"):
        return None
    try:
        status = str((await _usage_get("call:" + str(row["call_sid"]))).get("status") or "")
    except Exception as exc:  # noqa: BLE001
        logger.warning("call %s: Twilio's record not read: %s", row["id"], type(exc).__name__)
        return None
    if status not in ("no-answer", "canceled", "busy", "failed"):
        return None
    return {"el_conversation_id": row.get("el_conversation_id") or "", "status": "failed", "call_result": "no_answer",
            "error": "they rang and hung up before it connected" if status in ("no-answer", "canceled")
            else f"it never connected (Twilio: {status})"}


async def poll_overdue(now: Optional[datetime] = None) -> Dict[str, Any]:
    """The backstop (the ``*/5`` sweep, no model): a call still ringing
    ``POLL_GRACE_MINUTES`` past its ``max_minutes`` is fetched from
    ``GET /v1/convai/conversations/{id}`` and finished as if the webhook had
    come; one still processing is asked again every ``POLL_EVERY_MINUTES``,
    and given up ``POLL_GIVE_UP_MINUTES`` past due (failed; he is told)."""
    from sqlalchemy import select
    from services.database import async_session, CallModel

    now = now or _utcnow()
    out = {"due": 0, "stored": 0, "waiting": 0, "gave_up": 0}
    async with async_session() as session:
        rows = (await session.execute(select(CallModel).where(CallModel.status.in_(("starting", "ringing")))
                                      .limit(50))).scalars().all()
        rows = [_row_dict(r) | {"polled_at": r.polled_at, "call_sid": r.call_sid} for r in rows]
    for r in rows:
        due = r["created_at"] + timedelta(minutes=float(r.get("max_minutes") or DEFAULT_MAX_MINUTES)
                                          + POLL_GRACE_MINUTES)
        # Somebody who rang and hung up before he picked up leaves no result at
        # ElevenLabs: the row would say "ringing" for a quarter of an hour.
        unanswered = r.get("direction") == INBOUND and now - r["created_at"] > timedelta(minutes=HUNG_UP_AFTER_MINUTES)
        if (now < due and not unanswered) or (
                r.get("polled_at") and now - r["polled_at"] < timedelta(minutes=POLL_EVERY_MINUTES)):
            continue
        out["due"] += 1
        fields = await _hung_up(r) if unanswered else None
        if unanswered and fields is None and now < due:
            continue
        if fields is None and r.get("el_conversation_id"):
            try:
                data = await _request("GET", f"/v1/convai/conversations/{r['el_conversation_id']}")
                if isinstance(data, dict) and data.get("status") in ("done", "failed"):
                    fields = parse_result({"type": "post_call_transcription",
                                           "data": {**data, "conversation_id": r["el_conversation_id"]}})
            except (CallError, ValueError) as exc:
                logger.warning("call %s: poll failed: %s", r["id"], exc)
        if fields is None and now - due > timedelta(minutes=POLL_GIVE_UP_MINUTES):
            fields = {"el_conversation_id": r.get("el_conversation_id") or "", "status": "failed",
                      "call_result": "no_result", "error": "no result came back from ElevenLabs"}
            out["gave_up"] += 1
        if fields is None:
            await _update(r["id"], polled_at=now)
            out["waiting"] += 1
            continue
        call = await _store_result(fields, call_id=r["id"])
        await _finished(call, fields, via="poll")
        out["stored"] += 1
    return out




# ------------------------------------------------------------ usage --
#
# ``GET /api/calls/usage`` (2026-12-20). ElevenLabs' credits are its subscription's
# ``character_count`` / ``character_limit`` / ``next_character_count_reset_unix``
# (GET /v1/user/subscription; the docs do not say a call's credits are
# counted there, only that the subscription's credits are), Twilio's balance
# is ``Accounts/{sid}/Balance.json`` (``balance``, a string, and
# ``currency``). Each is cached ``USAGE_CACHE_S`` and bounded
# ``USAGE_TIMEOUT_S``; a failed read is nulls plus ``error``.

USAGE_CACHE_S = 300
USAGE_TIMEOUT_S = 10.0
TWILIO_API = "https://api.twilio.com/2010-04-01"
_USAGE_CACHE: Dict[str, Tuple[float, Any]] = {}


async def _usage_get(which: str) -> Dict[str, Any]:
    """One remote read (tests replace it): ``elevenlabs``, ``twilio`` or
    ``call:<sid>`` (Twilio's record of one call).
    Raises ``CallError`` naming the service and status, never a secret."""
    import httpx

    if which == "elevenlabs":
        key = _require("ELEVENLABS_API_KEY")["ELEVENLABS_API_KEY"]
        url, kw, name = API_BASE + "/v1/user/subscription", {"headers": {"xi-api-key": key}}, "ElevenLabs"
    else:
        cfg = _require("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN")
        sid = cfg["TWILIO_ACCOUNT_SID"]
        what = f"Calls/{which[5:]}" if which.startswith("call:") else "Balance"
        url, kw, name = (f"{TWILIO_API}/Accounts/{sid}/{what}.json",
                         {"auth": (sid, cfg["TWILIO_AUTH_TOKEN"])}, "Twilio")
    try:
        async with httpx.AsyncClient(timeout=USAGE_TIMEOUT_S) as client:
            r = await client.get(url, **kw)
    except httpx.HTTPError as exc:
        raise CallError(f"{name} unreachable: {type(exc).__name__}") from None
    if r.status_code >= 400:
        raise CallError(f"{name} answered {r.status_code}")
    try:
        data = r.json()
    except ValueError:
        raise CallError(f"{name} answered something that is not JSON") from None
    if not isinstance(data, dict):
        raise CallError(f"{name} answered something that is not an object")
    return data


async def _cached_remote(which: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """(data, error) for one remote, from the cache when fresh. A failure
    is cached too, so a dead service is not asked on every page load."""
    import asyncio

    hit = _USAGE_CACHE.get(which)
    if hit and time.monotonic() - hit[0] < USAGE_CACHE_S:
        return hit[1]
    try:
        data = await asyncio.wait_for(_usage_get(which), USAGE_TIMEOUT_S + 1)
        out: Tuple[Optional[Dict[str, Any]], Optional[str]] = (data, None)
    except asyncio.TimeoutError:
        out = (None, f"{'ElevenLabs' if which == 'elevenlabs' else 'Twilio'} timed out")
    except Exception as exc:  # noqa: BLE001 — never a 500
        out = (None, str(exc)[:200] if isinstance(exc, CallError) else f"{which}: {type(exc).__name__}")
    _USAGE_CACHE[which] = (time.monotonic(), out)
    return out


def _int(v: Any) -> Optional[int]:
    try:
        return int(v) if v is not None and not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None


def _local_month_start_utc(now: datetime) -> datetime:
    """The first of the owner's local month, as naive UTC (the column's
    convention)."""
    from services import timezone_utils

    tz = timezone_utils.get_user_tz()
    local = now.replace(tzinfo=timezone.utc).astimezone(tz)
    first = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return first.astimezone(timezone.utc).replace(tzinfo=None)


def usage_view(*, sub: Optional[Dict[str, Any]], balance: Optional[Dict[str, Any]],
               month_rows: List[Dict[str, Any]], history: Tuple[float, float],
               errors: List[str]) -> Dict[str, Any]:
    """The usage body. ``month_rows``: this local month's calls
    (``duration_s``, ``cost_usd``); ``history``: (credits, minutes) over
    every past call that has both. Pure."""
    used = _int((sub or {}).get("character_count"))
    limit = _int((sub or {}).get("character_limit"))
    left = max(limit - used, 0) if used is not None and limit is not None else None
    reset = _int((sub or {}).get("next_character_count_reset_unix"))
    resets_at = (datetime.fromtimestamp(reset, timezone.utc).replace(tzinfo=None).isoformat() + "Z"
                 if reset else None)
    minutes = sum(float(r.get("duration_s") or 0) for r in month_rows) / 60.0
    spent = sum(float(r.get("cost_usd") or 0) for r in month_rows)
    priced_min = sum(float(r.get("duration_s") or 0) for r in month_rows if r.get("cost_usd") is not None) / 60.0
    credits, credit_min = history
    per_min_credits = credits / credit_min if credit_min > 0 and credits > 0 else None
    bal = _num((balance or {}).get("balance"))
    return {
        "credits_used": used, "credits_limit": limit, "credits_left": left, "resets_at": resets_at,
        "calls_this_month": len(month_rows), "minutes_this_month": round(minutes, 2),
        "spent_usd_this_month": round(spent, 4),
        "avg_cost_per_min_usd": round(spent / priced_min, 4) if priced_min > 0 else None,
        "est_minutes_left": (round(left / per_min_credits, 1) if left is not None and per_min_credits else None),
        "twilio_balance_usd": round(bal, 2) if bal is not None else None,
        "error": "; ".join(errors) if errors else None,
    }


async def usage(now: Optional[datetime] = None) -> Dict[str, Any]:
    """``GET /api/calls/usage``. Never raises on a remote; a database
    failure is an ``error`` too."""
    import asyncio

    from sqlalchemy import func, select

    from services.database import CallModel, async_session

    now = now or _utcnow()
    errors: List[str] = []
    want_twilio = bool(_env("TWILIO_ACCOUNT_SID") and _env("TWILIO_AUTH_TOKEN"))
    (sub, e1), (bal, e2) = await asyncio.gather(
        _cached_remote("elevenlabs"),
        _cached_remote("twilio") if want_twilio else asyncio.sleep(0, result=(None, None)))
    errors += [e for e in (e1, e2) if e]
    month_rows: List[Dict[str, Any]] = []
    history = (0.0, 0.0)
    try:
        since = _local_month_start_utc(now)
        async with async_session() as session:
            rows = (await session.execute(
                select(CallModel.duration_s, CallModel.cost_usd)
                .where(CallModel.created_at >= since, CallModel.created_at <= now))).all()
            month_rows = [{"duration_s": d, "cost_usd": c} for d, c in rows]
            credits, secs = (await session.execute(
                select(func.coalesce(func.sum(CallModel.cost_credits), 0),
                       func.coalesce(func.sum(CallModel.duration_s), 0))
                .where(CallModel.cost_credits.is_not(None), CallModel.duration_s > 0))).one()
            history = (float(credits or 0), float(secs or 0) / 60.0)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"calls: {type(exc).__name__}")
    return usage_view(sub=sub, balance=bal, month_rows=month_rows, history=history, errors=errors)


# ------------------------------------------------------ provisioning --

def build_phone_import_body(*, number: str, sid: str, token: str, label: str = "Edward") -> Dict[str, Any]:
    # enable_sms False: importing must not take over SMS on Edward's number;
    # its texts keep going to /api/webhook/twilio.
    return {"provider": "twilio", "phone_number": normalize_number(number), "label": label,
            "sid": sid, "token": token, "enable_sms": False}


def build_webhook_body(url: Optional[str] = None) -> Dict[str, Any]:
    return {"settings": {"auth_type": "hmac", "name": "Edward post-call", "webhook_url": url or default_webhook_url()}}


# Turn-taking (2026-12-20: the agent would start, get cut and talk over
# people). Fields from
# the create-agent page's TurnConfig (elevenlabs.io/docs/api-reference/agents/
# create) and the conversation-flow guide: ``turn_eagerness`` patient (waits
# longer before taking its turn), no speculative turn (it never starts a
# reply on a guess), the soft-timeout filler off ("Hhmmmm...yeah."), and
# ``turn_timeout`` (silence before it re-engages) a little past the default
# 7 s, for someone checking a diary. The person can always cut in
# (``client_events`` keep ``interruption``); bare backchannels don't
# (``INTERRUPTION_IGNORE_TERMS``, 2026-12-21).
TURN_EAGERNESS = ("patient", "normal", "eager")
DEFAULT_TURN_EAGERNESS = "patient"
DEFAULT_TURN_TIMEOUT_S = 10.0
# Barge-in (2026-12-21): the person must always be able to cut
# him off, but a laugh or an "mm" while he talks should not stop him mid-line.
# ``interruption_ignore_terms`` (conversation-flow guide): while the agent
# speaks, an utterance made only of these words does not interrupt; any other
# word ("okay, wait") still does. Only this list — the language defaults are
# not merged, since ElevenLabs' presets include openers like "hello" / "are
# you there?", which must cut him off. Up to 300 terms of up to 20 characters.
INTERRUPTION_IGNORE_TERMS = ("mm", "mmm", "mhm", "mm-hmm", "uh-huh", "uh huh", "hm", "hmm", "ha", "haha",
                             "hahaha", "heh", "yeah", "yep", "right", "okay", "ok", "oh", "wow", "nice", "aw")
# ``conversation.client_events`` with ``interruption``: barge-in on, pinned
# (the list the live agent already carried on 2026-12-21).
CLIENT_EVENTS = ("audio", "interruption", "agent_response", "user_transcript", "agent_response_correction",
                 "agent_tool_response")


def turn_config() -> Dict[str, Any]:
    """``conversation_config.turn``: ``EDWARD_CALL_TURN_EAGERNESS`` and
    ``EDWARD_CALL_TURN_TIMEOUT_S`` override (1–30 s; anything else is the
    default)."""
    eager = _env("EDWARD_CALL_TURN_EAGERNESS").lower()
    if eager not in TURN_EAGERNESS:
        eager = DEFAULT_TURN_EAGERNESS
    try:
        timeout = float(_env("EDWARD_CALL_TURN_TIMEOUT_S") or DEFAULT_TURN_TIMEOUT_S)
    except ValueError:
        timeout = DEFAULT_TURN_TIMEOUT_S
    if not 1.0 <= timeout <= 30.0:
        timeout = DEFAULT_TURN_TIMEOUT_S
    return {"turn_eagerness": eager, "turn_timeout": timeout, "speculative_turn": False,
            "soft_timeout_config": {"timeout_seconds": -1},
            "interruption_ignore_terms": list(INTERRUPTION_IGNORE_TERMS),
            "interruption_ignore_term_languages": [], "merge_with_default_ignore_terms": False}


def build_agent_body(*, webhook_id: Optional[str], llm: str = DEFAULT_LLM, voice_id: Optional[str] = None,
                     tool_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """The base agent. ``built_in_tools``: ``end_call`` (it can hang up —
    the first voicemail call said goodbye nine times until the max duration
    cut it) and ``voicemail_detection`` leaving ``{{voicemail_message}}``
    (per call; "" when the tool's ``voicemail_ok`` is false). ``voice_id``:
    Edward's own voice (``ELEVENLABS_VOICE_ID``), else ElevenLabs' default.
    A ``webhook_id`` of None leaves the agent's webhook as it is, and so do its
    tools (``call_ask.tools_for``: ``ask_edward`` among them) ``tool_ids`` of None."""
    body: Dict[str, Any] = {
        "name": AGENT_NAME,
        "conversation_config": {
            "agent": {
                "first_message": AGENT_FIRST_MESSAGE,
                "language": "en",
                "prompt": {
                    "prompt": AGENT_PROMPT + "\n\n" + HOLD_PROMPT, "llm": llm,
                    "built_in_tools": {
                        "end_call": {"type": "system", "name": "end_call", "description": END_CALL_DESCRIPTION,
                                     "params": {"system_tool_type": "end_call"}},
                        "voicemail_detection": {"type": "system", "name": "voicemail_detection",
                                                "description": VOICEMAIL_DESCRIPTION,
                                                "params": {"system_tool_type": "voicemail_detection",
                                                           "voicemail_message": "{{voicemail_message}}"}},
                        # 2026-12-21: hold and phone trees (elevenlabs.io/docs/agents-platform/customization/
                        # tools/system-tools/skip-turn and …/play-keypad-touch-tone; Twilio sends in-band).
                        "skip_turn": {"type": "system", "name": "skip_turn", "description": SKIP_TURN_DESCRIPTION,
                                      "params": {"system_tool_type": "skip_turn"}},
                        "play_keypad_touch_tone": {"type": "system", "name": "play_keypad_touch_tone",
                                                   "description": KEYPAD_DESCRIPTION,
                                                   "params": {"system_tool_type": "play_keypad_touch_tone"}},
                    },
                },
            },
            "conversation": {"max_duration_seconds": DEFAULT_MAX_MINUTES * 60,
                             "client_events": list(CLIENT_EVENTS)},
            "turn": turn_config(),
        },
        "platform_settings": {
            # What a call may override (start_call sends max_duration_seconds;
            # may send first_message/prompt/language).
            "overrides": {"conversation_config_override": {
                "agent": {"first_message": True, "language": True, "prompt": {"prompt": True}},
                "conversation": {"max_duration_seconds": True},
            }},
        },
    }
    if voice_id:
        body["conversation_config"]["tts"] = {"voice_id": voice_id}
    if tool_ids:
        body["conversation_config"]["agent"]["prompt"]["tool_ids"] = tool_ids
    if webhook_id:
        body["platform_settings"]["workspace_overrides"] = {"webhooks": {
            "post_call_webhook_id": webhook_id, "events": ["transcript", "call_initiation_failure"],
        }}
    return body


def provision_plan(
    *, twilio_number: str, twilio_sid: str, twilio_token: str, agent_id: Optional[str],
    webhook_id: Optional[str], webhook_url: Optional[str] = None, llm: str = DEFAULT_LLM,
    phone_number_id: Optional[str] = None, voice_id: Optional[str] = None, agent_only: bool = False,
    tool_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """The requests, in order. ``{webhook_id}`` in a later body is filled
    from the webhook step's answer. ``agent_only``: just PATCH the existing
    agent in place (prompt, tools, voice), leaving its number and webhook."""
    if agent_only:
        if not agent_id:
            raise ValueError("agent_only needs the existing agent's id (ELEVENLABS_AGENT_ID)")
        return [{"step": "agent", "method": "PATCH", "path": f"/v1/convai/agents/{agent_id}",
                 "body": build_agent_body(webhook_id=webhook_id, llm=llm, voice_id=voice_id, tool_ids=tool_ids)}]
    steps: List[Dict[str, Any]] = []
    if not phone_number_id:
        steps.append({"step": "phone", "method": "POST", "path": "/v1/convai/phone-numbers",
                      "body": build_phone_import_body(number=twilio_number, sid=twilio_sid, token=twilio_token)})
    if not webhook_id:
        steps.append({"step": "webhook", "method": "POST", "path": "/v1/workspace/webhooks",
                      "body": build_webhook_body(webhook_url)})
    agent_body = build_agent_body(webhook_id=webhook_id or "{webhook_id}", llm=llm, voice_id=voice_id,
                                  tool_ids=tool_ids)
    if agent_id:
        steps.append({"step": "agent", "method": "PATCH", "path": f"/v1/convai/agents/{agent_id}", "body": agent_body})
    else:
        steps.append({"step": "agent", "method": "POST", "path": "/v1/convai/agents/create", "body": agent_body})
    return steps


SECRET_FIELDS = {"sid", "token", "account_auth_token", "webhook_secret"}


def _mask(value: Any) -> str:
    s = str(value or "")
    return "****" if len(s) <= 4 else f"{s[:2]}…****"


def masked(body: Any) -> Any:
    if isinstance(body, dict):
        return {k: (_mask(v) if k in SECRET_FIELDS else masked(v)) for k, v in body.items()}
    if isinstance(body, list):
        return [masked(v) for v in body]
    return body


def render_plan(plan: List[Dict[str, Any]]) -> str:
    lines = []
    for step in plan:
        lines.append(f"{step['method']} {API_BASE}{step['path']}  ({step['step']})")
        lines.append(json.dumps(masked(step["body"]), indent=2))
    return "\n".join(lines)


async def find_imported_number(number: str) -> Optional[str]:
    """The ``phone_number_id`` of a number already in ElevenLabs, if any."""
    want = normalize_number(number)
    numbers = await _request("GET", "/v1/convai/phone-numbers")
    for n in numbers if isinstance(numbers, list) else []:
        if isinstance(n, dict) and normalize_number(str(n.get("phone_number") or "")) == want:
            return n.get("phone_number_id")
    return None


async def run_provision(plan: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Run the plan for real. Returns ``agent_id``, ``phone_number_id``,
    ``webhook_id`` and, only when this run created the webhook,
    ``webhook_secret`` — the caller stores it, never prints it."""
    out: Dict[str, Any] = {}
    for step in plan:
        body = step["body"]
        if step["step"] == "agent" and out.get("webhook_id"):
            body = json.loads(json.dumps(body).replace("{webhook_id}", out["webhook_id"]))
        resp = await _request(step["method"], step["path"], body)
        resp = resp if isinstance(resp, dict) else {}
        if step["step"] == "phone":
            out["phone_number_id"] = resp.get("phone_number_id")
        elif step["step"] == "webhook":
            out["webhook_id"] = resp.get("webhook_id")
            out["webhook_secret"] = resp.get("webhook_secret")
        elif step["step"] == "agent":
            out["agent_id"] = resp.get("agent_id") or step["path"].rsplit("/", 1)[-1]
    return out
