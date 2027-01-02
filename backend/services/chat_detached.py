"""Turns that outlive the app (2026-11-10).

The owner's chat turn used to be the SSE response itself: when the stream dropped
— Stop, the iPhone suspending the app, a lost network — the router cancelled
the step in flight (``routers/chat.CLIENT_GONE``), and a turn cancelled mid-
step writes no checkpoint, so the answer was gone. On a phone that happens
constantly, and it makes long work ("indefinite tool usage") impossible.

Here a turn the client marked detachable — and every ``POST
/api/chat/detached`` turn — runs as its own task (a ``TurnRun``). A stream
is only a *follower*: it reads the run's events (each with a ``seq``) and
leaving changes nothing for the turn, which finishes its tools, writes its
checkpoint and stored trace and frees the thread like any turn. A client
that comes back re-attaches with ``follow(after=<last seq>)`` (``GET
/api/chat/{id}/stream``). When the turn ends with nobody following, the owner
gets one push that opens the thread (``push_service``, so it is in
``push_log``; source ``chat_detached``). Stop is explicit: ``stop()``
cancels the task at once (``POST /api/chat/{id}/stop``).

This generalises voice's handoff (``routers/voice_ws.py``: a spoken turn
let go of its socket keeps running in ``_DETACHED_TURNS`` and, the session
gone, pushes "Edward — done" with ``/chat?c=<id>``). Voice's detach is tied
to its session's speak/hold/push choice, so it stays there; the push title
and the strong-reference task set are the same idea, and a later voice
change can move onto this runner.

The turn itself is untouched: the same ``stream_with_memory_events`` with
``turn_source="chat"`` (the owner's policy, spend, rounds, the reply check, the
turn ledger and Live Activities' chat follow), every step in the one task's
context (what ``_yield_with_heartbeats`` gives an attached stream), one turn
at a time per thread (``thread_turns``). Runs live in this process only: a
backend restart loses a running turn, as it always has.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import time
import uuid
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional
from services.owner import owner_name

logger = logging.getLogger(__name__)

# The cancel message ``stop`` sends: the router's crash wrapper tells it
# from a crash (no explainer) like it tells ``CLIENT_GONE``.
STOPPED = f"chat turn stopped by {owner_name()}"

PUSH_SOURCE = "chat_detached"
PUSH_TITLE = "Edward — done"       # the same title voice's handoff push uses
PUSH_EMPTY_BODY = "Done. The answer is in our chat."
# A turn that broke where nobody was reading (rare: ``_wrap_chat_stream``
# turns a crash into an explained answer) is not "done".
PUSH_FAILED_TITLE = "Edward"
PUSH_FAILED_BODY = "Something broke before I finished. What I have is in our chat."
PUSH_BODY_MAX_CHARS = 200

RETAIN_S = 10 * 60                  # a finished run is kept this long (resume, retry dedupe)
MAX_EVENTS = 20_000                 # a run's replay buffer; the oldest go first past it
MAX_EVENT_CHARS = 4_000_000         # ... or past this much text (tool results run to 500 chars, a
                                    # bash tool's args deltas to many) — review 2026-11-10
MAX_RUNS = 16                       # finished runs kept, at most (each up to MAX_EVENT_CHARS)
CLAIM_WAIT_S = 30.0                 # a retry waits this long for the first request to open its turn
LEDGER_KIND = "chat_detached"

OUTCOMES = ("running", "done", "stopped", "failed")

_runs: Dict[str, List["TurnRun"]] = {}       # conversation_id -> runs, oldest first
_by_client_id: Dict[str, "TurnRun"] = {}
# A client message id whose turn is being opened right now (the conversation
# row, the settings — awaits): a retry that lands meanwhile waits for it
# instead of starting a second turn (review 2026-11-10).
_claims: Dict[str, asyncio.Event] = {}
_TASKS: set = set()                          # strong references (asyncio keeps only weak ones)


class TurnRun:
    """One chat turn running as its own task, and its event log."""

    def __init__(self, conversation_id: str, *, client_message_id: Optional[str] = None, origin: str = "stream"):
        self.id = uuid.uuid4().hex
        self.conversation_id = conversation_id
        self.client_message_id = client_message_id
        self.origin = origin                  # "stream" (POST /api/chat) | "detached" (POST /api/chat/detached)
        self.started_at = time.time()
        self.finished_at: Optional[float] = None
        self.events: List[Dict[str, Any]] = []
        self.next_seq = 1
        self.first_seq = 1                    # the seq of ``events[0]`` (the oldest may be dropped)
        self.kept_chars = 0
        self._sizes: List[int] = []
        self.attached = 0                     # followers reading right now
        self.left = origin == "detached"      # a follower went away mid-turn (or there never was one)
        self.stopped = False
        self.outcome = "running"
        self.pushed = False
        # Who hears the end instead of a push (``screen_ask``: said on the
        # screen, where the owner is). Set before the task can run.
        self.on_end: Optional[Callable[["TurnRun"], Any]] = None
        self.task: Optional[asyncio.Task] = None
        self._answer: List[str] = []
        self._reacted = ""      # his emoji on the owner's message, for a turn that ends with only that
        self._changed = asyncio.Event()

    # ---- state -----------------------------------------------------------

    @property
    def running(self) -> bool:
        return self.outcome == "running"

    @property
    def last_seq(self) -> int:
        return self.next_seq - 1

    @property
    def answer(self) -> str:
        """What streamed after the turn's last tool call: the answer."""
        return "".join(self._answer) or self._reacted

    @staticmethod
    def _size(event: Dict[str, Any]) -> int:
        """Roughly what the event weighs: its text fields plus a frame."""
        return 64 + sum(len(v) for v in event.values() if isinstance(v, str))

    def trimmed_past(self, after: int) -> bool:
        """The log no longer holds every event after ``after``: a replay
        from there would miss part of the turn."""
        return max(0, int(after or 0)) + 1 < self.first_seq

    def publish(self, event: Dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        event["seq"] = self.next_seq
        self.next_seq += 1
        size = self._size(event)
        self.events.append(event)
        self._sizes.append(size)
        self.kept_chars += size
        drop = 0
        while len(self.events) - drop > 1 and (
            len(self.events) - drop > MAX_EVENTS or self.kept_chars > MAX_EVENT_CHARS
        ):
            self.kept_chars -= self._sizes[drop]
            drop += 1
        if drop:
            del self.events[:drop]
            del self._sizes[:drop]
            self.first_seq += drop
        etype = event.get("type")
        if etype == "content" and isinstance(event.get("content"), str):
            self._answer.append(event["content"])
        elif etype == "tool_start":
            self._answer.clear()
        elif etype == "reaction":
            self._reacted = str(event.get("emoji") or "") if event.get("on") else ""
        self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    def _finish(self, outcome: str) -> None:
        if self.outcome == "running":
            self.outcome = outcome if outcome in OUTCOMES else "failed"
            self.finished_at = time.time()
        self._wake()

    # ---- followers -------------------------------------------------------

    async def follow(self, after: int = 0, heartbeat_s: float = 10.0) -> AsyncIterator[Optional[Dict[str, Any]]]:
        """Every event with ``seq > after``, then the live ones until the
        turn ends. ``None`` is a heartbeat: nothing new for ``heartbeat_s``.
        Leaving (closing this generator) never touches the turn."""
        self.attached += 1
        try:
            cursor = max(0, int(after or 0))
            while True:
                # By position, never by scanning: ``events[i]`` has seq
                # ``first_seq + i`` (a scan per wake was quadratic in a
                # turn's token deltas). Recomputed per event: the oldest may
                # be dropped while this one is out.
                while cursor < self.last_seq:
                    event = self.events[max(0, cursor + 1 - self.first_seq)]
                    cursor = event["seq"]
                    yield event
                if not self.running:
                    return
                changed = self._changed
                if cursor < self.last_seq:
                    continue
                try:
                    await asyncio.wait_for(changed.wait(), timeout=heartbeat_s)
                except asyncio.TimeoutError:
                    yield None
        finally:
            self.attached -= 1
            if self.running and self.attached <= 0:
                self.left = True

    def summary(self) -> Dict[str, Any]:
        return {"turn_id": self.id, "conversation_id": self.conversation_id, "outcome": self.outcome,
                "seq": self.last_seq, "client_message_id": self.client_message_id, "origin": self.origin}


# ---- the registry ----------------------------------------------------------

def _prune(now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    finished = []
    for cid in list(_runs):
        keep = [r for r in _runs[cid] if r.running or (r.finished_at or now) > now - RETAIN_S]
        if keep:
            _runs[cid] = keep
            finished += [r for r in keep if not r.running]
        else:
            _runs.pop(cid, None)
    if len(finished) > MAX_RUNS:
        drop = {r.id for r in sorted(finished, key=lambda r: r.finished_at or 0)[: len(finished) - MAX_RUNS]}
        for cid in list(_runs):
            _runs[cid] = [r for r in _runs[cid] if r.id not in drop]
            if not _runs[cid]:
                _runs.pop(cid, None)
    live = {r.id for runs in _runs.values() for r in runs}
    for key in [k for k, r in _by_client_id.items() if r.id not in live]:
        _by_client_id.pop(key, None)


def current(conversation_id: Optional[str]) -> Optional[TurnRun]:
    """The thread's running turn (the first in line), else its latest
    finished one still kept."""
    _prune()
    runs = _runs.get(conversation_id or "") or []
    running = [r for r in runs if r.running]
    if running:
        return running[0]
    return runs[-1] if runs else None


def is_running(conversation_id: Optional[str]) -> bool:
    return any(r.running for r in _runs.get(conversation_id or "") or [])


def find_by_client_id(client_message_id: Optional[str]) -> Optional[TurnRun]:
    """The run a client's message id already started (kept ``RETAIN_S``)."""
    if not client_message_id:
        return None
    _prune()
    return _by_client_id.get(client_message_id)


async def claim(client_message_id: Optional[str], wait_s: float = CLAIM_WAIT_S):
    """Before opening a turn for ``client_message_id``: ``(run, False)`` when
    that message already has a run (follow it), ``(None, True)`` when this
    caller now holds the id (start it, then ``release``), ``(None, False)``
    when there is no id — or the first request never finished opening."""
    if not client_message_id:
        return None, False
    while True:
        run = find_by_client_id(client_message_id)
        if run is not None:
            return run, False
        pending = _claims.get(client_message_id)
        if pending is None:
            _claims[client_message_id] = asyncio.Event()
            return None, True
        try:
            await asyncio.wait_for(pending.wait(), timeout=wait_s)
        except asyncio.TimeoutError:
            return None, False


def release(client_message_id: Optional[str]) -> None:
    pending = _claims.pop(client_message_id or "", None)
    if pending is not None:
        pending.set()


def clean_client_id(raw: Any) -> Optional[str]:
    value = raw.strip() if isinstance(raw, str) else ""
    return value[:120] if re.fullmatch(r"[A-Za-z0-9:_.\-]{1,120}", value) else None


async def start_owner_turn(message: str, conversation_id: Optional[str], *,
                         client_message_id: Optional[str],
                         on_end: Optional[Callable[["TurnRun"], Any]] = None,
                         opened: Optional[Callable[[str], Awaitable[None]]] = None) -> tuple:
    """The owner's words as their own chat turn with no stream — what ``POST
    /api/chat/detached`` does, for a caller that is not that route (a reply
    typed on a notification, ``POST /api/push/reply``). Opens the turn the
    router's way (the conversation row, a new one titled by the message, the
    message as the model sees it) and starts it with nobody following, so
    its end is the ordinary "Edward — done" push. ``(run, status)``:
    ``running`` when this call started it, ``already_running`` /
    ``finished`` when ``client_message_id`` already had a run (a retry
    starts nothing). Raises what the router raises (a 409 for a journal
    entry still being written). ``on_end`` answers instead of the push
    (``screen_ask``: the answer is said on the screen). ``opened`` is told
    the thread once the turn can start and before it reads anything
    (``question_service``: the card it answers closes there, 2026-12-21)."""
    from routers import chat as chat_router

    existing, claimed = await claim(client_message_id)
    if existing is not None:
        return existing, ("already_running" if existing.running else "finished")
    try:
        conversation_id, message_for_model, settings, graph = await chat_router._open_turn(
            message, conversation_id, [])
        if opened is not None:
            await opened(conversation_id)
        run = chat_router._start_detached_turn(
            conversation_id=conversation_id, message=message, message_for_model=message_for_model,
            settings=settings, graph=graph, attachments=[], client_message_id=client_message_id,
            origin="detached",
        )
        run.on_end = on_end  # no await since the task was made: it cannot have ended yet
    finally:
        if claimed:
            release(client_message_id)
    return run, "running"


def start_run(
    conversation_id: str,
    make_stream: Callable[[], AsyncIterator[Dict[str, Any]]],
    *,
    client_message_id: Optional[str] = None,
    origin: str = "stream",
) -> TurnRun:
    """Start ``make_stream()`` as its own task, in a copy of the caller's
    context (set the conversation ContextVar first). The thread counts as
    chatting (``GET /api/chat/{id}/processing``) from now until the task
    ends, however it ends."""
    from services.heartbeat.heartbeat_service import register_active_chat

    _prune()
    run = TurnRun(conversation_id, client_message_id=client_message_id, origin=origin)
    _runs.setdefault(conversation_id, []).append(run)
    if client_message_id:
        _by_client_id[client_message_id] = run
        release(client_message_id)
    register_active_chat(conversation_id)
    loop = asyncio.get_running_loop()
    run.task = loop.create_task(_pump(run, make_stream), context=contextvars.copy_context())
    _TASKS.add(run.task)
    run.task.add_done_callback(lambda task, run=run: _ended(run, task))
    return run


def _ended(run: TurnRun, task: asyncio.Task) -> None:
    """The task is over (also when it was cancelled before it began)."""
    _TASKS.discard(task)
    if run.running:
        run._finish("stopped" if task.cancelled() else "failed")
    try:
        # The mark is counted (heartbeat_service): this is this run's own,
        # paired with ``start_run``'s.
        from services.heartbeat.heartbeat_service import unregister_active_chat

        unregister_active_chat(run.conversation_id)
    except Exception:  # noqa: BLE001
        pass


async def _pump(run: TurnRun, make_stream: Callable[[], AsyncIterator[Dict[str, Any]]]) -> None:
    try:
        async for event in make_stream():
            run.publish(event)
    except asyncio.CancelledError:
        run._finish("stopped")
        _record(run, "stopped")
        raise
    except Exception as exc:  # noqa: BLE001 — the router's wrapper already explains crashes
        logger.warning("detached chat turn failed (conversation=%s): %s", run.conversation_id, exc)
        run._finish("failed")
    else:
        run._finish("done")
    await _after(run)


async def _after(run: TurnRun) -> None:
    """Nobody is reading the end: tell the owner, once — or, for a turn asked
    somewhere that answers in its own way (``on_end``), that does."""
    if run.on_end is not None and not run.stopped:
        try:
            await run.on_end(run)
        except Exception as exc:  # noqa: BLE001
            logger.warning("detached turn's end hook failed (conversation=%s): %s", run.conversation_id, exc)
        _record(run, "answered_there")
        return
    if run.stopped or run.attached > 0:
        if run.left and not run.stopped:
            _record(run, "attached")
        return
    pushed = await push_finished(run)
    _record(run, "pushed" if pushed else "push_failed")


async def stop(conversation_id: Optional[str], wait_s: float = 5.0) -> bool:
    """The owner's Stop: cancel the thread's running turns now. True when one was
    running. Waits (briefly) for the cancellation to land, so the thread is
    free when this returns.

    An answer or a reply of his still waiting its turn behind the first is
    not what he stopped (2026-12-21): its card says answered and cannot be
    tapped again, so it runs once the thread is free."""
    runs = [r for r in _runs.get(conversation_id or "") or [] if r.running and r.task is not None]
    runs = runs[:1] + [r for r in runs[1:] if r.origin != "detached" or r.last_seq]
    for run in runs:
        run.stopped = True
        run.task.cancel(STOPPED)
    if runs:
        await asyncio.wait({r.task for r in runs}, timeout=wait_s)
    return bool(runs)


# ---- the push ----------------------------------------------------------------

def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    cut = head.rfind(" ")
    return (head[:cut] if cut > limit // 2 else head).rstrip(" ,;:-") + "…"


def push_text_for(answer: str, outcome: str = "done") -> tuple:
    """(title, body): the answer's first line, flattened; never a secret —
    a lock screen is not the place for one, so a line with one in it is not
    shown at all — and never a tool call written as text
    (``services/tool_markup.py``). A failed turn says so, not "done"."""
    from services.voice.sentence_feed import strip_for_speech

    if outcome == "failed":
        return PUSH_FAILED_TITLE, PUSH_FAILED_BODY
    try:
        from services import answer_ui, tool_markup

        answer = answer_ui.without_ui(tool_markup.safe_reply(answer, ""))
    except Exception:  # noqa: BLE001 — unsure is not safe to show
        answer = ""
    first = next((ln for ln in (answer or "").splitlines() if ln.strip()), "")
    line = strip_for_speech(first)
    if not line:
        return PUSH_TITLE, PUSH_EMPTY_BODY
    try:
        from services import secret_scan

        _redacted, kinds = secret_scan.redact_secrets(line, secret_scan.known_secrets())
    except Exception:  # noqa: BLE001 — unsure is not safe to show
        kinds = ["unknown"]
    if kinds:
        return PUSH_TITLE, PUSH_EMPTY_BODY
    return PUSH_TITLE, _clip(line, PUSH_BODY_MAX_CHARS)


async def push_finished(run: TurnRun) -> bool:
    """One push for a turn the owner asked for and is no longer watching: it opens
    the thread, where the whole answer and its receipt are. In ``push_log``
    like every push. Quiet hours do not hold it — they asked for this answer
    (a templated sender's hold would bury it until morning)."""
    if run.pushed:
        return True
    run.pushed = True
    try:
        from services import push_service

        if not push_service.can_deliver():
            return False
        title, body = push_text_for(run.answer, run.outcome)
        await push_service.send_push_notification(
            title=title,
            body=body,
            url=f"/chat?c={run.conversation_id}",
            tag=f"chat-turn-{run.conversation_id}",
            source=PUSH_SOURCE,
            conversation_id=run.conversation_id,
            respect_quiet_hours=False,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("detached chat push failed (conversation=%s): %s", run.conversation_id, exc)
        return False


def _record(run: TurnRun, outcome: str) -> None:
    try:
        from services import event_ledger

        event_ledger.record_event(
            kind=LEDGER_KIND, source=run.origin, outcome=outcome, ref_id=run.conversation_id,
            detail={"events": run.last_seq, "elapsed_s": round(time.time() - run.started_at, 1)},
        )
    except Exception:  # noqa: BLE001
        pass


def reset_for_tests() -> None:
    for runs in _runs.values():
        for run in runs:
            if run.task is not None and not run.task.done():
                run.task.cancel()
    _runs.clear()
    _by_client_id.clear()
    for pending in _claims.values():
        pending.set()
    _claims.clear()
