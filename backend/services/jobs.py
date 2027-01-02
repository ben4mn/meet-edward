"""``~/bin/jobs``: long work on this Mac that goes on without the shell it was
typed in, and he hears once how it ended.

    ~/bin/jobs run [--for PURSUIT_ID] [--name N] [--in DIR] -- COMMAND
    ~/bin/jobs list | log NAME [LINES] | stop NAME

A ``nohup`` job stays in his shell's process group, which is killed on a
timeout, when another thread needs a shell and at every restart, and nothing
tells him when it ended.

``job_runner`` is the part that runs the job, and what a job's folder holds.
Here is his list of them (``.state/jobs.json``; a name is never used twice),
the command, and ``check``, which the ``*/5`` sweep calls. No cap on time or
money and no refusal because the Mac is busy: how busy it is, is in the answer.

Called with its path: a plain ``jobs`` is bash's own.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shlex
import signal
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from services import job_runner
from services.agents import common
from services.agents.common import AgentError, now_iso

# The end of a job's output, as he is told it. On a pursuit's log less of it:
# the log holds 20,000 characters, and his own lines are the oldest there.
LINES, CHARS = 40, 3_000
LOG_CHARS = 800
LISTED = 20
# A sweep that was cut off while it told him: another one takes over. And a
# job whose ``run`` was cut off before it started: it never began.
CLAIM_STANDS = timedelta(minutes=10)
NEVER_BEGAN = timedelta(minutes=20)


# ------------------------------------------------------------- the machine --

class Here:
    """This Mac, asked through ``job_runner``."""

    host, label = "mac", "this Mac"

    @property
    def root(self) -> str:
        return str(common.edward_home() / "jobs")

    def ask(self, what: str, **request: Any) -> Dict[str, Any]:
        return _answer(self, job_runner.answer({"do": what, **request}))


def _runner() -> str:
    return Path(job_runner.__file__).read_text(encoding="utf-8")


def _answer(host: Any, said: Dict[str, Any]) -> Dict[str, Any]:
    if "error" in said:
        raise AgentError(f"{host.label}: {said['error']}")
    return said


# ---------------------------------------------------------------- his list --
# One row a job: where it is, the command, who asked, how it stood when last
# seen. ``told_at``: he knows how it ended; a row without it is open.

def _list() -> Path:
    return common.edward_home() / ".state" / "jobs.json"


def _rows() -> List[Dict[str, Any]]:
    return sorted(common.read_registry(_list()).values(), key=lambda r: r["asked_at"])


def _open(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in rows if not r.get("told_at")]


def _row(name: str) -> Dict[str, Any]:
    row = common.read_registry(_list()).get(name)
    if row is None:
        raise AgentError(f"no job {name!r}; `~/bin/jobs list` shows them")
    return row


def _placed(name: str) -> Dict[str, Any]:
    row = _row(name)
    if not row.get("dir"):
        raise AgentError(f"{name} never began: there is nothing of it")
    return row


def _note(name: str, **changes: Any) -> None:
    with common.registry(_list()) as reg:
        reg[name].update(changes)


def _reserve(wanted: str, row: Dict[str, Any]) -> str:
    """A name none of his jobs had, and no folder in ``~/jobs`` (which is
    older than this command): build, build-2, build-3 …"""
    with common.registry(_list()) as reg:
        base = name = common.slug(wanted)
        n = 1
        while name in reg or (Path(Here().root) / name).exists():
            n += 1
            name = f"{base}-{n}"
        reg[name] = {**row, "name": name, "state": "starting", "asked_at": now_iso()}
    return name


def _look(rows: Sequence[Dict[str, Any]], *, lines: int = 0) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """How each job among ``rows`` stands, and the Mac's own facts."""
    here = Here()
    seen: Dict[str, Dict[str, Any]] = {r["name"]: {"state": "new"} for r in rows if not r.get("dir")}
    placed = [r for r in rows if r.get("dir")]
    said = here.ask("look", folders={r["name"]: r["dir"] for r in placed}, root=here.root, lines=lines, chars=CHARS,
                    stopping=[r["name"] for r in placed if r.get("stop_at")])
    seen.update(said["jobs"])
    with common.registry(_list()) as reg:
        for name, s in seen.items():
            if name in reg and not reg[name].get("told_at"):  # a ``run`` that failed took its row back
                _saw(reg[name], s)
    return seen, said["machine"]


def _saw(row: Dict[str, Any], s: Dict[str, Any]) -> None:
    if s["state"] == "new" and row["state"] == "running":
        s["state"] = "vanished"  # its folder went with it
    if s.get("stopped"):
        s["state"] = "stopped"
    if s.get("left"):  # not over: the next look tries again
        s.update(state="running", ended_at=None, exit_code=None)
    if s["state"] != "new":
        row["state"] = s["state"]
    if s["state"] == "running":
        row["seen_at"] = now_iso()
    row.update({k: s[k] for k in ("started_at", "ended_at", "exit_code") if s.get(k) is not None})


def _age(iso: Optional[str]) -> str:
    if not iso:
        return "at an unknown time"
    secs = max(0, int((common.utcnow() - _when(iso)).total_seconds()))
    if secs < 90:
        return f"{secs} s ago"
    return f"{secs // 60} min ago" if secs < 5400 else f"{secs / 3600:.1f} h ago"


def _iso(epoch: Optional[float]) -> Optional[str]:
    return common.ms_to_iso(epoch * 1000) if epoch else None


def took(row: Dict[str, Any]) -> Optional[str]:
    if not row.get("ended_at") or not row.get("started_at"):
        return None
    secs = max(0, int(row["ended_at"] - row["started_at"]))
    if secs < 120:
        return f"{secs} s"
    return f"{secs // 60} min" if secs < 5400 else f"{secs // 3600} h {secs % 3600 // 60:02d} min"


def _shown(row: Dict[str, Any]) -> Dict[str, Any]:
    out = {"name": row["name"], "state": row["state"], "command": row["command"],
           "since": _iso(row.get("started_at")) or row["asked_at"], "for": row.get("loop") or row.get("errand"),
           "conversation_id": row.get("conversation_id"), "log": row.get("dir") and f"{row['dir']}/log"}
    if "exit_code" in row:
        out.update(exit_code=row["exit_code"], ended_at=_iso(row["ended_at"]), took=took(row))
    return out


# --------------------------------------------------------------- the verbs --

def run(command: str, *, loop: Optional[str] = None, name: Optional[str] = None,
        folder: Optional[str] = None) -> Dict[str, Any]:
    here = Here()
    at = common.user_path(folder) if folder else Path.cwd()
    if not at.is_dir():
        raise AgentError(f"no such folder: {at}")
    name = _reserve(name or command, {"command": command, "cwd": str(at), "loop": loop, **common.asking_thread()})
    try:
        made = here.ask("make", root=here.root, name=name, source=_runner())
    except AgentError:
        with common.registry(_list()) as reg:  # nothing is there
            del reg[name]
        raise
    _note(name, dir=made["dir"])
    try:
        began = here.ask("start", folder=made["dir"], command=command, cwd=str(at))
    except AgentError:
        _note(name, state="failed", told_at=now_iso())
        raise
    missing = "text" in began
    with common.registry(_list()) as reg:
        if not reg[name].get("told_at"):  # a sweep can be quicker than this
            _saw(reg[name], began)
            if missing:
                reg[name]["told_at"] = now_iso()
    if missing:
        raise AgentError(f"it did not start, exit code {began['exit_code']}: {began['text']}")
    return {"ok": True, "name": name, "log": f"{made['dir']}/log", "machine": made["machine"]}


def listing() -> Dict[str, Any]:
    """What is open and the last that ended, with how the Mac does now."""
    _, machine = _look(_open(_rows()))
    rows = _rows()
    ended = [r for r in rows if r.get("told_at")][-LISTED:]
    return {"ok": True, "jobs": [_shown(r) for r in _open(rows)[::-1]] + [_shown(r) for r in ended[::-1]],
            "machine": machine}


def log(name: str, lines: int = LINES) -> Dict[str, Any]:
    row = _placed(name)
    return {"row": row, **Here().ask("log", folder=row["dir"], lines=lines, chars=job_runner.TAIL_BYTES)}


def stop(name: str) -> Dict[str, Any]:
    """End a job, all of it (blocking, some seconds), or what one that is over
    left behind. He is not told of the end: this is how he knows. If part of it
    is still there, the next look does it. Raises ``AgentError`` then, and for
    a name that is no job's."""
    row = _row(name)
    over = row.get("told_at")
    if not over:
        _note(name, stop_at=now_iso())
    seen = Here().ask("stop", folder=row["dir"]) if row.get("dir") else {"state": "new"}
    if not over:
        with common.registry(_list()) as reg:
            _saw(reg[name], seen)
            if seen["state"] not in ("new", "running"):
                reg[name]["told_at"] = now_iso()
            row = dict(reg[name])
    if seen.get("left"):
        raise AgentError(f"part of {name} is still there after KILL: it holds {row['dir']}/lock"
                         + ("" if over else ". The next sweep tries again"))
    return {"ok": True, **_shown(row)}


def errands() -> Dict[str, str]:
    """What each job is for, by name: the pursuit he gave with ``--for``, else
    the errand of the turn that started it (``services/errands.py``)."""
    return {r["name"]: on for r in _rows() if (on := r.get("loop") or r.get("errand"))}


def unlinked(conversation_id: Optional[str], since: str) -> List[Dict[str, Any]]:
    """The jobs this conversation started since then that are for nothing yet."""
    return [r for r in _open(_rows()) if r.get("conversation_id") == conversation_id and r["asked_at"] >= since
            and not r.get("loop") and not r.get("errand")]


def belongs(name: str, errand: str) -> None:
    _note(name, errand=errand)


def running() -> List[Dict[str, Any]]:
    """What he has going, cheap enough for every turn: his list and the locks."""
    out = []
    for row in _open(_rows()):
        begun = row["state"] == "running"
        if begun and job_runner.state(row["dir"])["state"] != "running":
            continue  # over: the next sweep says so
        if begun or (row["state"] == "starting" and not row.get("stop_at")):
            out.append(_shown(row))
    return out


# ------------------------------------------------------ how he hears of it --

async def check(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Tell him of every job that is over, once: a line on its pursuit's log
    and that pursuit due, or one wake for the rest. The ``*/5`` sweep calls
    this; with no job open it asks nobody anything."""
    rows = _open(_rows())
    if not rows:
        return {}
    now = now or common.utcnow()
    seen, _ = await asyncio.to_thread(_look, rows, lines=LINES)
    out: Dict[str, Any] = {"open": len(rows), "told": 0}
    news = _claim(seen, now)
    if news:
        try:
            await _tell(news, seen, now)
        except Exception:  # the database, most likely: the next sweep tells it
            for row in _open(_row(r["name"]) for r in news):
                _note(row["name"], claimed_at=None)
            raise
        out["told"] = len(news)
    return out


def _claim(seen: Dict[str, Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """The jobs that are news and nobody else is telling, now this sweep's to
    tell. What he stopped himself is no news."""
    mine = []
    with common.registry(_list()) as reg:
        for name, s in seen.items():
            row = reg.get(name)
            if row is None or row.get("told_at") or s["state"] == "running":
                continue
            if s["state"] == "new" and now - _when(row["asked_at"]) < NEVER_BEGAN:
                continue
            if row.get("stop_at"):
                row["told_at"] = now_iso()
            elif not row.get("claimed_at") or now - _when(row["claimed_at"]) > CLAIM_STANDS:
                row["claimed_at"] = now.isoformat()
                mine.append(dict(row))
    return mine


def _when(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _tell(news: Sequence[Dict[str, Any]], seen: Dict[str, Dict[str, Any]], now: datetime) -> None:
    from services import pursuit_service, scheduled_events_service, secret_scan
    from services.agents import watch

    known = secret_scan.known_secrets()
    rest = []
    for row in news:
        if await _already_told(row):
            _note(row["name"], told_at=now_iso())
            continue
        item = {"row": row, "text": seen[row["name"]].get("text") or "",
                "conversation": await watch._conversation(row.get("conversation_id"))}
        if row.get("loop"):
            try:
                line, _ = secret_scan.redact_secrets(_line(item), known)
                p = await pursuit_service.append_line(row["loop"], line, look_now=True, now=now)
                if p.status == "active":
                    _note(row["name"], told_at=now_iso())
                    continue
                item["loop_status"] = f"it is {p.status}"
            except Exception as exc:  # noqa: BLE001 — no such pursuit: he hears it the plain way
                item["loop_status"] = f"could not log to it: {exc}"[:160]
        rest.append(item)
    if not rest:
        return
    names = [item["row"]["name"] for item in rest]
    why, _ = secret_scan.redact_secrets(_why(rest), known)
    await scheduled_events_service.create_event(
        description=f"[mind wake] jobs: {', '.join(names)[:120]}", scheduled_at=now + timedelta(seconds=5),
        conversation_id="edward-mind", delivery_channel="chat", created_by="edward",
        event_metadata={"type": "mind_wake", "kind": "wake", "why": why, "from": "jobs", "jobs": names,
                        "since": now.isoformat(), **watch.asked_in(rest)})
    for name in names:
        _note(name, told_at=now_iso())


async def _already_told(row: Dict[str, Any]) -> bool:
    """A sweep that told him and went down before it could write that here."""
    from sqlalchemy import select

    from services import pursuit_service
    from services.database import ScheduledEventModel, async_session

    asked = _when(row["asked_at"]).astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        metas = (await s.execute(select(ScheduledEventModel.event_metadata).where(
            ScheduledEventModel.scheduled_at >= asked,
            ScheduledEventModel.event_metadata.contains('"from": "jobs"')))).scalars().all()
    if any(row["name"] in json.loads(m).get("jobs", ()) for m in metas):
        return True
    p = await pursuit_service.get(row["loop"]) if row.get("loop") else None
    return p is not None and p.status == "active" and any(_mark(row) in n for n in p.notes)


def _mark(row: Dict[str, Any]) -> str:
    return f"(jobs) \u201c{row['name']}\u201d "


def _how(row: Dict[str, Any]) -> str:
    if row["state"] == "ended":
        code = row["exit_code"]
        try:
            sig = f" ({signal.Signals(code - 128).name})" if code > 128 else ""
        except ValueError:
            sig = ""
        return f"is over: exit code {code}{sig} after {took(row)}"
    if row["state"] == "vanished":
        return (f"is gone without an exit code: it was killed, its disk was full, or the Mac went down "
                f"(last seen running {_age(row.get('seen_at'))})")
    return "never began: the `jobs run` that was to start it was cut off"


def _line(item: Dict[str, Any]) -> str:
    row = item["row"]
    said = " | ".join(line for line in job_runner.end_of(item["text"], LOG_CHARS).splitlines() if line.strip())
    return (f"{_mark(row)}{_how(row)}; command: {_cut(row['command'])}; its log ends: {said or '(nothing)'} "
            f"(`~/bin/jobs log {row['name']}` has more)")


def _why(items: Sequence[Dict[str, Any]]) -> str:
    """The wake's facts, for one job or several."""
    from services.agents import watch

    room = max(600, 3 * CHARS // max(3, len(items)))
    parts = []
    for item in items:
        row = item["row"]
        part = (f"Your job \u201c{row['name']}\u201d {_how(row)}.\n"
                f"For: {watch.who_asked(item)}.\nCommand: {_cut(row['command'])}")
        if row["state"] != "starting":
            part += (f"\nThe end of its log:\n{job_runner.end_of(item['text'], room) or '(nothing)'}\n"
                     f"All of it: {row['dir']}/log, `~/bin/jobs log {row['name']} 500`.")
        parts.append(part)
    return "\n\n".join(parts)


def _cut(command: str) -> str:
    return command if len(command) <= 600 else command[:600] + " \u2026"


# -------------------------------------------------------------- the command --

def _cmd_run(a: argparse.Namespace) -> Dict[str, Any]:
    words = a.command[1:] if a.command[:1] == ["--"] else a.command
    command = words[0] if len(words) == 1 else shlex.join(words)
    if not command.strip():
        raise AgentError("run what? ~/bin/jobs run [--name N] -- COMMAND")
    return run(command, loop=a.loop, name=a.name, folder=a.folder)


def _cmd_log(a: argparse.Namespace) -> None:
    said = log(a.name, a.lines)
    row = {**said["row"], **{k: said[k] for k in ("started_at", "ended_at", "exit_code") if k in said}}
    print(said["text"])
    how = f"exit code {row['exit_code']} after {took(row)}" if "exit_code" in row else said["state"]
    print(f"[{a.name} {how}; the whole log, {said['bytes']:,} bytes: {row['dir']}/log]", file=sys.stderr)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="~/bin/jobs", usage="~/bin/jobs run [--for PURSUIT_ID] [--name N] [--in DIR] -- COMMAND\n"
                                 "       ~/bin/jobs list | log NAME [LINES] | stop NAME",
        description="Long work that goes on without your shell. You are woken once when it ends.",
        epilog="Call it with its path: a plain `jobs` is bash's own.")
    sub = p.add_subparsers(dest="verb", required=True, metavar="VERB", prog="~/bin/jobs")
    s = sub.add_parser("run", help="start COMMAND (words, or one quoted shell line)")
    s.add_argument("--for", dest="loop", metavar="PURSUIT_ID", help="its end goes on that pursuit's log and wakes it")
    s.add_argument("--name", help="what you call it; the command's first words if not given")
    s.add_argument("--in", dest="folder", metavar="DIR",
                   help="where it runs")
    s.add_argument("command", nargs=argparse.REMAINDER, metavar="-- COMMAND")
    s.set_defaults(fn=_cmd_run)
    s = sub.add_parser("list", help="yours, open and lately ended, and how busy the Mac is")
    s.set_defaults(fn=lambda a: listing())
    s = sub.add_parser("log", help="the end of what it printed")
    s.add_argument("name")
    s.add_argument("lines", nargs="?", type=int, default=LINES)
    s.set_defaults(fn=_cmd_log)
    s = sub.add_parser("stop", help="end it, all of it")
    s.add_argument("name")
    s.set_defaults(fn=lambda a: stop(a.name))
    return p


def main(argv: Optional[List[str]] = None) -> int:
    a = parser().parse_args(argv)
    try:
        out, code = a.fn(a), 0
    except AgentError as exc:
        out, code = {"ok": False, "error": str(exc)}, 1
    if out is not None:
        print(json.dumps(out, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
