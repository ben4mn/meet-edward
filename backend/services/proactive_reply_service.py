"""Proactive replies into other people's threads.

Edward chimes in when a short reply would clearly *help* someone or
*genuinely land* as funny. This is the one risky
proactivity: it posts **from the owner's number to real people**. So it is built
shadow-first and is **off by default**, and it reuses the machinery that is
already load-bearing rather than inventing a second one:

  a ``noticings`` row about an active thread Edward is *not* addressed in
  → ``screen`` (pure: the hard exclusions, the owner's stay-out, the rate limit)
  → a look on the small model: is there anything to say or do there?
  → a full turn with his tools when there is (one short reply, or a decline)
  → ``EDWARD_PROACTIVE_REPLIES``: ``shadow`` records what it *would* send;
    ``on`` sends it via the iMessage transport under the same egress scan,
    signature and recipient discipline every other send obeys.

This is **distinct from reaching the owner** (``reach_service.tell_owner``): that
puts a note on Today or a banner on their phone; this posts a reply into the
third-party chat. A noticing can feed both paths — they do not block each
other.

``EDWARD_PROACTIVE_REPLIES`` (read at call time):

* ``off`` (the default) — nothing happens. Edward replies only when
  @mentioned, pinged or asked (``services/pings``);
* ``shadow`` — the turn runs, its outward calls recorded and not run; its draft, the chat and the reason are
  written to a ``proactive_reply`` ledger row. **Nothing is sent.** This is
  how the owner evaluates the judgement before trusting it;
* ``on`` — a drafted reply is actually sent (recipient rule + one-send
  guard + egress scan), and the send is recorded the same way.

Grief, health/medical, conflict/argument and anything the noticer flagged
``sensitive`` (``push_safety_gate``) are advice to the draft, not
a skip; a ``security`` noticing is still left alone (its thread may carry a
secret). Per-chat rate limit (a loop breaker):
``EDWARD_PROACTIVE_REPLIES_PER_CHAT_PER_HOUR`` (default 1). A chat the owner said
to stay out of (an active stand-down) is always off-limits.

It rides the noticer, so it only has candidates while ``EDWARD_PROACTIVITY``
is ``shadow``/``notice`` (that is what produces ``noticings``). The hook is
in ``noticing_service.gate_and_act`` and is flag-gated and fire-and-forget,
so with the flag ``off`` nothing in the owner-facing path changes.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional, Tuple
from services.owner import owner_name

logger = logging.getLogger(__name__)

MODE_ENV = "EDWARD_PROACTIVE_REPLIES"
MODES = ("off", "shadow", "on")
PER_CHAT_HOUR_ENV = "EDWARD_PROACTIVE_REPLIES_PER_CHAT_PER_HOUR"
DEFAULT_PER_CHAT_PER_HOUR = 1

PURPOSE = "mind:reply"
LOOK_PURPOSE = "mind:reply-look"
LOOK_TIMEOUT_S = 30.0
LOOKED = "at first sight"       # how a decline the look made begins
TURN_TIMEOUT_S = 300.0
CONVERSATION_ID = "edward-chime-ins"     # mind_service.CHIME_CONVERSATION_ID
LEDGER_KIND = "proactive_reply"
DRAFT_CHARS = 320           # one short reply; never a wall of text, never fragments
THREAD_LINES = 14
RATE_WINDOW = timedelta(hours=1)
# Outcomes that count against the per-chat rate limit (a reply Edward made
# or would have made — a skip or a decline does not).
RATE_OUTCOMES = ("sent", "shadow")

_warned: "set[str]" = set()


# ---------------------------------------------------------------- flags --

def mode() -> str:
    """``off`` | ``shadow`` | ``on`` from ``EDWARD_PROACTIVE_REPLIES``; an
    unknown value means ``off`` (warned once per value). Read at call time."""
    raw = (os.getenv(MODE_ENV) or "off").strip().lower()
    if raw in MODES:
        return raw
    if raw not in _warned:
        _warned.add(raw)
        logger.warning("%s=%r is not one of %s — proactive replies are off", MODE_ENV, raw, "|".join(MODES))
    return "off"


def per_chat_hourly_limit() -> int:
    """At most this many proactive replies into one chat an hour (default 1).
    Read at call time."""
    raw = (os.getenv(PER_CHAT_HOUR_ENV) or "").strip()
    try:
        return max(0, int(raw)) if raw else DEFAULT_PER_CHAT_PER_HOUR
    except ValueError:
        return DEFAULT_PER_CHAT_PER_HOUR


def _utcnow() -> datetime:
    from services import timezone_utils  # the one clock

    return timezone_utils.now_utc()


def _naive(dt: datetime) -> datetime:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)


def _chat_key(chat: Optional[str]) -> str:
    from services.speak_gate import chat_key

    return chat_key(chat)


# --------------------------------------------------------------- shapes --

@dataclass(frozen=True)
class Candidate:
    """A noticing seen as a possible reply into its own thread. Built from
    the ``noticings`` row, no I/O."""
    nid: str
    kind: str
    category: Optional[str]
    claim: str
    chat: Optional[str]
    who: Tuple[str, ...]
    sensitive: bool
    # The noticing's source refs (``sources_json``: ref, chat, at, from_me),
    # quoted in the draft's context.
    sources: Tuple[dict, ...] = ()


@dataclass(frozen=True)
class ReplyContext:
    """Everything ``screen`` reads, gathered once. Each piece fails toward
    silence (an unreadable count is a spent limit)."""
    now: datetime
    stood_down: frozenset = frozenset()
    replies_last_hour: int = 0
    per_chat_limit: int = DEFAULT_PER_CHAT_PER_HOUR


@dataclass(frozen=True)
class Screen:
    ok: bool
    reason: str
    sensitive_category: Optional[str] = None
    # A fact for the draft (the hour count, with the switch off).
    fact: str = ""


@dataclass(frozen=True)
class Result:
    outcome: str                       # skipped | declined | shadow | sent | send_failed
    reason: str
    draft: Optional[str] = None
    chat: Optional[str] = None


# ------------------------------------------------------- the classifier --

def sensitive_category(c: Candidate) -> Optional[str]:
    """What kind of hard thread this is (advice for the draft), or ``None``. Combines the noticer's own signals (``sensitive``, a
    ``conflict`` or ``security`` kind) with a text pass over the claim and
    the people named (``push_safety_gate``: grief, health/medical, conflict,
    self-harm, violence). Pure."""
    if c.kind == "security":
        return "security"
    if c.kind == "conflict":
        return "conflict"
    if c.sensitive:
        return "flagged sensitive"
    from services.push_safety_gate import classify_sensitive_thread_text

    return classify_sensitive_thread_text(f"{c.claim} {' '.join(c.who)}")


# --------------------------------------------------------------- screen --

def screen(c: Candidate, ctx: ReplyContext) -> Screen:
    """Whether to draft a reply into this thread. First block wins; nothing
    here calls a model or sends. Pure."""
    if not c.chat:
        # B9: nearly every one of these came from email alone —
        # a true skip, said as such; a chat-less row with a chat in its
        # sources already took it (``_candidate``).
        if not any(s.get("chat") for s in c.sources):
            return Screen(False, "it came from email, not a chat")
        return Screen(False, "no chat to reply in")
    # A misstatement or an answerable question reaches the chat
    # only through the gate's stand-in rules and the speaker; a chime-in on
    # the same noticing would be a second message.
    if c.kind in ("misstatement", "answerable"):
        return Screen(False, "the stand-in path owns this noticing")
    chat = _chat_key(c.chat)
    if chat in {_chat_key(x) for x in ctx.stood_down}:
        return Screen(False, f"{owner_name()} asked me to stay out of this chat")
    if c.kind == "security":
        return Screen(False, "a security noticing — its thread may carry a secret", sensitive_category="security")
    cat = sensitive_category(c)
    if ctx.per_chat_limit <= 0:
        return Screen(False, "per-chat limit is 0")
    if ctx.replies_last_hour >= ctx.per_chat_limit:
        from services.guardrails import guardrails_on

        if guardrails_on():
            return Screen(False, f"already replied {ctx.replies_last_hour} time(s) in this chat this hour")
        # With the switch off the
        # count is his to weigh, never a refusal.
        n = ctx.replies_last_hour
        return Screen(True, "a short reply may help here", sensitive_category=cat,
                      fact=f"you have already replied in this chat {n} time{'' if n == 1 else 's'} in the last hour")
    return Screen(True, "a short reply may help here", sensitive_category=cat)


# ------------------------------------------------- the look, then the turn --

# On the small model, once per state of a chat: 274 of these a week were a
# whole call on his own voice, for 8 sends.
LOOK_PROMPT = f"""You are Edward, {owner_name()}'s assistant. You read along in one of their iMessage chats and noticed something. Nobody asked you anything. Before you spend a full turn on it, take one quick look: is there something you could say or do there that would clearly help them, or that would be really funny?

It is worth a turn when you can name it: a question you could answer or look up, a plan you could unblock, a wrong fact, work you could do for them, a line that would make this very group laugh.
It is not when they are only chatting, the moment has passed, somebody has already answered, it is between them, or you would only agree, react or say you are there.
Most of the time it is not. If you can't name it, it is not.

Answer with one JSON object and nothing else:
{{"worth_it": true or false, "what": "one short sentence: what you would say or do, or why not"}}"""


CHIME_PROMPT = f"""## Chiming in

You read along in one of {owner_name()}'s group or 1:1 iMessage chats and think you may have something for them. Nobody
asked you anything: you decide whether to chime in, and with what. It should be clearly helpful or really
funny. When it is neither, stay out; that is the usual answer and a good one.

- This is a full turn with your tools. If the help is work (a price, a time, a booking page, what was said
  before, something you did), do it first and bring the result, never a promise to look.
- One short message, in your own voice: plain, warm, first person, lowercase-casual is fine. No greeting, no
  "let me know", never several fragments.
- You are not {owner_name()}. Don't speak as them, and don't commit their time or their money.
- Whose each thing is matters: know what is {owner_name()}'s, what is theirs, and what they already know. How much of it
  helps here is your judgement. Never a password, a key, a code or a card number.
- If the thread is tense, grieving, about health, or an argument, a chime-in usually doesn't help and a joke
  never does.
- You are told how old the newest line is. Whether the moment is still there is your call. If your work took a while, read the chat again before you answer.

End with exactly one line, starting with either:
  REPLY: <the message, as it should be sent>
or
  DECLINE: <one short reason you're staying out>
A REPLY line is signed and posted in that chat for you: don't send it there yourself as well."""


def _text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") in (None, "text", "output_text"):
                if isinstance(part.get("text"), str):
                    parts.append(part["text"])
        return "".join(parts)
    return str(content)


_LINE_RE = re.compile(r"(?im)^[\s*]*(REPLY|DECLINE)\s*:[ \t*]*(.*)$")


def _one_reply(body: str) -> str:
    """One message: surrounding quotes stripped, whitespace collapsed,
    clipped to ``DRAFT_CHARS``. Never split into fragments. Pure."""
    t = (body or "").strip().strip('"').strip("“”").strip()
    t = re.sub(r"\s+", " ", t).strip()
    return t[:DRAFT_CHARS].strip()


def parse_draft(text: str) -> Tuple[Optional[str], Optional[str]]:
    """``(reply, None)`` or ``(None, decline_reason)`` from the turn's last
    ``REPLY:`` or ``DECLINE:`` line. Anything else a full turn may end on (an
    apology for an error, a summary of its work) is never posted. Pure."""
    from services import tool_markup

    t = (text or "").strip()
    if not t:
        return None, "empty draft"
    lines = _LINE_RE.findall(t)
    if not lines:
        return None, "it ended with no reply line"
    word, body = lines[-1]
    if word.upper() == "DECLINE":
        return None, (body.strip() or "declined")[:200]
    body = _one_reply(body)
    if not body or tool_markup.has_tool_markup(body):
        return None, "nothing to say"
    return body, None


async def _gather_thread(c: Candidate, now: datetime) -> str:
    """The draft turn's context: the claim, who is in it, where the reply
    would go and where the noticing came from, the source lines whole,
    the chat's recent lines and
    what he did there lately (best effort). Never raises."""
    from services import recent_self

    where: List[str] = []
    quoted: List[str] = []
    try:
        from services import noticing_service

        src_chats = [s.get("chat") for s in c.sources if s.get("chat")]
        facts = await noticing_service.thread_facts([*src_chats, c.chat])
        where = noticing_service.where_lines(src_chats, c.chat, facts, target_phrase="Your reply would go to")
        quoted = await noticing_service.quoted_source_lines(list(c.sources), facts, now)
    except Exception:  # noqa: BLE001 — facts are best effort, never the draft
        where, quoted = [], []
    lines: List[str] = []
    last: Optional[datetime] = None
    if c.chat:
        try:
            from services import noticing_service

            rows = await noticing_service._chat_lines(c.chat, now, set(), THREAD_LINES)
            last = max((r.created_at for r in rows if getattr(r, "created_at", None)), default=None)
            for r in rows:
                who = noticing_service.speaker(r)
                txt = noticing_service.safe_text(r)
                when = noticing_service._when(getattr(r, "created_at", None), now)
                lines.append(f"- {when} {who}: {txt}")
        except Exception:  # noqa: BLE001
            lines = []
    out = [f"What you noticed: {c.claim}",
           f"People in the thread: {', '.join(c.who) or 'unknown'}"]
    if last is not None:
        out.append(f"The newest line in the chat is {max(0, int((_naive(now) - _naive(last)).total_seconds() // 60))} "
                   "min old.")
    if where:
        out.append("\nWhere this is:")
        out.extend(where)
    if quoted:
        out.append("\nThe lines you were woken by, in full:")
        out.extend(quoted)
    if lines:
        out.append("\nThe chat's recent lines:")
        out.extend(lines)
    lately = await recent_self.recent_self_block(c.chat, now=now, shown="\n".join(lines))
    if lately:
        out.append("\n" + lately)
    return "\n".join(out)


async def _look(context: str) -> Tuple[bool, str]:
    """``(worth a turn, what for or why not)`` from the small model. Unclear or
    failed is no: a chime-in nobody asked for is not missed. Never raises."""
    from services import mind_service
    from services.json_parsing import extract_json_payload

    try:
        said = await mind_service.background_look(LOOK_PROMPT, context, purpose=LOOK_PURPOSE, timeout_s=LOOK_TIMEOUT_S)
        payload = extract_json_payload(said, expected="object", subsystem="reply-look")
    except Exception as exc:  # noqa: BLE001
        return False, f"the look failed: {type(exc).__name__}"
    if not isinstance(payload, dict):
        return False, "the look gave no answer"
    what = " ".join(str(payload.get("what") or "").split())[:200]
    return payload.get("worth_it") is True, what or "nothing named"


@dataclass
class Ran:
    """The turn behind a decision: its record and its closing words whole, for
    his history. """
    turn: Any = None
    said: str = ""
    cut: bool = False       # it was out of time

    def ended(self, prior: Any) -> None:
        from services import turn_ledger

        turn = turn_ledger.last_finished_turn()
        if turn is not None and turn is not prior:
            self.turn = turn
            self.cut = self.cut or turn.outcome == "exhausted"


async def _turn(context: str, c: Candidate, *, rehearsal: bool) -> str:
    """The chime-in's turn, tools and all; its closing words. In ``shadow``
    (``rehearsal``) every outward call in it is recorded, never run. Tests
    stub this."""
    from services import mind_service, one_edward, own_rules, thought_journal
    from services.graph.streaming import chat_with_memory, with_route_prompt
    from services.graph.tools import set_current_conversation_id
    from services.toolset.policy import TurnPolicy

    settings, graph = await mind_service._settings(), await mind_service._graph()
    # What came in is a friend's words, so with the guardrails on this turn
    # has a friend's rights; with them off it acts as he judges.
    policy = TurnPolicy(source="mind", third_party=True, final_text_is_reply=False,
                        deadline_s=TURN_TIMEOUT_S - 30, dry_run_outward=rehearsal)
    async with mind_service.thread_lock(CONVERSATION_ID):       # a mind turn's caller holds it
        await mind_service._ensure_conversation(CONVERSATION_ID)
        set_current_conversation_id(CONVERSATION_ID)
        thought_journal.clear_entry()
        one_edward.WOKEN_FOR.set(c.claim)
        return await asyncio.wait_for(chat_with_memory(
            message=context, conversation_id=CONVERSATION_ID, turn_source="mind",
            system_prompt=with_route_prompt(own_rules.text("chiming-in", CHIME_PROMPT), settings.system_prompt or ""),
            model=mind_service.model_for_wake("reply", "mind"), temperature=settings.temperature, graph=graph,
            max_history_chars=0, memory_query=c.claim[:400], skip_extraction=True, policy=policy), TURN_TIMEOUT_S)


async def draft_reply(c: Candidate, now: datetime, sensitive: Optional[str] = None,
                      fact: str = "", ran: Optional[Ran] = None) -> Tuple[Optional[str], Optional[str]]:
    """The look, then the turn when it is worth one, under Edward's own spend
    share. Returns ``(reply, None)`` or ``(None, reason)``; ``ran`` is filled
    with the turn behind it. Never raises."""
    from services import turn_ledger
    from services.call_purpose import purpose_scope
    from services.llm_spend import own_work_scope

    context = await _gather_thread(c, now)
    if sensitive:
        context += f"\n\nWorth weighing: this thread looks like {sensitive}."
    if fact:
        context += f"\n\nWorth weighing: {fact}."
    ran = ran if ran is not None else Ran()
    prior = turn_ledger.last_finished_turn()
    try:
        with own_work_scope():
            worth, what = await _look(context)
            if not worth:
                return None, f"{LOOKED}: {what}"
            with purpose_scope(PURPOSE):
                said = await _turn(f"{context}\n\nWhat you thought at first sight: {what}\n\nReply or decline.", c,
                                   rehearsal=mode() != "on")
    except Exception as exc:  # noqa: BLE001 — a failed turn is a decline, never a crash
        ran.cut = isinstance(exc, asyncio.TimeoutError)
        ran.ended(prior)
        return None, f"the turn failed: {type(exc).__name__}"
    ran.said = _text(said)
    ran.ended(prior)
    return parse_draft(ran.said)


async def _keep(c: Candidate, ran: Ran, ledger_id: Optional[int], *, replied: bool) -> None:
    """What the turn found stays where every run of his can read it (his
    history), and work it was cut off in goes on in a wake. Never raises."""
    from services import flow_service, one_edward

    if ran.turn is None:
        return
    await flow_service.keep_wake(ledger_id=ledger_id, turn=ran.turn, woke_for=c.claim, closing=ran.said)
    if ran.cut and not replied and mode() == "on":
        one_edward.hand_on(ran.turn, about=c.claim, closing=ran.said)


async def _sent_there_since(chat: Optional[str], since: datetime) -> bool:
    """Did he write in that chat himself since ``since`` (the turn has
    ``send_message``)? Unreadable is no: the transport's own check for the
    same text stands."""
    from sqlalchemy import select

    from services.database import ImessageOutgoingSendModel as Sent, async_session

    try:
        async with async_session() as s:
            chats = (await s.execute(select(Sent.chat_identifier).where(
                Sent.ok.is_(True), Sent.sent_at >= since))).scalars().all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[reply] send read failed: %s", exc)
        return False
    return _chat_key(chat) in {_chat_key(x) for x in chats}


# ----------------------------------------------------------- the send --

def _scan_secret(text: str) -> Optional[str]:
    """The kinds of secret found ("" when the scan itself broke), or ``None``
    when clean. Fails closed, like the ping reply's scan."""
    try:
        from services import secret_scan, taint_service

        if not taint_service.secret_scan_enabled():
            return None
        hits = secret_scan.find_secrets(text, secret_scan.known_secrets())
    except Exception as exc:  # noqa: BLE001 — a broken scan must not leak
        logger.warning("[reply] secret scan failed; withholding: %s", type(exc).__name__)
        return ""
    if not hits:
        return None
    return ", ".join(sorted({getattr(h, "kind", "scan_error") for h in hits}))


async def _send_reply(chat: str, text: str) -> dict:
    """Post ``text`` into ``chat`` through the iMessage transport — the same
    path ``send_message`` uses, with the egress secret scan and the
    signature. A reply goes into the thread the content came from, so the
    recipient rule (answer where you were addressed, or the thread itself) is
    met by construction. Tests stub this. Never raises."""
    kinds = _scan_secret(text)
    if kinds is not None:
        try:
            from services import event_ledger

            event_ledger.record_event(kind="egress", source="proactive_reply", outcome="blocked",
                                       reason=kinds or "scan_failed")
        except Exception:  # noqa: BLE001
            pass
        return {"success": False, "error": f"withheld: possible secret ({kinds or 'scan failed'})"}
    try:
        from utils.message_signature import ensure_message_signature

        signed = ensure_message_signature(text)
    except Exception:  # noqa: BLE001
        signed = text
    try:
        from services import imessage_service

        return await asyncio.to_thread(imessage_service.send_to_chat, chat, signed, purpose="proactive_reply")
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}


# ------------------------------------------------------------ the ledger --

async def _replies_last_hour(chat: Optional[str], now: datetime) -> int:
    """How many proactive replies (sent or shadow-drafted) went into this
    chat in the last hour. An unreadable count is treated as the limit so a
    broken read can't open the floodgates."""
    if not chat:
        return 0
    key = _chat_key(chat)
    try:
        from sqlalchemy import select

        from services.database import LedgerEventModel, async_session

        async with async_session() as s:
            rows = (await s.execute(
                select(LedgerEventModel.source, LedgerEventModel.outcome).where(
                    LedgerEventModel.kind == LEDGER_KIND,
                    LedgerEventModel.created_at >= _naive(now) - RATE_WINDOW))).all()
        return sum(1 for src, outcome in rows
                   if _chat_key(src) == key and (outcome or "") in RATE_OUTCOMES)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[reply] rate read failed: %s", exc)
        return per_chat_hourly_limit()


async def _ledger(c: Candidate, *, outcome: str, reason: str, draft: Optional[str], now: datetime,
                  extra: Optional[dict] = None) -> Optional[int]:
    from services.event_ledger import record_event_now

    detail: dict = {"chat": _chat_key(c.chat) or None, "noticing": c.nid, "kind": c.kind,
                    "category": c.category, "who": list(c.who)[:4]}
    if draft:
        detail["draft"] = draft[:200]
    if extra:
        detail.update(extra)
    return await record_event_now(kind=LEDGER_KIND, source=_chat_key(c.chat) or "unknown", outcome=outcome,
                                  reason=reason, ref_id=c.nid, detail=detail)


# ---------------------------------------------------------- orchestrate --

def _candidate(row: Any) -> Candidate:
    import json

    try:
        who = tuple(str(w) for w in json.loads(getattr(row, "who_json", None) or "[]"))
    except (TypeError, ValueError):
        who = ()
    try:
        sources = tuple(x for x in json.loads(getattr(row, "sources_json", None) or "[]") if isinstance(x, dict))
    except (TypeError, ValueError):
        sources = ()
    chat = row.chat_identifier
    if not chat:
        # A row stored before B9 lost its chat when an email was cited first.
        from services.noticing_service import chat_of_sources

        chat = chat_of_sources(sources)
    return Candidate(nid=str(row.id), kind=str(row.kind or ""), category=row.category,
                     claim=str(row.claim or ""), chat=chat, who=who,
                     sensitive=bool(getattr(row, "sensitive", False)), sources=sources)


async def _reply_context(c: Candidate, now: datetime) -> ReplyContext:
    from services import noticing_service

    try:
        stood_down = await noticing_service._stood_down_chats(now)
    except Exception:  # noqa: BLE001
        stood_down = frozenset()
    return ReplyContext(now=now, stood_down=stood_down,
                        replies_last_hour=await _replies_last_hour(c.chat, now),
                        per_chat_limit=per_chat_hourly_limit())


#: once per state of the chat. Production showed 614
# ledger rows for 290 noticings: every re-gate of a held noticing (the */5
# sweep, the short-hold timer) ran ``consider`` again — up to ten drafts for
# one noticing, and a decline-decline-…-SENT that could send a second time
# once the hour limit lapsed. Now the decision is written on the noticing
# with the chat's state (its newest inbound line); the same state is never
# screened, drafted or logged again, and these outcomes close it for good.
FINAL_OUTCOMES = ("sending", "sent", "shadow", "send_failed")
NO_STATE = "none"


async def _chat_state(chat: Optional[str], now: datetime) -> str:
    """The chat's state for this decision: the id of its newest inbound line
    (not the owner's, not Edward's) at ``now``; ``none`` without a chat or a line.
    A new inbound line is the one material change that reopens a noticing."""
    if not chat:
        return NO_STATE
    from sqlalchemy import select

    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        eid = (await s.execute(
            select(HeartbeatEventModel.id).where(
                HeartbeatEventModel.chat_identifier == chat,
                HeartbeatEventModel.is_from_user.is_not(True),
                HeartbeatEventModel.created_at <= _naive(now))
            .order_by(HeartbeatEventModel.created_at.desc(), HeartbeatEventModel.id.desc()).limit(1))).scalar()
    return str(eid)[:64] if eid else NO_STATE


async def _claim(nid: str, state: str, now: datetime) -> bool:
    """Take this noticing's decision for ``state``, atomically: only when no
    pass took this state before and no pass ever sent (or shadow-drafted).
    Two passes at once: one wins."""
    from sqlalchemy import or_, update

    from services.database import NoticingModel, async_session

    async with async_session() as s:
        res = await s.execute(
            update(NoticingModel).where(
                NoticingModel.id == nid,
                NoticingModel.reply_state.is_distinct_from(state),
                or_(NoticingModel.reply_outcome.is_(None), NoticingModel.reply_outcome.not_in(FINAL_OUTCOMES)))
            .values(reply_state=state, reply_outcome="pending", reply_considered_at=_naive(now)))
        await s.commit()
        return (res.rowcount or 0) == 1


async def _settle(nid: str, outcome: str) -> None:
    from sqlalchemy import update

    from services.database import NoticingModel, async_session

    async with async_session() as s:
        await s.execute(update(NoticingModel).where(NoticingModel.id == nid).values(reply_outcome=outcome))
        await s.commit()


async def consider(noticing: Any, now: Optional[datetime] = None) -> Optional[Result]:
    """Consider a reply into this noticing's own thread — once per state of
    its chat: a pass that finds this state already decided, or a
    noticing that already sent, returns ``None`` with nothing recorded.

    ``off`` → ``None`` (nothing recorded, nothing sent). Otherwise: screen
    (hard exclusions, the owner's stay-out, the rate limit); a blocked screen logs
    ``skipped`` and stops. If it passes, look, then reply or not; a decline
    logs ``declined``. A drafted reply is logged ``shadow`` and **not sent**,
    or in ``on`` mode sent (``sent`` / ``send_failed``). Never raises past a
    logged outcome."""
    m = mode()
    if m == "off":
        return None
    now = now or _utcnow()
    row = noticing if hasattr(noticing, "id") else await _load_row(str(noticing))
    if row is None:
        return None
    c = _candidate(row)
    try:
        state = await _chat_state(c.chat, now)
        claimed = await _claim(c.nid, state, now)
    except Exception as exc:  # noqa: BLE001 — an unreadable decision is a decided one
        logger.warning("[reply] claim failed for %s: %s", c.nid[:8], exc)
        return None
    if not claimed:
        return None

    sc = screen(c, await _reply_context(c, now))
    if not sc.ok:
        await _settle(c.nid, "skipped")
        await _ledger(c, outcome="skipped", reason=sc.reason, draft=None, now=now,
                      extra={"sensitive": sc.sensitive_category} if sc.sensitive_category else None)
        print(f"[reply] {c.nid[:8]} {c.kind}/{c.category or '-'} → skipped ({sc.reason})")
        return Result(outcome="skipped", reason=sc.reason, chat=c.chat)

    began, ran = _utcnow(), Ran()
    draft, decline = await draft_reply(c, now, sc.sensitive_category, fact=sc.fact, ran=ran)
    behind = {"turn_id": ran.turn.id, "ran_out": ran.cut} if ran.turn is not None else {}
    if m == "on" and await _sent_there_since(c.chat, began):
        # He wrote there with his own tool: that was the reply.
        await _settle(c.nid, "sent")
        row = await _ledger(c, outcome="sent", reason="you sent it yourself in the turn", draft=draft, now=now, extra=behind)
        await _keep(c, ran, row, replied=True)
        print(f"[reply] {c.nid[:8]} → sent by the turn itself")
        return Result(outcome="sent", reason="sent in the turn", draft=draft, chat=c.chat)
    if not draft:
        await _settle(c.nid, "declined")
        row = await _ledger(c, outcome="declined", reason=decline or "no reply", draft=None, now=now, extra=behind)
        await _keep(c, ran, row, replied=False)
        print(f"[reply] {c.nid[:8]} → declined ({decline})")
        return Result(outcome="declined", reason=decline or "no reply", chat=c.chat)

    if m == "shadow":
        await _settle(c.nid, "shadow")
        row = await _ledger(c, outcome="shadow", reason="would send (shadow)", draft=draft, now=now, extra=behind)
        await _keep(c, ran, row, replied=True)
        print(f"[reply] {c.nid[:8]} → SHADOW (not sent): {draft[:80]!r}")
        return Result(outcome="shadow", reason="shadow", draft=draft, chat=c.chat)

    # on: actually send — marked ``sending`` first, so a crash between the
    # send and its record can never let a later pass send again.
    await _settle(c.nid, "sending")
    send = await _send_reply(str(c.chat), draft)
    if send.get("success"):
        await _settle(c.nid, "sent")
        row = await _ledger(c, outcome="sent", reason=str(send.get("route") or "sent"), draft=draft, now=now,
                            extra={"rowid": send.get("message_rowid"), **behind})
        await _keep(c, ran, row, replied=True)
        print(f"[reply] {c.nid[:8]} → SENT into {_chat_key(c.chat)}: {draft[:80]!r}")
        return Result(outcome="sent", reason="sent", draft=draft, chat=c.chat)
    await _settle(c.nid, "send_failed")
    row = await _ledger(c, outcome="send_failed", reason=str(send.get("error"))[:160], draft=draft, now=now, extra=behind)
    await _keep(c, ran, row, replied=False)
    print(f"[reply] {c.nid[:8]} → send failed ({send.get('error')})")
    return Result(outcome="send_failed", reason=str(send.get("error")), draft=draft, chat=c.chat)


async def consider_safely(noticing: Any, now: Optional[datetime] = None) -> None:
    """``consider`` for the fire-and-forget hook: swallows everything so the
    noticing path is never affected by a reply-path bug."""
    try:
        await consider(noticing, now=now)
    except Exception as exc:  # noqa: BLE001
        print(f"[reply] consider failed ({type(exc).__name__}: {str(exc)[:160]})")


async def _load_row(nid: str) -> Optional[Any]:
    try:
        from services import noticing_service

        return await noticing_service._load_noticing(nid)
    except Exception:  # noqa: BLE001
        return None
