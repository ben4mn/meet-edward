"""Notices when the whole backend stands still, and what it was doing.

Every request, wake and ping runs on one event loop. When it
stands still, chats and the screen freeze, timers all run out at once, and no
log says what held it.

A thread asks the loop for a sign of life every second. When none comes for
``STUCK_S`` it writes down where the loop's thread is; when the loop is back,
the ledger gets one ``stall`` row: how long, where, and what the process did
meanwhile. Little CPU and many page faults means its memory had been paged
out; much CPU means our own code kept it busy.
"""

from __future__ import annotations

import asyncio
import logging
import os
import resource
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Deque, List, Optional

logger = logging.getLogger(__name__)

ASK_EVERY_S = 1.0
STUCK_S = 5.0
_BACKEND = str(Path(__file__).resolve().parents[1]) + os.sep


@dataclass(frozen=True)
class Stall:
    at: datetime        # aware UTC, when it began
    seconds: float
    where: str
    cpu_s: float        # CPU time the process used meanwhile
    faults: int         # pages it had to fetch from disk meanwhile

    def line(self) -> str:
        return (f"stood still {self.seconds:.0f} s at {self.where or 'an unknown place'} "
                f"({self.cpu_s:.1f} s of CPU, {self.faults} page faults)")


def where(frame) -> str:
    """The innermost call, then the calls in our own code that led to it."""
    ours: List[str] = []
    inner = ""
    while frame is not None:
        name = frame.f_code.co_filename
        mine = name.startswith(_BACKEND) and "site-packages" not in name and name != __file__
        spot = f"{name[len(_BACKEND):] if mine else os.path.basename(name)}:{frame.f_lineno} {frame.f_code.co_name}"
        if not inner:
            inner = spot
        elif mine and len(ours) < 4:
            ours.append(spot)
        frame = frame.f_back
    return " < ".join([inner, *ours]) if inner else ""


class LoopWatch:
    def __init__(self, loop: asyncio.AbstractEventLoop, *, on_stall: Optional[Callable[[Stall], None]] = None,
                 stuck_s: float = STUCK_S, ask_every_s: float = ASK_EVERY_S) -> None:
        self.loop, self.on_stall, self.stuck_s, self.ask_every_s = loop, on_stall, stuck_s, ask_every_s
        self.stalls: Deque[Stall] = deque(maxlen=50)
        self._loop_thread = threading.get_ident()   # made on the loop's own thread
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="loop-watch", daemon=True)

    def start(self) -> "LoopWatch":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _spot(self) -> str:
        try:
            return where(sys._current_frames().get(self._loop_thread))
        except Exception:  # noqa: BLE001
            return ""

    def _run(self) -> None:
        while not self._stop.is_set():
            asked, used = time.monotonic(), resource.getrusage(resource.RUSAGE_SELF)
            answered = threading.Event()
            try:
                self.loop.call_soon_threadsafe(answered.set)
            except RuntimeError:
                return  # the loop is closed
            # When something holds the interpreter itself, or the Mac paused the
            # whole process, this thread stands still too and wakes up late: the
            # time is still counted, and the place is where the loop is by then.
            spot = "" if answered.wait(self.stuck_s) else self._spot()
            if spot:
                logger.warning("[loop] no sign of life for %.0f s, at %s", time.monotonic() - asked, spot)
            while not answered.wait(1.0) and not self._stop.is_set():
                pass
            took = time.monotonic() - asked
            if took >= self.stuck_s and answered.is_set():
                self._note(took, spot or self._spot(), used)
            self._stop.wait(self.ask_every_s)

    def _note(self, took: float, spot: str, before) -> None:
        now = resource.getrusage(resource.RUSAGE_SELF)
        stall = Stall(at=datetime.now(timezone.utc) - timedelta(seconds=took), seconds=took, where=spot,
                      cpu_s=(now.ru_utime + now.ru_stime) - (before.ru_utime + before.ru_stime),
                      faults=now.ru_majflt - before.ru_majflt)
        self.stalls.append(stall)
        logger.warning("[loop] %s", stall.line())
        if self.on_stall is not None:
            try:
                self.loop.call_soon_threadsafe(self.on_stall, stall)
            except RuntimeError:
                pass


_watch: Optional[LoopWatch] = None


def _keep(stall: Stall) -> None:
    from services import event_ledger

    event_ledger.record_event(kind="stall", source="backend", outcome="stood_still", reason=stall.line(),
                              detail={"seconds": round(stall.seconds, 1), "where": stall.where,
                                      "cpu_s": round(stall.cpu_s, 1), "faults": stall.faults})


def start() -> None:
    """Watch the running loop; called once at startup, on the loop's thread."""
    global _watch
    stop()
    _watch = LoopWatch(asyncio.get_running_loop(), on_stall=_keep).start()


def stop() -> None:
    global _watch
    if _watch is not None:
        _watch.stop()
        _watch = None


def lately(hours: float = 24, now: Optional[datetime] = None) -> List[Stall]:
    """The stalls of the last ``hours`` since this process started, oldest first."""
    since = (now or datetime.now(timezone.utc)) - timedelta(hours=hours)
    return [s for s in (_watch.stalls if _watch else ()) if s.at >= since]
