"""The commit this backend booted from.

Written once at every start (``computer.startup``) to
``$EDWARD_HEALTH_STATE/boot-commit`` (default ``~/.edward-health``) as
``<sha> clean|dirty <pid>``. The watchdog's rescue net stamps a commit
"last good" only when the running backend booted from it, from a clean
tree, and has answered on it for two checks in a row
(``scripts/health_check.sh::stamp_last_good``): a HEAD committed while an
old process kept answering never booted, so it never becomes last good.
Never raises: a missing repo or git writes nothing.
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _state_dir() -> Path:
    return Path(os.path.expanduser(os.getenv("EDWARD_HEALTH_STATE", "~/.edward-health")))


def _git(repo: Path, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _what_booted() -> Optional[str]:
    """``<sha> clean|dirty``, or None."""
    from services.computer.home import live_repo

    repo = live_repo()
    sha = _git(repo, "rev-parse", "HEAD")
    if not sha:
        return None
    status = _git(repo, "status", "--porcelain")
    state = "clean" if status == "" else "dirty"
    return f"{sha} {state} {{pid}}"


def record_boot_commit() -> Optional[Path]:
    try:
        line = _what_booted()
        if not line:
            return None
        d = _state_dir()
        d.mkdir(parents=True, exist_ok=True)
        path = d / "boot-commit"
        tmp = d / f".boot-commit.{os.getpid()}"
        tmp.write_text(line.format(pid=os.getpid()) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        return path
    except Exception as exc:  # noqa: BLE001 - never stops a boot
        logger.warning("boot commit not recorded: %s", exc)
        return None
