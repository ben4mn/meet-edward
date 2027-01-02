"""Edward's computer: his home directory, a persistent sandboxed shell per
thread, an in-process file editor, and the kernel rails that keep all of it
off production.

The toolset's ``bash`` and the file editor
run here, under a macOS Seatbelt (``sandbox-exec``) profile generated from
one shared rails table (:mod:`services.computer.rails`), so the in-process
editor and the shell deny exactly the same things.

Design decision: Edward gets broad access. The rails that hold
are the ones that stop real, unattended harm — never a second Google
Chrome, no AppleScript control of other apps, no writes to the live repo or
the releases (nor renaming anything above them), no signalling processes he
didn't start, never a database of Edward's (:5432, nor the test cluster on
:5433), Edward's own API or the WhatsApp bridge. Reads are allowed
everywhere but Edward's own credentials; command output is scanned and
redacted before the model sees it. The sandbox does not isolate the owner's
home or Homebrew's prefix (docs/architecture/computer.md): for strong
isolation, run Edward as a separate macOS user.

``startup()``/``shutdown()`` are called from ``main.py``'s lifespan.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Callable, Dict, Optional

from services.computer import home, profile, shell
from services.guardrails import guardrails_on as _guardrails_on

logger = logging.getLogger(__name__)


_map_task: Optional[asyncio.Task] = None  # held, or the loop may drop it


async def _write_self_map(write: Callable[[], Any]) -> None:
    """``~/SELF.md``, ``CODE.md`` and ``TABLES.md``, new at every start
   , off the loop: a slow disk or git costs the boot nothing."""
    try:
        await asyncio.to_thread(write)
    except Exception as exc:  # noqa: BLE001 — the old files stay
        logger.warning("computer: SELF.md failed: %s", exc)


async def startup() -> None:
    """Prepare the computer at backend boot: lay out ``~/edward-home``, write
    the Seatbelt profile, and kill any shell process groups left recorded by
    a previous run. Never raises — a broken computer must not stop boot.
    """
    try:
        home.ensure_home()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("computer: ensure_home failed: %s", exc)
    try:
        if sandbox_enabled():
            profile.write_profile()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("computer: write_profile failed: %s", exc)
    try:
        from services.boot_stamp import record_boot_commit

        record_boot_commit()  # the watchdog's "last good" is only ever a commit that booted
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("computer: boot commit failed: %s", exc)
    try:
        from services.audit_token import ensure_token

        ensure_token()  # ~/.edward-health/audit.token, made when missing 
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("computer: audit token failed: %s", exc)
    try:
        from services import self_knowledge

        if not _guardrails_on():
            self_knowledge.refresh_home_notes(home.edward_home())
        global _map_task
        _map_task = asyncio.create_task(_write_self_map(self_knowledge.write_self_map))
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("computer: his home's notes failed: %s", exc)
    try:
        shell.sweep_stale_sessions()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("computer: session sweep failed: %s", exc)
    logger.info("computer: ready (sandbox=%s, home=%s)", sandbox_enabled(), home.edward_home())


async def shutdown() -> None:
    """Close every live shell session (kills their process groups)."""
    try:
        await shell.shutdown_all()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("computer: shutdown failed: %s", exc)


def sandbox_enabled() -> bool:
    """Whether the Seatbelt sandbox is in force. The master switch decides
    first: with ``EDWARD_GUARDRAILS=off`` his shell is never
    sandboxed. With it ``on``, ``EDWARD_COMPUTER_SANDBOX=off`` is the old
    emergency switch that runs the shell unsandboxed.
    """
    from services.guardrails import guardrails_on

    if not guardrails_on():
        return False
    return os.getenv("EDWARD_COMPUTER_SANDBOX", "on").strip().lower() != "off"


def status() -> Dict[str, Any]:
    """A snapshot for the skills panel and the health report: ``sessions``
    is the count (``session_list`` the detail); ``status``/``status_message``
    are set when the shell can't start (fail-closed: sandbox-exec missing)
    or runs unsandboxed (the emergency switch), so the Settings row says so."""
    sessions = shell.session_snapshot()
    out: Dict[str, Any] = {
        "sandbox": sandbox_enabled(),
        "home": str(home.edward_home()),
        "sessions": len(sessions),
        "session_list": sessions,
    }
    n = len(sessions)
    open_line = f"{n} shell session{'s' if n != 1 else ''} open"
    if not out["sandbox"]:
        out["status"] = "connected"
        why = "EDWARD_COMPUTER_SANDBOX=off" if _guardrails_on() else "EDWARD_GUARDRAILS=off"
        out["status_message"] = f"UNSANDBOXED ({why}) — {open_line}"
    elif not os.path.exists(shell._SANDBOX_EXEC):
        out["status"] = "error"
        out["status_message"] = f"my computer is unavailable ({shell._SANDBOX_EXEC} — sandbox-exec is missing)"
    return out
