"""Calls and messages feed the task's log and counterparties.

Coding sessions report onto a pursuit (``agents start --loop``); so do calls and
messages, or the next look at the task would not know they happened unless he
wrote them down.

``call(…, loop=<pursuit id>)`` and ``send_message(…, loop=)``:

* upsert the counterparty — name, channel, "contacted" (matched by name, or
  for a call with no name by its number);
* put the send or the call on the log, in parentheses ("(texted) …",
  "(called) …", "(call 1a2b3c4d) …") so it never reads as a line of his own;
* add the recipient's chat (or email address, or phone number) to the
  pursuit's watch, so the reply lands on its log and wakes it;
* and the call's transcript makes the pursuit due with its summary on the
  log, instead of a separate ``self`` wake (``on_call_result``).

Without ``loop`` a call goes on the task its wake is for, or the one its
words name (``errands.link``); a send is left alone. A dry run (the judgement check)
records the send and still links the task (``dry_run_link``): what reaches a
person is never performed there, but the task's own state is real.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Sequence

from services.toolset.result import ToolFailure

LINE_TEXT_CHARS = 160
SUMMARY_CHARS = 500


def _one_line(text: Any, n: int) -> str:
    out = " ".join(str(text or "").split())
    return out if len(out) <= n else out[: n - 1].rstrip() + "…"


def digits(value: Any) -> str:
    """The last ten digits of a phone number, or "" (a number written any
    way matches itself). Pure."""
    d = re.sub(r"\D", "", str(value or ""))
    return d[-10:] if len(d) >= 7 else ""


async def check(loop: Any):
    """The open pursuit ``loop`` names, or a tool error that says where the
    ids are — before anything goes out."""
    from services import pursuit_logic as pl
    from services import pursuit_service as ps

    pid = str(loop or "").strip()
    p = await ps.get(pid) if pid else None
    if p is None:
        raise ToolFailure(f"loop={pid[:40]!r} is no pursuit — `pursue(action=\"list\")` names each one's id. "
                          "Nothing was sent.")
    if p.status in pl.CLOSED_STATUSES:
        raise ToolFailure(f"loop: [{p.id}] {p.title} is {p.status} — nothing was sent; start or resume one first.")
    from services import errands

    errands.touch(p)
    return p


async def for_call(loop: Any, *, who: Any, number: str, goal: Any, why: Any = None):
    """What a call is for, before it rings: (the ``errands.Link``, the open
    task it goes on or None). ``loop`` he named is checked as ever, unless it
    is the chain this wake is on itself (``event:<id>``, ``call:<id>``)."""
    from services import errands

    on = await errands.link(f"{who or ''} {number} {goal or ''} {why or ''}", loop)
    named = on.ref and str(loop or "").strip() and not errands.own_chain(on.ref)
    return on, (await check(loop) if named else on.open)


def name_for_number(p: Any, number: str, who: Any = None) -> str:
    """Who a call is to: the name he gave, else the counterparty already on
    the pursuit whose name, channel or note carries the number, else the
    number. Pure."""
    name = _one_line(who, 80)
    if name:
        return name
    want = digits(number)
    if want:
        for c in getattr(p, "counterparties", None) or ():
            hay = " ".join(str(c.get(k) or "") for k in ("name", "channel", "note"))
            if want in re.sub(r"\D", "", hay):
                return str(c.get("name"))
    return number


def _fact(p: Any, name: str, what: str) -> str:
    return (f"On [{p.id}] {p.title}: {name} is a counterparty (contacted); {what}")


async def after_call(loop: Any, *, number: str, who: Any, goal: Any) -> str:
    """A call placed for a pursuit: its counterparty, a "(called) …" line,
    the number on the watch. Returns the fact for the tool's result."""
    from services import pursuit_service as ps

    p = await check(loop)
    name = name_for_number(p, number, who)
    p = await ps.link_contact(
        p.id, {"name": name, "channel": f"phone {number}", "state": "contacted"},
        f"(called) {name} ({number}): {_one_line(goal, 200)}", chats=[number])
    return _fact(p, name, "it is paused, so the transcript goes on its log and wakes you." if p.status == "paused"
                 else "the transcript goes on its log and makes it due — no separate wake.")


def _email_name(who: Any, address: str) -> str:
    name = re.sub(r"<[^>]*>", "", str(who or "")).strip().strip('"').strip()
    return _one_line(name or address, 80)


async def after_send(loop: Any, *, name: str, channel: str, text: Any, subject: Any = None,
                     chats: Sequence[str] = (), email_from: Sequence[str] = (), who: Sequence[str] = ()) -> str:
    """A text or an email sent for a pursuit: its counterparty, a "(texted)"
    or "(emailed)" line with the first words, the chat or address on the
    watch. Returns the fact for the tool's result."""
    from services import pursuit_service as ps

    p = await check(loop)
    name = _one_line(name, 80) or "someone"
    verb = "(emailed)" if email_from else "(texted)"
    said = _one_line(text, LINE_TEXT_CHARS)
    if subject:
        said = f"{_one_line(subject, 80)} — {said}"
    p = await ps.link_contact(p.id, {"name": name, "channel": channel, "state": "contacted"},
                              f"{verb} {name} ({channel}): “{said}”", chats=chats, email_from=email_from,
                              who=who)
    return _fact(p, name, "a reply lands on its log and wakes you.")


async def on_call_result(row: Dict[str, Any], *, look_now: bool = True, closed: bool = False) -> bool:
    """A call made for a pursuit has ended (the webhook or the poll): its
    outcome and summary on the log, the pursuit due now. True when handled
    — the caller then asks for no separate wake; False when the call had no
    pursuit or it is gone or closed, and, its log written, when it is paused
    and so never due (the ``self`` wake follows as before).
    ``look_now=False`` (someone is waiting in a thread and the
    follow-up wake answers them) logs it without making the pursuit due.
    ``closed``: on a closed one's log too (the owner stopped it while the call was
    on the line). Never raises."""
    from services import pursuit_logic as pl
    from services import pursuit_service as ps

    pid = str(row.get("pursuit_id") or "").strip()
    if not pid:
        return False
    try:
        p = await ps.get(pid)
        if p is None or (p.status in pl.CLOSED_STATUSES and not closed):
            return False
        cid = str(row.get("id") or "")
        number = str(row.get("to_number") or "?")
        name = name_for_number(p, number)
        bits = [str(row.get("call_result") or row.get("status") or "ended")]
        if row.get("duration_s") is not None:
            bits.append(f"{int(row['duration_s'])} s")
        line = f"(call {cid[:8]}) {name}" + (f" ({number})" if name != number else "") + ": " + ", ".join(bits)
        if row.get("status") == "failed" and row.get("error"):
            line += f" — {_one_line(row['error'], 200)}"
        if row.get("summary"):
            line += f" — {_one_line(row['summary'], SUMMARY_CHARS)}"
        line += (f". Transcript: `messages(action=\"calls\", id=\"{cid[:8]}\")`; `call(action=\"review\", call_id=\"{cid[:8]}\", "
                 "goal_met=…, lesson=…)` keeps your review.")
        await ps.append_line(p.id, line, look_now=look_now)
        return p.status != "paused"
    except Exception as exc:  # noqa: BLE001 — the self wake is the fallback
        print(f"[pursuit links] call result for {pid} not logged: {exc}")
        return False


async def watching_task(target: Any) -> Optional[str]:
    """The one open pursuit whose watch names this chat, or None (none, or
    more than one: then it is nobody's guess). A text into a chat a task
    already watches is that task's, with or without loop=. Never raises."""
    from services import pursuit_service as ps

    want = " ".join(str(target or "").split()).lower()
    if not want:
        return None
    try:
        hits = [p.id for p in await ps.list_pursuits(statuses=("active", "paused"))
                if want in ((p.watch or {}).get("chats") or [])]
    except Exception:  # noqa: BLE001
        return None
    return hits[0] if len(hits) == 1 else None


def _is_counterparty(p: Any, target: str) -> bool:
    """Does one of the pursuit's counterparties carry this number, address or
    chat id? Pure."""
    want, number = target.strip().lower(), digits(target)
    for c in getattr(p, "counterparties", None) or ():
        channel = str(c.get("channel") or "").lower()
        if want and want in channel.split():
            return True
        if number and _looks_like_phone(target) and number in re.sub(r"\D", "", channel):
            return True
    return False


async def on_owners_errand(policy: Any, target: Any, task: Any = None) -> bool:
    """Is this send, from a wake of his own, for a pursuit the owner asked for:
    the one ``loop=`` named (``task``), else an active one whose counterparties
    or watched chats include ``target``? The ask covers who he writes to for
    it. Never a friend's turn, a goal of his own, or a pursuit somebody
    else's turn opened. False on any error."""
    from services import errands
    from services import pursuit_logic as pl
    from services import pursuit_service as ps
    from services.toolset import policy as policy_mod

    want = " ".join(str(target or "").split())
    if not want or getattr(policy, "source", None) != "mind" or not policy_mod.own_turn(policy):
        return False
    try:
        found = [task] if task is not None else [
            p for p in await ps.list_pursuits(statuses=("active",))
            if want.lower() in ((p.watch or {}).get("chats") or []) or _is_counterparty(p, want)]
        for p in found:
            if not pl.is_own(p) and await errands.asked_by_owner(p.id):
                return True
    except Exception as exc:  # noqa: BLE001 — fail closed: the recipient rule stands
        print(f"[pursuit links] could not tell whose errand {want[:40]} is on: {exc}")
    return False


def _looks_like_phone(value: str) -> bool:
    return bool(digits(value)) and all(ch in "0123456789+()-. " for ch in value.strip())


async def dry_run_link(tool: str, args: Any) -> Optional[str]:
    """The judgement check records a send or a call instead of making it;
    the pursuit is linked all the same (its state is the check's to read).
    None when it is on no task; a fact line otherwise (or what went wrong)."""
    if not isinstance(args, dict):
        return None
    loop = str(args.get("loop") or "").strip()
    if not loop and tool == "send_message" and not args.get("subject"):
        loop = await watching_task(args.get("chat_id") or args.get("to")) or ""
    if not loop and tool != "call":
        return None
    try:
        if tool == "call":
            number = str(args.get("to") or "").strip()
            on, task = await for_call(loop, who=args.get("who"), number=number, goal=args.get("goal"),
                                      why=args.get("why"))
            if task is None:
                return on.note.strip() or None
            return await after_call(task.id, number=number, who=args.get("who"), goal=args.get("goal"))
        if tool == "send_message":
            to = str(args.get("to") or "").strip()
            chat_id = str(args.get("chat_id") or "").strip()
            if args.get("subject"):
                address = to or chat_id
                return await after_send(loop, name=_email_name(None, address), channel=f"email {address}",
                                        text=args.get("message"), subject=args.get("subject"),
                                        email_from=[address] if "@" in address else [])
            target = chat_id or to
            by_chat = bool(chat_id or _looks_like_phone(to))
            return await after_send(loop, name=to or chat_id, channel=f"imessage {target}",
                                    text=args.get("message"), chats=[target] if by_chat else [],
                                    who=[] if by_chat else [to])
    except ToolFailure as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001 — a dry run never fails on a link
        return f"(the loop link failed: {exc})"
    return None
