"""What Edward does *to* the household screen rather than draws over it, and
what the kiosk says about itself (2026-11-09).

The canvas (``hub_canvas_service``) covers what sits over a page;
this covers the rest: turning the hub to one of its own pages (``go``) and
starting a kitchen timer (``timer``). A command is delivered once: the hub
polls with the last id it acted on, and a command older than a minute is
never replayed — a Pi that reboots must not jump to a page asked for an hour
ago.

The kiosk report is how a broken mic is diagnosed from this Mac: the hub
posts whether its page is a secure origin, whether Chromium offers a
microphone and how many it sees, and the last thing voice said when it
failed. ``voice_verdict`` turns that into one plain sentence.

Pure: ``page_path``, ``make_command``, ``fresh``, ``clean_report``,
``voice_verdict``. I/O: ``push`` / ``pending`` and ``save_report`` /
``report``, each one ``display_config`` row.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

COMMANDS_ID = "hub_commands"
KIOSK_ID = "hub_kiosk"
FRESH_SECONDS = 60
MAX_STORED = 10
MAX_TIMER_SECONDS = 24 * 3600

# The apps on the kitchen's home screen (frontend hub/os/HubOS.tsx, `AppId`)
# and the words people use for them. "photos" is the frame itself.
PAGES = {
    "home": "/hub",
    "calendar": "/hub?app=calendar",
    "clock": "/hub?app=clock",
    "stopwatch": "/hub?app=clock",
    "timers": "/hub?app=timers",
    "youtube": "/hub?app=youtube",
    "videos": "/hub?app=youtube",
    "weather": "/hub?app=weather",
    "album": "/hub?app=photos",
    "draw": "/hub?app=draw",
    "groceries": "/hub?app=groceries",
    "lists": "/hub?app=groceries",
    "settings": "/hub?app=settings",
    "edward": "/hub?app=edward",
    "ask": "/hub?app=edward",
    "photos": "/hub/idle",
    "slideshow": "/hub/idle",
    "pets": "/hub/pets",
}


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def page_path(name: Optional[str]) -> str:
    key = (name or "").strip().lower().removeprefix("/hub/").strip("/") or "home"
    if key not in PAGES:
        raise ValueError(f"unknown page {name!r}; use one of {', '.join(sorted(set(PAGES)))}")
    return PAGES[key]


def make_command(kind: str, *, now: Optional[datetime] = None, page: Optional[str] = None,
                 label: Optional[str] = None, seconds: Any = 0) -> Dict[str, Any]:
    now = _utc(now or datetime.now(timezone.utc))
    base = {"id": int(now.timestamp() * 1000), "type": kind, "at": now.isoformat()}
    if kind == "go":
        return {**base, "path": page_path(page)}
    if kind == "timer":
        try:
            secs = int(seconds or 0)
        except (TypeError, ValueError):
            raise ValueError("a timer needs seconds as a number")
        if secs < 5 or secs > MAX_TIMER_SECONDS:
            raise ValueError("a timer needs seconds between 5 and 86400")
        return {**base, "label": (label or "").strip()[:40] or "Timer", "seconds": secs}
    raise ValueError(f"unknown command {kind!r}")


def fresh(commands: List[Dict[str, Any]], *, now: datetime, after: int = 0) -> List[Dict[str, Any]]:
    """What the hub has not acted on and is still worth acting on."""
    floor = _utc(now) - timedelta(seconds=FRESH_SECONDS)
    out = []
    for c in commands:
        try:
            if int(c["id"]) > int(after) and _utc(datetime.fromisoformat(c["at"])) >= floor:
                out.append(c)
        except (KeyError, TypeError, ValueError):
            continue
    return out


_REPORT_BOOLS = ("secure", "media")
_PERMISSIONS = ("granted", "denied", "prompt")


def clean_report(raw: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Only known keys, bounded: this is posted by a page, not by Edward."""
    data = raw if isinstance(raw, dict) else {}
    out: Dict[str, Any] = {}
    for key in _REPORT_BOOLS:
        if isinstance(data.get(key), bool):
            out[key] = data[key]
    for key in ("mics", "width", "height"):
        if isinstance(data.get(key), int) and not isinstance(data.get(key), bool):
            out[key] = max(0, min(int(data[key]), 100_000))
    if data.get("mic_permission") in _PERMISSIONS:
        out["mic_permission"] = data["mic_permission"]
    for key, cap in (("ua", 200), ("voice_error", 300), ("origin", 120), ("note", 300)):
        if isinstance(data.get(key), str) and data[key].strip():
            out[key] = data[key].strip()[:cap]
    stamp = _utc(now or datetime.now(timezone.utc)).isoformat()
    if "voice_error" in out:
        out["voice_error_at"] = stamp
    if any(k in out for k in ("secure", "media", "mics")):
        out["at"] = stamp
    return out


def voice_verdict(report: Optional[Dict[str, Any]]) -> Optional[str]:
    """Why voice cannot work on this kiosk, in one sentence; None when
    nothing the kiosk reported stands in its way."""
    if not report or "at" not in report:
        return "The hub has not reported in since this was added; open it once."
    if report.get("secure") is False or report.get("media") is False:
        return ("The hub's page is not a secure origin, so Chromium hides the microphone: the kiosk needs "
                "--unsafely-treat-insecure-origin-as-secure=http://my-mac.local:3000 (or an https address).")
    if "mics" not in report and report.get("note"):
        return (f"Chromium on the hub could not even list its audio devices ({report['note']}): "
                "the Pi's audio stack is stuck or missing, so no microphone can open.")
    if report.get("mics") == 0:
        return "Chromium on the hub sees no microphone: none is plugged in, or the Pi's audio input is not set up."
    if report.get("mic_permission") == "denied":
        return ("The microphone is blocked for this page: allow it in Chromium, or start the kiosk with "
                "--use-fake-ui-for-media-stream so it never has to ask.")
    if report.get("voice_error"):
        return f"The mic looks fine, but voice last failed with: {report['voice_error']} (the socket or the turn, not the Pi's mic)."
    return None


# ---- I/O ------------------------------------------------------------------------

async def _read(config_id: str, default: Any) -> Any:
    from services.database import DisplayConfigModel, async_session

    async with async_session() as session:
        row = await session.get(DisplayConfigModel, config_id)
    if row is None:
        return default
    try:
        data = json.loads(row.data or "null")
    except json.JSONDecodeError:
        return default
    return data if isinstance(data, type(default)) else default


async def _write(config_id: str, data: Any, by: str) -> None:
    from services.database import DisplayConfigModel, async_session

    async with async_session() as session:
        row = await session.get(DisplayConfigModel, config_id)
        if row is None:
            session.add(DisplayConfigModel(id=config_id, data=json.dumps(data), updated_by=by))
        else:
            row.data = json.dumps(data)
            row.updated_by = by
        await session.commit()


async def push(kind: str, *, by: str = "edward", **kwargs) -> Dict[str, Any]:
    stored = await _read(COMMANDS_ID, [])
    command = make_command(kind, **kwargs)
    if stored and int(stored[-1].get("id", 0)) >= command["id"]:
        command["id"] = int(stored[-1]["id"]) + 1
    await _write(COMMANDS_ID, (stored + [command])[-MAX_STORED:], by)
    print(f"[hub] command {kind} {command.get('path') or command.get('label')}")
    return command


async def last_id() -> int:
    """The newest command's id (0 when there is none): whether a command was
    pushed since, without asking whether it is still fresh."""
    stored = await _read(COMMANDS_ID, [])
    try:
        return int(stored[-1]["id"]) if stored else 0
    except (KeyError, TypeError, ValueError):
        return 0


async def pending(after: int = 0, *, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    return fresh(await _read(COMMANDS_ID, []), now=now or datetime.now(timezone.utc), after=after)


async def save_report(raw: Any) -> Dict[str, Any]:
    new, old = clean_report(raw), await _read(KIOSK_ID, {})
    # A look at the audio devices either counted them or says why it could
    # not: the last look's half is not this one's (the Pi stood there with
    # "mics: 0" beside "no answer", 2026-12-23).
    if "mics" in new or "note" in new:
        old = {k: v for k, v in old.items() if k not in ("mics", "note")}
    merged = {**old, **new}
    await _write(KIOSK_ID, merged, "hub")
    return merged


async def report() -> Optional[Dict[str, Any]]:
    return (await _read(KIOSK_ID, {})) or None
