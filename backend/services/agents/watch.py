"""The agents watch — a session of Edward's that finished, stopped or got
stuck wakes him.

``--bg`` sessions are invisible unless someone looks. Two eyes, one claim:

* **Hooks.** Every session he starts or resumes carries ``--settings``
  (``common.hook_settings``) whose Stop / StopFailure / Notification hooks
  POST to ``POST /api/agents/event`` (``routers/agents.py``, loopback only):
  :func:`on_hook`.
* **The poller.** The ``*/5`` ``proactive_sweep`` calls :func:`check` — no
  model, and no ``claude`` call at all unless the registry has a live
  session of his (``seen_state`` working, blocked or silent). It reads
  ``cli.collect()`` (which also stops a session of his past its budget) and
  classifies each: done, blocked, failed, over_budget, stopped (not by him),
  silent (working with no output for ``AGENTS_SILENT_MINUTES``), gone.

Each transition is **claimed** in the registry under its lock
(``seen_state``), so a hook and the sweep, or two sweeps, or a restart,
never wake him twice for one change. A finished session's news is what it
said last, whole (:data:`ANSWER_CHARS`): the Stop hook's ``last_assistant_message``,
or the last message in its transcript. What a claim yields:

* a commission (``agents evolve``) also puts a line on its wish, and
  the wake says which wish and the next step (``agents review`` / ``pr``);
* a study (``agents study``) has its answer kept in ``~/edward-home/studies``,
  and the sweep removes its worktree (``study.clean_up``);
* a session started for a pursuit (``agents start --loop``) gets a line on
  that pursuit's log and the pursuit is due now — the pursuit sweep (next in
  the ``*/5`` order) asks its wake;
* everything else becomes **one** ``mind_wake`` event (a DB row — it
  survives a restart and runs within 30 s) whose ``why`` is the facts: which
  session, for whom, where (repo, worktree, branch), cost against budget,
  what it is asking, and its answer (or, not finished, the end of its log).
  Asked in a ping, the event carries
  that chat's stamp, so the ``self`` wake follows through there; asked in
  the owner's chat, the facts name the thread and its link.

The owner's own sessions are never claimed, woken on or stopped; the facts list
the live ones beside his. One ``ledger_events`` row per transition, kind
``agent``. Never raises out of :func:`check`.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.agents import common
from services.owner import owner_name

WAKE_CLASSES = ("done", "blocked", "failed", "over_budget", "stopped", "silent", "gone")
# Watched by the poller; anything else is settled until a send or a hook moves it.
LIVE_SEEN = ("working", "blocked", "silent")
SAME_EPISODE = ({"failed", "blocked"},)
LOG_LINES = 12
LOG_CHARS = 1_400
# What a finished session said last goes to him whole up to here; one wake may carry several.
ANSWER_CHARS = 6_000
WHY_MAX_CHARS = 40_000

_last: Dict[str, Any] = {"at": None, "result": None}


def reset_state() -> None:
    """Forget what this process saw (tests: a restart). The claims live in the registry."""
    _last.update(at=None, result=None)


def last_check() -> Dict[str, Any]:
    return dict(_last)


def silent_after_s() -> float:
    try:
        return max(60.0, float(os.getenv("AGENTS_SILENT_MINUTES") or 30) * 60)
    except ValueError:
        return 1800.0


def _now() -> datetime:
    return common.utcnow()


# ----------------------------------------------------------- classifying --

def classify(session: Optional[Dict[str, Any]], row: Dict[str, Any], *, now: datetime,
             last_activity: Optional[datetime] = None, silent_s: Optional[float] = None) -> str:
    """What a session of his is now, in the watch's words. Pure."""
    if session is None:
        return "gone"
    state = str(session.get("state") or "").lower()
    if row.get("over_budget"):
        return "over_budget"
    if state in ("done", "idle", "exited"):
        return "done"
    if state == "failed":
        return "failed"
    if state == "stopped":
        return "stopped_by_edward" if row.get("stopped_at") else "stopped"
    if state == "blocked" or (session.get("waiting_for") and state != "working"):
        return "blocked"
    limit = silent_s if silent_s is not None else silent_after_s()
    if last_activity is not None and (now - last_activity).total_seconds() > limit:
        return "silent"
    return "working"


def _mark(answer: Optional[str]) -> Optional[str]:
    """A final message, told apart from another whatever its spacing."""
    return hashlib.sha1("".join(answer.split()).encode("utf-8")).hexdigest()[:12] if answer else None


def claim(ref: str, cls: str, *, via: str, now: Optional[datetime] = None,
          answer: Optional[str] = None, ended: bool = False) -> Tuple[bool, Dict[str, Any]]:
    """Record what the session is now; True when that is news to wake him
    with (a change into a wake class). Under the registry's lock, so only
    one caller ever wins one transition. A finished one that went on by
    itself (its background work ended) and finished again with other words
    is news again: the row keeps a mark of its last ``answer``. After a
    finish that ``ended`` it (its Stop listed nothing still to come) only a
    person makes it go on: the owner, at its terminal, who reads the answers
    there. Those are not news."""
    stamp = common.now_iso()
    said = _mark(answer)
    with common.registry() as reg:
        row = reg.get(ref)
        if row is None:
            return False, {}
        prev = row.get("seen_state") or "working"
        more = prev == cls == "done" and said and row.get("said") not in (None, said)
        if prev == cls and not more:
            return False, dict(row)
        row["seen_state"] = cls
        row["seen_at"] = stamp
        if said:
            row["said"] = said
        # One stop seen two ways is one piece of news: Claude Code 2.1.322
        # sends StopFailure (failed) while ``claude agents`` says blocked.
        news = cls in WAKE_CLASSES and {prev, cls} not in SAME_EPISODE
        reports = list(row.get("reports") or [])
        if more and reports and reports[-1].get("ended"):
            news = False
        if news:
            row["reports"] = (reports + [{"state": cls, "at": stamp, "via": via, "ended": ended}])[-10:]
        return news, dict(row)


# --------------------------------------------------------------- the facts --

def _local(dt: Optional[datetime]) -> str:
    if dt is None:
        return "?"
    try:
        from services.timezone_utils import utc_to_local

        d = utc_to_local(dt.astimezone(timezone.utc).replace(tzinfo=None))
    except Exception:  # noqa: BLE001
        d = dt
    return d.strftime("%-I:%M %p").lower()


def _parse(iso: Any) -> Optional[datetime]:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _ago(dt: Optional[datetime], now: datetime) -> str:
    if dt is None:
        return ""
    mins = int((now - dt).total_seconds() // 60)
    if mins < 1:
        return "just now"
    if mins < 90:
        return f"{mins} min ago"
    return f"{mins // 60} h {mins % 60:02d} min ago"


def _money(v: Any) -> str:
    return f"${float(v):.2f}" if isinstance(v, (int, float)) else "$?"


def _of_budget(v: Any) -> str:
    """"of $5.00" or "(no budget)" — a session may have none."""
    return f"of {_money(v)}" if isinstance(v, (int, float)) else "(no budget)"


def what_happened(item: Dict[str, Any], now: datetime) -> str:
    cls, row = item["cls"], item["row"]
    if cls == "done" and row.get("kind") == "study":
        return "answered what you asked it"
    if cls == "done":
        return "finished its turn (idle, waiting for its next instruction)"
    if cls == "blocked":
        ask = item.get("waiting_for") or "(it does not say; read its log)"
        return f"is blocked — it is asking: \u201c{ask}\u201d"
    if cls == "failed":
        err = item.get("error")
        return "failed" + (f": {err}" if err else "")
    if cls == "over_budget":
        return f"was stopped: {_money(item.get('cost_usd'))} is over its {_money(row.get('budget_usd'))} budget"
    if cls == "stopped":
        return f"was stopped, not by you ({owner_name()}, or the machine)"
    if cls == "silent":
        last = item.get("last_activity")
        mins = int((now - last).total_seconds() // 60) if last else None
        return f"is still marked working but has had no output for {mins} min" if mins else \
            "is still marked working but shows no output"
    if cls == "gone":
        return "is no longer listed by Claude Code (its daemon ended, or it was removed)"
    return cls


def who_asked(item: Dict[str, Any]) -> str:
    row = item["row"]
    ping = row.get("ping") if isinstance(row.get("ping"), dict) else None
    conv = item.get("conversation") or {}
    parts: List[str] = []
    if row.get("loop"):
        parts.append(f"your pursuit [{row['loop']}]" + (f" ({item['loop_status']})" if item.get("loop_status") else ""))
    if ping:
        from services.scheduled_events_service import asked_where

        who = f"someone who is not {owner_name()}" if ping.get("third_party") else f"{owner_name()}"
        parts.append(f"{who}, {asked_where(ping)}")
    elif conv.get("source") == "user":
        cid = conv["id"]
        parts.append(f"{owner_name()}, in the chat \u00ab{conv.get('title') or cid}\u00bb (/chat?c={cid}) — "
                     f"`tell_owner` with link \"/chat?c={cid}\" also leaves it in that chat")
    elif row.get("conversation_id"):
        parts.append(f"you, on your own (thread {row['conversation_id']})")
    if row.get("asked_by"):
        parts.append(f"noted at start: {row['asked_by']}")
    return "; ".join(parts) or "not recorded"


def item_lines(item: Dict[str, Any], now: datetime) -> List[str]:
    row = item["row"]
    name = row.get("name") or item.get("name") or "?"
    lines = [f"- {item['ref']} \u201c{name}\u201d {what_happened(item, now)}."]
    lines.append(f"  For: {who_asked(item)}.")
    where = row.get("cwd") or "?"
    if row.get("kind") == "study":
        where = f"your own code at {str(row.get('commit'))[:10]}, the commit you ran when you asked"
    elif row.get("repo"):
        where = f"{row['repo']} \u2192 worktree {row.get('worktree') or row.get('cwd')} on branch {row.get('branch')}"
    started = _parse(row.get("started_at"))
    lines.append(f"  Where: {where} ({row.get('backend') or 'claude'} on {row.get('host') or 'mac'}). "
                 f"Started {_local(started)} ({_ago(started, now)}); cost {_money(item.get('cost_usd'))} "
                 + (f"of its {_money(row.get('budget_usd'))} budget."
                    if isinstance(row.get('budget_usd'), (int, float)) else "(no budget).")
                 + (f" That is {owner_name()}'s Claude plan, not your credit." if row.get("kind") == "evolve" else ""))
    if row.get("kind") == "study":
        lines.append(f"  You asked: {' '.join(str(row.get('question')).split())[:600]}")
        if item.get("saved"):
            lines.append(f"  Its answer is kept in {item['saved']}.")
    elif row.get("prompt"):
        lines.append(f"  Its task: {' '.join(str(row['prompt']).split())[:240]}")
    if row.get("kind") == "evolve":
        ref = item["ref"]
        lines.append(f"  It works on your wish [{row.get('wish_id')}] \u201c{row.get('wish_title') or '?'}\u201d "
                     f"(a commission; its report: {row.get('report') or 'none asked'}). Read the report, then "
                     f"`agents review {ref}`; when you are satisfied, `agents review {ref} --pass \"\u2026\"` "
                     "tests it and puts it live.")
    answer = item.get("answer")
    if answer:
        lines.append("  Its answer:")
        lines.extend(f"    | {ln}".rstrip() for ln in _whole(item).splitlines())
    elif item.get("log_tail"):
        lines.append("  Its log ends:")
        lines.extend(f"    | {ln}" for ln in item["log_tail"].splitlines())
    return lines


def _whole(item: Dict[str, Any]) -> str:
    """A session's final message as he gets it: all of it, or its first
    ``ANSWER_CHARS`` and where the rest is."""
    answer = item["answer"]
    if len(answer) <= ANSWER_CHARS:
        return answer
    return (f"{answer[:ANSWER_CHARS].rstrip()}\n(the first {ANSWER_CHARS:,} of {len(answer):,} characters; "
            f"{item.get('saved') or '`agents status ' + item['ref'] + '`'} has all of it)")


def render(items: Sequence[Dict[str, Any]], owners: Sequence[Dict[str, Any]], now: datetime) -> str:
    """The wake's facts. Pure."""
    head = (f"Coding sessions you started have news ({_local(now)}):" if len(items) != 1 else
            f"A coding session you started has news ({_local(now)}):")
    lines = [head]
    for it in items:
        lines.extend(item_lines(it, now))
    # A study that answered is over: there is nothing to steer.
    refs = " ".join(it["ref"] for it in items if it["cls"] != "done" or it["row"].get("kind") != "study")
    if refs:
        lines.append(f"`agents status|logs <ref>` reads more ({refs}); `agents send <ref> \"…\"` answers or steers "
                     "it; `agents stop <ref>` ends it.")
    if owners:
        shown = []
        for s in list(owners)[:8]:
            w = f", waiting: {s['waiting_for']}" if s.get("waiting_for") else ""
            shown.append(f"\u201c{s.get('name') or '?'}\u201d {s['ref']} {s.get('state')}{w}")
        lines.append(f"{owner_name()}'s own sessions (read them, never stop them): " + "; ".join(shown) + ".")
    text = "\n".join(lines)
    return text if len(text) <= WHY_MAX_CHARS else text[:WHY_MAX_CHARS] + "\n…(cut; `agents status` has the rest)"


async def note_wishes(items: Sequence[Dict[str, Any]], now: datetime) -> None:
    """A commissioned session's news goes on its wish too: a dated
    line, no bump, no status change — he decides what the wish becomes."""
    for it in items:
        row = it["row"]
        if not row.get("wish_id"):
            continue
        line = (f"Session {it['ref']} \u201c{row.get('name')}\u201d {what_happened(it, now)}; cost "
                f"{_money(it.get('cost_usd'))} {_of_budget(row.get('budget_usd'))}; branch {row.get('branch')}.")
        try:
            from services import wishlist_service

            await wishlist_service.note_wish(row["wish_id"], line)
        except Exception as exc:  # noqa: BLE001 — the wake still carries the news
            print(f"[agents] could not note wish {row.get('wish_id')}: {exc}")


def pursuit_line(item: Dict[str, Any], now: datetime) -> str:
    row = item["row"]
    line = (f"(agents) {item['ref']} \u201c{row.get('name')}\u201d {what_happened(item, now)}; cost "
            f"{_money(item.get('cost_usd'))} {_of_budget(row.get('budget_usd'))}"
            + (f"; branch {row.get('branch')}" if row.get("branch") else "")
            + (f"; you asked: {row.get('question')}" if row.get("kind") == "study" else "")
            + (f"; kept in {item['saved']}" if item.get("saved") else ""))
    if item.get("answer"):
        return f"{line}. Its answer: {_whole(item)}"
    tail = " | ".join((item.get("log_tail") or "").splitlines()[-4:])
    return line + (f"; log ends: {tail}" if tail else "") + f". `agents status {item['ref']}` for more."


# ------------------------------------------------------------- gathering --

def _tail(text: str) -> str:
    lines = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]
    out = "\n".join(lines[-LOG_LINES:])
    return out[-LOG_CHARS:]


def _backend(row: Dict[str, Any]) -> Any:
    from services.agents import cli

    try:
        return cli.backend_for_host(row.get("host") or cli.DEFAULT_HOST())
    except common.AgentError:
        return None


def _last_activity(backend: Any, session_id: str, session: Optional[Dict[str, Any]] = None) -> Optional[datetime]:
    files = getattr(backend, "transcript_files", None)
    if not session_id or files is None:
        return None
    try:
        paths = list(files(session_id))
    except Exception:  # noqa: BLE001
        return None
    stamps = [p.stat().st_mtime for p in paths if Path(p).exists()]
    return datetime.fromtimestamp(max(stamps), timezone.utc) if stamps else None


def _final_message(row: Dict[str, Any]) -> Optional[str]:
    """What it said last, from its transcript (blocking: run in a thread);
    None where the backend keeps none."""
    read = getattr(_backend(row), "last_message", None)
    if read is None or not row.get("session_id"):
        return None
    try:
        return read(row["session_id"])
    except Exception:  # noqa: BLE001 — then the end of its log
        return None


def _enrich(item: Dict[str, Any]) -> Dict[str, Any]:
    """Its cost and, with no answer to show, the end of its log; a study's
    answer is kept (blocking: run in a thread)."""
    row, backend = item["row"], _backend(item["row"])
    session = item.get("session") or dict(row, ref=item["ref"])
    if backend is not None and not item.get("answer") and item.get("log_tail") is None:
        try:
            item["log_tail"] = _tail(backend.logs(session)[0])
        except Exception as exc:  # noqa: BLE001
            item["log_tail"] = f"(its log could not be read: {exc})"[:300]
    if item.get("cost_usd") is None and backend is not None and row.get("session_id"):
        try:
            item["cost_usd"] = backend.transcript_cost(row["session_id"])
        except Exception:  # noqa: BLE001
            pass
    if row.get("kind") == "study" and item["cls"] == "done" and item.get("answer"):
        from services.agents import study

        try:
            item["saved"] = study.keep(item["ref"], row, item["answer"], item.get("cost_usd"))
        except OSError as exc:  # the wake still carries it
            print(f"[agents] could not keep {item['ref']}'s answer: {exc}")
    return item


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


# --------------------------------------------------------------- reporting --

async def _ledger(item: Dict[str, Any], via: str) -> None:
    from services import event_ledger

    row = item["row"]
    await event_ledger.record_event_now(
        kind="agent", source=via, outcome=item["cls"], ref_id=item["ref"],
        reason=f"{row.get('name')}: {what_happened(item, _now())}"[:300],
        detail={"name": row.get("name"), "cost_usd": item.get("cost_usd"), "budget_usd": row.get("budget_usd"),
                "waiting_for": item.get("waiting_for"), "loop": row.get("loop"),
                "conversation_id": row.get("conversation_id"), "branch": row.get("branch")})


async def report(items: List[Dict[str, Any]], owners: Sequence[Dict[str, Any]], *, via: str,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    """Tell him: pursuits' sessions on their log, the rest in one wake."""
    now = now or _now()
    out: Dict[str, Any] = {"woke": 0, "pursuits": 0, "wake_event": None}
    if not items:
        return out
    items = list(await asyncio.gather(*(asyncio.to_thread(_enrich, it) for it in items)))
    for it in items:
        it["conversation"] = await _conversation(it["row"].get("conversation_id"))
        await _ledger(it, via)
    await note_wishes(items, now)
    rest: List[Dict[str, Any]] = []
    for it in items:
        loop = it["row"].get("loop")
        if not loop:
            rest.append(it)
            continue
        try:
            from services import pursuit_service

            p = await pursuit_service.append_line(loop, pursuit_line(it, now), look_now=True, now=now,
                                                  max_chars=ANSWER_CHARS + 1_000)
        except Exception as exc:  # noqa: BLE001 — no such pursuit: he hears it the plain way
            it["loop_status"] = f"could not log to it: {exc}"[:160]
            rest.append(it)
            continue
        if p.status == "active":
            out["pursuits"] += 1
        else:
            it["loop_status"] = f"it is {p.status}"
            rest.append(it)
    if not rest:
        return out
    why = render(rest, owners, now)
    meta: Dict[str, Any] = {"type": "mind_wake", "kind": "wake", "why": why, "from": "agents",
                            "agents": [it["ref"] for it in rest], "states": {it["ref"]: it["cls"] for it in rest},
                            # since when a report is owed where it was asked (loop_close)
                            "since": (now if now.tzinfo else now.replace(tzinfo=timezone.utc)).isoformat(),
                            **asked_in(rest)}
    from services import scheduled_events_service as ses

    names = ", ".join(str(it["row"].get("name")) for it in rest)[:120]
    event = await ses.create_event(description=f"[mind wake] agents: {names}",
                                   scheduled_at=now + timedelta(seconds=5), conversation_id="edward-mind",
                                   delivery_channel="chat", created_by="edward", event_metadata=meta)
    out.update(woke=1, wake_event=getattr(event, "id", None))
    print(f"[agents] wake {out['wake_event']} for {meta['states']} ({via})")
    return out


def asked_in(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """For the wake's metadata: the chat these were asked for in, when it is
    one, so the wake can answer there. Pure."""
    pings = {json_key(it["row"].get("ping")) for it in items}
    if len(pings) == 1 and None not in pings:
        ping = items[0]["row"]["ping"]
        return {"ping": ping, "requested_by_owner": not ping.get("third_party")}
    threads = {it["conversation"]["id"] for it in items if (it.get("conversation") or {}).get("source") == "user"}
    if not threads:
        return {}
    return {"requested_by_owner": True, **({"thread": threads.pop()} if len(threads) == 1 else {})}


def json_key(v: Any) -> Optional[str]:
    if not isinstance(v, dict) or not v.get("chat_identifier"):
        return None
    return str(v.get("chat_identifier"))


# ------------------------------------------------------------------ check --

def _collect() -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, str]]]:
    from services.agents import cli

    return cli.collect()


async def check(now: Optional[datetime] = None) -> Dict[str, Any]:
    """The ``*/5`` look at his sessions. Code only. Never raises."""
    now = now or _now()
    try:
        res = await _check(now)
    except Exception as exc:  # noqa: BLE001
        res = {"error": repr(exc)[:200]}
        print(f"[agents] watch failed: {exc}")
    try:
        from services.agents import study

        await asyncio.to_thread(study.clean_up, now)
    except Exception as exc:  # noqa: BLE001
        print(f"[agents] a study could not be cleaned up: {exc}")
    _last.update(at=now.isoformat(), result=res)
    return res


async def _check(now: datetime) -> Dict[str, Any]:
    reg = await asyncio.to_thread(common.read_registry)
    live = [ref for ref, row in reg.items() if (row.get("seen_state") or "working") in LIVE_SEEN]
    if not live:
        return {"live": 0, "woke": 0, "pursuits": 0}
    sessions, notes, errors = await asyncio.to_thread(_collect)
    # A host that did not answer: its cached listing is old news, never a change.
    sessions = [s for s in sessions if not s.get("stale")]
    reg = await asyncio.to_thread(common.read_registry)  # collect may have stopped one over budget
    blind = {e.get("host") for e in errors}
    by_ref = {s["ref"]: s for s in sessions}
    by_sid = {s.get("session_id"): s for s in sessions if s.get("session_id")}
    items: List[Dict[str, Any]] = []
    for ref in live:
        row = reg.get(ref)
        if row is None:
            continue
        s = by_ref.get(ref) or by_sid.get(row.get("session_id"))
        if s is None and (row.get("host") or "mac") in blind:
            continue  # its host did not answer: unknown, not gone
        backend = _backend(row)
        last = await asyncio.to_thread(_last_activity, backend, row.get("session_id") or "", s) if s else None
        cls = classify(s, row, now=now, last_activity=last)
        answer = await asyncio.to_thread(_final_message, row) if cls == "done" else None
        if answer and row.get("said") == _mark(answer):
            continue  # it has not begun on his message yet: this is the end he was told of
        if answer and row.get("paused") == _mark(answer) and last and (now - last).total_seconds() < silent_after_s():
            continue  # it waits for a command of its own (``on_hook``); its list says done all the same
        news, row = claim(ref, cls, via="poll", now=now, answer=answer)
        if news:
            items.append({"ref": ref, "cls": cls, "row": row, "session": s, "last_activity": last, "answer": answer,
                          "waiting_for": (s or {}).get("waiting_for"), "cost_usd": (s or {}).get("cost_usd")})
    owners = [s for s in sessions if not s.get("mine") and s.get("state") not in common.TERMINAL_STATES]
    out = await report(items, owners, via="poll", now=now) if items else {"woke": 0, "pursuits": 0}
    out.update(live=len(live), seen=len(sessions))
    if errors:
        out["errors"] = [e.get("error") for e in errors][:3]
    if notes:
        out["notes"] = notes[:5]
    return out


# ------------------------------------------------------------------- hooks --

BLOCKED_NOTIFICATIONS = ("permission_prompt", "agent_needs_input", "elicitation_dialog", "elicitation_url_dialog")
# ``idle_prompt`` ("Claude is waiting for your input") is only a reminder a
# minute after Stop or StopFailure already said what happened: ignored.
DONE_NOTIFICATIONS = ("agent_completed",)


def hook_state(body: Dict[str, Any]) -> Optional[str]:
    """The watch's class for one hook's JSON, or None to ignore it. Pure.
    Stop comes at the end of every turn, one that only waits for the
    session's own subagents or commands too: Claude Code lists those in
    ``background_tasks`` / ``session_crons``, and it goes on by itself."""
    event = str(body.get("hook_event_name") or "")
    if event == "Stop":
        return None if body.get("background_tasks") or body.get("session_crons") else "done"
    if event == "StopFailure":
        return "failed"
    if event == "Notification":
        kind = str(body.get("notification_type") or "")
        if kind in BLOCKED_NOTIFICATIONS:
            return "blocked"
        if kind in DONE_NOTIFICATIONS:
            return "done"
    return None


def _find_ref(reg: Dict[str, Any], session_id: str) -> Optional[str]:
    if not session_id:
        return None
    for ref, row in reg.items():
        if row.get("session_id") == session_id:
            return ref
    return None


def _note_pause(ref: str, said: str) -> None:
    with common.registry() as reg:
        if ref in reg:
            reg[ref]["paused"] = _mark(said)


async def on_hook(body: Dict[str, Any]) -> Dict[str, Any]:
    """One hook from a session of his (``POST /api/agents/event``)."""
    cls = hook_state(body)
    sid = str(body.get("session_id") or "")
    reg = await asyncio.to_thread(common.read_registry)
    ref = _find_ref(reg, sid)
    if ref is None:
        return {"ok": True, "woke": False, "state": cls, "note": "not a session Edward started"}
    if cls is None:
        if body.get("hook_event_name") == "Stop":  # a pause: the sweep must know these are not its last words
            await asyncio.to_thread(_note_pause, ref, str(body.get("last_assistant_message") or ""))
        return {"ok": True, "woke": False, "ref": ref, "state": None, "note": "nothing to tell"}
    row = reg[ref]
    if cls == "done" and row.get("stopped_at"):
        cls = "stopped_by_edward"
    answer = None
    if cls == "done":
        answer = str(body.get("last_assistant_message") or "").strip() or await asyncio.to_thread(_final_message, row)
    ended = cls == "done" and "background_tasks" in body and "session_crons" in body  # listed, so empty
    news, row = claim(ref, cls, via="hook", answer=answer, ended=ended)
    if not news:
        return {"ok": True, "woke": False, "ref": ref, "state": cls}
    item = {"ref": ref, "cls": cls, "row": row, "session": None, "answer": answer,
            "waiting_for": " ".join(str(body.get("message") or "").split())[:400] or None,
            "error": " ".join(": ".join(str(x) for x in (body.get("error"), body.get("last_assistant_message"))
                                        if x).split())[:400] or None}
    out = await report([item], [], via="hook")
    return {"ok": True, "woke": bool(out.get("woke") or out.get("pursuits")), "ref": ref, "state": cls,
            "wake_event": out.get("wake_event")}


__all__ = ["check", "on_hook", "classify", "claim", "render", "hook_state", "reset_state", "last_check",
           "WAKE_CLASSES"]
