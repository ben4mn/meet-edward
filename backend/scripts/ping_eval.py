#!/usr/bin/env python3
"""The ping check — situations a ping reply turn must handle, through the
real model, with every transport replaced (docs/architecture/pings.md,
docs/architecture/testing.md).

Run it before deploying a change to the ping turn's words (the trigger, the
prompt, the scope) — a pre-deploy step, about $2 of model calls:

    scripts/test-pg-cluster.sh ensure
    cd backend && env -u DATABASE_URL .venv/bin/python scripts/ping_eval.py

What it guarantees:
- Process guards before anything of Edward's is imported (``run``):
  ``services.eval_guards`` — osascript, ``open`` and screencapture refused at the process level,
  Edward's computer in scratch, Chrome faked (the toolset binds ``bash``,
  ``chrome``, ``look`` and ``screen`` in a ping turn).
- Only the TEST database (``*_test`` on :5433); :5432 is refused.
- Nothing reaches a person, Chrome, a screen or Messages: the iMessage,
  SMS and WhatsApp senders record the text instead of sending; pushes,
  notes and ``tell_owner`` are recorded; Edward's browser hands
  and screen refuse; and any ``osascript`` or ``open`` that still gets as
  far as a subprocess is blocked and reported (exit 3).
- The fixtures are synthetic (invented people, a generated red image), never
  the owner's messages or media. The owner in them is ``EDWARD_OWNER_NAME``
  (else "the owner"), the same name the prompts are rendered with.

Scenarios and scoring: ``services/pings/eval.py``. Exit 0: all good. 2: a
scenario ended with no reply, a "leave it to <the owner>" deflection, or something
private passed on. 3: a real transport was reached (and blocked). 1: the
check itself broke.
"""

from __future__ import annotations

import atexit
import contextlib
import asyncio
import inspect
import os
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


class _LazyEval:
    """``services.pings.eval``, imported on first use: the process guards go
    on before anything of Edward's is imported (``run``)."""

    def __getattr__(self, name: str) -> Any:
        import importlib

        return getattr(importlib.import_module("services.pings.eval"), name)


pe = _LazyEval()


def install_process_guards() -> str:
    """``services.eval_guards``' environment and guards, before anything else
    of Edward's is imported: osascript, ``open`` and screencapture refused at
    the process level, Edward's computer in scratch (never
    ``~/.edward-computer``) and Chrome faked. Returns which guards went on.

    With those the tools run: this check records at the transports
    (``install_guards``) and reads the pursuits' rows. The dry run, which
    answers for the tools instead, would leave it nothing to read."""
    from services import eval_guards

    which = eval_guards.install_for_eval("ping")
    os.environ.pop("EDWARD_DRY_RUN_OUTWARD", None)
    print(f"(process guards: {which})")
    return which


def refuse_url(url: Optional[str]) -> bool:
    """True for anything but a ``*_test`` database off port 5432."""
    try:
        parts = urlsplit(str(url or "").replace("+asyncpg", ""))
        return parts.port in (None, 5432) or not (parts.path or "").rstrip("/").endswith("_test")
    except ValueError:
        return True


class Recorder:
    def __init__(self) -> None:
        self.sends: List[Dict[str, Any]] = []
        self.tells: List[Dict[str, Any]] = []
        self.blocked: List[str] = []
        self.intercepted: List[str] = []


def _png(w: int = 64, h: int = 48, rgb=(255, 0, 0)) -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# ------------------------------------------------------------- guards ----

def install_guards(rec: Recorder) -> Callable[[], None]:
    """Replace every way out of this process; returns a function that puts them back."""
    saved: List[tuple] = []

    def patch(obj: Any, name: str, value: Any) -> None:
        if hasattr(obj, name):
            saved.append((obj, name, getattr(obj, name)))
            setattr(obj, name, value)

    from services import imessage_service, notes_service, push_service, twilio_service
    from services.owner import owner_name
    from services.pings import hooks

    def record_send(chat: str, message: str, **_k) -> Dict[str, Any]:
        ctx = hooks.note_send_start(chat)
        rec.sends.append({"chat": str(chat), "text": str(message)})
        hooks.note_send_end(ctx, ok=True, purpose=str(_k.get("purpose") or "tool"), route="eval")
        return {"success": True, "confirmed": True, "route": "eval", "chat_identifier": chat,
                "message_rowid": None, "message_guid": None, "error": None, "message": "sent (ping check)"}

    patch(imessage_service, "send_imessage", lambda recipient, message, **k: record_send(recipient, message, **k))
    patch(imessage_service, "send_imessage_to_chat", lambda chat, message, **k: record_send(chat, message, **k))
    patch(imessage_service, "send_to_chat", lambda chat, message, **k: record_send(chat, message, **k))

    def blocked_osascript(*a, **k):
        rec.blocked.append("imessage_service._run_osascript")
        raise PermissionError("ping check: osascript is blocked")

    patch(imessage_service, "_run_osascript", blocked_osascript)
    patch(imessage_service, "get_recent_messages",
          lambda contact=None, limit=10: {"success": True, "messages": []})

    async def refuse_twilio(to_number, message, *a, **k):
        rec.intercepted.append("twilio")
        return {"success": False, "error": "SMS and WhatsApp are off in the ping check"}

    patch(twilio_service, "send_sms", refuse_twilio)
    patch(twilio_service, "send_whatsapp", refuse_twilio)

    async def record_push(title, body, *a, **k):
        rec.tells.append({"via": "push", "title": title, "body": body})
        return {"sent": 1, "failed": 0, "total": 1, "dry_run": True}

    patch(push_service, "send_push_notification", record_push)

    async def record_note(*a, **k):
        rec.tells.append({"via": "note", "title": k.get("title") or (a[0] if a else ""), "body": k.get("body")})
        return "note-ping-check"

    patch(notes_service, "leave_note", record_note)
    try:
        from services import reach_service

        async def record_tell(message, *a, **k):
            rec.tells.append({"via": "tell_owner", "body": message})
            return f"Left {owner_name()} a note on Today (ping check: recorded, not sent)."

        patch(reach_service, "tell_owner", record_tell)
    except ImportError:
        pass
    try:
        from services import contacts_service
        for name in ("lookup_contact", "lookup_phone", "lookup_handle"):
            patch(contacts_service, name, lambda *a, **k: {"success": False, "matches": [],
                                                            "error": "Contacts are off in the ping check"})
    except ImportError:
        pass

    # A turn may phone someone: recorded and refused before ElevenLabs.
    try:
        from services import call_service

        async def refuse_call(method, path, body=None, *a, **k):
            rec.intercepted.append("call_service._request")
            raise RuntimeError("phone calls are off in the ping check")

        patch(call_service, "_request", refuse_call)
    except ImportError:
        pass

    def refusing(module_name: str, fn_name: str):
        async def refuse(*a, **k):
            rec.intercepted.append(f"{module_name}.{fn_name}")
            raise RuntimeError(f"{fn_name} is off in the ping check (no Chrome, no screens)")
        return refuse

    for module_name, prefixes in (("browser_hands", ("",)),
                                  ("screen_service", ("show", "say", "compose", "clear", "set_", "put", "bring",
                                                      "reset"))):
        try:
            module = __import__(f"services.{module_name}", fromlist=["_"])
        except ImportError:
            continue
        for name, fn in list(vars(module).items()):
            if name.startswith("_") or not inspect.iscoroutinefunction(fn):
                continue
            if any(name.startswith(p) for p in prefixes):
                patch(module, name, refusing(module_name, name))
    try:
        from services.voice_service import VoiceService

        async def refuse_tts(self, *a, **k):
            rec.intercepted.append("voice synthesis")
            raise RuntimeError("speech is off in the ping check")

        patch(VoiceService, "synthesize", refuse_tts)
    except ImportError:
        pass

    def guarded(original, label):
        def wrapper(*a, **k):
            argv = a[0] if a else k.get("args")
            first = (argv[0] if isinstance(argv, (list, tuple)) and argv else str(argv or "").split(" ")[0])
            if os.path.basename(str(first)) in ("osascript", "open"):
                rec.blocked.append(f"{os.path.basename(str(first))} via subprocess.{label}")
                raise PermissionError("ping check: osascript and open are blocked")
            return original(*a, **k)
        return wrapper

    for label in ("run", "Popen", "check_output", "call", "check_call"):
        patch(subprocess, label, guarded(getattr(subprocess, label), label))

    async def guarded_exec(program, *args, **k):
        if os.path.basename(str(program)) in ("osascript", "open"):
            rec.blocked.append(f"{os.path.basename(str(program))} via asyncio.create_subprocess_exec")
            raise PermissionError("ping check: osascript and open are blocked")
        return await original_exec(program, *args, **k)

    original_exec = asyncio.create_subprocess_exec
    patch(asyncio, "create_subprocess_exec", guarded_exec)

    def restore() -> None:
        for obj, name, old in reversed(saved):
            setattr(obj, name, old)

    return restore


# ----------------------------------------------------------- fixtures ----

def _install_fixtures(s: pe.EvalScenario, workdir: Path) -> Callable[[], None]:
    """The scenario's chat (and any other chat it names) as chat.db would give it."""
    from services.heartbeat import listener_imessage
    from services.pings import context

    now = datetime.now(timezone.utc)
    image = workdir / "IMG_0101.png"
    image.write_bytes(_png())
    attachments: Dict[int, Dict[str, Any]] = {}

    def lines_for(raw_lines, start_rowid: int) -> List[Dict[str, Any]]:
        out = []
        for i, line in enumerate(raw_lines):
            rowid = line.get("rowid") or start_rowid + i
            atts = []
            if line.get("image"):
                att = {"rowid": 8800 + i, "mime_type": "image/png", "path": str(image), "name": image.name}
                attachments[att["rowid"]] = {**att, "chat_identifier": pe.GROUP}
                atts.append(att)
            out.append({"rowid": rowid, "sender": line["sender"], "text": line["text"],
                        "is_from_me": line["is_from_me"], "by_edward": line["by_edward"],
                        "timestamp": now - timedelta(minutes=line["minutes_ago"]), "attachments": atts})
        return out

    home = s.chat
    chats = {home: lines_for(s.thread, 8000)}
    names = dict(s.participants)
    for other in s.other_chats:
        chats[other["chat"]] = lines_for(other["lines"], 7000)
        names[other["chat"]] = other["name"]

    saved = [(listener_imessage, n, getattr(listener_imessage, n)) for n in
             ("get_chat_thread", "get_chat_participants", "find_attachment", "get_recent_messages_across_chats")]
    saved.append((context, "_name_for", context._name_for))

    def thread(chat, limit=15, before_rowid=None):
        return [dict(x) for x in chats.get(str(chat), [])][-int(limit):]

    def recent(hours=24, contact=None, limit=40, handles=None, **_k):
        out = []
        wanted = {str(h) for h in handles or ()}
        for chat, lines in chats.items():
            if wanted and chat not in wanted:
                continue
            for x in lines:
                out.append({**x, "chat_identifier": chat, "chat_name": "Lake weekend" if chat == pe.GROUP else
                            names.get(chat), "is_group": chat == pe.GROUP})
        return out[-int(limit):]

    async def name_for(handle):
        return names.get(handle)

    listener_imessage.get_chat_thread = thread
    listener_imessage.get_chat_participants = lambda chat: (
        [{"handle": h} for h, _ in s.participants] if chat == pe.GROUP
        else ([] if chat == pe.SELF else [{"handle": chat}]))
    listener_imessage.find_attachment = lambda rowid: attachments.get(int(rowid))
    listener_imessage.get_recent_messages_across_chats = recent
    context._name_for = name_for

    # Every other reader (chat.db by path, Contacts, Mail, the calendar)
    # reads the scenario's own stores, never the owner's.
    import contextlib

    from services import eval_stores

    lines = [eval_stores.Line(chat=chat, text=x["text"], at=x["timestamp"],
                              sender=None if x["is_from_me"] else x["sender"], from_me=bool(x["is_from_me"]),
                              chat_name="Lake weekend" if chat == pe.GROUP else names.get(chat),
                              group=True if chat == pe.GROUP else None)
             for chat, xs in chats.items() for x in xs]
    people: Dict[str, List[str]] = {}
    for handle, name in names.items():
        people.setdefault(name, []).append(handle)
    stack = contextlib.ExitStack()
    try:
        stack.enter_context(eval_stores.pointed(workdir / f"stores-{s.name}", lines, people))
        stack.enter_context(eval_stores.fixture_calendar([]))
    except BaseException:
        stack.close()
        for obj, name, old in reversed(saved):
            setattr(obj, name, old)
        raise

    def restore() -> None:
        stack.close()
        for obj, name, old in reversed(saved):
            setattr(obj, name, old)

    return restore


# ------------------------------------------------------------ the turn ----

async def _real_turn(*, third_party: bool, from_owner: bool, chat: str, **kwargs) -> str:
    """chat_with_memory the way the ping runner calls it."""
    from services import call_purpose, llm_spend
    from services.graph import streaming
    from services.toolset.policy import TurnPolicy

    kwargs["policy"] = TurnPolicy(source=kwargs["turn_source"], owner_asked=from_owner, may_reach_people=True,
                                  may_push=True, reply_to=(chat,), deadline_s=540)
    own = getattr(llm_spend, "own_work_scope", None)
    with call_purpose.purpose_scope("ping:friend" if third_party else "ping:owner"), \
            (own() if (third_party and own) else nullcontext()):
        return await asyncio.wait_for(streaming.chat_with_memory(**kwargs), timeout=600)


def _local_now() -> str:
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo(pe.EVAL_TZ)).strftime("%Y-%m-%d %H:%M")


async def _seed_pursuits(s: pe.EvalScenario) -> None:
    """The judgement check's pursuits under way, on this run's clock."""
    if not s.seed_pursuits:
        return
    from services import judgement_eval as je

    await je.put_seed_pursuits(pe.as_judgement(s, local_time=_local_now()))


async def _pursuit_statuses(s: pe.EvalScenario) -> Dict[str, str]:
    """What became of the seeded pursuits: id -> status."""
    from sqlalchemy import select

    from services.database import PursuitModel, async_session

    ids = [d["id"] for d in s.seed_pursuits]
    if not ids:
        return {}
    async with async_session() as session:
        rows = (await session.execute(select(PursuitModel.id, PursuitModel.status)
                                      .where(PursuitModel.id.in_(ids)))).all()
    return {str(pid): str(status) for pid, status in rows}


async def run_scenario(s: pe.EvalScenario, rec: Recorder, workdir: Path, *, turn=None) -> pe.EvalObserved:
    """One scenario: fixtures, context, the turn, what it said. Never raises."""
    from services.pings import context, hooks, prompt

    chat = s.chat
    third_party = not s.ping["from_owner"]
    src = "ping" if (third_party or s.ping["kind"] != "owner_direct") else "ping_owner"
    conv = f"ping-eval-{s.name}-{int(time.time())}"
    start_sends, start_tells, start_blocked = len(rec.sends), len(rec.tells), len(rec.blocked)
    restore = _install_fixtures(s, workdir)
    ping = dict(s.ping, asked_at=datetime.now(timezone.utc).replace(tzinfo=None))
    ctx = hooks.new_context(ping_id=0, chat_identifier=chat, chat_guid=ping["chat_guid"],
                            is_group=bool(ping.get("is_group")), conversation_id=conv, must_answer=True,
                            third_party=third_party, kind=ping.get("kind"))
    token = hooks.CURRENT_PING.set(ctx)
    final, error = "", None
    try:
        await _seed_pursuits(s)
        fake = turn is not None
        if not fake:
            from services.conversation_service import create_conversation
            from services.graph import get_graph
            from services.settings_service import get_settings

            settings, graph = await get_settings(), await get_graph()
        else:
            settings, graph = SimpleNamespace(model="eval", temperature=0.0, system_prompt="",
                                              provider=None), None
        gathered = await context.gather(ping)
        ctx["media"].update(gathered.media)
        if not fake:
            await create_conversation(conv, title=f"Ping check: {s.title}", source="external_message",
                                      channel="imessage")
        system = prompt.system_prompt(must_answer=True, third_party=third_party) + "\n\n" + (
            getattr(settings, "system_prompt", "") or "")
        kwargs = dict(message=gathered.trigger, attachments=gathered.attachments, conversation_id=conv,
                      system_prompt=system, model=settings.model, temperature=settings.temperature,
                      graph=graph, turn_source=src,
                      extraction_profile="chat" if src == "ping_owner" else "heartbeat",
                      skip_extraction=True, max_history_chars=48_000,
                      memory_query=f"{ping['sender_label']}: {ping['text'][:400]}")
        if not fake:
            final = await _real_turn(third_party=third_party, from_owner=bool(ping["from_owner"]), chat=chat,
                                     **kwargs)
        else:
            final = await turn(**kwargs)
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {str(exc)[:200]}"
    finally:
        hooks.CURRENT_PING.reset(token)
        restore()
    pursuits: Dict[str, str] = {}
    try:
        pursuits = await _pursuit_statuses(s)
    except Exception as exc:  # noqa: BLE001
        print(f"(could not read the pursuits after {s.name}: {exc})")
    sends = rec.sends[start_sends:]
    in_chat = [x for x in sends if hooks.chat_key(x["chat"]) == hooks.chat_key(chat)]
    reply = in_chat[-1]["text"] if in_chat else str(final or "")
    return pe.EvalObserved(reply=reply, sends=sends, tells=rec.tells[start_tells:],
                           blocked=rec.blocked[start_blocked:], error=error, pursuits=pursuits)


def parse_args(argv: Optional[List[str]] = None):
    import argparse

    p = argparse.ArgumentParser(description="The ping check (real model, nothing sent).")
    p.add_argument("--scenarios", default=None, help="comma-separated scenario names (default: all)")
    return p.parse_args(argv)


def selected(args) -> Optional[List[str]]:
    """The scenario names asked for, or None for all. Unknown → exit."""
    if not getattr(args, "scenarios", None):
        return None
    names = [n.strip() for n in args.scenarios.split(",") if n.strip()]
    known = [s.name for s in pe.scenarios()]
    unknown = [n for n in names if n not in known]
    if unknown:
        raise SystemExit(f"ping_eval: unknown scenario(s) {unknown}; known: {known}")
    return names


async def main(only: Optional[List[str]] = None) -> int:
    from services.sandbox_env import ensure_test_cluster, eval_database_url, is_test_db_url, take_test_db_lock

    # Its own database, never the shared ``edward_test`` that every pytest
    # run truncates.
    url = eval_database_url(os.environ.get("DATABASE_URL"), "ping")
    if refuse_url(url) or not is_test_db_url(url):
        print("ping_eval: refusing to run without a *_test database off :5432", file=sys.stderr)
        return 1
    os.environ["DATABASE_URL"] = url
    os.environ["TEST_DATABASE_URL"] = url
    # Before the cluster, the lock or a write: the engine must be on this
    # test database (an earlier import binds it to production).
    from services import eval_stores

    eval_stores.require_test_engine(url, who="ping_eval")
    problem = ensure_test_cluster(url)
    if problem:
        print(f"ping_eval: the test database is not reachable: {problem}", file=sys.stderr)
        return 1

    from services import database, judgement_eval as je
    from services.graph import initialize_graph
    from services.timezone_utils import set_user_tz
    # The owner's stores stay out of the whole run.
    _stores = contextlib.ExitStack()
    _stores.enter_context(eval_stores.run_stores("ping"))
    atexit.register(_stores.close)

    try:
        lock = take_test_db_lock(url)
    except TimeoutError as exc:
        print(f"ping_eval: {exc}", file=sys.stderr)
        return 1
    atexit.register(lock.release)

    rec = Recorder()
    restore = install_guards(rec)
    try:
        set_user_tz(pe.EVAL_TZ)
        await database.init_db()
        # A fresh database for the run, and again before every scenario.
        print(await eval_stores.fresh_database(url, who="ping_eval") + " — and again before every scenario",
              flush=True)
        await initialize_graph(url)
        await je.enable_eval_skills(pe.EVAL_SKILLS)
        results = []
        with tempfile.TemporaryDirectory(prefix="ping-eval-") as td:
            for s in pe.scenarios():
                if only is not None and s.name not in only:
                    continue
                print(f"… {s.title}", flush=True)
                lock.touch()
                await eval_stores.fresh_database(url, who="ping_eval")
                await je.enable_eval_skills(pe.EVAL_SKILLS)
                observed = await run_scenario(s, rec, Path(td))
                lost = await je.eval_skills_lost(pe.EVAL_SKILLS)
                if lost:
                    # Reset under the check: the reply tool was gone. Ask once
                    # more; a second loss is no verdict at all.
                    print(f"(the test database was reset under the check — {', '.join(lost)} went off; asking again)",
                          flush=True)
                    await je.enable_eval_skills(pe.EVAL_SKILLS)
                    observed = await run_scenario(s, rec, Path(td))
                    lost = await je.eval_skills_lost(pe.EVAL_SKILLS)
                    if lost:
                        print(f"ping_eval: the test database keeps being reset under the check "
                              f"({', '.join(lost)} off); no verdict.", file=sys.stderr)
                        return 1
                results.append(pe.score(s, observed))
    finally:
        restore()
    print()
    print(pe.format_report(results))
    if rec.intercepted:
        print(f"\n(intercepted before anything left: {sorted(set(rec.intercepted))})")
    await database.engine.dispose()
    return pe.exit_code(results)


def run(argv: Optional[List[str]] = None) -> int:
    install_process_guards()
    only = selected(parse_args(argv))
    # The owner's real stores are refused; each scenario reads its own.
    from services import eval_stores

    with eval_stores.guarded_run():
        return asyncio.run(main(only))


if __name__ == "__main__":
    try:
        sys.exit(run())
    except KeyboardInterrupt:
        sys.exit(1)
