"""``/api/presence/desktop`` — the stream Edward for Mac listens on (Phase 6).

* ``GET  /api/presence/desktop`` — server-sent events (needs the owner's session,
  like every route): ``hello`` once, ``mind`` (the ``/api/mind/now``
  snapshot) on connect and every 20 s, and the ``screen`` tool's desktop
  commands (``say``, ``walk_to``, ``point_at``, ``act``, ``notify``) as they come; a
  ``: keep-alive`` comment every 15 s keeps the tunnel open.
* ``POST /api/presence/desktop/ack`` — the app's answer to a command.
* ``GET  /api/presence/desktop/status`` — is a Mac connected.
* ``GET  /api/desktop/release`` / ``GET /api/desktop/download`` — the latest
  Edward for Mac build (a DMG under ``EDWARD_DESKTOP_RELEASES``, default
  ``~/edward-releases/desktop``, written by ``desktop/scripts/publish-release.sh``),
  for the Settings → House → Edward for Mac panel.

``services/desktop_link.py`` owns the registry; see its docstring.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from services import desktop_link

router = APIRouter()

KEEPALIVE_S = 15.0
MIND_EVERY_S = 20.0


def _event(data: Dict[str, Any]) -> str:
    return f"data: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"


async def _mind() -> Dict[str, Any]:
    try:
        from services import wake_state

        return {"type": "mind", "now": await wake_state.snapshot()}
    except Exception as exc:  # noqa: BLE001 — the stream never dies of a bad snapshot
        return {"type": "mind", "now": None, "error": type(exc).__name__}


@router.get("/presence/desktop")
async def desktop_stream(request: Request, name: str = Query("Mac", max_length=60)):
    client = desktop_link.connect(name)

    async def gen():
        loop = asyncio.get_running_loop()
        next_mind = loop.time()
        try:
            yield _event({"type": "hello", "client": client.id})
            while True:
                if await request.is_disconnected():
                    break
                now = loop.time()
                if now >= next_mind:
                    yield _event(await _mind())
                    next_mind = now + MIND_EVERY_S
                try:
                    cmd = await asyncio.wait_for(client.queue.get(), timeout=min(KEEPALIVE_S, max(0.5, next_mind - now)))
                    if cmd.get("type") == "mind":  # his looks changed: send his state now
                        next_mind = loop.time()
                        continue
                    yield _event(cmd)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                desktop_link.touch(client)
        finally:
            desktop_link.disconnect(client)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        # no-transform: through Cloudflare a stream without it delivered nothing
        # at all (2026-10-26), so every desktop command timed out.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


class AckRequest(BaseModel):
    id: str
    ok: bool = True
    detail: str = ""


@router.post("/presence/desktop/ack")
async def desktop_ack(req: AckRequest):
    return {"accepted": desktop_link.ack(req.id, req.ok, req.detail)}


@router.get("/presence/desktop/status")
async def desktop_status():
    return desktop_link.status()


def releases_dir() -> Path:
    return Path(os.path.expanduser(os.getenv("EDWARD_DESKTOP_RELEASES", "~/edward-releases/desktop")))


def latest_release() -> Optional[Dict[str, Any]]:
    """``latest.json`` beside the DMG it names, or None. Never a path outside the folder."""
    folder = releases_dir()
    try:
        meta = json.loads((folder / "latest.json").read_text())
    except (OSError, ValueError):
        return None
    name = str(meta.get("file") or "")
    if not name or "/" in name or name.startswith(".") or not name.endswith(".dmg"):
        return None
    path = folder / name
    if not path.is_file():
        return None
    return {**meta, "file": name, "size": path.stat().st_size, "path": path}


def changelog() -> list:
    """``changelog.json`` beside the DMG (copied from ``desktop/changelog.json``), newest first."""
    try:
        log = json.loads((releases_dir() / "changelog.json").read_text())
    except (OSError, ValueError):
        return []
    return [e for e in log if isinstance(e, dict) and e.get("version")] if isinstance(log, list) else []


@router.get("/desktop/release")
async def desktop_release():
    rel = latest_release()
    if rel is None:
        return {"available": False}
    return {"available": True, **{k: v for k, v in rel.items() if k != "path"}, "changelog": changelog()}


@router.get("/desktop/download")
async def desktop_download():
    rel = latest_release()
    if rel is None:
        raise HTTPException(status_code=404, detail="No Edward for Mac build has been published yet")
    return FileResponse(rel["path"], media_type="application/x-apple-diskimage", filename=rel["file"])
