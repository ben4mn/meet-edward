"""``tell_owner`` — reach the owner (docs/architecture/push-and-notes.md;
``reach_service`` owns the semantics).

It calls ``reach_service.tell_owner(message, title, urgent, link)``
when that exists: note vs push, one follow-up then stop, a private lock
screen for sensitive words, and the night. It returns a success sentence (a
downgrade to a note is a success, with the reason) or ``Tool error: …``, and
raises only on a transport failure.

Without it, the fallback is the older paths: ``urgent`` → a plain push
(``send_push_notification`` with ``push_safety_gate``; never the
interrupt ladder, which could end in a text to the owner), otherwise a note
on Today (``leave_note``).

``urgent`` needs ``TurnPolicy.may_push``. The description names no push
count: no cap exists on this path, so it says only what is judgment (the
night, no repeats).
"""

from __future__ import annotations

import importlib
import uuid
from typing import Any, Optional

from langchain_core.tools import tool

from services import question_card
from services.owner import owner_doc, owner_name
from services.toolset import policy as policy_mod
from services.toolset.result import ToolFailure

TITLE_MAX = 60
_PUSH_FAILURES = ("Push notifications not configured", "Push notification failed", "No active push subscriptions",
                  "Push notification error", "Tool error:")


def _reach_service():
    try:
        return importlib.import_module("services.reach_service")
    except ImportError:
        return None


def _legacy():
    from services.graph import tools as legacy

    return legacy


def _title_from(message: str) -> str:
    first = message.strip().split("\n", 1)[0]
    words = first.split()
    title = " ".join(words[:8])
    return title[:TITLE_MAX] or "Edward"


async def _push_skill_on() -> bool:
    from services.toolset.skills import skill_enabled

    return await skill_enabled("push_notifications")


async def _resolve(note_id: str, outcome: str = "") -> str:
    """Take one of his notes off Today — it is settled (the owner did it, a
    calendar event covers it). By the pack's short id or the full one; the
    outcome stays on the note. Never the owner's "Done". A task that
    waits on it waits no more: its card stands on Today for as
    long as it does, also once the note has run out."""
    from services import notes_service, pursuit_service

    try:
        done = await notes_service.resolve_note(note_id, outcome=outcome or None)
    except notes_service.AmbiguousNoteId as exc:
        raise ToolFailure(f"{exc} — pass the full id") from exc
    task = await pursuit_service.question_settled(note_id, outcome)
    if done is None and task is None:
        raise ToolFailure(f"there is no note {note_id!r} — the pack names each open note's note_id")
    if not done and task is None:
        return f"Note {note_id} was already off Today."
    return (f"Took note {note_id} off Today: settled" + (f" — {outcome}." if outcome else ".")
            + (f" [{task.id}] {task.title} waits on it no more." if task is not None else ""))


def _link_id(link: Optional[str], path: str, key: str) -> Optional[str]:
    from urllib.parse import parse_qs, urlparse

    if not link:
        return None
    u = urlparse(str(link).strip())
    if u.path.rstrip("/") != path:
        return None
    return (parse_qs(u.query).get(key) or [""])[0].strip() or None


def chat_link_id(link: Optional[str]) -> Optional[str]:
    """The conversation a ``/chat?c=<id>`` link opens, or None. Pure."""
    return _link_id(link, "/chat", "c")


def call_link_id(link: Optional[str]) -> Optional[str]:
    """The phone call a ``/settings/calls?call=<id>`` link opens, or None. Pure."""
    return _link_id(link, "/settings/calls", "call")


async def _append_to_thread(conversation_id: str, text: str, ask: Optional[dict] = None) -> bool:
    """Edward's message at the end of a thread, without a turn there (as
    ``scheduler_service.deliver_event_result`` leaves an event's answer).
    With ``ask`` the thread keeps its choices as numbered lines, so "2" means
    something there, and the message says which card it is (the apps draw
    that instead of the lines: ``routers/conversations.py``)."""
    from langchain_core.messages import AIMessage

    from services.conversation_service import increment_message_count
    from services.graph import get_graph
    from services.mind_service import thread_lock

    graph = await get_graph()
    config = {"configurable": {"thread_id": conversation_id}}
    async with thread_lock(conversation_id):
        state = await graph.aget_state(config)
        if not (state and state.values and state.values.get("messages")):
            return False
        card = {"question_id": ask["id"], "said": text} if ask else {}
        await graph.aupdate_state(config, {"messages": [AIMessage(content=_with_choices(text, ask), additional_kwargs={
            "told_owner": True, **card})]}, as_node="extract_memory")
    try:
        await increment_message_count(conversation_id)
    except Exception:  # noqa: BLE001
        pass
    return True


def _with_choices(text: str, ask: Optional[dict]) -> str:
    lines = question_card.numbered(ask or {})
    return f"{text}\n\n{lines}" if lines else text


async def _leave_in_chat(link: Optional[str], text: str, ask: Optional[dict] = None) -> bool:
    """A note whose link is one of the owner's chats is also left in that
    chat, so the answer is where they asked (a session he asked for there
    finished). Never his own thread it is written from, never someone
    else's thread. Best effort."""
    cid = chat_link_id(link)
    if not cid:
        return False
    try:
        from services.conversation_service import get_conversation
        from services.graph.tools import get_current_conversation_id

        if cid == get_current_conversation_id():
            return False
        conv = await get_conversation(cid)
        if conv is None or getattr(conv, "source", None) != "user":
            return False
        if not await _append_to_thread(cid, text, **({"ask": ask} if ask else {})):
            return False
        # What reached that chat closes a loop owed there
        # (``loop_close``), and the owner still talking to him by voice in it
        # hears it.
        from services import loop_close

        await loop_close.note_told("chat", cid)
        try:
            from routers import voice_ws

            await voice_ws.say_in_session(cid, _with_choices(text, ask))
        except Exception as exc:  # noqa: BLE001
            print(f"[tell_owner] could not say it in the voice session: {exc}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[tell_owner] could not leave the note in {cid}: {exc}")
        return False


async def _pursuit(pursuit_id: str):
    """The pursuit an update is about, with where the owner asked; an
    unknown id is a tool error that says where the ids are."""
    from services import pursuit_service as ps

    p = await ps.get(pursuit_id)
    if p is None:
        raise ToolFailure(f"there is no pursuit {pursuit_id!r} — `pursue(action=\"list\")` names each one's id")
    return (await ps.with_origins([p]))[0]


async def _record_update(p, text: str) -> str:
    """Stamp the update on the task (``last_told_at``, its log). Never
    fails the reach: the owner already has it."""
    from services import pursuit_service as ps

    try:
        await ps.record_update(p.id, text)
        return f" On [{p.id}] {p.title}'s log as told."
    except Exception as exc:  # noqa: BLE001
        print(f"[tell_owner] could not stamp the update on {p.id}: {exc}")
        return ""


def question_for(choices: Any = None, pick: Any = None, why: Any = None) -> dict:
    """The card a question goes to the owner with, named here so the note, the
    push, the chat and a task's wait are one question (``question_card``)."""
    try:
        return {"id": str(uuid.uuid4()), **question_card.build(choices, pick, why)}
    except question_card.BadCard as exc:
        raise ToolFailure(str(exc)) from exc


async def tell_owner_impl(message: str = "", title: Optional[str] = None, urgent: bool = False,
                        link: Optional[str] = None, resolve: Optional[str] = None,
                        pursuit: Optional[str] = None, needs_you: Optional[bool] = None,
                        stamp: bool = True, ask: Optional[dict] = None) -> str:
    """``needs_you``, ``stamp`` and ``ask`` (the card, ``question_for``) are
    not on the tool: ``pursue(action="ask")`` sends its question as a
    needs-you note through here and writes its own "(asked the owner)" line
    instead of the update's stamp."""
    text = (message or "").strip()
    note_id = (resolve or "").strip()
    pursuit_id = (pursuit or "").strip()
    if note_id:
        # The message is the outcome, kept on the note; no new note is left.
        return await _resolve(note_id, text)
    if not text:
        raise ToolFailure("the message is empty")
    # An update about a task carries it; with no link of its own it
    # goes to the chat the owner asked in (and is left there), else his page.
    task = await _pursuit(pursuit_id) if pursuit_id else None
    if task is not None and not (link or "").strip():
        from services import pursuit_logic as pl

        link = pl.update_link(task)
    policy = policy_mod.current_policy()
    urgent = bool(urgent)
    owner = owner_name()
    if urgent and not policy_mod.allows(policy, "may_push"):
        raise ToolFailure(f"this turn can't push {owner} — leave it as a note (urgent=false), and it waits on Today")
    if urgent and not await _push_skill_on():
        raise ToolFailure("push notifications are switched off in Settings — leave it as a note (urgent=false)")
    if policy.dry_run_outward:
        kind = "push" if urgent else "note"
        about = f" about [{task.id}]" if task is not None else ""
        choices = question_card.inline(ask or {})
        return (f"[dry run] Would have told {owner_name()} ({kind}){about}: {(title + ' — ') if title else ''}{text[:300]}"
                + (f" [{choices}]" if choices else ""))

    reach = _reach_service()
    if reach is not None and hasattr(reach, "tell_owner"):
        try:
            extra = {"pursuit_id": task.id} if task is not None else {}
            if needs_you is not None:
                extra["needs_you"] = needs_you
            if ask:
                extra["ask"] = ask
            reply: Any = await reach.tell_owner(text, title, urgent, link, **extra)
        except ToolFailure:
            raise
        except Exception as exc:  # noqa: BLE001 — a transport failure
            raise ToolFailure(f"couldn't reach {owner} ({type(exc).__name__}: {exc})") from exc
        out = str(reply if reply is not None else "")
        if out.strip().startswith("Tool error:"):
            raise ToolFailure(out.strip())
        out = out or (f"Pushed {owner_name()}." if urgent else f"Left {owner_name()} a note on Today.")
        if not out.startswith(("Already told", "NOT_DELIVERED")):
            from services import live_activity

            live_activity.note_left(title)
        if await _leave_in_chat(link, text, ask if (ask or {}).get("choices") else None):
            out += " (also left in that chat)"
        from services import call_service, loop_close

        # A call's readout: what closes the loop owed on it.
        for call_id in {call_link_id(link), call_service.current_readout()} - {None}:
            await loop_close.note_told("call", call_id)
        if task is not None and stamp and not out.startswith(("Already told", "NOT_DELIVERED")):
            out += await _record_update(task, text)
        return out

    legacy = _legacy()
    text = _with_choices(text, ask)
    head = (title or "").strip() or _title_from(text)
    if urgent:
        reply = str(await legacy.send_push_notification.ainvoke(
            {"title": head, "body": text, "url": link, "urgency": "normal"}))
        if reply.strip().startswith(_PUSH_FAILURES):
            raise ToolFailure(reply.strip().removeprefix("Tool error:").strip())
        return f"Pushed {owner_name()}: {head} ({reply.strip()})"
    reply = str(await legacy.leave_note.ainvoke({"title": head, "body": text, "needs_you": bool(needs_you),
                                                 "url": link}))
    if not reply.strip().startswith("ok"):
        raise ToolFailure(reply.strip().removeprefix("Tool error:").strip() or "the note could not be written")
    return f"Left {owner_name()} a note on Today: {head}" + (await _record_update(task, text) if task is not None and stamp
                                                  else "")


@tool
@owner_doc
async def tell_owner(message: str, title: Optional[str] = None, urgent: bool = False, link: Optional[str] = None,
                     resolve: str = "", pursuit: str = "", choices: Any = None, pick: Any = None,
                     why: str = "") -> str:
    """Reach {OWNER}: a note on Today, or urgent=true for a push when it can't wait. In quiet hours they usually sleep
    and a push wakes them: then push only what can't wait for morning; never repeat a push they have.
    Shape: what you saw and where (whose message, when) → what it means → what you prepared ("not sent") → one
    question. This reaches them without texting. link = where a tap goes (e.g. /chat?c=<id>).
    resolve = a settled note_id: off Today, message = its outcome (no new note). pursuit = a task id: an update
    on it. choices = up to 4 [{label, fact: price, time or place}] they tap, pick = the one you'd take, why = one
    line: for a real fork you can't settle yourself. What doesn't hang on it goes on."""
    return await tell_owner_impl(message=message, title=title, urgent=urgent, link=link, resolve=resolve,
                                 pursuit=pursuit, ask=question_for(choices, pick, why) if choices else None)
