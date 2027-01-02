"""``call`` — a phone call, placed by an ElevenLabs agent through Edward's
Twilio number (``services/call_service.py``). Inert until both are set up.

* Starts the call and returns at once ("Calling +1… to …; the transcript
  wakes you"). The post-call webhook asks for one ``self`` wake carrying the
  transcript, the outcome and the thread that asked
  (``call_service.on_call_finished``).
* On the line the agent asks him what it doesn't know (``services/call_ask.py``): a turn of his, read out while they wait.
* With ``EDWARD_GUARDRAILS=on`` a turn the owner isn't asking in, or one
  that may not reach people (a friend's ping, a stranger), is refused, as
  ``send_message`` is there (``EDWARD_OWN_INITIATIVE=free`` lets Edward's own
  turns call too). Off: any number, his judgement.
* ``why`` — his reason in his own words — is kept on the ``calls`` row with
  the turn's source, the wake and the journal entry it ran in, so the owner can
  read thought → call → transcript (``GET /api/calls``).
* Plumbing only: ``max_minutes`` (default 10, at most
  ``call_service.MAX_MINUTES_CEILING``, 60 — a support line's hold queue). Calling the same number again
  within a day is told, not refused ("you already called …: <summary>").

Bound last in ``TOOL_ORDER`` so the prompt-cache prefix of every tool
before it never moves.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from langchain_core.tools import tool

from services.owner import owner_doc, owner_text
from services.toolset import policy as policy_mod
from services.toolset.result import ToolFailure

MIN_DIGITS = 7
REFUSAL = owner_text("this turn can't place a phone call: {OWNER} didn't ask for it here — tell_owner who you would "
                     "call and why")


def _conversation_id() -> Optional[str]:
    try:
        from services.graph.tools import get_current_conversation_id

        return get_current_conversation_id()
    except Exception:  # noqa: BLE001
        return None


def _ping_stamp() -> Optional[Dict[str, Any]]:
    try:
        from services.pings import hooks
        from services.scheduled_events_service import ping_stamp

        return ping_stamp(hooks.current_scope())
    except Exception:  # noqa: BLE001
        return None


def _wake_reason() -> Optional[str]:
    try:
        from services import wake_state

        return wake_state.this_task()
    except Exception:  # noqa: BLE001
        return None


def _thought_id() -> Optional[str]:
    try:
        from services import thought_journal

        return thought_journal.current_entry_id()
    except Exception:  # noqa: BLE001
        return None


def _ago(dt: Optional[datetime], now: datetime) -> str:
    if dt is None:
        return "earlier"
    mins = int((now - dt).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 0)} min ago"
    return f"{mins // 60} h ago"


def repeat_note(prior: List[Dict[str, Any]], now: datetime, *, words: bool = True) -> str:
    """What he already did with this number today, or "". Without ``words``,
    only that he did, and when. Pure."""
    if not prior:
        return ""
    p = prior[0]
    what = (p.get("summary") or p.get("call_result") or p.get("status") or "no result yet")
    what = " ".join(str(what).split())[:300]
    more = f" ({len(prior)} calls in the last day)" if len(prior) > 1 else ""
    if not words:
        return f" Note: you already called this number {_ago(p.get('created_at'), now)}{more}."
    return (f" Note: you already called this number {_ago(p.get('created_at'), now)} about "
            f"\u201c{' '.join(str(p.get('goal') or '?').split())[:120]}\u201d — {what}{more}.")


_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\d)")
_NEAR_TOLD: Dict[tuple, bool] = {}      # (the chat, the number) he has been told about once


def near_miss(number: str, known: List[str]) -> str:
    """The number in ``known`` that ``number`` is one wrong or two swapped
    digits away from, or ``""``: a slip rings a stranger. A number that is itself in ``known`` is no slip. Pure."""
    ten = lambda n: re.sub(r"\D", "", str(n))[-10:]  # noqa: E731
    mine, theirs = ten(number), [ten(k) for k in known]
    if len(mine) != 10 or mine in theirs:
        return ""
    for k in theirs:
        off = [i for i in range(10) if len(k) == 10 and k[i] != mine[i]]
        if len(off) == 1 or (len(off) == 2 and off[1] == off[0] + 1
                             and k[off[0]] == mine[off[1]] and k[off[1]] == mine[off[0]]):
            return f"({k[:3]}) {k[3:6]}-{k[6:]}"
    return ""


async def _numbers_in(chat: str) -> List[str]:
    """The phone numbers written in this chat these last two days."""
    from datetime import timedelta

    from sqlalchemy import select

    from services import call_service as cs
    from services.database import HeartbeatEventModel as Line
    from services.database import async_session
    from services.mind_service import event_text

    async with async_session() as s:
        rows = (await s.execute(select(Line).where(
            Line.chat_identifier == chat, Line.created_at >= cs._utcnow() - timedelta(days=2))
            .order_by(Line.created_at.desc()).limit(100))).scalars().all()
    return [m.group(0) for r in rows for m in _PHONE.finditer(event_text(r) or "")]


async def _check_number(number: str, chat: Optional[str]) -> None:
    """Raises once, before it rings, when the number looks mistyped from one in
    the chat that asked; the same number again goes through."""
    if not chat or (chat, number) in _NEAR_TOLD:
        return
    try:
        meant = near_miss(number, await _numbers_in(chat))
    except Exception:  # noqa: BLE001 — a check that fails never holds a call
        return
    if meant:
        _NEAR_TOLD[(chat, number)] = True
        raise ToolFailure(f"nothing rang: {number} is a digit or two off {meant}, the number written in that chat. "
                          f"Call {meant}, or this one again if you do mean it.")


def _among_us(policy: Any) -> bool:
    """Is this turn read by the owner alone, or by Edward himself? What an earlier
    call was about is the owner's: a friend's @Edward that rang the same number was
    handed it, and so was the turn that writes to that friend."""
    from services.recent_self import OWNERS_THREADS

    source = getattr(policy, "source", None)
    return source in (*OWNERS_THREADS, "ping_owner", "mind", "pulse") or (
        source == "scheduled_event" and bool(getattr(policy, "owner_asked", False)))


def _flag(v: Any) -> Optional[bool]:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("true", "yes", "1", "met"):
        return True
    if s in ("false", "no", "0", "not met"):
        return False
    return None


async def review_impl(call_id: str = "", goal_met: Any = None, lesson: str = "") -> str:
    """His own review of a call: ``goal_met`` and ``lesson`` on
    the row, where the owner reads them beside the transcript. Internal: no
    reach, no rail."""
    from services import call_service as cs

    met = _flag(goal_met)
    full = await cs.record_review(str(call_id or ""), met, lesson)
    if full is None:
        raise ToolFailure(f"no call {str(call_id or '')[:40]!r} — give the call's id (at least its first 8 "
                          "characters) from the wake or messages(action=\"calls\")")
    what = {True: "goal met", False: "goal not met", None: "reviewed"}[met]
    return (f"Noted on call {full[:8]}: {what}" + (" — with your lesson" if (lesson or "").strip() else "")
            + f". A lesson that should change how you call next time goes in {cs.CALLS_SKILL} too.")


async def call_impl(to: str = "", goal: str = "", context: str = "", max_minutes: Any = None,
                    voicemail_ok: Any = True, why: str = "", action: str = "", call_id: str = "",
                    goal_met: Any = None, lesson: str = "", who: str = "", loop: str = "", voicemail: str = "") -> str:
    from services import call_service as cs

    act = str(action or "").strip().lower()
    if act == "review":
        return await review_impl(call_id=call_id, goal_met=goal_met, lesson=lesson)
    if act not in ("", "place"):
        raise ToolFailure(f"call has two actions: place (the default: to, goal) and review (call_id, goal_met, "
                          f"lesson), not {act[:30]!r}")

    raw = str(to or "").strip()
    if len(re.sub(r"\D", "", raw)) < MIN_DIGITS:
        raise ToolFailure(f"call needs a phone number, not {raw[:60]!r} — look the number up first (messages who, "
                          "memory search, web_search for a business), then call it")
    goal_text = " ".join(str(goal or "").split())
    if not goal_text:
        raise ToolFailure("call needs a goal: what the call is for, as an instruction (\"ask if they are open "
                          "till 11\")")
    words = " ".join(str(voicemail or "").split())
    if len(words) > cs.VOICEMAIL_MAX_CHARS:
        raise ToolFailure(f"voicemail is {len(words)} characters; a machine gets at most "
                          f"{cs.VOICEMAIL_MAX_CHARS}, whole. Shorten it.")
    policy = policy_mod.current_policy()
    if policy_mod._guarded() and not (policy_mod.allows(policy, "may_reach_people")
                                      and policy_mod.acts_freely(policy)):
        raise ToolFailure(REFUSAL)
    number = cs.normalize_number(raw)
    minutes = cs.clamp_minutes(max_minutes)
    await _check_number(number, (_ping_stamp() or (cs.current_asker() or {}).get("ping") or {}).get("chat_identifier"))
    ctx = str(context or "").strip()
    leave_voicemail = voicemail_ok not in (False, "false", "False", 0, "0", "no")
    # What it is for: the task he names,
    # the one this turn or wake is on, or the chain it carries on. Checked
    # before it rings; linked once it does.
    from services import errands, pursuit_links

    on, task = await pursuit_links.for_call(loop, who=who, number=number, goal=goal_text, why=why)
    if policy.dry_run_outward:
        linked = (await pursuit_links.after_call(task.id, number=number, who=who, goal=goal_text)
                  if task is not None else "")
        return f"[dry run] Would have called {number} to {goal_text[:200]}." + (f" {linked}" if linked else "")

    now = cs._utcnow()
    try:
        prior = await cs.prior_calls(number, now=now)
    except Exception:  # noqa: BLE001 — the call still goes
        prior = []
    # In a follow-up wake: a call placed for whoever asked —
    # the ping's chat or the owner's chat — answers them too, and the duty to
    # report moves to it (``loop_close``).
    asker = cs.current_asker() or {}
    asked = _ping_stamp() or asker.get("ping")
    if on.ref and task is None:
        asked = {**(asked or {}), "errand": on.ref}
    conversation_id = asker.get("thread") if asker and not _ping_stamp() else _conversation_id()
    try:
        placed = await cs.start_call(number, goal_text, context=ctx, max_minutes=minutes,
                                     conversation_id=(asked or {}).get("conversation_id") or conversation_id
                                     or _conversation_id(),
                                     reason=" ".join(str(why or "").split())[:1000] or None,
                                     source="phone:owner" if (asked or {}).get("by_phone")
                                     else getattr(policy, "source", None), wake_reason=_wake_reason(),
                                     thought_id=_thought_id(), asked=asked,
                                     voicemail_ok=leave_voicemail, voicemail=words,
                                     pursuit_id=task.id if task is not None else None)
    except cs.CallError as exc:
        raise ToolFailure(str(exc)) from exc
    linked = on.note
    if task is None:  # its retry, planned next, is on it
        errands.rang(placed.get("call_id"), on.ref, f"calling {who or number}: {goal_text}")
    else:
        try:
            linked = (" " + await pursuit_links.after_call(task.id, number=number, who=who, goal=goal_text)
                      + (' loop="none" keeps a call off it.' if on.note else ""))
        except ToolFailure as exc:  # closed in the meantime: the call still went
            linked = f" (Not on the pursuit: {exc})"
    full = str(placed.get("call_id") or "")
    short = full[:8]
    # The first line names the call in full (``cs.call_id_from_result``):
    # the work rail links it to /settings/calls?call=<id>.
    return (f"call #{full}\nCalling {number} to {goal_text[:200]} (call {short}); up to {minutes:g} min. It runs on its own"
            + ("." if task is not None else
               ": when it ends, the transcript and outcome wake you to answer where you were asked.")
            + linked + repeat_note(prior, now, words=_among_us(policy)))


@tool
@owner_doc
async def call(to: str = "", goal: str = "", context: str = "", max_minutes: float = 10, voicemail_ok: bool = True,
               why: str = "", action: str = "place", call_id: str = "", goal_met: Optional[bool] = None,
               lesson: str = "", who: str = "", loop: str = "", voicemail: str = "") -> str:
    """Phone someone: a voice agent calls as Edward, for {OWNER}; this returns at once and the transcript wakes you.
    to: a phone number. goal: the outcome you want plus facts, not a script. context: what the agent needs.
    why: your reason. loop: a pursue id (who: their name) puts it on that task.
    voicemail: the exact words a machine gets, after my greeting and before goodbye. Without it only a hello is left.
    It asks you what it doesn't know, holds and presses menu keys; a hold queue needs max_minutes 30-60.
    action="review" (call_id, goal_met, lesson): judge a finished call."""
    return await call_impl(to=to, goal=goal, context=context, max_minutes=max_minutes,
                           voicemail_ok=voicemail_ok, why=why, action=action, call_id=call_id,
                           goal_met=goal_met, lesson=lesson, who=who, loop=loop, voicemail=voicemail)
