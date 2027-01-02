"""The part of ``~/bin/jobs`` that runs where a job runs .

``services/jobs.py`` calls these functions. ``make`` leaves a copy in the job's
folder, and that copy, run by itself, is the wrapper around the command.
Standard library only.

A job is a folder:

    run.py      this file
    job.json    the command, where it runs and when it was started
    lock        held (flock) for as long as the wrapper or the command lives
    pid         the command's session, to stop it
    log         all it prints
    end.json    the exit code and when it ended, written last

The wrapper has a session of its own, so what happens to the shell, the
connection or the process that started it does not reach it. A process id can
be somebody else's by tomorrow; a lock goes when the last process that holds
it does. So a job without a lock and without an ``end.json`` was killed, or its
machine went down.
"""

from __future__ import annotations

import fcntl
import glob
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

TAIL_BYTES = 256 * 1024
_SCREEN_CODES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _read(folder: str, name: str) -> Any:
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(folder: str, name: str, value: Any) -> None:
    path = os.path.join(folder, name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(value, f)
    os.replace(path + ".tmp", path)


# ------------------------------------------------------------ the wrapper --

def supervise(folder: str) -> None:
    """Run the command, wait, write how it ended. Standard output and the lock
    came open from ``start``; the command gets both (``close_fds``)."""
    job = _read(folder, "job.json")
    try:
        p = subprocess.Popen(["/bin/bash", "-c", job["command"]], cwd=job["cwd"],
                             stdin=subprocess.DEVNULL, start_new_session=True, close_fds=False)
    except OSError as exc:
        print(exc, flush=True)
        code = 127
    else:
        _write(folder, "pid", p.pid)
        code = p.wait()
    _write(folder, "end.json", {"exit_code": code if code >= 0 else 128 - code, "ended_at": time.time()})


# ----------------------------------------------------------- what is asked --

def make(root: str, name: str, source: str) -> Dict[str, Any]:
    """A new folder for a job. One that is there already is never taken, but
    for one nothing was put in: he was not told that it was made."""
    os.makedirs(root, exist_ok=True)
    folder = os.path.join(root, name)
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        if set(os.listdir(folder)) - {"run.py"}:
            raise
    with open(os.path.join(folder, "run.py"), "w", encoding="utf-8") as f:
        f.write(source)
    return {"dir": folder, "machine": machine(root)}


def start(folder: str, command: str, cwd: Optional[str] = None) -> Dict[str, Any]:
    """Start the wrapper and leave. Waits
    a second for a command that is not there (126, 127): then with its words."""
    with open(os.path.join(folder, "lock"), "w") as lock, open(os.path.join(folder, "log"), "ab") as log:
        fcntl.flock(lock, fcntl.LOCK_EX)  # from here on it lives
        _write(folder, "job.json", {"command": command, "cwd": cwd, "started_at": time.time()})
        subprocess.Popen([sys.executable, "-I", os.path.join(folder, "run.py"), folder],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                         pass_fds=(lock.fileno(),))
    _wait(lambda: _read(folder, "end.json"), 1.0)
    how = state(folder)
    return {**how, **(tail(folder, 5, 500) if how.get("exit_code") in (126, 127) else {})}


def state(folder: str) -> Dict[str, Any]:
    """``running``, ``ended`` (with its exit code), ``vanished`` (neither), or
    ``new``: made, never started. The lock first: the wrapper writes the end
    before it lets go."""
    living = _living(folder)
    job, end = _read(folder, "job.json") or {}, _read(folder, "end.json")
    what = "ended" if end else "running" if living else "vanished" if job else "new"
    return {"state": what, "started_at": job.get("started_at"), **(end or {})}


def _living(folder: str) -> bool:
    try:
        with open(os.path.join(folder, "lock")) as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


def look(folders: Dict[str, str], root: str, lines: int = 0, chars: int = 0,
         stopping: Optional[List[str]] = None) -> Dict[str, Any]:
    """How each job (name → folder) stands, with the end of its log once it is
    over, and the machine. ``stopping``: those to stop first."""
    jobs = {}
    for name, folder in folders.items():
        jobs[name] = stop(folder) if name in (stopping or ()) else state(folder)
        if lines and jobs[name]["state"] != "running":
            jobs[name].update(tail(folder, lines, chars))
    return {"jobs": jobs, "machine": machine(root)}


def stop(folder: str, grace: float = 5.0) -> Dict[str, Any]:
    """End all of the command; the wrapper lives and writes the end. Then
    whoever holds the lock even so: a daemon, what a command that is over left
    behind, a wrapper that has yet to begin. ``stopped``: it was running until
    then. ``left``: something of it is there all the same."""
    was, command = state(folder)["state"] == "running", _read(folder, "pid")
    if was and command:
        _end(lambda everyone: (pid for pid in everyone if _session(pid) == command), grace)
        _wait(lambda: _read(folder, "end.json") or not _living(folder), 5.0)  # with its end written, the wrapper may go
    if _living(folder):
        _end(lambda _: _holders(os.path.join(folder, "lock")), grace)
    left = _living(folder)
    return {**state(folder), "stopped": was and not left, "left": left}


def _end(which: Callable[[Iterable[int]], Iterable[int]], grace: float) -> None:
    """TERM to these processes and to all they started, whatever group or
    session that is in, and KILL to what is still there ``grace`` seconds on."""
    mine: Set[int] = set()
    for sig, patience in ((signal.SIGTERM, grace), (signal.SIGKILL, 2.0)):
        told: Set[int] = set()

        def gone() -> bool:
            parents = _parents()
            mine.update(which(parents))
            mine.intersection_update(parents)
            while more := {pid for pid, parent in parents.items() if parent in mine} - mine:
                mine.update(more)
            for pid in sorted(mine - told):  # a shell before its child, or it goes on to its next command
                try:
                    os.kill(pid, sig)
                except OSError:  # gone since, or another user's
                    pass
            told.update(mine)
            return not mine

        if _wait(gone, patience):
            return


def _parents() -> Dict[int, int]:
    """Everyone else alive, and who started them (1 once that one is gone)."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,stat="], capture_output=True, text=True).stdout
    alive = {int(pid): int(parent) for pid, parent, how in map(str.split, out.splitlines()) if how[0] != "Z"}
    alive.pop(os.getpid(), None)
    return alive


def _session(pid: int) -> Optional[int]:
    try:
        return os.getsid(pid)
    except OSError:
        return None


def _holders(lock: str) -> Set[int]:
    """Who has it from ``start``, which opened it for writing. ``_living``
    opens it to read, so one who only looks is not among them."""
    if sys.platform == "darwin":
        out = subprocess.run(["/usr/sbin/lsof", "-F", "pa", lock], capture_output=True, text=True).stdout
        return {int(pid) for pid, how in re.findall(r"^p(\d+)\n((?:[fa].*\n)*)", out, re.M) if "\naw" in how}
    held, it = set(), os.stat(lock)
    for fd in glob.glob("/proc/[0-9]*/fd/*"):
        try:
            if os.lstat(fd).st_mode & stat.S_IWUSR and os.path.samestat(os.stat(fd), it):
                held.add(int(fd.split("/")[2]))
        except OSError:  # closed since, or another user's
            pass
    return held


def _wait(done: Any, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not done():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def tail(folder: str, lines: int, chars: int) -> Dict[str, Any]:
    """The end of the log as a screen would show it: no colour codes, a
    progress bar as it stood last."""
    try:
        with open(os.path.join(folder, "log"), "rb") as f:
            size = os.fstat(f.fileno()).st_size
            f.seek(max(0, size - TAIL_BYTES))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return {"text": "", "bytes": 0}
    rows = [row.rstrip("\r").rsplit("\r", 1)[-1] for row in text.rstrip().split("\n")]
    return {"text": end_of(_SCREEN_CODES.sub("", "\n".join(rows[-lines:])), chars), "bytes": size}


def end_of(text: str, chars: int) -> str:
    """Whole lines, but for one longer than all there is room for."""
    return text if len(text) <= chars else text[-chars:].split("\n", 1)[-1]


def log(folder: str, lines: int, chars: int) -> Dict[str, Any]:
    os.stat(folder)  # he may have cleaned it up since: say so
    return {**state(folder), **tail(folder, lines, chars)}


# ------------------------------------------------------------- the machine --

def _memory() -> Any:
    """(free, whole) in bytes: what a new program could get, as ``psutil`` counts it."""
    if sys.platform == "darwin":
        out = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True).stdout
        pages = {k: int(v) for k, v in re.findall(r"^Pages (\w+):\s+(\d+)", out, re.M)}
        whole = int(subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True).stdout)
        return sum(pages[k] for k in ("free", "speculative", "inactive")) * os.sysconf("SC_PAGE_SIZE"), whole
    with open("/proc/meminfo") as f:
        kb = {k: int(v) for k, v in re.findall(r"^(\w+):\s+(\d+)", f.read(), re.M)}
    return kb["MemAvailable"] * 1024, kb["MemTotal"] * 1024


def machine(root: str) -> Dict[str, Any]:
    free, whole = _memory()
    while not os.path.exists(root):
        root = os.path.dirname(root)
    return {"load": round(os.getloadavg()[0], 1), "cores": os.cpu_count(), "memory_free_gb": round(free / 2 ** 30, 1),
            "memory_gb": round(whole / 2 ** 30, 1), "disk_free_gb": round(shutil.disk_usage(root).free / 2 ** 30)}


# --------------------------------------------------------------- the calls --

def answer(request: Dict[str, Any]) -> Dict[str, Any]:
    """One request, ``{"do": "look", …}``; what went wrong is in the answer."""
    calls = {"make": make, "start": start, "look": look, "stop": stop, "log": log}
    try:
        return calls[request.pop("do")](**request)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__" and len(sys.argv) == 2:
    supervise(sys.argv[1])
