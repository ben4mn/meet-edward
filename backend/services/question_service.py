"""The owner's answer to one of Edward's questions, whatever he touched.

A tap on Today, on the task's page or under the message in the chat, a typed answer, a Reply on the lock screen ("2"
or the label): all of them end in ``answer``. The owner's words become **his own chat turn** (``owners_turn``, which a Reply to
any other push uses too) in the chat the question came from, the turn quotes the question and the choice, and Edward
is at work on it within seconds. The task's wait clears, the note leaves Today with what he picked on it, the lock
screen lets go of the question. A second tap or a retry finds the answer there and changes nothing. What the owner types in
the chat itself is already his turn: ``heard_in_chat`` closes a card only when he typed one of its choices, and
``still_open_line`` tells that turn what still stands, for Edward to settle from his words.

A question's id is its note's id; the push that announced it names it (``push_log.note_id``) and so does the task that
waits on it (``pursuits.waiting_json``). The shape and the words are ``question_card``'s (pure).
"""

from __future__ import annotations

import asyncio
import contextvars
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import and_, func, or_, select

from services import notes_service, question_card
from services.owner import owner_name

TASK_REF = "task:"  # a task's open question from before it had an id of its own

# The owner answers one thing at a time: two taps on the same card, one after the other, are one answer.
_one_answer = asyncio.Lock()
# Set while words given somewhere else (a card, a push) start their turn: they answer that, so they are not also read
# as a message typed in the chat they land in, which would answer the others waiting there.
_answering: contextvars.ContextVar[bool] = contextvars.ContextVar("edward_answering_a_card", default=False)


class BadAnswer(ValueError):
    """An answer with nothing in it, or a choice the card does not have."""


@dataclass
class Question:
    """One question, wherever it is kept."""
    id: str
    text: str
    title: str
    card: Dict[str, Any]
    asked_at: Optional[str] = None
    note: Any = None  # its ``edward_notes`` row
    task: Any = None  # the pursuit it was asked for, with where the owner asked (``origin``)
    waits: bool = False  # that pursuit waits on this very question

    @property
    def answer(self) -> Optional[Dict[str, Any]]:
        said = self.card.get("answer")
        return said if isinstance(said, dict) else None

    def public(self) -> Dict[str, Any]:
        return question_card.public(self.id, self.text, self.card, asked_at=self.asked_at)


# ------------------------------------------------------------------ finding it --

async def _task(pursuit_id: Optional[str]) -> Any:
    if not pursuit_id:
        return None
    from services import pursuit_service

    p = await pursuit_service.get(pursuit_id)
    return (await pursuit_service.with_origins([p]))[0] if p is not None else None


async def _note(question_id: str) -> Any:
    from services.database import EdwardNoteModel, async_session

    async with async_session() as s:
        return await s.get(EdwardNoteModel, question_id)


async def _of_note(n: Any) -> Optional[Question]:
    card = notes_service.card_of(n)
    if card is None:
        return None
    task = await _task(n.pursuit_id)
    return Question(id=n.id, text=n.body, title=n.title, card=card, asked_at=notes_service.iso_z(n.created_at), note=n,
                    task=task, waits=task is not None and (task.waiting_on_owner or {}).get("id") == n.id)


async def _of_task(p: Any) -> Optional[Question]:
    """The question a task waits on now."""
    w = getattr(p, "waiting_on_owner", None)
    if not w:
        return None
    n = await _note(w["id"]) if w.get("id") else None
    if n is not None and n.ask_json:
        return await _of_note(n)
    return Question(id=w.get("id") or f"{TASK_REF}{p.id}", text=w["question"], title=p.title, card=w,
                    asked_at=w.get("asked_at"), task=p, waits=True)


async def find(question_id: str) -> Optional[Question]:
    """The question with this id, answered or not; None when nothing knows it."""
    from services.database import PursuitModel, async_session

    ref = str(question_id or "").strip()[:80]
    if not ref:
        return None
    if ref.startswith(TASK_REF):
        return await _of_task(await _task(ref[len(TASK_REF):]))
    n = await _note(ref)
    if n is not None:
        return await _of_note(n)
    async with async_session() as s:  # asked, but its note could not be left
        pid = (await s.execute(select(PursuitModel.id).where(
            PursuitModel.waiting_json.contains(f'"{ref}"', autoescape=True)))).scalars().first()
    return await _of_task(await _task(pid))


async def of_push(row: Any) -> Optional[Question]:
    """The question a push asked: the card it announced (``note_id``), else the one the task it is about waits on, when
    the push repeats it. Anything else he pushed about that task is not that question: a "yes" to the inspector must
    not pick a quote."""
    if row is None:
        return None
    if getattr(row, "note_id", None):
        return await find(row.note_id)
    q = await _of_task(await _task(getattr(row, "pursuit_id", None)))
    return q if q is not None and question_card.repeats(row.body, q.text) else None


# -------------------------------------------------------------------- his turn --

def edwards_threads() -> frozenset:
    """Edward's own threads (the mind's, the pulse's, …): the owner's words are never a turn inside one."""
    try:
        from services.mind_service import EDWARD_OWN_THREAD_IDS

        return frozenset(EDWARD_OWN_THREAD_IDS)
    except Exception:  # noqa: BLE001
        return frozenset({"edward-mind", "edward-surfaces"})


async def _takes_owner(thread: Optional[str]) -> bool:
    """Can the owner's words be a turn in this thread: it exists, it is not Edward's own, and it is not a journal entry
    still being written."""
    if not thread or thread in edwards_threads():
        return False
    try:
        from services import conversation_service, thought_journal

        return not thought_journal.is_open_entry(thread) and await conversation_service.conversation_exists(thread)
    except Exception:  # noqa: BLE001
        return False


async def owners_turn(words: Callable[[bool], str], thread: Optional[str], client_id: str, *,
                    typed_there: bool = False,
                    opened: Optional[Callable[[str], Awaitable[None]]] = None) -> Tuple[Any, str, bool]:
    """The owner's words as his own turn with no stream (``chat_detached``): in ``thread``, or in a new one when that cannot
    take them. ``words(new_thread)`` is what the turn says — a new thread has to be told what is answered.
    ``typed_there``: as good as typed in that chat, so a question waiting there hears them (``heard_in_chat``).
    ``opened``: ``start_owner_turn``'s. Idempotent on ``client_id``. ``(run, status, new_thread)``."""
    from services import chat_detached

    new_thread = not await _takes_owner(thread)
    token = _answering.set(not typed_there)
    try:
        run, status = await chat_detached.start_owner_turn(words(new_thread), None if new_thread else thread,
                                                         client_message_id=client_id, opened=opened)
    finally:
        _answering.reset(token)
    return run, status, new_thread


async def _where_asked(q: Question) -> Optional[str]:
    """Where the owner reads the question: the chat of his it was left in or asked in; the chat he gave the task in; the
    journal entry of the wake that asked."""
    from services import conversation_service

    linked = notes_service.thread_of(q.note.url) if q.note is not None else None
    for chat in filter(None, (linked, q.card.get("thread"))):
        conv = await conversation_service.get_conversation(chat)
        if conv is not None and conv.source == "user":
            return chat
    if q.task is not None:
        origin = q.task.origin or {}
        return notes_service.thread_of(origin.get("link")) if origin.get("owners_chat") else None
    return q.card.get("thread") or linked


def _same(said: Dict[str, Any], words: str, choice: Optional[int]) -> bool:
    if choice is not None and choice == said.get("choice"):
        return True
    again, first = (" ".join(str(t or "").split()).casefold() for t in (words, said.get("text")))
    return again == first


async def answer(question_id: str, *, client_id: str, choice: Optional[int] = None, text: str = "",
                 via: str = "app") -> Optional[Dict[str, Any]]:
    """The owner answered: ``choice`` (the index he tapped) or ``text`` (what he typed, which may be a choice's label, and in
    a ``via="reply"``, where the choices are numbered lines, its number). Starts his turn and closes the card; None when
    there is no such question.

    Answered already: a tap, or the same words again, changes nothing (``already_answered``, with what he said the
    first time). Other words are a turn of his own beside it, and the card keeps his first answer. A turn that cannot
    start closes nothing: the card is still his to tap."""
    from services import pursuit_logic, pursuit_service

    async with _one_answer:
        q = await find(question_id)
        if q is None:
            return None
        choices = q.card.get("choices") or []
        if choice is not None and not 0 <= choice < len(choices):
            raise BadAnswer("That is not one of the choices.")
        words = choices[choice]["label"] if choice is not None else text.strip()
        if not words:
            raise BadAnswer("An answer needs words or a choice.")
        numbered = via == "reply"
        picked = choice if choice is not None else question_card.choice_in(words, choices, numbers=numbered)
        if q.answer is not None and (choice is not None or _same(q.answer, words, picked)):
            return {"status": "already_answered", "conversation_id": q.answer.get("thread"), "turn_id": None,
                    "client_message_id": client_id, "new_thread": False, "ask": q.public()}
        first = q.answer is None
        said = choices[picked]["label"] if picked is not None else words

        async def put_down(thread: str) -> None:
            if q.waits:  # on the task before his turn reads it
                try:
                    await pursuit_service.answer(q.task.id, said, via=via, only_if_waiting=True)
                except Exception as exc:  # noqa: BLE001 — the turn still starts with his words
                    print(f"[question] could not put the answer on {q.task.id}: {type(exc).__name__}")
            await _close(q, text=said, choice=picked, thread=thread)

        task = pursuit_logic.reply_head(q.task) if q.task is not None else ""
        run, status, new_thread = await owners_turn(
            lambda new: question_card.turn_text(words, question=q.text, card=q.card, choice=picked, title=q.title,
                                                task=task, new_thread=new, numbers=numbered),
            await _where_asked(q), client_id, opened=put_down if first else None)
        if first and status == "running":
            await _name(run.conversation_id, q, new_thread)
        if q.answer is None:  # a retry of a turn that had started
            await put_down(run.conversation_id)
        print(f"[question] {owner_name()} answered {q.id} ({via}) → {'new thread' if new_thread else 'thread'} "
              f"{run.conversation_id}")
        return {"status": status, "conversation_id": run.conversation_id, "turn_id": run.id,
                "client_message_id": client_id, "new_thread": new_thread, "ask": q.public()}


async def _name(thread: str, q: Question, new_thread: bool) -> None:
    """A thread his answer opened, or Edward's own that it went into, is named by what was asked: the owner
    answered about Facebook and looked for it, and the row said something else. A chat of his keeps its name."""
    from services import conversation_service as cs

    try:
        if not new_thread:
            conv = await cs.get_conversation(thread)
            if conv is None or conv.source not in cs.EDWARD_GROUP_SOURCES:
                return
        name = " ".join(str(q.title or "").split())
        await cs.update_conversation(thread, title=question_card.question_of(q.text) if name in ("", "Edward") else name)
    except Exception as exc:  # noqa: BLE001 — his turn is already running
        print(f"[question] could not name {thread}: {type(exc).__name__}")


async def _close(q: Question, *, text: Optional[str], choice: Optional[int], thread: Optional[str]) -> None:
    """The card is answered, everywhere: on its note (off Today, with what he said), the lock screen, the count on
    the Edward tab. Never raises: his turn is already running."""
    now = datetime.now(timezone.utc)
    q.card = {**q.card, "answer": {"text": text, "choice": choice, "thread": thread, "at": notes_service.iso_z(now)}}
    try:
        from services import live_activity, push_ledger
        from services.today_service import forget_needs_count

        if q.note is not None:
            await notes_service.answered(q.id, q.card)
            for ledger_id in await _announced_by(q.id):
                await push_ledger.mark_opened_ids(source="answer", ledger_id=ledger_id)
                live_activity.push_answered(ledger_id, "done")
            live_activity.note_dismissed(q.id)
        forget_needs_count()
    except Exception as exc:  # noqa: BLE001
        print(f"[question] could not close {q.id}: {type(exc).__name__}: {exc}")


async def _announced_by(question_id: str) -> List[str]:
    from services.database import PushLogModel, async_session

    async with async_session() as s:
        return list((await s.execute(select(PushLogModel.id).where(PushLogModel.note_id == question_id))).scalars())


# -------------------------------------------------------------- typed in the chat --

async def _asked_in(conversation_id: str) -> List[Question]:
    """The questions still open that the owner can see in this chat, newest first: what the tasks he started there wait on,
    what was left in it, and the cards it shows (``cards_in_chat``)."""
    from services import pursuit_logic
    from services.database import EdwardNoteModel, PursuitModel, async_session

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        tasks = (await s.execute(select(PursuitModel.id).where(
            PursuitModel.conversation_id == conversation_id, PursuitModel.status.in_(pursuit_logic.OPEN_STATUSES),
            PursuitModel.waiting_json.is_not(None)))).scalars().all()
        notes = (await s.execute(select(EdwardNoteModel).where(
            EdwardNoteModel.ask_json.is_not(None), EdwardNoteModel.resolved_at.is_(None),
            EdwardNoteModel.dismissed_at.is_(None), EdwardNoteModel.expires_at > now))).scalars().all()
    out = [q for pid in tasks if (q := await _of_task(await _task(pid))) is not None]
    seen = {q.id for q in out}
    for n in notes:
        card = notes_service.card_of(n) or {}
        here = conversation_id in (notes_service.thread_of(n.url), card.get("choices") and card.get("thread"))
        if here and n.id not in seen and (q := await _of_note(n)) is not None:
            out.append(q)
    return sorted(out, key=lambda q: q.asked_at or "", reverse=True)


async def _said_last(conversation_id: str, q: Question) -> bool:
    """Is this question the last thing Edward said in the chat: the message he left there with it, or the answer of the
    turn he asked it in (whose card has no message of its own)."""
    from langchain_core.messages import AIMessage

    from services.database import TurnLogModel, async_session
    from services.graph import get_graph

    state = await (await get_graph()).aget_state({"configurable": {"thread_id": conversation_id}})
    said = [m for m in (state.values or {}).get("messages") or [] if isinstance(m, AIMessage) and m.content]
    about = said[-1].additional_kwargs if said else {}
    if about.get("told_owner"):
        return about.get("question_id") == q.id
    if q.note is None:
        return False
    async with async_session() as s:
        turns_since = (await s.execute(select(func.count()).select_from(TurnLogModel).where(
            TurnLogModel.conversation_id == conversation_id, TurnLogModel.started_at > q.note.created_at))).scalar()
    return not turns_since


async def heard_in_chat(conversation_id: Optional[str], text: Any) -> None:
    """The owner typed in a chat a question waits in; his message is already a turn, so nothing is started. One of the
    choices, typed right after the question, picks it. Any other words leave a card with choices standing: they may be
    about something else, and it is Edward who reads them (``still_open_line``). A question without choices takes them
    as its answer, as it always did. Never raises."""
    said = " ".join(str(text or "").split())
    if not conversation_id or not said or _answering.get():
        return
    from services import pursuit_service

    chat = str(conversation_id)
    try:
        waiting = await _asked_in(chat)
        hit = next(((q, i) for q in waiting
                    if (i := question_card.choice_in(said, q.card.get("choices"))) is not None), None)
        if hit and not await _said_last(chat, hit[0]):
            hit = None
        for q, choice in [hit] if hit else [(q, None) for q in waiting if not q.card.get("choices")]:
            label = q.card["choices"][choice]["label"] if choice is not None else None
            if q.waits:
                await pursuit_service.answer(q.task.id, label or said, via="chat", only_if_waiting=True)
            await _close(q, text=label, choice=choice, thread=chat)
    except Exception as exc:  # noqa: BLE001 — the owner's turn must start whatever this does
        print(f"[question] could not read an answer from {conversation_id}: {type(exc).__name__}: {exc}")


async def still_open_line(conversation_id: Optional[str]) -> str:
    """The one fact the owner's turn in a chat carries about the cards standing there: what he types does not close them
    (``heard_in_chat``), so Edward has to know they are open, and by what id he takes one down. "" without any, and
    whenever they cannot be read."""
    if not conversation_id:
        return ""
    try:
        cards = [q for q in await _asked_in(str(conversation_id)) if q.card.get("choices")]
    except Exception as exc:  # noqa: BLE001 — never costs a turn
        print(f"[question] could not read the open cards of {conversation_id}: {type(exc).__name__}: {exc}")
        return ""
    if not cards:
        return ""
    named = "; ".join(f"“{question_card.question_of(q.text)}” ({question_card.inline(q.card)}; note_id: "
                      f"{notes_service.short_note_id(q.id)})" for q in cards)
    return (f"\nStill open here, as a card {owner_name()} can tap: {named}. When their words settle one: tell_owner(resolve=its "
            "note_id, message=what they chose).")


# ---------------------------------------------------------------- the chat, the pack --

async def cards_in_chat(conversation_id: str, ids: Iterable[str]) -> Tuple[Dict[str, dict], List[dict]]:
    """The cards a chat shows: those of the messages that name one (``ids``), by id, and the questions still on Today
    that this chat is where to answer but no message carries (a wake's own entry), oldest first. Only with choices to
    tap: for words the chat has a box of its own."""
    from services.database import EdwardNoteModel, async_session

    named = {i for i in ids if i}
    now = datetime.now(timezone.utc)
    async with async_session() as s:
        rows = (await s.execute(select(EdwardNoteModel).where(EdwardNoteModel.ask_json.is_not(None), or_(
            EdwardNoteModel.id.in_(named),
            and_(EdwardNoteModel.resolved_at.is_(None), EdwardNoteModel.dismissed_at.is_(None),
                 EdwardNoteModel.expires_at > now.replace(tzinfo=None)))).order_by(
                     EdwardNoteModel.created_at))).scalars().all()
    under: Dict[str, dict] = {}
    loose: List[dict] = []
    for n in rows:
        card = notes_service.card_of(n) or {}
        if not card.get("choices"):
            continue
        shown = question_card.public(n.id, n.body, card, asked_at=notes_service.iso_z(n.created_at))
        if n.id not in named:
            if conversation_id in (notes_service.thread_of(n.url), card.get("thread")):
                loose.append(shown)
            continue
        if n.resolved_at is not None and not shown["answer"]:
            if n.resolved_reason != notes_service.ANSWERED:
                continue  # settled by Edward: the words stand, there is nothing left to tap
            shown["answer"] = {"text": None, "choice": None, "thread": None, "at": notes_service.iso_z(n.resolved_at)}
        under[n.id] = shown
    return under, loose


async def tally_line(now: Optional[datetime] = None) -> Optional[str]:
    """The pack's one fact about his cards (``question_card.tally_line``)."""
    from services.database import EdwardNoteModel, PursuitModel, async_session

    now = now or datetime.now(timezone.utc)
    since = now.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(days=question_card.TALLY_DAYS)
    async with async_session() as s:
        notes = (await s.execute(select(EdwardNoteModel).where(
            EdwardNoteModel.ask_json.is_not(None), EdwardNoteModel.created_at > since))).scalars().all()
        waits = {(question_card.load(raw) or {}).get("id") for raw in (await s.execute(
            select(PursuitModel.waiting_json).where(PursuitModel.waiting_json.is_not(None)))).scalars()}
    rows = []
    for n in notes:
        card = notes_service.card_of(n) or {}
        closed = n.resolved_reason if n.resolved_at is not None else (
            None if n.id in waits  # it stands on Today until he answers, long after its note ran out
            else "done" if n.dismissed_at is not None else "expired" if notes_service.closed_how(n, now) else None)
        rows.append({"answer": card.get("answer"), "pick": card.get("pick"), "closed": closed})
    return question_card.tally_line(rows)
