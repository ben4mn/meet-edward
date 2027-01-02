"""What a command did to the machine that its own output does not say: a
second Google Chrome, the owner's Chrome gone, a nearly full disk.

Tools, not rules: the precheck used to refuse any command
with "open" or "osascript" and "chrome" in its text, and stopped Edward
saving notes that only mentioned them. These lines read what is running, not
what was typed, so they cover every way of doing it, and he decides what to
do about it. They go under the command's result (``shell.format_for_model``).
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import FrozenSet, List, Optional

from services.computer import rails
from services.owner import owner_name

logger = logging.getLogger(__name__)

# The Chromes running after the last command in any of his shells. Compared
# across commands, not around one: an app that starts or quits a moment after
# its command returned is still told, with the next.
_seen: FrozenSet[int] = frozenset()


async def chrome_pids() -> Optional[FrozenSet[int]]:
    """Google Chrome's main processes (never its helpers, nor Chrome for
    Testing); None when that can't be read."""
    if sys.platform != "darwin":
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/pgrep", "-x", "Google Chrome",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
    except Exception:  # noqa: BLE001 - a fact he can do without
        return None
    if proc.returncode not in (0, 1):  # 1: none running
        return None
    return frozenset(int(p) for p in out.split())


def chrome_line(before: FrozenSet[int], now: FrozenSet[int]) -> Optional[str]:
    """What changed about Chrome that matters to him, or None. Pure."""
    if len(now) > 1 and now != before:
        new = sorted(now - before) if before else []
        which = f"; new: {', '.join(map(str, new))}" if new else ""
        return (f"[note: {len(now)} Google Chromes are running (pids {', '.join(map(str, sorted(now)))}{which}). "
                f"`open -a` and AppleScript may now reach the wrong one, and your chrome tool and /screen with them, "
                f"until the extra one is closed.]")
    if before and not now:
        return (f"[note: Google Chrome was running and now isn't. The chrome tool and /screen need {owner_name()}'s Chrome; "
                "`open -a \"Google Chrome\"` starts it.]")
    return None


def disk_line(free_gb: Optional[float]) -> Optional[str]:
    if free_gb is None:
        return None
    return (f"[note: the disk is nearly full, {free_gb:.1f} GB free. Postgres and the backups stop when it fills; "
            f"a command that goes on filling it is ended.]")


async def after_command() -> List[str]:
    """The lines for the result of the command that just ran. Never raises."""
    global _seen
    lines: List[Optional[str]] = []
    try:
        now = await chrome_pids()
        if now is not None:
            before, _seen = _seen, now
            lines.append(chrome_line(before, now))
        lines.append(disk_line(rails.low_disk_gb()))
    except Exception:  # noqa: BLE001
        logger.exception("[computer] the facts after a command failed")
    return [line for line in lines if line]
