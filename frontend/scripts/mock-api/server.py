"""Mock Edward backend for the UX harness.

Run with the backend's venv (FastAPI + uvicorn live there), from frontend/:

    ../backend/.venv/bin/python scripts/mock-api/server.py --port 8100

Every endpoint the frontend calls answers with synthetic data (``mockdata.py``,
an invented household — nothing in it is real);
``POST /api/chat`` streams a scripted turn (``chatscript.py``). No auth, no
database, no LLM, nothing leaves the machine. The Today feed is composed by
the backend's own pure ``services.today_service.compose_today`` (imported from
the worktree's backend) so its shape is exactly what production sends.

Mock-only routes:
  GET  /__mock/health    liveness
  GET  /__mock/misses    every /api request no route answered (should be empty)
  GET  /__mock/requests  the last 300 requests with status codes
  POST /__mock/reset     rebuild all fixtures (undo every mutation, every answered question)
  POST /__mock/mind_now  override GET /api/mind/now: {"preset": name} and/or fields; {"clear": true}
  POST /__mock/display_signals  override GET /api/display/signals fields; {"clear": true}
  POST /__mock/hub_health  override GET /api/hub/health fields, {"overall": "problem", …}; {"clear": true}
  POST /api/screen/ask   202; the answer becomes a line on the stage two seconds later
  POST /__mock/screen    override GET /api/screen (the stage) fields, relative times; {"clear": true}
  POST /__mock/screen_live  set GET /api/screen/live (his thinking, folds, recent thoughts), relative times; {"clear": true}
  POST /__mock/wake      {"id": "...", "state": "running|settling|done|gone", "thought_id"?, "line"?}: GET /api/mind/wake/{id}
                         (running shows /__mock/screen_live's thinking; an id never set is gone)
  POST /__mock/call_usage  {"preset": "normal|low|error"} or fields for GET /api/calls/usage
  POST /__mock/long_chat {"id"?, "exchanges"?: 30, "working"?: true}: a long chat, and with "working" his errand
                         already running in it, started somewhere else
  POST /__mock/connection {"every": 0, "drop": 0}: a poor one for turns followed live: events arrive in a lump every so
                         many seconds, and each stream is dropped after so many (0: neither)
  GET  /__mock/mic       live voice's microphone: sessions, the conversation asked for, frames and the loudness of the last 400
  POST /__mock/auth      {"authenticated": false} signs everyone out; for one browser set the
                         cookie mock_signed_out=1 instead (POST /api/auth/logout does)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import struct
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# The worktree's backend, for its pure composers only (no DB module is imported).
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse  # noqa: E402

import album as mock_album  # noqa: E402
import chatscript  # noqa: E402
import mockdata as md  # noqa: E402
from services import question_card, switches_service  # noqa: E402
from services.today_service import TodayInputs, compose_today  # noqa: E402

assert "services.database" not in sys.modules, "mock must never import the backend's database module"

UTC = timezone.utc
TZ = ZoneInfo(md.TZ_NAME)

app = FastAPI(title="Edward mock API")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

S: Dict[str, Any] = md.fresh_state()
MISSES: List[Dict[str, Any]] = []
REQUESTS: List[Dict[str, Any]] = []
PROCESSING: set = set()
FILE_BLOBS: Dict[str, tuple] = {}  # uploaded file id -> (mime, bytes)

mock_album.mount(app)  # /api/hub and /api/photo-door: the kitchen screen's photo album

SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive", "X-Accel-Buffering": "no"}


def now() -> datetime:
    return datetime.now(UTC)


def iso_now() -> str:
    return md.iso(now())


def err(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


def parse_iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def body_json(request: Request) -> Dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


@app.middleware("http")
async def log_requests(request: Request, call_next):
    t0 = time.monotonic()
    response = await call_next(request)
    ms = int((time.monotonic() - t0) * 1000)
    row = {"at": iso_now(), "method": request.method, "path": request.url.path,
           "query": request.url.query, "status": response.status_code, "ms": ms}
    REQUESTS.append(row)
    del REQUESTS[:-300]
    if request.url.path.startswith("/api/"):
        tag = "MISS" if getattr(request.state, "miss", False) else "    "
        print(f"{tag} {response.status_code} {request.method} {request.url.path}"
              f"{'?' + request.url.query if request.url.query else ''} ({ms}ms)", flush=True)
    return response


# ---------------------------------------------------------------------------
# Mock control
# ---------------------------------------------------------------------------

@app.get("/__mock/health")
async def mock_health():
    return {"ok": True, "started": md.iso(md.START), "conversations": len(S["conversations"])}


VIEWPORTS: list = []


@app.get("/__mock/viewport")
async def mock_viewport_page():
    """A blank page that reports the browser's real viewport (the Duo
    simulator's Safari, whose side column narrows the page) to
    /__mock/viewport/report; GET /__mock/viewports lists what came in."""
    return HTMLResponse("""<!doctype html><meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover">
<body style="background:#111;color:#eee;font:20px system-ui"><pre id=o></pre><script>
function r(){var v=window.visualViewport||{};var d={iw:innerWidth,ih:innerHeight,vw:v.width,vh:v.height,dpr:devicePixelRatio,
seg2:matchMedia('(horizontal-viewport-segments: 2)').matches,ua:navigator.userAgent,
safe:getComputedStyle(document.documentElement).getPropertyValue('--x')};
document.getElementById('o').textContent=JSON.stringify(d,null,1);fetch('/__mock/viewport/report',{method:'POST',body:JSON.stringify(d)});}
r();addEventListener('resize',r);</script>""")


@app.post("/__mock/viewport/report")
async def mock_viewport_report(request: Request):
    VIEWPORTS.append(await body_json(request))
    return {"ok": True}


@app.get("/__mock/viewports")
async def mock_viewports():
    return {"viewports": VIEWPORTS[-20:]}


@app.get("/__mock/misses")
async def mock_misses():
    return {"misses": MISSES}


@app.get("/__mock/requests")
async def mock_requests():
    return {"requests": REQUESTS}


@app.post("/__mock/reset")
async def mock_reset():
    global S
    S = md.fresh_state()
    mock_album.ALBUM.reset()
    for run in RUNS.values():
        run["task"].cancel()
    RUNS.clear()
    MISSES.clear()
    FILE_BLOBS.clear()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

MOCK_SIGNED_OUT_COOKIE = "mock_signed_out"


@app.get("/api/auth/status")
async def auth_status(request: Request):
    """Signed in, unless this browser signed out (a cookie, so one agent's
    login test never signs out another's screenshots) or /__mock/auth said so."""
    signed_out = request.cookies.get(MOCK_SIGNED_OUT_COOKIE) == "1"
    return {"configured": True,
            "authenticated": bool(S.get("mock_authenticated", True)) and not signed_out,
            # The fictional owner's name (EDWARD_OWNER_NAME on a real backend).
            "owner_name": "Ellis"}


@app.post("/api/auth/login")
@app.post("/api/auth/setup")
async def auth_login(request: Request):
    """Any password signs in, except the literal "wrong" (a 401 like the
    backend's), so the login page's wince can be seen."""
    body = await body_json(request)
    if body.get("password") == "wrong":
        return err(401, "Invalid password")
    resp = JSONResponse({"status": "ok", "message": "Logged in (mock)"})
    resp.delete_cookie(MOCK_SIGNED_OUT_COOKIE, path="/")
    return resp


@app.post("/api/auth/logout")
async def auth_logout():
    resp = JSONResponse({"status": "ok"})
    resp.set_cookie(MOCK_SIGNED_OUT_COOKIE, "1", path="/")
    return resp


@app.post("/__mock/auth")
async def mock_auth(request: Request):
    """Everyone signed in or out: ``{"authenticated": false}``. Prefer the
    per-browser cookie (``document.cookie = "mock_signed_out=1"``) so other
    sessions are untouched; /__mock/reset signs everyone back in."""
    body = await body_json(request)
    S["mock_authenticated"] = bool(body.get("authenticated", True))
    return {"ok": True, "authenticated": S["mock_authenticated"]}


@app.post("/api/auth/change-password")
async def auth_change_password():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------

YOURS = {"user", "external_message"}
LIST_KEYS = ("id", "title", "source", "channel", "notified_user", "created_at", "updated_at",
             "last_activity_at", "message_count", "thought")


def conv_public(c: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: c.get(k) for k in LIST_KEYS}
    # An ask by text says which Messages chat it was asked in, and how many
    # that chat has (services/pings/chats.py). Absent where it is not known.
    if c.get("asked_in"):
        asks = sum(1 for o in S["conversations"].values()
                   if (o.get("asked_in") or {}).get("chat") == c["asked_in"]["chat"])
        out["asked_in"] = {**c["asked_in"], "asks": asks}
    # The row's second line: his opening line on a thread he started.
    if (c.get("source") or "user") not in YOURS:
        first = next((m.get("content") or "" for m in c.get("messages", []) if m.get("role") == "assistant"), "")
        line = next((ln.replace("**", "").strip() for ln in first.splitlines() if ln.strip()), "")
        out["preview"] = (line[:119] + "…") if len(line) > 120 else (line or None)
    return out


def match_snippet(c: Dict[str, Any], q: str) -> Optional[str]:
    """Mock of the backend's `match`: a few words around the first hit, the hit in « »."""
    if q in (c.get("title") or "").lower():
        return None
    for m in c.get("messages", []):
        text = " ".join((m.get("content") or "").replace("**", "").split())
        i = text.lower().find(q)
        if i >= 0:
            start = max(0, text.rfind(" ", 0, max(0, i - 10)) + 1)
            end = text.find(" ", i + len(q) + 32)
            end = len(text) if end < 0 else end
            return ("…" if start else "") + text[start:i] + "«" + text[i:i + len(q)] + "»" + text[i + len(q):end] + ("…" if end < len(text) else "")
    return None


def sort_key(c: Dict[str, Any]) -> str:
    if c.get("source") == "heartbeat" and c.get("last_activity_at"):
        return c["last_activity_at"]
    return c["updated_at"]


@app.get("/api/conversations")
async def list_conversations(limit: int = 50, offset: int = 0, include_scheduled: bool = False,
                             search: Optional[str] = None, group: Optional[str] = None):
    rows = list(S["conversations"].values())
    if group == "yours":
        rows = [c for c in rows if (c.get("source") or "user") in YOURS]
    elif group == "chats":
        rows = [c for c in rows if (c.get("source") or "user") == "user"]
    elif group == "texts":
        rows = [c for c in rows if c.get("source") == "external_message"]
    elif group == "edwards":
        rows = [c for c in rows if (c.get("source") or "user") not in YOURS]
    elif not include_scheduled:
        rows = [c for c in rows if c.get("source") != "scheduled_event"]
    if search and search.strip():
        q = search.strip().lower()
        rows = [c for c in rows if q in (c.get("title") or "").lower()
                or any(q in (m.get("content") or "").lower() for m in c.get("messages", []))]
    rows.sort(key=sort_key, reverse=True)
    page = rows[offset: offset + limit]
    out = [conv_public(c) for c in page]
    if search and search.strip():
        for o, c in zip(out, page):
            o["match"] = match_snippet(c, search.strip().lower())
    return {"conversations": out, "has_more": offset + limit < len(rows)}


@app.get("/api/conversations/{cid}")
async def get_conversation(cid: str):
    c = S["conversations"].get(cid)
    if not c:
        return err(404, "Conversation not found")
    out = conv_public(c)
    out.pop("last_activity_at", None)
    # ``trace``: the turn's thinking and tools, kept on assistant messages
    # (services/graph/turn_trace.py); None on turns stored before it.
    keys = ("role", "content", "said", "attachments", "is_trigger", "trigger_type", "asks")
    out["messages"] = [{**{k: m.get(k) for k in keys}, "message_id": m["id"], "reactions": m.get("reactions") or [],
                        "trace": m.get("trace") if m.get("role") == "assistant" else None}
                       for m in c["messages"] if (m.get("content") or "").strip() or m.get("attachments")]
    out["cc_sessions"] = [
        {"task_id": t["id"], "description": t["task_description"], "status": t["status"],
         "result_summary": t.get("result_summary"), "error": t.get("error")}
        for t in []
    ]
    c["notified_user"] = False  # reading clears the dot, like the real endpoint
    return out


@app.put("/api/conversations/{cid}/reactions")
async def react_to_message(cid: str, request: Request):
    body = await body_json(request)
    m = next((m for m in (S["conversations"].get(cid) or {}).get("messages", []) if m["id"] == body.get("message_id")), None)
    if not m:
        return err(404, "That message isn't saved here.")
    _react(m, body.get("emoji"), "owner", body.get("on", True))
    return {"message_id": m["id"], "reactions": m["reactions"]}


def _react(m: Dict[str, Any], emoji: str, by: str, on: bool) -> None:
    kept = [r for r in m.get("reactions") or [] if (r["emoji"], r["by"]) != (emoji, by)]
    m["reactions"] = kept + ([{"emoji": emoji, "by": by}] if on else [])


@app.patch("/api/conversations/{cid}")
async def patch_conversation(cid: str, request: Request):
    c = S["conversations"].get(cid)
    if not c:
        return err(404, "Conversation not found")
    body = await body_json(request)
    if body.get("title"):
        c["title"] = body["title"]
        c["updated_at"] = iso_now()
    return conv_public(c)


@app.delete("/api/conversations/{cid}")
async def delete_conversation(cid: str):
    if cid not in S["conversations"]:
        return err(404, "Conversation not found")
    del S["conversations"][cid]
    return {"status": "deleted", "id": cid}


# ---------------------------------------------------------------------------
# Chat (SSE)
# ---------------------------------------------------------------------------

def _open_chat(cid: str, title: str) -> Dict[str, Any]:
    S["conversations"][cid] = {
        "id": cid, "title": title[:50].strip(), "source": "user", "channel": "text", "notified_user": False,
        "created_at": iso_now(), "updated_at": iso_now(), "last_activity_at": None, "message_count": 0,
        "thought": None, "messages": [], "chat_identifier": None,
    }
    return S["conversations"][cid]


def _add_message(conv: Dict[str, Any], role: str, content: str, **extra: Any) -> None:
    conv["messages"].append({"id": f"m-{uuid.uuid4().hex[:8]}", "role": role, "content": content, "attachments": None, "is_trigger": False,
                             "trigger_type": None, **extra})
    conv["message_count"] = len(conv["messages"])
    conv["updated_at"] = iso_now()


def _keep_answer(conv: Dict[str, Any], streamed: List[Tuple[float, Dict[str, Any]]],
                 ask: Optional[Dict[str, Any]] = None, mid: Optional[str] = None) -> None:
    """What a turn said, as the message the chat keeps, with its trace, and
    the question he asked in it as a card there and on Today."""
    text = "".join(e.get("content") or "" for _, e in streamed if e.get("type") == "content")
    if text:
        asks = [_ask(conv, ask)] if ask else None
        _add_message(conv, "assistant", text, trace=chatscript.trace_from_events(streamed), asks=asks, **({"id": mid} if mid else {}))


def _ask(conv: Dict[str, Any], ask: Dict[str, Any]) -> Dict[str, Any]:
    qid = f"q-{uuid.uuid4().hex[:8]}"
    q = question_card.public(qid, ask["question"], question_card.build(ask["choices"], ask["pick"], ask["why"]),
                             asked_at=iso_now())
    md.QUESTION_THREADS[qid] = conv["id"]
    S["questions"][qid] = q
    S["notes"].append({"id": qid, "kind": "mind", "title": conv["title"], "body": q["question"], "needs_you": True,
                       "href": None, "created_at": iso_now(), "expires_at": md.iso(now() + timedelta(days=1)),
                       "ask": q})
    return q


@app.post("/__mock/long_chat")
async def mock_long_chat(request: Request):
    body = await body_json(request)
    cid = str(body.get("id") or "c-long")
    conv = _open_chat(cid, "The long one")
    for i in range(int(body.get("exchanges", 30))):
        turn, _ = chatscript.build_turn("long" if i % 4 == 0 else ("pets", "weather", "calendar today")[i % 3], cid)
        _add_message(conv, "user", f"Question {i + 1}: how does this week look, and is there anything I should move?")
        _add_message(conv, "assistant", f"Answer {i + 1}. {turn.answer}",
                     trace=chatscript.trace_from_events([(n * 0.05, s[1]) for n, s in enumerate(turn.steps)]))
    if body.get("working"):
        _start_turn(conv, chatscript.build_turn("errand", cid)[0], asked="Run the errand")
    return {"id": cid, "messages": len(conv["messages"])}


# Turns with no stream of their own (``chat_detached``): an answer to a
# question. Their events are kept, so whoever opens the chat follows them.
RUNS: Dict[str, Dict[str, Any]] = {}


async def _run_turn(conv: Dict[str, Any], run: Dict[str, Any], turn: "chatscript.Turn",
                    asked: Optional[str] = None) -> None:
    """``asked``: what Ellis said, kept with the answer when the turn is over,
    as the backend's one checkpoint is."""
    streamed: List[Tuple[float, Dict[str, Any]]] = []
    try:
        for delay, event in turn.steps:
            await asyncio.sleep(delay)
            streamed.append((time.monotonic(), event))
            run["events"].append({**event, "seq": len(run["events"]) + 1})
    finally:
        run["running"] = False
        if asked:
            _add_message(conv, "user", asked)
        _keep_answer(conv, streamed)


def _start_turn(conv: Dict[str, Any], turn: "chatscript.Turn", asked: Optional[str] = None) -> str:
    run = {"id": f"turn-{uuid.uuid4().hex[:8]}", "events": [], "running": True}
    RUNS[conv["id"]] = run
    run["task"] = asyncio.create_task(_run_turn(conv, run, turn, asked))
    return run["id"]


def _running(cid: str) -> Optional[Dict[str, Any]]:
    run = RUNS.get(cid)
    return run if run is not None and run["running"] else None


@app.get("/api/chat/{cid}/processing")
async def chat_processing(cid: str):
    run = _running(cid)
    return {"processing": cid in PROCESSING or run is not None, "detached": run is not None,
            "seq": len(run["events"]) if run else 0}


@app.get("/api/chat/{cid}/stream")
async def chat_stream(cid: str, after: int = 0):
    run = RUNS.get(cid)
    if run is None:
        return err(404, "No turn is running in this conversation.")
    return _follow(run, after)


CONNECTION = {"every": 0.0, "drop": 0.0}


@app.post("/__mock/connection")
async def mock_connection(request: Request):
    body = await body_json(request)
    CONNECTION.update(every=float(body.get("every", 0)), drop=float(body.get("drop", 0)))
    return CONNECTION


def _follow(run: Dict[str, Any], after: int = 0) -> StreamingResponse:
    async def follow():
        at = max(0, after)
        began = time.monotonic()
        while run["running"] or at < len(run["events"]):
            for event in run["events"][at:]:
                at = event["seq"]
                yield f"data: {json.dumps(event)}\n\n"
            if CONNECTION["drop"] and time.monotonic() - began > CONNECTION["drop"]:
                return
            await asyncio.sleep(CONNECTION["every"] or 0.03)

    return StreamingResponse(follow(), media_type="text/event-stream", headers=SSE_HEADERS)


@app.post("/api/chat/{cid}/stop")
async def chat_stop(cid: str):
    run = _running(cid)
    if run is not None:
        run["task"].cancel()
    return {"stopped": run is not None}


def _store_upload(filename: str, mime: str, data: bytes, conv_id: str) -> Dict[str, Any]:
    fid = f"f-up-{uuid.uuid4().hex[:8]}"
    FILE_BLOBS[fid] = (mime or "application/octet-stream", data)
    S["files"].insert(0, {"id": fid, "filename": filename, "mime_type": mime, "size_bytes": len(data),
                          "category": "image" if mime.startswith("image/") else ("audio" if mime.startswith("audio/") else "document"),
                          "description": None, "tags": None, "source": "upload", "source_conversation_id": conv_id,
                          "created_at": iso_now(), "updated_at": iso_now(), "last_accessed": None, "access_count": 0,
                          "download_url": f"/api/files/{fid}/download"})
    return {"file_id": fid, "filename": filename, "mime_type": mime, "size": len(data)}


@app.post("/api/chat")
async def chat(request: Request):
    ctype = request.headers.get("content-type", "")
    uploads: List[Dict[str, Any]] = []
    if "multipart/form-data" in ctype:
        form = await request.form()
        message = str(form.get("message") or "")
        conv_id = form.get("conversation_id") or None
        raw_files = [(f.filename, f.content_type, await f.read()) for f in form.getlist("files") if hasattr(f, "read")]
    else:
        body = await body_json(request)
        message = str(body.get("message") or "")
        conv_id = body.get("conversation_id") or None
        raw_files = []
    if not message and not raw_files:
        return err(400, "Message or files required")

    _, flags = chatscript.build_turn(message, conv_id or "pending")
    if flags.get("status"):
        return err(flags["status"], flags["detail"])

    is_new = conv_id is None or conv_id not in S["conversations"]
    conv_id = conv_id or f"c-new-{uuid.uuid4().hex[:8]}"
    for name, mime, data in raw_files:
        uploads.append(_store_upload(name or "upload", mime or "application/octet-stream", data, conv_id))

    memo = [u for u in uploads if (u["mime_type"] or "").startswith("audio/")]
    if memo and not message.strip():
        message = "What's left on my list for today?"  # the mock "transcript"

    conv = _open_chat(conv_id, message or "Image upload") if is_new else S["conversations"][conv_id]
    if "errand" in message.lower():
        _start_turn(conv, chatscript.build_turn(message, conv_id)[0], asked=message)
        return _follow(RUNS[conv_id])
    _add_message(conv, "user", message, attachments=uploads or None)

    turn, _ = chatscript.build_turn(message, conv_id)
    asked, answer_id = conv["messages"][-1], f"m-{uuid.uuid4().hex[:8]}"

    async def generate():
        PROCESSING.add(conv_id)
        streamed: List[Tuple[float, Dict[str, Any]]] = []
        try:
            yield "data: " + json.dumps({"type": "message_ids", "conversation_id": conv_id,
                                         "user_message_id": asked["id"], "assistant_message_id": answer_id}) + "\n\n"
            if memo:
                yield "data: " + json.dumps({
                    "type": "user_message", "conversation_id": conv_id, "content": message,
                    "attachments": [dict(u, transcript=message) for u in memo]}) + "\n\n"
            for step in turn.steps:
                if step[0] in ("abort", "end"):
                    yield "data: " + json.dumps({"type": "error", "conversation_id": conv_id,
                                                 "message": "mock: the turn failed mid-stream"}) + "\n\n"
                    await asyncio.sleep(0.05)
                    if step[0] == "end":
                        return
                    raise ConnectionAbortedError("mock stream cut (hangup)")
                delay, event = step
                if delay:
                    await asyncio.sleep(delay)
                if event["type"] == "reaction":
                    event = {**event, "message_id": asked["id"]}
                    _react(asked, event["emoji"], "edward", True)
                streamed.append((time.monotonic(), event))
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            PROCESSING.discard(conv_id)
            _keep_answer(conv, streamed, flags.get("ask") if len(streamed) == len(turn.steps) else None, answer_id)

    return StreamingResponse(generate(), media_type="text/event-stream", headers=SSE_HEADERS)


@app.post("/api/chat/simple")
async def chat_simple(request: Request):
    body = await body_json(request)
    turn, _ = chatscript.build_turn(str(body.get("message") or ""), body.get("conversation_id") or "simple")
    return {"response": turn.answer, "conversation_id": body.get("conversation_id") or "simple"}


@app.post("/api/greeting")
async def greeting():
    return {"greeting": S["greeting"]}


@app.get("/api/greeting/stream")
async def greeting_stream():
    async def gen():
        for chunk in chatscript.GREETING_CHUNKS:
            await asyncio.sleep(0.12)
            yield f"data: {json.dumps({'chunk': chunk})}\n\n"
        yield "data: [DONE]\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)


# ---------------------------------------------------------------------------
# Settings, models, usage
# ---------------------------------------------------------------------------

CATALOG = [
    ("claude-sonnet-5-6", "Claude Sonnet 5.6"),
    ("claude-haiku-5-5", "Claude Haiku 5.5"),
]


@app.get("/api/settings")
async def get_settings():
    return S["settings"]


@app.post("/api/settings")
async def post_settings(request: Request):
    body = await body_json(request)
    for k, v in body.items():
        if k in S["settings"] and v is not None:
            S["settings"][k] = v
    return S["settings"]


# The settings page: the backend's own table, over this process's environment
# and an .env in a temp folder. Only the three database toggles are kept here.
os.environ[switches_service.ENV_FILE_ENV] = os.path.join(tempfile.mkdtemp(prefix="edward-mock-"), ".env")
_LISTENING = {"imessage_enabled": True, "email_enabled": True, "gmail_enabled": False}


async def _listening() -> Dict[str, bool]:
    return dict(_LISTENING)


async def _took(_sw: Any) -> None:
    return None


def _says(value: str):
    async def glance() -> str:
        return value

    return glance


switches_service._listening = _listening
switches_service._took = _took
switches_service._SHOWN = {"pursuits": _says("3 open"), "locale": _says("Springfield"), "skills": _says("10 on")}


async def _credit() -> Dict[str, Any]:
    return None  # no monthly grant is set, as on a fresh install


_CHANGES: List[Dict[str, Any]] = []


async def _lately(listening: Any) -> List[Dict[str, Any]]:
    on = listening or _LISTENING
    now = {s.id: switches_service.value_of(s) for s in switches_service.SWITCHES}
    now.update({id: "on" if on[field] else "off" for id, field, _t, _d in switches_service.LISTENERS})
    return switches_service.lately_rows(_CHANGES, now)


def _changed(id: str, was: str, now: Any, by: str, ago_h: float = 0) -> None:
    at = datetime.now(timezone.utc) - timedelta(hours=ago_h)
    _CHANGES.insert(0, {"id": id, "by": by, "at": at.isoformat(), "detail": {"from": was, "to": now}})


_changed("effort_mind", "medium", "high", "edward", 50)
_changed("redraw", "6", "3", "edward", 49)
_changed("listen_mail", "off", "on", "owner", 3)
switches_service._credit = _credit
switches_service._lately = _lately


@app.get("/api/settings/board")
async def settings_board():
    return await switches_service.board()


@app.patch("/api/settings/board")
async def change_setting(request: Request):
    body = await request.json()
    for id, field, _title, _detail in switches_service.LISTENERS:
        if body.get("id") == id:
            was, _LISTENING[field] = _LISTENING[field], str(body.get("value")).lower() in ("true", "on")
            _changed(id, "on" if was else "off", "on" if _LISTENING[field] else "off", "owner")
            page = await switches_service.board()
            section, row = next((s, r) for s in page["sections"] for r in s["rows"] if r["id"] == id)
            return {**row, "section": section["id"], "section_shown": section["shown"], "lately": page["lately"]}
    try:
        was = switches_service.value_of(switches_service.BY_ID[body["id"]])
        out = await switches_service.change(body["id"], body.get("value"))
        _changed(body["id"], was, out["value"], "owner")
        return {**out, "lately": await _lately(None)}
    except switches_service.BadValue as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)


@app.get("/api/settings/models")
async def settings_models():
    entries = [{"id": i, "name": n} for i, n in CATALOG]
    # What each kind of turn runs on (the real endpoint resolves
    # these through mind_service.routing_summary).
    return {"providers": {"anthropic": {"available": True, "models": entries}},
            "models": entries, "provider": "anthropic", "background_model": "claude-haiku-5-5",
            **{k: "claude-sonnet-5-6" for k in ("voice_model", "mind_model", "pulse_model", "chat_model")},
            "mind_effort": "high",
            "mind_efforts": {"manual": "high", "self": "high", "speak": "high", "nightly": "high",
                             "messages": "medium", "mention": "medium", "pursuit": "high", "free": "high"},
            "pulse_effort": "low", "chat_effort": "medium"}


@app.get("/api/settings/fuel")
async def fuel():
    return {"status": "available", "provider": "anthropic", "background_allowed": True, "background_reason": "",
            "calls_last_hour": 64, "claude": S["claude_spend"]}


@app.get("/api/health/spend")
async def health_spend(days: int = 7):
    """Only the ``claude`` block the apps read; ``by_day`` cut to ``days``."""
    claude = dict(S["claude_spend"])
    claude["by_day"] = claude["by_day"][-max(1, min(30, days)):]
    return {"window_days": days, "claude": claude}


@app.get("/api/usage")
async def usage():
    return S["usage"]


# ---------------------------------------------------------------------------
# Today, approvals, signals
# ---------------------------------------------------------------------------


# The fixture events' ``event_metadata`` type (and a tick's kind), as the
# real ``today_service._events`` reads it: Edward's plumbing is never a need
# or a "what I did" row, and the next wake is presence.
MOCK_EVENT_META = {
    "ev-pulse": ("expression_pulse", None), "ev-tick-done": ("mind_wake", None), "ev-parker-check": ("mind_wake", None), "ev-forecast": ("mind_wake", None),
}


def _typed_event(e: Dict[str, Any]) -> Dict[str, Any]:
    t, k = MOCK_EVENT_META.get(e["id"], (None, None))
    return {**e, "type": t, "kind": k}


def today_inputs() -> TodayInputs:
    from services.today_service import did_since

    n = now()
    since = did_since(n, TZ)
    fired = [{"id": e["id"], "description": e["description"], "recurrence_pattern": e["recurrence_pattern"],
              "last_fired_at": e["last_fired_at"], "type": _typed_event(e)["type"]}
             for e in S["events"] if (parse_iso(e.get("last_fired_at")) or datetime.min.replace(tzinfo=UTC)) >= since]
    convs = sorted(S["conversations"].values(), key=lambda c: c["updated_at"], reverse=True)
    actions = []
    for c in S["conversations"].values():
        t = c.get("thought")
        if t and t.get("kind") == "mind_action":
            first = next((m["content"] for m in c["messages"] if m["role"] == "assistant"), "")
            line = next((ln[2:] for ln in first.splitlines() if ln.startswith("- ") and not ln.startswith("- Also")), "")
            actions.append({"ledger_id": t["ledger_id"], "thought_id": c["id"], "title": c["title"],
                            "first_line": line, "at": t["acted_at"]})
    wishes = [w for w in S["wishlist"] if (parse_iso(w["created_at"]) or n) >= n - timedelta(hours=24)]
    return TodayInputs(
        board=S["board"],
        heartbeat=S["heartbeat_events"],
        open_loops=[l for l in S["proactive"]["loops"]],
        events=[_typed_event(e) for e in S["events"] if e.get("status") == "pending"],
        fired_events=fired,
        triage_counts={"total": 47, "noted": 6, "escalated": 4, "handled_by_owner": 3, "dismissed": 34,
                       "latest_at": S["heartbeat_events"][0]["created_at"] if S["heartbeat_events"] else None},
        conversations=[{"id": c["id"], "title": c["title"], "source": c["source"], "updated_at": c["updated_at"]} for c in convs],
        status=S["heartbeat_status"],
        wishes=wishes,
        notes=S["notes"],
        pursuits=S.get("pursuits", []),
        approvals=S["approvals"],
        actions=actions,
        wakes=[w for w in S["mind_log"] if (parse_iso(w["at"]) or n) >= since] or S["mind_log"][:1],
        sessions=[{**x, "asked_by_owner": False} for x in S["agent_sessions"]],
        spent_today=1.84,
    )


# ---------------------------------------------------------------- the widget
#
# The harness served no widget routes at all, so the phone widget could only
# ever draw its empty state here. Edward's real widget is usually in PICTURE
# mode — he writes the HTML, the backend renders it to a PNG, and the widget
# shows that whole — which is exactly the case the app got wrong.
#
# Point EDWARD_MOCK_WIDGET_PNG at a PNG to exercise that path. Without it the
# payload has no picture and the text sections are used, which is the other
# branch worth being able to see.

WIDGET_PNG = os.environ.get("EDWARD_MOCK_WIDGET_PNG", "")


@app.get("/api/widget/token")
async def widget_token():
    return {"token": "harness-widget-token"}


@app.get("/api/widget")
async def widget(token: str = ""):
    state = {
        "title": "Biscuit's 6pm dose",
        "subtitle": "42 min late",
        "sections": [
            {"type": "list", "items": [
                {"label": "Carprofen 100mg"},
                {"label": "Joint chew"},
                {"label": "Missed Mom's text"},
                {"label": "Tell Dad about Sunday"},
            ]},
        ],
        "updated_at": iso_now(),
        "updated_by": "edward",
    }
    if WIDGET_PNG and Path(WIDGET_PNG).exists():
        # Versioned like the real one, so the widget's cache-by-version works.
        stamp = str(int(Path(WIDGET_PNG).stat().st_mtime))
        state["picture"] = {"url": f"/api/widget/picture?v={stamp}", "note": "drawn by Edward"}
        # In picture mode the real Edward leaves these empty on purpose.
        state["title"] = ""
        state["subtitle"] = ""
        state["sections"] = []
    return state


@app.get("/api/widget/picture")
async def widget_picture(token: str = "", v: str = ""):
    if not WIDGET_PNG or not Path(WIDGET_PNG).exists():
        return err(404, "No picture on the widget")
    return Response(content=Path(WIDGET_PNG).read_bytes(), media_type="image/png")


@app.get("/api/today")
async def today():
    return compose_today(today_inputs(), now=now(), tz_name=md.TZ_NAME)


@app.post("/api/today/heartbeat/{eid}/done")
async def today_heartbeat_done(eid: str, request: Request):
    """"Done" on a message or calendar card: its events are stamped seen."""
    ids = {eid, *((await body_json(request)).get("also") or [])}
    rows = [e for e in S["heartbeat_events"] if e["id"] in ids]
    if not any(e["id"] == eid for e in rows):
        return err(404, "Event not found")
    done = 0
    for e in rows:
        if not e.get("notified_at") or e.get("notification_batch_id") == "mind:gave-up":
            e["notified_at"], e["notification_batch_id"] = iso_now(), "owner:done"
            done += 1
    return {"ok": True, "done": done}


@app.post("/api/today/event/{eid}/done")
async def today_event_done(eid: str):
    """"Done" on an upcoming reminder's card: off Today; it still fires."""
    e = next((e for e in S["events"] if e["id"] == eid), None)
    if e is None:
        return err(404, "Event not found")
    e["today_done_at"] = iso_now()
    return {"ok": True}


@app.get("/api/notes")
async def list_notes(hours: float = 24, limit: int = 60):
    n = now()
    rows = [x for x in S["notes"] if (parse_iso(x.get("expires_at")) or n + timedelta(days=1)) > n
            and (parse_iso(x.get("created_at")) or n) >= n - timedelta(hours=hours) and x.get("kind") != "idea"]
    rows.sort(key=lambda x: x["created_at"], reverse=True)
    return {"notes": [{**x, "href": x.get("href") or "/today"} for x in rows[:limit]]}


@app.post("/api/notes/{nid}/dismiss")
async def dismiss_note(nid: str, request: Request):
    """"Done" on a note card: the note and the rest of its card expire now."""
    ids = {nid, *((await body_json(request)).get("also") or [])}
    rows = [x for x in S["notes"] if x["id"] in ids]
    if not any(x["id"] == nid for x in rows):
        return err(404, "Note not found")
    n, dismissed = now(), 0
    for x in rows:
        if (parse_iso(x.get("expires_at")) or n + timedelta(days=1)) > n:
            x["expires_at"] = iso_now()
            dismissed += 1
    return {"ok": True, "dismissed": dismissed}


@app.post("/api/questions/{qid}/answer", status_code=202)
async def answer_question(qid: str, request: Request):
    """Ellis's answer to a question's card (``question_service.answer``): a turn
    in the chat it came from, and the card closed on Today, on its task and in
    the chat. A second tap changes nothing."""
    q = S["questions"].get(qid)
    if q is None:
        return err(404, "I can't find that question any more.")
    body = await body_json(request)
    choice, words, choices = body.get("choice"), str(body.get("text") or "").strip(), q["choices"]
    if choice is not None and not 0 <= choice < len(choices):
        return err(400, "That is not one of the choices.")
    picked = choice if choice is not None else question_card.choice_in(words, choices)
    said = choices[picked]["label"] if picked is not None else words
    if not said:
        return err(400, "An answer needs words or a choice.")
    cid = md.QUESTION_THREADS[qid]
    out = {"conversation_id": cid, "client_message_id": body.get("client_id"), "new_thread": False, "ask": q}
    if q["answer"] and (choice is not None or said == q["answer"]["text"]):
        return {**out, "status": "already_answered", "turn_id": None}
    if q["answer"] is None:
        q["answer"] = {"text": said, "choice": picked, "thread": cid, "at": iso_now()}
        for n in S["notes"]:
            if n["id"] == qid:
                n["resolved"], n["expires_at"] = "answered", iso_now()
        for p in S["pursuits"]:
            if (p.get("waiting_on_owner") or {}).get("id") == qid:
                p["waiting_on_owner"], p["next_check_in"] = None, "now"
                p.setdefault("notes", []).append(f"[{md._stamp(now())}] Ellis: {said} (to “{q['question']}”)")
    conv = S["conversations"].get(cid) or _open_chat(cid, said)
    mine = md.owners_answer(q, words or said, picked)
    _add_message(conv, "user", mine["content"], said=mine["said"])
    return {**out, "status": "running", "turn_id": _start_turn(conv, chatscript.answered(said, cid))}


def approval_public(a: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(a)
    for k in ("created_at", "decided_at"):
        v = a.get(k)
        out[k] = (v.isoformat() + "Z") if isinstance(v, datetime) else v
    return out


@app.get("/api/approvals")
async def list_approvals(status: Optional[str] = None, limit: int = 50):
    rows = [a for a in S["approvals"] if not status or a["status"] == status]
    return {"approvals": [approval_public(a) for a in rows[:limit]]}


@app.get("/api/approvals/{aid}")
async def get_approval(aid: int):
    a = next((a for a in S["approvals"] if a["id"] == aid), None)
    return approval_public(a) if a else err(404, f"no approval #{aid}")


@app.post("/api/approvals/{aid}")
async def decide_approval(aid: int, request: Request):
    body = await body_json(request)
    decision = body.get("decision")
    if decision not in ("approve", "deny"):
        return err(400, "decision must be approve or deny")
    a = next((a for a in S["approvals"] if a["id"] == aid), None)
    if not a:
        return err(404, f"no approval #{aid}")
    if a["status"] != "pending":
        if a["status"] == ("approved" if decision == "approve" else "denied"):
            from services.approvals_service import delivered
            return {**approval_public(a), "already_decided": True,
                    "delivered": a["status"] == "approved" and delivered(a["tool_name"], a.get("result_text"))}
        return err(409, f"approval #{aid} is already {a['status']}")
    a["status"] = "approved" if decision == "approve" else "denied"
    a["decided_at"] = now().replace(tzinfo=None)
    who = (a.get("args") or {}).get("contact") or "them"
    a["result_text"] = (f"iMessage sent to {who} (mock — nothing left this machine)." if decision == "approve"
                        else "Denied by Ellis; not sent.")
    # From the send tool's own reply, like approvals_service.decide.
    from services.approvals_service import delivered
    return {**approval_public(a), "delivered": decision == "approve" and delivered(a["tool_name"], a["result_text"])}


@app.post("/api/signals")
async def post_signal(request: Request):
    body = await body_json(request)
    S["signals"].append({**body, "at": iso_now()})
    return {"id": len(S["signals"]), "kind": body.get("kind")}


@app.get("/api/signals")
async def get_signals(days: int = 7):
    return {"signals": S["signals"]}


@app.post("/api/presence/beacon")
async def presence_beacon(request: Request):
    body = await body_json(request)
    return {"ok": True, "device_id": body.get("device_id"), "state": body.get("state")}


# ---------------------------------------------------------------------------
# The mind, journal
# ---------------------------------------------------------------------------

@app.get("/api/mind/log")
async def mind_log(days: int = 7):
    cutoff = now() - timedelta(days=days)
    return {"days": days, "wakes": [w for w in S["mind_log"] if (parse_iso(w["at"]) or now()) >= cutoff]}


@app.get("/api/mind/recent")
async def mind_recent(limit: int = 20):
    return {"wakes": S["mind_log"][:limit]}


@app.get("/api/mind/intentions")
async def mind_intentions():
    return {"intentions": S["intentions"]}


@app.post("/api/mind/intentions/{mid}/close")
async def close_intention(mid: str):
    if not any(i["id"] == mid for i in S["intentions"]):
        return err(404, "no such intention")
    S["intentions"] = [i for i in S["intentions"] if i["id"] != mid]
    return {"closed": True, "id": mid}


@app.post("/api/mind/wake")
async def mind_wake(request: Request):
    """Like the backend: 202 at once, the wake runs in the
    background (``waking`` in /api/mind/now meanwhile), a press while it runs
    joins it."""
    body = await body_json(request)
    reason = body.get("reason") or "manual"
    if S.get("mind_waking"):
        return JSONResponse(status_code=202, content={"accepted": True, "reason": reason, "joined": True})
    S["mind_waking"] = {"reason": reason, "started_at": md.iso(now().replace(microsecond=0)),
                        "conversation_id": "edward-mind"}
    state = S

    async def _finish():
        await asyncio.sleep(MOCK_WAKE_SECONDS)
        if state is not S:  # /__mock/reset ran meanwhile
            return
        S["counters"]["wake"] += 1
        S["mind_log"].insert(0, md._wake(S["counters"]["wake"], now(), reason, "left_alone",
                                         "Looked because you asked; nothing needs you right now."))
        S["mind_waking"] = None

    asyncio.get_running_loop().create_task(_finish())
    return JSONResponse(status_code=202, content={"accepted": True, "reason": reason, "joined": False})


@app.get("/api/mind/shape")
async def mind_shape():
    """Only the shape he has on; set it with /__mock/mind_now {"wearing": {"shape": {…}}}."""
    return {"wearing": (S.get("mind_now_override") or {}).get("wearing")}


@app.get("/api/mind/now")
async def mind_now():
    """Edward's own live state (backend ``services/wake_state.py``)."""
    override = dict(S.get("mind_now_override") or {})
    preset = override.pop("preset", None)
    if preset == "offline":
        return err(503, "mock: Edward is offline")
    if preset == "missing":
        return err(404, "Not Found")
    body = md.mind_now(S, now())
    try:  # what Today asks of Ellis, the backend's own count
        from services.today_service import needs_count
        body["needs_waiting"] = needs_count(compose_today(today_inputs(), now=now(), tz_name=md.TZ_NAME))
    except Exception:  # noqa: BLE001 — unknown, as the backend degrades it
        body["needs_waiting"] = None
    if preset:
        body = md.merge_mind_now(body, md.mind_now_preset(preset, now()))
    return {**md.merge_mind_now(body, override), "wearing": override.get("wearing"), "moving": override.get("moving")}


@app.get("/api/mind/wake/{turn_id}")
async def mind_one_wake(turn_id: str):
    """One wake by its turn (backend ``services/glance_thought.wake_page``)."""
    set_to = (S.get("wakes") or {}).get(turn_id) or {"state": "gone"}
    live = (S.get("screen_live") or {}).get("thinking") if set_to["state"] == "running" else None
    done = set_to["state"] == "done"
    return {"id": turn_id, "state": set_to["state"], "reason": (live or {}).get("about") or "self",
            "started_at": (live or {}).get("since"), "thinking": live,
            "wake": {"at": iso_now(), "reason": "self", "outcome": "acted", "line": set_to.get("line"),
                     "thought_id": set_to.get("thought_id")} if done else None}


@app.post("/__mock/wake")
async def mock_wake(request: Request):
    body = await body_json(request)
    S.setdefault("wakes", {})[body["id"]] = {"state": "gone", **body}
    return {"ok": True}


@app.post("/api/mind/thoughts/seen")
async def mind_thoughts_seen(request: Request):
    """Rows Ellis has had on screen stop being "new" (clears the mark)."""
    ids = (await body_json(request)).get("ids") or []
    seen = 0
    for cid in ids:
        c = S.get("conversations", {}).get(cid)
        if c and c.get("notified_user") and c.get("source") in md.EDWARD_OWN_SOURCES:
            c["notified_user"] = False
            seen += 1
    return {"seen": seen}


@app.get("/api/app/layer")
async def app_layer(have: str = ""):
    """Edward's changes to the app: the files in $EDWARD_HARNESS_APP_LAYER,
    read by the backend's own code; nothing without it."""
    import os
    root = os.environ.get("EDWARD_HARNESS_APP_LAYER")
    if not root:
        return {"version": "none", "items": []}
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
    from services import app_layer as real
    now = real.layer(Path(root))
    return {"version": now["version"]} if have == now["version"] else now


@app.get("/api/made")
async def made():
    """The small pages he made: one today, one from weeks ago (the
    app lists today's under What I did, the rest behind one line)."""
    return {"widgets": [{k: w[k] for k in ("name", "title", "modified_at", "size")} for w in S["made"]]}


@app.get("/api/made/{name}.html")
async def made_page(name: str):
    w = next((w for w in S["made"] if w["name"] == name), None)
    if w is None:
        return err(404, "Not Found")
    scheme = f"<style>:root{{color-scheme:{w['scheme']}}}</style>" if w.get("scheme") else ""
    return HTMLResponse(f"<!doctype html><title>{w['title']}</title><meta name=viewport content='width=device-width'>"
                        f"{scheme}<body style='font:17px -apple-system;padding:24px'><h2>{w['title']}</h2>"
                        f"<p>{w['text']}</p>")


@app.delete("/api/made/{name}.html")
async def made_delete(name: str):
    before = len(S["made"])
    S["made"] = [w for w in S["made"] if w["name"] != name]
    return {"ok": True} if len(S["made"]) < before else err(404, "Not Found")


@app.post("/__mock/mind_now")
async def mock_mind_now(request: Request):
    """Override /api/mind/now for UI testing: ``{"preset": <name>}`` (one of
    ``md.MIND_NOW_PRESETS``) and/or any top-level field (``quota`` / ``hands``
    merge key by key). ``{"clear": true}`` (or /__mock/reset) removes it."""
    body = await body_json(request)
    if body.pop("clear", False):
        S["mind_now_override"] = {}
    preset = body.get("preset")
    if preset is not None and preset not in md.MIND_NOW_PRESETS:
        return err(400, f"unknown preset {preset!r}; expected one of {list(md.MIND_NOW_PRESETS)}")
    S["mind_now_override"] = {**(S.get("mind_now_override") or {}), **body}
    return {"ok": True, "override": S["mind_now_override"]}


@app.get("/api/journal/week")
async def journal_week():
    return S["journal"]


# ---------------------------------------------------------------------------
# The flow: GET /api/flow, one record, and asking about it
# ---------------------------------------------------------------------------

_FLOW_LONG_LIVED = ("edward-mind", "edward-surfaces", "edward-research", "edward-free-time")
_FLOW_WHY = {"messages": "A message came in", "mention": "Someone asked me", "self": "A follow-up I set myself",
             "nightly": "The nightly look back", "speak": "Something I noticed", "manual": "You asked me to look"}


def _flow_item(ref: str, kind: str, who: str, title: str, at: str, line: Optional[str] = None, **more: Any) -> Dict[str, Any]:
    return {"ref": ref, "kind": kind, "who": who, "title": title, "line": line or None, "at": at, "conversation_id": None,
            "source": None, "channel": None, "is_new": False, "reached": None, "live": False, "journal": False, **more}


def _flow_items() -> List[Dict[str, Any]]:
    out = []
    for c in S["conversations"].values():
        if c["id"] in _FLOW_LONG_LIVED:
            continue
        p = conv_public(c)
        own, asked, t = (c.get("source") or "user") not in YOURS, p.get("asked_in"), p.get("thought")
        kind, who = ("own", "On my own") if own else ("other", f"{asked['name']} and me") if asked and asked.get("name") \
            else ("mine", "You and me")
        out.append(_flow_item(f"chat:{c['id']}", kind, who, re.sub(r"^iMessage: ", "", c["title"]), sort_key(c), p.get("preview"),
                              conversation_id=c["id"], source=c.get("source"), channel=c.get("channel"),
                              is_new=bool(own and c.get("notified_user")), reached=(t or {}).get("reached"), journal=bool(t)))
    for w in S["mind_log"]:
        if w.get("thought_id") or w["source"] == "surfaces" or w["outcome"] not in ("acted", "left_alone"):
            continue
        out.append(_flow_item(f"wake:{w['id']}", "own" if w["outcome"] == "acted" else "rest", "On my own", w["note"].split(". ")[0],
                              w["at"], _FLOW_WHY.get(w["source"], "Time to myself")))
    for p in S.get("pursuits", []):
        out.append(_flow_item(f"errand:{p['id']}", "errand", "An errand for you", p["title"],
                              p.get("closed_at") or p.get("last_check_at") or p["created_at"], p.get("result") or p.get("goal")))
    for c in S["calls"]:
        name = c.get("who") or c.get("to_name") or c.get("name")
        whom = name or "(555) 010-0142"
        out.append(_flow_item(f"call:{c['id']}", "other", f"{name or 'Someone else'} and me",
                              f"{whom} rang me" if c.get("direction") == "inbound" else f"I called {whom}",
                              c["created_at"], c.get("summary") or c.get("goal"), channel="phone"))
    for i in out:
        i["type"] = {"mine": "chat", "rest": "quiet", "errand": "request", "other": "people"}.get(i["kind"]) \
            or ("did" if i["reached"] or i["ref"].startswith("wake:") else "thought")
        i["story"], i["sorting"] = None, False
    out.sort(key=lambda i: i["at"], reverse=True)
    for n, (words, title, icon, line) in enumerate(_STORIES):
        its = [i for i in out if i["kind"] != "rest" and re.search(words, f"{i['title']} {i['line']}", re.I) and not i["story"]]
        for i in its:
            i["sorting"] = False
            i["story"] = {"id": f"s{n}", "title": title, "icon": icon, "hue": n % 5, "line": line, "at": its[0]["at"], "count": len(its)}
    for i in [i for i in out if i["kind"] != "rest"][:1]:  # the last moment: he is still sorting it
        i["story"], i["sorting"] = None, True
    return out


# What Edward made of them (backend: story_service): invented, by a word in the record.
_STORIES = (("cabin|pine lake", "Cabin weekend", "tent", "Saturday works for everyone. The cabin is held until Friday."),
            ("biscuit|vet", "Biscuit's vet visit", "paw", "Booked for Tuesday at 10:30 am."),
            ("dishwasher|mixer|price", "Things I'm shopping for", "shopping", "Two are close to your price."),
            ("pharmacy|refill|prescription", "Your prescription", "medicine", "Ready to pick up after 4."),
            ("bug|code|deploy|label|release", "Fixing myself", "tools", "One fix is live, one is being tested."),
            # A story of one is a card too, under its own name.
            ("chair", "A chair for the window", "home", "Found one under your price. Pickup is up to you."),
            ("jordan", "Sunday with Jordan", "food", "A reply is ready for you to send."),
            ("birthday", "Rowan's birthday", "gift", "Dinner for two on the 14th. Pick a time."),
            ("fence", "The back fence", "tools", "Two quotes are in. One question for you."),
            ("parker", "Parker's question", "people", "Answered: Saturday is still on."))


@app.get("/api/flow/story/{story_id}")
async def flow_story(story_id: str):
    its = [i for i in _flow_items() if (i["story"] or {}).get("id") == story_id]
    return {**its[0]["story"], "items": its} if its else err(404, "Edward has no such story")


@app.get("/api/display/stories")
async def display_stories():
    seen = {i["story"]["id"]: i["story"] for i in reversed(_flow_items()) if i["story"]}
    return {"stories": sorted(seen.values(), key=lambda s: s["at"], reverse=True)[:8]}


@app.get("/api/flow")
async def flow(show: str = "all", q: str = "", before: Optional[str] = None, limit: int = 40, types: str = ""):
    kinds = {"mine": ("mine",), "own": ("own", "rest"), "errands": ("errand",), "others": ("other",), "solo": ("own", "rest", "errand")}.get(show)
    every = _flow_items()
    only = [t for t in types.split(",") if t]
    rows = [i for i in every if (not kinds or i["kind"] in kinds) and (not only or i["type"] in only)
            and all(w in f"{i['title']} {i['line']}".lower() for w in q.lower().split())]
    start = int(before or 0)
    live = (S.get("mind_waking") or {}) if not (before or q) and show in ("all", "own", "solo") and (not only or "thought" in only) else {}
    page = rows[start: start + limit]
    if live:
        page.insert(0, _flow_item("wake:now", "own", "Now", _FLOW_WHY.get(live["reason"], "Time to myself"), live["started_at"],
                                  "Looking at what came in since this morning", live=True, type="thought", story=None))
    return {"items": page, "next": str(start + limit) if start + limit < len(rows) else None}


@app.get("/api/flow/{kind}/{record_id}")
async def flow_record(kind: str, record_id: str):
    ref = f"{kind}:{record_id}"
    live = ref == "wake:now" and S.get("mind_waking")
    item = (await flow(before=None))["items"][0] if live else next((i for i in _flow_items() if i["ref"] == ref), None)
    if item is None:
        return err(404, "Edward has no record of that")
    meta: Dict[str, Any] = {"model": None, "seconds": None, "cost_usd": None, "tools": []}
    more: Dict[str, Any] = {"started": None, "blocks": [], "can_ask": False, "connected": []}
    if kind == "wake":
        w = next((w for w in S["mind_log"] if str(w["id"]) == record_id), None)
        more = {"started": item["line"], "can_ask": not live,
                "connected": [{"ref": "chat:c-cabin-weekend", "title": "Cabin weekend at Pine Lake"}],
                "blocks": [
                    {"type": "thought", "heading": "Reading what came in", "text":
                     "Two messages since I last looked. One is a joke between friends, and the other already has an answer."},
                    {"type": "thought", "heading": "Is there anything here for you?", "text":
                     "The rain on Friday matters more than either of them. " + "You planned to stain the fence that afternoon, "
                     "and the stain needs a dry day before and a dry day after. Saturday and Sunday are both clear. " * 3},
                ] + ([] if live else [{"type": "did", "text": "Moved the fence reminder to Saturday, 9:00 am"},
                                      {"type": "decided", "text": w["note"]}])}
        if w:
            meta = {"model": "claude-sonnet-5-6", "seconds": 74, "cost_usd": 0.031,
                    "tools": [{"name": t, "times": 1, "failed": 0} for t in w["tools"]] or [{"name": "messages", "times": 2, "failed": 0}]}
    elif kind == "errand":
        p = next(p for p in S["pursuits"] if str(p["id"]) == record_id)
        more["blocks"] = [{"type": "goal", "text": p.get("goal") or p["title"]}] + [
            {"type": "did", "text": n.get("text") if isinstance(n, dict) else str(n)} for n in (p.get("notes") or [])[-6:]]
    elif kind == "call":
        c = next(c for c in S["calls"] if str(c["id"]) == record_id)
        more["blocks"] = [{"type": "said", "me": ln.get("role") == "edward", "who": "Me" if ln.get("role") == "edward" else c.get("name") or "Them",
                           "text": ln.get("text") or ""} for ln in (c.get("transcript") or [])]
    return {**item, **more, "meta": meta}


@app.post("/api/flow/wake/{record_id}/ask")
async def flow_ask(record_id: str):
    w = next((w for w in S["mind_log"] if str(w["id"]) == record_id), None)
    if w is None:
        return err(404, "Edward has no record of that")
    cid = f"wake-{record_id}"
    if cid not in S["conversations"]:
        S["conversations"][cid] = md._conv(cid, w["note"].split(". ")[0], "edward_thought", now(), [md._a(w["note"])],
                                           thought={**md._thought(w["id"], w["source"], now(), False), "rested": w["outcome"] == "left_alone"})
        w["thought_id"] = cid
    return {"conversation_id": cid}


# ---------------------------------------------------------------------------
# Memories, documents, provenance, forget
# ---------------------------------------------------------------------------

def memory_page(rows: List[Dict[str, Any]], limit: int, offset: int) -> Dict[str, Any]:
    return {"memories": rows[offset: offset + limit], "stats": md.memory_stats(S["memories"]),
            "pagination": {"limit": limit, "offset": offset, "total": len(rows)}}


@app.get("/api/memories")
async def search_memories(query: Optional[str] = None, memory_type: Optional[str] = None,
                          min_importance: Optional[float] = None, temporal_nature: Optional[str] = None,
                          tier: Optional[str] = None, limit: int = 50, offset: int = 0):
    rows = list(S["memories"])
    if query:
        words = [w for w in query.lower().split() if w]
        scored = []
        for m in rows:
            hits = sum(1 for w in words if w in m["content"].lower())
            if hits:
                scored.append(dict(m, score=round(0.55 + 0.4 * hits / len(words), 3)))
        rows = sorted(scored, key=lambda m: m["score"], reverse=True)
    if memory_type:
        rows = [m for m in rows if m["memory_type"] == memory_type]
    if min_importance is not None:
        rows = [m for m in rows if m["importance"] >= min_importance]
    if temporal_nature:
        rows = [m for m in rows if m["temporal_nature"] == temporal_nature]
    if tier:
        rows = [m for m in rows if m["tier"] == tier]
    return memory_page(rows, limit, offset)


@app.get("/api/debug/memories")
async def debug_memories(limit: int = 50, offset: int = 0):
    return memory_page(list(S["memories"]), limit, offset)


@app.get("/api/debug/memories/stats")
async def debug_memory_stats():
    return md.memory_stats(S["memories"])


@app.get("/api/memories/context")
async def memory_context(chat_id: Optional[str] = None, limit: int = 2):
    conv = next((c for c in S["conversations"].values() if c.get("chat_identifier") == chat_id), None)
    name = (conv["title"].replace("iMessage: ", "") if conv else None)
    mems = [m for m in S["memories"] if name and name.lower() in m["content"].lower()][:limit]
    return {"contact_name": name, "memories": [{k: m[k] for k in ("id", "content", "memory_type", "importance")} for m in mems]}


@app.get("/api/memories/{mid}")
async def get_memory(mid: str):
    # One memory by id (routers/memories.get_memory): MemoryBrowser opens a
    # deep link past the page.
    m = next((m for m in S["memories"] if m["id"] == mid), None)
    return dict(m) if m else err(404, "Memory not found")


@app.get("/api/memories/{mid}/provenance")
async def memory_provenance(mid: str):
    m = next((m for m in S["memories"] if m["id"] == mid), None)
    if not m:
        return err(404, "Memory not found")
    conv = S["conversations"].get(m.get("source_conversation_id") or "")
    chat = None
    if conv and conv.get("chat_identifier"):
        chat = {"chat_identifier": conv["chat_identifier"], "chat_name": conv["title"].replace("iMessage: ", ""),
                "is_group": conv["chat_identifier"].startswith("chat")}
    ref: Dict[str, Any] = {"kind": "remember" if m["origin"] in ("thought", "did") else "extraction",
                           "turn_source": "mind" if m["origin"] in ("thought", "did") else "chat"}
    if m["origin"] == "read" and chat:
        ref.update(event_ids=["hb-8839"], rowids=[418221])
    if m["reinforcement_count"] > 2:
        ref["also"] = [{"at": md.iso(md.ago(days=i))} for i in range(1, min(4, m["reinforcement_count"]))]
    return {
        "memory": {"id": m["id"], "content": m["content"], "origin": m["origin"], "about": m["about"],
                   "source_type": "conversation" if conv else "unknown", "created_at": m["created_at"],
                   "source_conversation_id": m.get("source_conversation_id"), "confidence": 0.6 if m["origin"] == "thought" else 0.9,
                   "tier": m["tier"], "reinforcement_count": m["reinforcement_count"]},
        "conversation": ({"id": conv["id"], "title": conv["title"], "source": conv["source"], "channel": conv["channel"]}
                         if conv else None),
        "chat": chat,
        "contact": None,
        "fold": None,
        "source_ref": ref,
        "summary": f"Stored {m['created_at'][:10]} from {'“' + conv['title'] + '”' if conv else 'no recorded conversation'}.",
    }


FORGET_PLANS: Dict[str, Dict[str, Any]] = {}


@app.post("/api/memories/forget")
async def memories_forget(request: Request):
    body = await body_json(request)
    subject = (body.get("subject") or "").strip()
    if not subject:
        return err(400, "subject is required")
    if not body.get("confirm"):
        terms = [subject] + ([subject.split()[0]] if " " in subject else [])
        pat = re.compile(r"\b" + re.escape(subject.lower()) + r"\b")
        mems = [{"id": m["id"], "content": m["content"], "why": f"mentions “{subject}”"}
                for m in S["memories"] if pat.search(m["content"].lower())]
        docs = [{"id": d["id"], "title": d["title"], "why": f"mentions “{subject}”"}
                for d in S["documents"] if pat.search((d["title"] + " " + d["content"]).lower()) and d["title"] != "Edward: state"]
        protected = [{"id": d["id"], "title": d["title"], "why": "the state document is never deleted"}
                     for d in S["documents"] if d["title"] == "Edward: state" and pat.search(d["content"].lower())]
        convs = [c["title"] for c in S["conversations"].values()
                 if any(pat.search((mm.get("content") or "").lower()) for mm in c["messages"])]
        plan = {"id": f"plan-{uuid.uuid4().hex[:8]}", "subject": subject, "terms": terms, "memories": mems,
                "documents": docs, "protected_documents": protected,
                "related": {"enrichments": len(mems) * 2,
                            "entity_mentions": len(mems), "entities": 1 if mems else 0},
                "conversations": {"count": len(convs), "titles": convs[:5]}}
        FORGET_PLANS[plan["id"]] = plan
        return {"plan": plan}
    plan = FORGET_PLANS.get(body.get("plan_id") or "")
    if not plan:
        return err(409, "That preview has expired; preview again.")
    ids = {m["id"] for m in plan["memories"]}
    S["memories"] = [m for m in S["memories"] if m["id"] not in ids]
    ndocs = 0
    if body.get("include_documents"):
        dids = {d["id"] for d in plan["documents"]}
        ndocs = len(dids)
        S["documents"] = [d for d in S["documents"] if d["id"] not in dids]
    return {"result": {"subject": plan["subject"], "plan_id": plan["id"],
                       "deleted": dict(plan["related"], memories=len(ids), documents=ndocs),
                       "still_matching": {"memories": 0, "documents": 0 if body.get("include_documents") else len(plan["documents"])},
                       "protected_documents": [d["title"] for d in plan["protected_documents"]],
                       "conversations_mentioning": plan["conversations"]["count"]}}


@app.patch("/api/memories/{mid}")
async def patch_memory(mid: str, request: Request):
    m = next((m for m in S["memories"] if m["id"] == mid), None)
    if not m:
        return err(404, "Memory not found")
    body = await body_json(request)
    for k in ("content", "memory_type", "importance"):
        if body.get(k) is not None:
            m[k] = body[k]
    m["updated_at"] = iso_now()
    return m


@app.delete("/api/memories/{mid}")
async def delete_memory(mid: str):
    before = len(S["memories"])
    S["memories"] = [m for m in S["memories"] if m["id"] != mid]
    if len(S["memories"]) == before:
        return err(404, "Memory not found")
    return {"status": "deleted", "id": mid}


def doc_stats() -> Dict[str, Any]:
    by_tag: Dict[str, int] = {}
    for d in S["documents"]:
        for t in (d.get("tags") or "").split(","):
            if t.strip():
                by_tag[t.strip()] = by_tag.get(t.strip(), 0) + 1
    return {"total": len(S["documents"]), "by_tag": by_tag}


@app.get("/api/documents")
async def search_documents(query: Optional[str] = None, tags: Optional[str] = None, limit: int = 50, offset: int = 0):
    rows = sorted(S["documents"], key=lambda d: d["updated_at"], reverse=True)
    if query:
        q = query.lower()
        rows = [dict(d, score=0.8) for d in rows if q in d["title"].lower() or q in d["content"].lower()]
    if tags:
        want = {t.strip() for t in tags.split(",") if t.strip()}
        rows = [d for d in rows if want & {t.strip() for t in (d.get("tags") or "").split(",")}]
    return {"documents": rows[offset: offset + limit], "stats": doc_stats(),
            "pagination": {"limit": limit, "offset": offset, "total": len(rows)}}


@app.post("/api/documents")
async def create_document(request: Request):
    body = await body_json(request)
    d = md._doc(f"d-{uuid.uuid4().hex[:8]}", body.get("title") or "Untitled", body.get("content") or "",
                body.get("tags") or "", created=now())
    S["documents"].insert(0, d)
    return d


@app.get("/api/documents/{did}")
async def get_document(did: str):
    d = next((d for d in S["documents"] if d["id"] == did), None)
    return d if d else err(404, "Document not found")


@app.patch("/api/documents/{did}")
async def patch_document(did: str, request: Request):
    d = next((d for d in S["documents"] if d["id"] == did), None)
    if not d:
        return err(404, "Document not found")
    body = await body_json(request)
    for k in ("title", "content", "tags"):
        if body.get(k) is not None:
            d[k] = body[k]
    d["updated_at"] = iso_now()
    return d


@app.delete("/api/documents/{did}")
async def delete_document(did: str):
    S["documents"] = [d for d in S["documents"] if d["id"] != did]
    return {"status": "deleted", "id": did}


# ---------------------------------------------------------------------------
# Events, files, databases
# ---------------------------------------------------------------------------

def event_public(e: Dict[str, Any]) -> Dict[str, Any]:
    """An event as GET /api/events returns it: with its
    ``event_metadata`` (parsed) and ``event_type``."""
    t, k = MOCK_EVENT_META.get(e["id"], (None, None))
    meta = e.get("event_metadata")
    if meta is None and t:
        meta = {"type": t, **({"kind": k} if k else {})}
        if t == "mind_wake":
            meta["why"] = e["description"]
    if meta is None and str(e["id"]).startswith("ev-goal-"):
        meta = {"type": "mind_wake", "goal_document_id": e["id"][len("ev-goal-"):], "check_in": "weekly"}
    return {**e, "event_metadata": meta, "event_type": (meta or {}).get("type")}


@app.get("/api/events")
async def list_events(status: Optional[str] = None, sort_order: str = "asc", search: Optional[str] = None, limit: int = 100):
    rows = [e for e in S["events"] if not status or e["status"] == status]
    if search:
        rows = [e for e in rows if search.lower() in e["description"].lower()]
    rows.sort(key=lambda e: e["next_fire_at"] or "", reverse=(sort_order == "desc"))
    return [event_public(e) for e in rows[:limit]]


@app.post("/api/events")
async def create_event(request: Request):
    body = await body_json(request)
    e = md._ev(f"ev-{uuid.uuid4().hex[:8]}", body.get("description") or "Scheduled",
               parse_iso(body.get("scheduled_at")) or now() + timedelta(hours=1),
               recurrence=body.get("recurrence_pattern"), created_by="user")
    S["events"].append(e)
    return e


@app.get("/api/events/{eid}")
async def get_event(eid: str):
    e = next((e for e in S["events"] if e["id"] == eid), None)
    return event_public(e) if e else err(404, "Event not found")


@app.patch("/api/events/{eid}")
async def patch_event(eid: str, request: Request):
    e = next((e for e in S["events"] if e["id"] == eid), None)
    if not e:
        return err(404, "Event not found")
    body = await body_json(request)
    for k in ("status", "description", "next_fire_at", "recurrence_pattern"):
        if k in body:
            e[k] = body[k]
    e["updated_at"] = iso_now()
    if e["status"] == "cancelled":  # cancelling the wake retires what it watched
        S["intentions"] = [i for i in S["intentions"] if i["event_id"] != eid]
    return e


@app.delete("/api/events/{eid}")
async def delete_event(eid: str):
    S["events"] = [e for e in S["events"] if e["id"] != eid]
    return {"status": "deleted"}


@app.get("/api/files")
async def list_files(category: Optional[str] = None, source: Optional[str] = None, limit: int = 10, offset: int = 0):
    rows = [f for f in S["files"] if (not category or f["category"] == category) and (not source or f["source"] == source)]
    return {"files": rows[offset: offset + limit], "pagination": {"limit": limit, "offset": offset, "total": len(rows)}}


@app.get("/api/files/{fid}")
async def get_file(fid: str):
    f = next((f for f in S["files"] if f["id"] == fid), None)
    return f if f else err(404, "File not found")


@app.patch("/api/files/{fid}")
async def patch_file(fid: str, request: Request):
    f = next((f for f in S["files"] if f["id"] == fid), None)
    if not f:
        return err(404, "File not found")
    body = await body_json(request)
    for k in ("description", "tags", "category"):
        if k in body:
            f[k] = body[k]
    return f


@app.delete("/api/files/{fid}")
async def delete_file(fid: str):
    S["files"] = [f for f in S["files"] if f["id"] != fid]
    return {"status": "deleted", "id": fid}


def svg_art(label: str, hue: int, w: int = 1200, h: int = 800) -> bytes:
    h2 = (hue + 40) % 360
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="hsl({hue},45%,38%)"/><stop offset="1" stop-color="hsl({h2},55%,18%)"/></linearGradient></defs>'
            f'<rect width="100%" height="100%" fill="url(#g)"/>'
            f'<circle cx="{w * 0.72:.0f}" cy="{h * 0.3:.0f}" r="{h * 0.16:.0f}" fill="hsla({h2},80%,85%,.35)"/>'
            f'<text x="48" y="{h - 56}" font-family="-apple-system,Helvetica,sans-serif" font-size="{h // 16}" '
            f'fill="rgba(255,255,255,.85)">{label}</text></svg>').encode()


def tiny_wav(seconds: float = 1.2, rate: int = 8000) -> bytes:
    n = int(seconds * rate)
    samples = b"".join(struct.pack("<h", int(1200 * math.sin(2 * math.pi * 220 * i / rate) * (1 - i / n))) for i in range(n))
    return (b"RIFF" + struct.pack("<I", 36 + len(samples)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", len(samples)) + samples)


def file_body(fid: str) -> tuple:
    if fid in FILE_BLOBS:
        return FILE_BLOBS[fid]
    f = next((f for f in S["files"] if f["id"] == fid), None)
    mime = (f or {}).get("mime_type", "text/plain")
    name = (f or {}).get("filename", fid)
    if mime.startswith("image/"):
        return "image/svg+xml", svg_art(name, abs(hash(fid)) % 360)
    if mime.startswith("audio/"):
        return "audio/wav", tiny_wav()
    if mime == "text/csv":
        return mime, b"item,estimate\ncabin,412\ngas,38\ngroceries,120\nkayaks,70\ndinner,95\n"
    if mime == "application/pdf":
        return mime, b"%PDF-1.1\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    return "text/plain; charset=utf-8", f"# {name}\n\n(mock file content)\n".encode()


@app.get("/api/files/{fid}/download")
async def download_file(fid: str):
    mime, data = file_body(fid)
    return Response(content=data, media_type=mime)


@app.get("/api/databases")
async def list_databases():
    return S["databases"]["dbs"]


@app.get("/api/databases/{name}")
async def get_database(name: str):
    d = next((d for d in S["databases"]["dbs"] if d["name"] == name), None)
    return dict(d, tables=S["databases"]["tables"].get(name, [])) if d else err(404, "Database not found")


@app.delete("/api/databases/{name}")
async def delete_database(name: str):
    S["databases"]["dbs"] = [d for d in S["databases"]["dbs"] if d["name"] != name]
    return {"status": "deleted", "name": name}


@app.get("/api/databases/{name}/tables")
async def database_tables(name: str):
    return S["databases"]["tables"].get(name, [])


@app.get("/api/databases/{name}/tables/{table}/columns")
async def database_columns(name: str, table: str):
    return S["databases"]["columns"].get((name, table), [])


# ---------------------------------------------------------------------------
# Skills, custom MCP, voice, gmail, alexa, push, wishlist
# ---------------------------------------------------------------------------

@app.get("/api/skills")
async def get_skills():
    return {"skills": S["skills"], "last_reload": md.iso(md.ago(hours=26))}


@app.patch("/api/skills/{sid}")
async def set_skill(sid: str, request: Request):
    body = await body_json(request)
    s = next((s for s in S["skills"] if s["id"] == sid), None)
    if not s:
        return err(404, "Skill not found")
    s["enabled"] = bool(body.get("enabled"))
    s["status"] = "connected" if s["enabled"] else "disabled"
    s["status_message"] = None
    return s


@app.post("/api/skills/reload")
async def reload_skills():
    await asyncio.sleep(0.6)
    return {"skills": S["skills"], "last_reload": iso_now()}


@app.get("/api/custom-mcp")
async def custom_mcp():
    return {"servers": S["custom_mcp"]}


@app.patch("/api/custom-mcp/{sid}")
async def custom_mcp_patch(sid: str, request: Request):
    body = await body_json(request)
    s = next((s for s in S["custom_mcp"] if s["id"] == sid), None)
    if not s:
        return err(404, "Server not found")
    s["enabled"] = bool(body.get("enabled"))
    s["status"] = "connected" if s["enabled"] else "disabled"
    return s


@app.post("/api/custom-mcp/{sid}/restart")
async def custom_mcp_restart(sid: str):
    s = next((s for s in S["custom_mcp"] if s["id"] == sid), None)
    if not s:
        return err(404, "Server not found")
    await asyncio.sleep(0.8)
    return s


@app.delete("/api/custom-mcp/{sid}")
async def custom_mcp_delete(sid: str):
    S["custom_mcp"] = [s for s in S["custom_mcp"] if s["id"] != sid]
    return {"status": "removed", "server_id": sid}


@app.get("/api/voice/status")
async def voice_status():
    return {"enabled": True, "status": "connected", "status_message": "ElevenLabs ready (mock)",
            "metadata": {"voice_id": "mock-voice"}}


@app.post("/api/voice/transcribe")
async def voice_transcribe():
    await asyncio.sleep(0.5)
    return {"text": "What's left on my list for today?", "language": "en"}


@app.post("/api/voice/synthesize")
async def voice_synthesize():
    return Response(content=tiny_wav(0.6), media_type="audio/wav")


@app.get("/api/gmail/status")
async def gmail_status():
    return {"configured": True, "email_address": "owner@example.com", "token_valid": True}


@app.get("/api/gmail/oauth/url")
async def gmail_oauth_url():
    return {"url": "http://localhost:3100/settings/gmail?mock_oauth=1"}


@app.post("/api/gmail/disconnect")
async def gmail_disconnect():
    return {"status": "disconnected"}


@app.get("/api/alexa/status")
async def alexa_status():
    return {"outbound": {"configured": True, "healthy": True, "ha_url": "http://homeassistant.local:8123", "device_count": 2},
            "inbound": {"configured": False, "skill_id": ""},
            "devices": [{"entity_id": "media_player.kitchen_echo", "friendly_name": "Kitchen Echo", "state": "idle"},
                        {"entity_id": "media_player.office_echo", "friendly_name": "Office Echo", "state": "idle"}],
            "recent_announcements": [{"id": "an-1", "message": "Biscuit's meds are due", "device": "Kitchen Echo",
                                      "timestamp": md.iso(md.ago(days=1, hours=1)), "success": True}]}


@app.post("/api/alexa/test")
async def alexa_test():
    await asyncio.sleep(0.4)
    return {"success": True, "message": "Announced on Kitchen Echo (mock)"}


VAPID = "BDummyMockVapidKeyForHarness0000000000000000000000000000000000000000000000000000000000"


@app.get("/api/push/status")
async def push_status():
    return {"configured": True, "subscriptionCount": 2, "vapidPublicKey": VAPID}


@app.get("/api/push/vapid-key")
async def push_vapid():
    return {"vapidPublicKey": VAPID}


@app.post("/api/push/subscribe")
@app.post("/api/push/unsubscribe")
@app.post("/api/push/snooze")
async def push_ok(request: Request):
    return {"ok": True, "status": "ok"}


@app.post("/api/push/ack")
async def push_ack(request: Request):
    lid = (await body_json(request)).get("ledger_id")
    if lid:
        S.setdefault("push_opened", {}).setdefault(lid, iso_now())
    return {"acked": True, "opened": True}


@app.post("/api/push/test")
async def push_test():
    return {"ok": True, "sent": 2, "failed": 0, "message": "Test notification sent (mock — nothing left this machine)"}


@app.get("/api/push/log")
async def push_log():
    opened = S.get("push_opened", {})
    rows = [
        # His lock-screen card updating itself: most of the real ledger.
        {"id": "p-774", "source": "live:working", "title": "Working on it", "body": "", "url": "/chat?c=c-cabin-weekend",
         "sent_at": md.iso(md.ago(minutes=20)), "opened_at": None, "snoozed_until": None},
        {"id": "p-771", "source": "mind", "title": "Dog food is on the porch — rain in 20 min", "body": "", "url": "/chat?c=t-push-package",
         "sent_at": md.iso(md.ago(hours=4)), "opened_at": md.iso(md.ago(hours=3, minutes=55)), "snoozed_until": None},
        {"id": "p-768", "source": "approval", "title": "Send Jordan \"Sunday works for us\"?", "body": "", "url": "/today",
         "sent_at": md.iso(md.ago(hours=1, minutes=2)), "opened_at": None, "snoozed_until": None},
        {"id": "p-760", "source": "spend", "title": "I've used $4 of today's $5", "body": "", "url": "/settings/usage",
         "sent_at": md.iso(md.ago(days=1, hours=2)), "opened_at": None, "snoozed_until": None},
        {"id": "p-752", "source": "voice_handoff", "title": "Done: the cabin packing list is in Documents", "body": "", "url": "/chat?c=c-cabin-weekend",
         "sent_at": md.iso(md.ago(days=2, hours=5)), "opened_at": md.iso(md.ago(days=2, hours=4)), "snoozed_until": None},
    ]
    return {"pushes": [{**r, "opened_at": r["opened_at"] or opened.get(r["id"])} for r in rows]}


@app.get("/api/wishlist")
async def get_wishlist(status: Optional[str] = None):
    return {"items": [w for w in S["wishlist"] if not status or w["status"] == status]}


@app.post("/api/wishlist")
async def create_wish(request: Request):
    body = await body_json(request)
    if not (body.get("title") or "").strip():
        return err(400, "title is required")
    w = {"id": f"wish-{uuid.uuid4().hex[:6]}", "title": body["title"], "why": body.get("why") or "",
         "detail": body.get("detail"), "status": "open", "priority": body.get("priority") or 2, "source": "owner",
         "conversation_id": None, "times_wanted": 1, "created_at": iso_now(), "updated_at": iso_now()}
    S["wishlist"].insert(0, w)
    return w


@app.patch("/api/wishlist/{wid}")
async def patch_wish(wid: str, request: Request):
    w = next((w for w in S["wishlist"] if w["id"] == wid), None)
    if not w:
        return err(404, "Wish not found")
    body = await body_json(request)
    for k in ("status", "title", "why", "detail", "priority"):
        if k in body:
            w[k] = body[k]
    w["updated_at"] = iso_now()
    return w


@app.delete("/api/wishlist/{wid}")
async def delete_wish(wid: str):
    S["wishlist"] = [w for w in S["wishlist"] if w["id"] != wid]
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Heartbeat
# ---------------------------------------------------------------------------

HB_KEYS = ("id", "source", "event_type", "sender", "contact_name", "chat_identifier", "chat_name", "summary",
           "raw_data", "is_from_user", "created_at", "triage_status", "briefed")


@app.get("/api/heartbeat/status")
async def heartbeat_status():
    st = S["heartbeat_status"]
    st["last_triage_at"] = md.iso(now() - timedelta(minutes=3))
    st["next_triage_at"] = md.iso(now() + timedelta(minutes=1))
    return st


@app.get("/api/heartbeat/events")
async def heartbeat_events(limit: int = 50, offset: int = 0, triage_status: Optional[str] = None, source: Optional[str] = None):
    rows = [e for e in S["heartbeat_events"] if (not triage_status or e["triage_status"] == triage_status)
            and (not source or e["source"] == source)]
    return [{k: e[k] for k in HB_KEYS} for e in rows[offset: offset + limit]]


@app.post("/api/heartbeat/triage/run")
async def heartbeat_triage_run():
    return {"ok": True}


@app.get("/api/heartbeat/recent-senders")
async def heartbeat_recent_senders(limit: int = 50):
    seen, out = set(), []
    for e in S["heartbeat_events"]:
        key = e.get("chat_identifier")
        if key and key not in seen and not e["is_from_user"]:
            seen.add(key)
            out.append({"identifier": key, "label": e.get("chat_name") or e.get("contact_name") or key})
    return out[:limit]


@app.patch("/api/heartbeat/config")
async def heartbeat_config(request: Request):
    body = await body_json(request)
    st = S["heartbeat_status"]
    for k, v in body.items():
        st[k] = v
        for track in ("imessage", "calendar", "email", "gmail"):
            if k == f"{track}_enabled":
                st["tracks"][track]["enabled"] = bool(v)
                st["tracks"][track]["status"] = "running" if v else "disabled"
            if k == f"{track}_poll_seconds":
                st["tracks"][track]["poll_seconds"] = v
    return {k: st.get(k) for k in ("enabled", "triage_interval_seconds", "digest_token_cap", "allowed_senders",
                                   "imessage_enabled", "imessage_poll_seconds", "imessage_thread_limit_direct",
                                   "imessage_thread_limit_group", "calendar_enabled", "calendar_poll_seconds",
                                   "calendar_lookahead_minutes", "email_enabled", "email_poll_seconds",
                                   "gmail_enabled", "gmail_poll_seconds", "mind_enabled")}


# ---------------------------------------------------------------------------
# What he is working on over days: the "Working
# on" panel's routes, shaped like ``pursuit_service.public``.
# ---------------------------------------------------------------------------

_CHAIR_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300"><rect width="400" height="300" fill="#e7dfd2"/>'
    '<rect y="230" width="400" height="70" fill="#c9b79c"/><rect x="128" y="62" width="130" height="120" rx="26" fill="#3f7d6b"/>'
    '<rect x="112" y="150" width="162" height="48" rx="18" fill="#4f9380"/><rect x="100" y="124" width="26" height="74" rx="12" fill="#35695a"/>'
    '<rect x="260" y="124" width="26" height="74" rx="12" fill="#35695a"/><path d="M124 198l-10 44M262 198l10 44" stroke="#7a5635" stroke-width="9"/>'
    '<rect x="300" y="186" width="66" height="26" rx="11" fill="#4f9380"/><path d="M310 212l-4 30M356 212l4 30" stroke="#7a5635" stroke-width="7"/></svg>'
)


@app.get("/__mock/img/chair.svg")
async def mock_chair_image():
    from fastapi.responses import Response

    return Response(_CHAIR_SVG, media_type="image/svg+xml")


def _pursuit(pid: str):
    return next((p for p in S.get("pursuits", []) if p["id"] == pid), None)


def _refresh_finds(p):
    finds = p.get("finds") or []
    p["finds_new"] = sum(1 for f in finds if f.get("state") == "new")
    live = [f for f in finds if f.get("state") in ("new", "told")]
    p["top_find"] = live[-1] if live else None


@app.get("/api/pursuits")
async def pursuits_list(include_closed: bool = False, limit: int = 50):
    rows = [p for p in S.get("pursuits", []) if include_closed or p.get("status") in ("active", "paused")][:limit]
    return {"pursuits": rows, "active": sum(1 for p in rows if p.get("status") == "active"), "summary": None}


@app.get("/api/pursuits/{pid}")
async def pursuits_one(pid: str):
    p = _pursuit(pid)
    return p if p is not None else err(404, "No such pursuit")


@app.post("/api/pursuits/{pid}/check", status_code=202)
async def pursuits_check(pid: str):
    p = _pursuit(pid)
    if p is None:
        return err(404, "No such pursuit")
    p["status"], p["next_check_in"] = "active", "now"
    return {"queued": True, "id": pid, "detail": "He'll pick it up on the next sweep (within five minutes)."}


@app.patch("/api/pursuits/{pid}")
async def pursuits_patch(pid: str, request: Request):
    p = _pursuit(pid)
    if p is None:
        return err(404, "No such pursuit")
    body = await body_json(request)
    if body.get("status") in ("active", "paused", "done", "given_up"):
        p["status"] = body["status"]
        p["next_check_in"] = "in 4h" if p["status"] == "active" else None
        if body.get("result"):
            p["result"] = body["result"]
    find = body.get("find")
    if isinstance(find, dict):
        f = next((x for x in p.get("finds") or [] if x.get("key") == find.get("key")), None)
        if f is None:
            return err(400, "no such find")
        f["state"] = find.get("state") or f["state"]
        _refresh_finds(p)
    return p


# ---------------------------------------------------------------------------
# Edward's phone calls: GET /api/calls and GET /api/calls/{id}
# ---------------------------------------------------------------------------

_CALL_DETAIL_ONLY = ("context", "max_minutes", "error", "transcript", "lesson", "reviewed_at")


# As slow as the real thing: the usage asks ElevenLabs and
# Twilio (~2 s), a call ~1 s over the tunnel. MOCK_SLOW_CALLS=0 turns it off.
_SLOW = os.environ.get("MOCK_SLOW_CALLS", "1") != "0"


@app.get("/api/calls")
async def calls_list(limit: int = 30):
    if _SLOW:
        await asyncio.sleep(0.6)
    rows = sorted(S["calls"], key=lambda c: c.get("created_at") or "", reverse=True)[:limit]
    return {"calls": [{k: v for k, v in c.items() if k not in _CALL_DETAIL_ONLY} for c in rows],
            "number": "+12015550199", "answers": True}


@app.get("/api/calls/usage")
async def calls_usage():
    if _SLOW:
        await asyncio.sleep(2.0)
    return S["call_usage"]


@app.post("/__mock/call_usage")
async def mock_call_usage(request: Request):
    body = await body_json(request)
    preset = body.pop("preset", None)
    if preset is not None:
        if preset not in md.CALL_USAGE_PRESETS:
            return err(400, f"unknown preset {preset!r}; expected one of {list(md.CALL_USAGE_PRESETS)}")
        S["call_usage"] = md.build_call_usage(preset)
    S["call_usage"] = {**S["call_usage"], **body}
    return {"ok": True, "usage": S["call_usage"]}




@app.get("/api/calls/{call_id}")
async def calls_one(call_id: str):
    if _SLOW:
        await asyncio.sleep(1.0)
    c = next((x for x in S["calls"] if str(x["id"]) == call_id), None)
    if c is None:
        return err(404, f"no call {call_id!r}")
    return c


# ---------------------------------------------------------------------------
# Coding sessions: GET /api/agents/sessions and Ellis's taps
# ---------------------------------------------------------------------------

@app.get("/api/agents/sessions")
async def agents_sessions():
    return {"sessions": S["agent_sessions"], "errors": [],
            "as_of": iso_now(), "age_s": 4.0, "refreshing": False}


def _agent(ref: str) -> Optional[Dict[str, Any]]:
    return next((x for x in S["agent_sessions"] if x["ref"] == ref), None)


@app.get("/api/agents/sessions/{ref}/log")
async def agents_session_log(ref: str):
    s = _agent(ref)
    if s is None:
        return err(404, f"no session {ref!r}")
    lines = [f"⏺ Read {s['cwd'] or '.'}/README.md", "⏺ Bash(git status)", "  On branch " + (s.get("branch") or "main"),
             f"⏺ {s.get('last_line') or s['task']}"]
    return {"ref": ref, "state": s["state"], "source": "screen", "log": "\n".join(lines)}


@app.post("/api/agents/sessions/{ref}/stop")
async def agents_session_stop(ref: str):
    s = _agent(ref)
    if s is None:
        return err(404, f"no session {ref!r}")
    s.update(state="stopped", can_stop=False, last_op={"action": "stop", "ok": True, "message": "stopped", "at": iso_now()})
    return JSONResponse({"ok": True, "ref": ref, "action": "stop", "status": "started"}, status_code=202)


@app.post("/api/agents/sessions/{ref}/message")
async def agents_session_message(ref: str, request: Request):
    s = _agent(ref)
    if s is None:
        return err(404, f"no session {ref!r}")
    if not str((await body_json(request)).get("text") or "").strip():
        return err(400, "the message is empty")
    s.update(state="working", waiting_for=None, last_op={"action": "message", "ok": True, "message": "sent", "at": iso_now()})
    return JSONResponse({"ok": True, "ref": ref, "action": "message", "status": "started"}, status_code=202)


@app.post("/api/agents/sessions/{ref}/done")
async def agents_session_done(ref: str):
    s = _agent(ref)
    if s is None:
        return err(404, f"no session {ref!r}")
    if s["state"] == "blocked":
        s["today_done_asks"] = " ".join(str(s.get("waiting_for") or s.get("last_line") or "").split())
    else:
        s["today_done_at"] = iso_now()
    return {"ok": True, "ref": ref}


# ---------------------------------------------------------------------------
# Proactive
# ---------------------------------------------------------------------------

@app.get("/api/proactive/status")
async def proactive_status():
    p = S["proactive"]
    return {"config": p["config"], "entity_count": len(p["entities"]),
            "open_loop_count": sum(1 for l in p["loops"] if l["status"] == "open"), "wakes": p["wakes"]}


@app.get("/api/proactive/config")
async def proactive_config():
    return S["proactive"]["config"]


@app.patch("/api/proactive/config")
async def proactive_config_patch(request: Request):
    S["proactive"]["config"].update({k: v for k, v in (await body_json(request)).items() if k in S["proactive"]["config"]})
    return S["proactive"]["config"]


@app.get("/api/proactive/open-loops")
async def open_loops(status: Optional[str] = None):
    return [l for l in S["proactive"]["loops"] if not status or l["status"] == status]


@app.patch("/api/proactive/open-loops/{lid}")
async def open_loop_patch(lid: str, request: Request):
    l = next((l for l in S["proactive"]["loops"] if l["id"] == lid), None)
    if not l:
        return err(404, "Open loop not found")
    body = await body_json(request)
    l["status"] = body.get("status") or l["status"]
    if body.get("snooze_until"):
        l["snooze_until"] = body["snooze_until"]
    if l["status"] == "resolved":
        l["resolved_at"] = iso_now()
    return l


@app.get("/api/proactive/entities")
async def entities(entity_type: Optional[str] = None):
    return [e for e in S["proactive"]["entities"] if not entity_type or e["entity_type"] == entity_type]


# ---------------------------------------------------------------------------
# Hub, display, screen
# ---------------------------------------------------------------------------

@app.get("/api/hub/board")
async def hub_board():
    return S["board"]


def _find_board_item(item_id: str):
    for pet in S["board"]["pets"]:
        for med in pet["meds"]:
            if med["id"] == item_id:
                return pet, "med", med
        for window, feed in pet["feedings"].items():
            if feed["item_id"] == item_id or item_id in feed["bundled_item_ids"]:
                return pet, "feeding", feed
    return None, None, None


def _recompute_alerts() -> None:
    S["board"]["alerts"] = [{"pet": p["name"], "item": m["name"], "minutes_late": m["minutes_late"]}
                            for p in S["board"]["pets"] for m in p["meds"] if m["status"] == "overdue"]


@app.post("/api/hub/care/{item_id}/log")
async def hub_log(item_id: str, request: Request):
    body = await body_json(request)
    pet, kind, entry = _find_board_item(item_id)
    if not entry:
        return err(404, "Care item not found")
    who = body.get("given_by") or "Ellis"
    clock = now().astimezone(TZ).strftime("%-I:%M") + ("a" if now().astimezone(TZ).hour < 12 else "p")
    # Remember the state before the log so an undo restores it (the real
    # board recomputes overdue/late from the schedule; the fixture cannot).
    entry.setdefault("_before_log", {k: entry.get(k) for k in ("status", "by", "at_local", "minutes_late", "done")})
    if kind == "med":
        entry.update(status=body.get("status") or "given", by=who, at_local=clock, minutes_late=None)
    else:
        entry.update(done=True, by=who, at_local=clock)
    _recompute_alerts()
    return {"ok": True, "logged": [item_id], "board": S["board"]}


@app.delete("/api/hub/care/{item_id}/log")
async def hub_undo(item_id: str):
    pet, kind, entry = _find_board_item(item_id)
    if not entry:
        return err(404, "Care item not found")
    before = entry.pop("_before_log", None)
    if before:
        entry.update({k: v for k, v in before.items() if k in entry or v is not None})
    elif kind == "med":
        entry.update(status="due", by=None, at_local=None)
    else:
        entry.update(done=False, by=None, at_local=None)
    _recompute_alerts()
    return {"ok": True}


# Who lives at the hub (EDWARD_HOUSEHOLD on a real backend, owner first);
# GET and POST /api/hub/who both carry it as "people", as the real API does.
HUB_PEOPLE = ["Ellis", "Rowan"]


@app.get("/api/hub/who")
async def hub_who_get():
    return {**S["hub_who"], "people": list(HUB_PEOPLE)}


@app.post("/api/hub/who")
async def hub_who(request: Request):
    body = await body_json(request)
    now = iso_now()
    S["hub_who"] = {"person": body.get("person"), "since": now, "last_seen": now}
    return {"ok": True, **S["hub_who"], "people": list(HUB_PEOPLE)}


# ---- the counter: groceries by aisle, messages, calendar, videos ----

_AISLE_HINTS = {"Produce": ("lemon", "banana", "spinach", "onion", "avocado", "tomato"), "Dairy": ("milk", "egg", "butter", "yogurt", "cheese"),
                "Bakery": ("bread", "bagel", "tortilla"), "Pantry": ("coffee", "rice", "pasta", "oil", "beans"),
                "Pets": ("cat", "dog", "litter"), "Household": ("towel", "soap", "foil", "filter", "bulb"),
                "Meat & fish": ("chicken", "salmon", "beef")}
_AISLES = ["Produce", "Bakery", "Meat & fish", "Dairy", "Frozen", "Pantry", "Drinks", "Household", "Pets", "Other"]


def _aisle(text: str) -> str:
    low = (text or "").lower()
    for aisle, words in _AISLE_HINTS.items():
        if any(w in low for w in words):
            return aisle
    return "Other"


def _counter_lists():
    lists = S["hub_lists"]
    if "Groceries" not in lists:  # the fixture's old names
        groceries = lists.get("shopping") or lists.get("Shopping") or []
        household = lists.get("household") or lists.get("Household") or []
        seen = {i["text"].lower() for i in groceries}
        for n, text in enumerate(["lemons", "sourdough bread", "eggs", "chicken thighs", "baby spinach"]):
            if text not in seen:
                groceries.append({"id": f"li-seed{n}", "list_name": "Groceries", "text": text,
                                  "done": False, "created_by": "edward", "done_by": None})
        S["hub_lists"] = {"Groceries": groceries, "Household": household}
    return S["hub_lists"]


@app.get("/api/hub/lists")
async def hub_lists():
    lists = _counter_lists()
    for items in lists.values():
        for it in items:
            it["aisle"] = _aisle(it["text"])
    open_now = {i["text"].lower() for i in lists.get("Groceries", []) if not i["done"]}
    usuals = [u for u in ("oat milk", "bananas", "coffee", "greek yogurt", "cat litter", "butter", "tortillas", "avocados")
              if u not in open_now]
    return {"lists": lists, "names": list(lists.keys()), "aisles": _AISLES, "usuals": usuals}


@app.post("/api/hub/lists/{name}/items")
async def hub_list_add(name: str, request: Request):
    body = await body_json(request)
    lists = _counter_lists()
    name = "Groceries" if name.lower() in ("shopping", "groceries") else name.capitalize()
    added = []
    for text in [t.strip() for t in (body.get("text") or "").replace(" and ", ",").split(",") if t.strip()]:
        item = {"id": f"li-{uuid.uuid4().hex[:6]}", "list_name": name, "text": text, "done": False,
                "created_by": body.get("created_by"), "done_by": None}
        lists.setdefault(name, []).append(item)
        added.append({"id": item["id"], "text": text})
    return {"list_name": name, "added": added, "already": []}


def _counter_messages():
    if "hub_messages" not in S:
        S["hub_messages"] = [
            {"id": "m1", "title": None, "body": "The dog food is on the porch.", "kind": "delivery",
             "to": "Rowan", "sender": "edward", "created_at": md.iso(now() - timedelta(minutes=50)),
             "expires_at": md.iso(now() + timedelta(hours=20)), "seen_by": []},
            {"id": "m2", "title": None, "body": "Furnace service is Thursday 9 to 11. Someone needs to be home.", "kind": "tools", "icon": "tools",
             "to": "everyone", "sender": "edward", "created_at": md.iso(now() - timedelta(hours=3)),
             "expires_at": md.iso(now() + timedelta(hours=40)), "seen_by": ["ellis"]},
            {"id": "m3", "title": None, "body": "Took Biscuit out at 2, she did great", "kind": "note",
             "to": "Ellis", "sender": "Rowan", "created_at": md.iso(now() - timedelta(hours=4)),
             "expires_at": md.iso(now() + timedelta(hours=20)), "seen_by": []},
        ]
    return S["hub_messages"]


def _msg_live(m):
    audience = [p.lower() for p in (HUB_PEOPLE if m["to"] == "everyone" else [m["to"]])]
    return not all(p in m["seen_by"] for p in audience)


@app.get("/api/hub/messages")
async def hub_messages():
    return {"messages": [m for m in _counter_messages() if _msg_live(m)]}


@app.post("/api/hub/messages")
async def hub_message_post(request: Request):
    body = await body_json(request)
    m = {"id": f"m-{uuid.uuid4().hex[:6]}", "title": None, "body": (body.get("body") or "").strip(), "kind": "note",
         "to": body.get("to") or "everyone", "sender": body.get("sender") or "hub",
         "created_at": iso_now(), "expires_at": md.iso(now() + timedelta(hours=24)), "seen_by": []}
    _counter_messages().insert(0, m)
    return m


@app.post("/api/hub/messages/{mid}/seen")
async def hub_message_seen(mid: str, request: Request):
    body = await body_json(request)
    for m in _counter_messages():
        if m["id"] == mid and (body.get("person") or "").lower() not in m["seen_by"]:
            m["seen_by"].append((body.get("person") or "").lower())
    return {"seen": mid}


_CAL_FIXTURE = [  # (day offset, hour or None for all day, hours long, title, where, calendar)
    (0, None, 24, "Rowan's sister visits", "", "Home"),
    (0, 9, 0.5, "Biscuit — vet recheck", "Dr. Patel", "Home"),
    (0, 17.5, 1, "Pick up dry cleaning", "", "Home"),
    (0, 19, 1.5, "Dinner with Jordan", "Olive & Ash", "Home"),
    (1, 8, 1, "Furnace tune-up", "Home", "Home"),
    (1, 18, 1, "Yoga", "", "Home"),
    (2, None, 24, "Library sale", "", "Town"),
    (2, 12, 1, "Lunch with Parker", "Corner Deli", "Home"),
    (3, 9, 2, "Furnace service window", "Home", "Home"),
    (3, 19, 2, "Book club", "Dana's", "Home"),
    (4, 15, 1, "Pepper — checkup", "Dr. Patel", "Home"),
    (5, None, 48, "Cabin weekend", "Pine Lake", "Home"),
    (5, 10, 1, "Farmers market", "", "Home"),
    (8, 18.5, 1.5, "Pottery class", "", "Home"),
    (11, None, 24, "Dana's birthday", "", "Birthdays"),
    (12, 11, 1, "Haircut", "", "Home"),
    (17, None, 24, "Garden day", "", "Town"),
    (17, 14, 4, "Sunday lunch at Mom's", "", "Home"),
    (24, 19, 2, "Spring concert", "Town hall", "Home"),
]


@app.get("/api/hub/calendar")
async def hub_calendar(start: str = "", days: int = 7):
    from datetime import date as _date

    today = now().astimezone(TZ).date()
    try:
        first = _date.fromisoformat(start) if start else today
    except ValueError:
        first = today
    days = max(1, min(45, days))
    out = []
    for i in range(days):
        day = first + timedelta(days=i)
        midnight = datetime(day.year, day.month, day.day, tzinfo=TZ)
        events = []
        for n, (off, hour, dur, title, where, cal) in enumerate(_CAL_FIXTURE):
            begin = today + timedelta(days=off)
            if hour is None:
                last = begin + timedelta(days=int(dur // 24) - 1)
                if not (begin <= day <= last):
                    continue
                s0 = datetime(begin.year, begin.month, begin.day, tzinfo=TZ)
                events.append({"id": f"hc-{n}", "title": title, "start": md.iso(s0), "end": md.iso(s0 + timedelta(hours=dur)),
                               "all_day": True, "where": where, "calendar": cal, "shared": cal == "Home"})
            elif begin == day:
                s0 = midnight + timedelta(hours=hour)
                events.append({"id": f"hc-{n}", "title": title, "start": md.iso(s0), "end": md.iso(s0 + timedelta(hours=dur)),
                               "all_day": False, "where": where, "calendar": cal, "shared": cal == "Home"})
        events.sort(key=lambda e: (not e["all_day"], e["start"]))
        out.append({"date": day.isoformat(), "events": events})
    return {"start": first.isoformat(), "days_count": days, "today": today.isoformat(), "shared_calendar": "Home",
            "available": True, "stale": False, "days": out}


def _counter_videos():
    if "hub_videos" not in S:
        S["hub_videos"] = [
            {"url": f"https://www.youtube.com/watch?v={vid}", "video_id": vid, "title": title,
             "thumb": f"/api/hub/photos/{photo}", "played_at": md.iso(now() - timedelta(hours=h))}
            for vid, title, photo, h in [
                ("carbonara01", "Carbonara, the Roman way", "lake-dogs.jpg", 2),
                ("spatchcock2", "How to spatchcock a chicken", "garden.jpg", 26),
                ("sourdough03", "No-knead sourdough, start to finish", "cabin-dock.jpg", 50),
                ("knifeskill4", "Knife skills: dicing an onion", "tacos.jpg", 75),
                ("pizzadough5", "72-hour pizza dough", "ridge.jpg", 120),
            ]
        ]
    return S["hub_videos"]


@app.get("/api/hub/videos")
async def hub_videos():
    return {"videos": _counter_videos()}


@app.get("/api/hub/videos/search")
async def hub_video_search(q: str = ""):
    return {"videos": [{**v, "channel": "Sample channel", "length": "9:40"} for v in _counter_videos()] if q.strip() else []}


@app.get("/api/hub/weather")
async def hub_weather():
    local = now().astimezone(ZoneInfo("America/Chicago"))
    codes = [2, 2, 1, 1, 0, 0, 0, 1, 1, 2, 2, 3]
    hours = [local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=i) for i in range(12)]
    lit = lambda at: 7 <= at.hour < 17  # noqa: E731
    return {
        "place": "Springfield", "now": {"temp": 64, "feels": 63, "code": 2, "day": lit(local)},
        "hours": [{"at": md.iso(at), "temp": 64 - i // 2, "code": codes[i], "day": lit(at)} for i, at in enumerate(hours)],
        "days": [{"date": (local.date() + timedelta(days=i)).isoformat(), "high": high, "low": low, "code": code, "wet": wet}
                 for i, (high, low, code, wet) in enumerate([(66, 48, 2, 10), (68, 50, 1, 0), (63, 47, 61, 70), (67, 49, 1, 0),
                                                             (70, 52, 0, 0), (69, 51, 3, 20), (65, 48, 2, 10)])],
    }


@app.post("/api/hub/videos/play")
async def hub_video_play(request: Request):
    body = await body_json(request)
    S["hub_canvas"] = {"kind": "video", "title": body.get("title"), "source": body.get("url"), "body": None,
                       "embed_url": "about:blank", "shown_at": iso_now(), "expires_at": None, "shown_by": "user"}
    return S["hub_canvas"]


# ---- end the counter ----


def _list_item(iid: str):
    for items in S["hub_lists"].values():
        for it in items:
            if it["id"] == iid:
                return items, it
    return None, None


@app.patch("/api/hub/lists/items/{iid}")
async def hub_list_patch(iid: str, request: Request):
    items, it = _list_item(iid)
    if not it:
        return err(404, "Item not found")
    body = await body_json(request)
    it["done"] = bool(body.get("done"))
    it["done_by"] = body.get("done_by") if it["done"] else None
    return it


@app.delete("/api/hub/lists/items/{iid}")
async def hub_list_delete(iid: str):
    items, it = _list_item(iid)
    if it:
        items.remove(it)
    return {"ok": True}


@app.get("/api/hub/health")
async def hub_health():
    def comp(label, status, detail=None, pid=None, pct=None):
        return {"label": label, "status": status, "detail": detail, "pid": pid, "exit": 0 if pid else None, "pct": pct}
    return {
        "overall": "repaired",
        "watchdog": {"status": "repaired", "stale": False, "age_minutes": 3, "checked_at": md.iso(now() - timedelta(minutes=3)),
                     "problems": [], "repairs": ["the tunnel restarted at 04:10"]},
        "agents": [comp("Backend", "healthy", "uvicorn :8000", 4211), comp("Frontend", "healthy", "next start :3000", 4302),
                   comp("Tunnel", "repaired", "restarted 04:10", 612)],
        "components": [comp("Postgres", "healthy", "16.4, 3.1 GB"), comp("Disk", "stale", "21 GB free of 228 GB", pct=91),
                       comp("Backups", "healthy", "last dump 03:30, 14 kept"), comp("Scheduler", "healthy", "stamped 12s ago")],
        "host": "my-mac.local", "checked_at": iso_now(),
        **S.get("hub_health", {}),
    }


@app.post("/__mock/hub_health")
async def mock_hub_health(request: Request):
    body = await body_json(request)
    S["hub_health"] = {} if body.pop("clear", False) else {**S.get("hub_health", {}), **body}
    return {"ok": True, "hub_health": S["hub_health"]}


# The hub's photo album behind both doors (/api/hub and /api/photo-door) is
# album.py; only the kiosk's playlist is here.

def _hub_settings() -> Dict[str, Any]:
    return mock_album.ALBUM.settings


@app.get("/api/hub/photos")
async def hub_photos(seed: Optional[int] = None):
    """The kiosk's playlist: hidden ones dropped, the settings' order, and
    this day in another year first."""
    import random

    album = mock_album.ALBUM
    names = [n for n in album.order if not album.meta[n]["hidden"]]
    if album.settings.get("order") == "shuffle" and seed:
        random.Random(seed).shuffle(names)
    today = now().astimezone(TZ).date().isoformat()
    if album.settings.get("memories"):
        names.sort(key=lambda n: (album.meta[n]["taken"] or "")[5:] != today[5:])
    return {"photos": names, "items": {n: album.meta[n] for n in names}, "skipped_unsupported": 0,
            "dir": "~/edward-photos", "dir_present": True}


@app.get("/api/photo-door/photos")
async def photo_door_photos():
    return {"photos": sorted(mock_album.ALBUM.order), "skipped_unsupported": 0, "dir_present": True}



@app.get("/api/hub/canvas")
async def hub_canvas(after: int = 0):
    return {"content": S["hub_canvas"], "commands": [c for c in S.get("hub_commands", []) if c["id"] > after]}


@app.get("/api/hub/live")
async def hub_live(after: int = 0, parts: str = "", start: str = "", days: int = 3):
    """The kiosk's one poll (backend services/hub_live_service.py)."""
    wanted = {p for p in parts.split(",") if p in ("glance", "home")}
    body: Dict[str, Any] = {"at": iso_now(), "canvas": await hub_canvas(after), "errors": {}}
    if wanted:
        home = "home" in wanted
        body["settings"] = _hub_settings()
        body["messages"] = (await hub_messages())["messages"]
        body["calendar"] = await hub_calendar(start, max(1, min(7, days)) if home else 1)
        if home:
            body["lists"] = await hub_lists()
            body["board"] = S["board"] if _hub_settings().get("show_pets") else None
    return body


@app.post("/api/hub/kiosk")
async def hub_kiosk(request: Request):
    S["hub_kiosk"] = {**S.get("hub_kiosk", {}), **(await body_json(request))}
    return {"report": S["hub_kiosk"], "voice": None}


@app.post("/api/hub/ask")
async def hub_ask(request: Request):
    body = await body_json(request)
    return {"reply": "Recycling goes out Thursday morning, and the dog food lands today.",
            "conversation_id": body.get("conversation_id") or "c-hub-typed"}


@app.delete("/api/hub/canvas")
async def hub_canvas_delete(by: Optional[str] = None):
    S["hub_canvas"] = None
    return {"ok": True}


def _local_clock(dt: datetime) -> str:
    return dt.astimezone(TZ).strftime("%H:%M")


@app.get("/api/display/calendar")
async def display_calendar():
    base = now().astimezone(TZ).replace(minute=0, second=0, microsecond=0)
    items = [("Standup", -8, 0.5, "Zoom", "work"), ("1:1 with Kai", 1, 0.5, "Zoom", "work"),
             ("Focus: budget review", 2, 1, "", "focus"), ("Rowan lands — flight 418", 3, 0.5, "Arrivals door 3", "personal"),
             ("Vet call (Biscuit)", 16, 0.25, "", "personal")]
    events = []
    for i, (title, h, dur, where, kind) in enumerate(items):
        start = base + timedelta(hours=h)
        events.append({"id": f"cal-{i}", "title": title, "start": md.iso(start), "end": md.iso(start + timedelta(hours=dur)),
                       "where": where, "kind": kind, "all_day": False})
    events.insert(0, {"id": "cal-allday", "title": "Rowan's sister visits", "start": md.iso(base.replace(hour=0)),
                      "end": md.iso(base.replace(hour=0) + timedelta(days=1)), "where": "", "kind": "personal", "all_day": True})
    return {"source": "apple_calendar", "fetched_at": iso_now(), "events": events}


@app.get("/api/display/vitals")
async def display_vitals():
    return {"host": "my-mac.local", "uptime_seconds": 9 * 86400 + 4 * 3600, "cpu_pct": 17.5, "mem_pct": 71.2,
            "disk_pct": 91.0, "net_kbps": 142.0, "model": S["settings"]["model"], "tokens_in_today": 912_004,
            "tokens_out_today": 28_220, "cost_today": 1.84, "credit_left": None, "convos_today": 14, "memory_count": 4843, "docs_count": len(S["documents"])}


@app.get("/api/display/working")
async def display_working():
    def row(kind, title, detail="", waits=False, since=None):
        return {"kind": kind, "title": title, "detail": detail, "since": since, "waits": waits}

    items = {
        "normal": [row("call", "On the phone with the vet's office", since=md.iso(md.ago(minutes=2))),
                   row("session", "A rain hat for wet days", "Coding"),
                   row("pursuit", "Book the vet for Biscuit", waits=True), row("pursuit", "Find a reading chair under $150")],
        "nothing": [],
        "long": [row("call", "On the phone with the Springfield Animal Hospital and Rehabilitation Center", since=md.iso(md.ago(minutes=2))),
                 row("session", "Stop me restarting a job Ellis already stopped, and say which one it was when I tell him", "Stopped to ask"),
                 row("pursuit", "Compare every quiet dishwasher that fits a 24-inch opening and tell Ellis which\u2026", waits=True),
                 row("pursuit", "Watch Bistro Lumen for a table for four at seven on any Friday or Saturday in January"),
                 row("pursuit", "Find a used stand mixer"), row("pursuit", "Renew the parking permit before it lapses"),
                 row("pursuit", "Keep an eye on the parcel")],
    }[S.get("working_preset") or "normal"]
    return {"items": items, "more": 0, "errors": []}


@app.post("/__mock/working")
async def mock_working(request: Request):
    """{"preset": "normal|nothing|long"} for GET /api/display/working."""
    S["working_preset"] = (await body_json(request)).get("preset") or "normal"
    return {"ok": True}


@app.get("/api/display/listening")
async def display_listening():
    keys = ("id", "source", "sender", "contact_name", "summary", "created_at", "triage_status")
    rows = [{**{k: e.get(k) for k in keys}, "waits": False} for e in S["heartbeat_events"] if not e.get("is_from_user")][:30]
    first = next((r for r in rows if r["triage_status"] == "escalated"), None)
    if first:
        first["waits"] = True
    return {"events": rows}


@app.get("/api/display/recents")
async def display_recents():
    return {"items": [
        {"t": md.iso(md.ago(minutes=50)), "verb": "drafted", "obj": "a reply to Jordan (held)", "status": "warn"},
        {"t": md.iso(md.ago(hours=1, minutes=5)), "verb": "replied", "obj": "to Parker", "status": "ok"},
        {"t": md.iso(md.ago(hours=4)), "verb": "pushed", "obj": "dog food on the porch", "status": "ok"},
        {"t": md.iso(md.ago(hours=10)), "verb": "saved", "obj": "Research: quiet dishwashers", "status": "ok"},
    ]}


@app.get("/api/display/memory_ticker")
async def display_memory_ticker():
    return {"total": 4843, "items": [m["content"] for m in S["memories"][:8]]}


@app.get("/api/display/now_thinking")
async def display_now_thinking():
    return {"item": {"id": "nt-1", "title": "Watching Bistro Lumen for a 7pm table", "detail": "Checks twice a day until the 29th",
                     "started_at": md.iso(md.ago(minutes=3)), "elapsed_seconds": 180,
                     "steps": [{"label": "Open the booking page", "state": "done"}, {"label": "Look for 6:30–7:30", "state": "active"},
                               {"label": "Tell Ellis", "state": "pending"}],
                     "sources": ["Ember's booking page"], "confidence": 0.7}}


@app.get("/api/display/alerts")
async def display_alerts():
    items = [{"level": "warn", "t": md.iso(md.ago(minutes=42)), "text": "Biscuit's 18:00 meds are 42 min late"}]
    items.append({"level": "info", "t": md.iso(md.ago(minutes=50)), "text": "A send to Jordan is waiting for your approval"})
    return {"items": items}


@app.get("/api/display/signals")
async def display_signals():
    body = {"pending_interrupt": None, "voice_state": "idle", "active_chat_streams": len(PROCESSING),
            "recent_alert_at": md.iso(md.ago(minutes=42)), "calendar_near_fire_at": None,
            "fetched_at": iso_now()}
    body.update(S.get("display_signals_override") or {})
    return body


@app.post("/__mock/display_signals")
async def mock_display_signals(request: Request):
    """Override /api/display/signals fields for /screen and hub testing, e.g.
    ``{"voice_state": "speaking"}``; ``{"clear": true}``
    (or /__mock/reset) removes it. ``"recent_alert_at": "now"`` stamps the current time."""
    body = await body_json(request)
    if body.pop("clear", False):
        S["display_signals_override"] = {}
    for key in ("recent_alert_at", "calendar_near_fire_at"):
        if body.get(key) == "now":
            body[key] = iso_now()
    S["display_signals_override"] = {**(S.get("display_signals_override") or {}), **body}
    return {"ok": True, "override": S["display_signals_override"]}


@app.get("/api/display/settings")
async def display_settings():
    return S["display_settings"]


@app.patch("/api/display/settings")
async def display_settings_patch(request: Request):
    S["display_settings"].update(await body_json(request))
    return S["display_settings"]


# The stage. The scene comes placed, as screen_service.place_scene
# would send it (rects in 24×12 cells). "His own scene" mirrors the canvas board.
STAGE = {"cols": 24, "rows": 12}


def stage_scene() -> Dict[str, Any]:
    return {
        "pieces": [
            {"id": "title", "kind": "words", "size": "l", "enter": "fade", "place": "top-left",
             "rect": {"x": 1, "y": 1, "w": 14, "h": 3}, "title": "The house has been still for a while.",
             "text": "A quiet evening."},
            {"id": "photo", "kind": "image", "size": "m", "enter": "fade", "place": "top-right",
             "rect": {"x": 15, "y": 1, "w": 8, "h": 5}, "title": "From your photos · Aug 2026",
             "source": "/api/hub/photos/lake-dogs.jpg"},
            {"id": "thought", "kind": "note", "size": "m", "enter": "rise", "place": {"x": 1, "y": 8},
             "rect": {"x": 1, "y": 8, "w": 9, "h": 3}, "title": "A thought",
             "body": "While it's quiet I'm reading up on what you asked about Saturday. "
                     "I'll have a short summary for you in the morning."},
            {"id": "later", "kind": "list", "size": "m", "enter": "fade", "place": "bottom-right",
             "rect": {"x": 15, "y": 7, "w": 8, "h": 4}, "title": "Tomorrow",
             "items": [{"label": "Call with the contractor", "detail": "9:30 am"}, {"label": "Kayaks at Pine Lake", "detail": "1:00 pm"}]},
        ],
        "me": {"at": "on", "rect": {"x": 6, "y": 4, "w": 3, "h": 4}, "on": "thought", "side": "left", "look": "thought"},
        "why": "You're out, so I kept it calm.",
        "source": "edward",
        "updated_at": md.iso(now() - timedelta(minutes=2)),
        "updated_by": "edward",
    }


def _stamp(value: Any, key: str) -> Any:
    """Relative times in a /__mock override become real ones: {"ago": s} → at, "ends_in" → ends_at…"""
    if isinstance(value, list):
        return [_stamp(v, key) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: _stamp(v, k) for k, v in value.items()}
    t = now()
    if "ago" in out:
        out["at"] = md.iso(t - timedelta(seconds=float(out.pop("ago"))))
    if "since_ago" in out:
        out["since"] = md.iso(t - timedelta(seconds=float(out.pop("since_ago"))))
    if "started_ago" in out:
        out["started_at"] = md.iso(t - timedelta(seconds=float(out.pop("started_ago"))))
    if "ends_in" in out:
        out["ends_at"] = md.iso(t + timedelta(seconds=float(out.pop("ends_in"))))
    if "for" in out and key == "asked":
        out["until"] = md.iso(parse_iso(out["at"]) + timedelta(seconds=float(out.pop("for"))))
    if "updated_ago" in out:
        out["updated_at"] = md.iso(t - timedelta(seconds=float(out.pop("updated_ago"))))
    return out


@app.get("/api/screen")
async def screen():
    body = {"stage": STAGE, "scene": stage_scene(), "asked": None, "lines": [], "owner_at_mini": False,
            "show": S["screen_show"], "now": iso_now(),
            # legacy keys, one release
            "grid": {"cols": 6, "rows": 4}, "layout": [], "layout_source": "default", "layout_note": None,
            "layout_updated_at": None, "layout_updated_by": None}
    body.update(S.get("screen_override") or {})
    return body


@app.post("/__mock/screen")
async def mock_screen(request: Request):
    """Override /api/screen fields for the stage's screenshots: ``scene``, ``asked``, ``lines``,
    ``owner_at_mini``, ``show``. Relative times: ``{"ago": s}`` → ``at``; a timer's ``started_ago`` /
    ``ends_in``; ``asked: {"ago": s, "for": s}``; a scene's ``updated_ago``. ``{"clear": true}`` removes it."""
    body = await body_json(request)
    if body.pop("clear", False):
        S["screen_override"] = {}
    S["screen_override"] = {**(S.get("screen_override") or {}), **{k: _stamp(v, k) for k, v in body.items()}}
    return {"ok": True, "override": S["screen_override"]}


@app.post("/api/screen/ask")
async def screen_ask(request: Request):
    """Ellis typed to him on /screen. 202 at once; a moment later the answer is a line on the
    stage (``lines``), as screen_ask._say_answer would say it. Never a model call."""
    body = await body_json(request)
    text = str(body.get("text") or "").strip()
    if not text:
        return err(400, "Nothing to ask.")
    cid = body.get("conversation_id") or f"screen-{uuid.uuid4().hex[:8]}"

    async def answer():
        await asyncio.sleep(2.0)
        over = S.get("screen_override") or {}
        lines = list(over.get("lines") or [])
        lines.append({"id": f"ask-{uuid.uuid4().hex[:6]}", "text": "Dry on Saturday, and warm enough for the porch.",
                      "at": iso_now(), "aloud": True})
        S["screen_override"] = {**over, "lines": lines}

    asyncio.get_event_loop().create_task(answer())
    return JSONResponse({"status": "started", "conversation_id": cid, "turn_id": uuid.uuid4().hex}, status_code=202)


# His own recent thoughts: what the lane drifts through when no turn runs.
# Seconds ago, newest last, like services/screen_thoughts.py `recent`.
SAMPLE_RECENT = [
    ("Biscuit's evening meds are at six and nobody has logged them yet — I'll look again at 6:15.", 4 * 3600, "self", "mind"),
    ("Parker's Saturday plan is still open. Ellis hasn't answered yet, and it isn't mine to answer.", 2 * 3600 + 600, "messages", "mind"),
    ("I read up on kayak rentals near the lake. Two places still have a 1 pm slot on Saturday.", 5400, "free", "mind"),
    ("The Riverside Fest dates are in the project doc now; Rowan has them too.", 3000, "self", "mind"),
    ("A quiet evening. Nothing in the messages needs Ellis before morning.", 1500, "messages", "mind"),
]


_RECENT_BASE: Dict[str, Any] = {}


def _sample_recent() -> list:
    """Stamped once per mock state (a reset restamps), so each poll sends the same thoughts."""
    key = id(S)
    if _RECENT_BASE.get("state") != key:
        _RECENT_BASE.update(state=key, at=now())
    t = _RECENT_BASE["at"]
    return [{"text": text, "at": md.iso(t - timedelta(seconds=ago)), "about": about, "kind": kind}
            for text, ago, about, kind in SAMPLE_RECENT]


@app.get("/api/screen/live")
async def screen_live():
    live = S.get("screen_live") or {"thinking": None, "folded": []}
    recent = live["recent"] if "recent" in live else _sample_recent()
    return {**live, "recent": recent, "now": iso_now()}


@app.post("/__mock/screen_live")
async def mock_screen_live(request: Request):
    """Set GET /api/screen/live: ``{"thinking": {...} | null, "folded": [...], "recent": [...]}`` with
    relative times (``since_ago``, and ``ago`` on lines, receipts, folds and recent thoughts). Without
    ``recent`` the sample thoughts are served; ``"recent": []`` means none. ``{"clear": true}`` removes it."""
    body = await body_json(request)
    if body.pop("clear", False):
        S["screen_live"] = None
    S["screen_live"] = {"thinking": None, "folded": [], **(S.get("screen_live") or {}),
                        **{k: _stamp(v, k) for k, v in body.items()}}
    return {"ok": True, "live": S["screen_live"]}


@app.delete("/api/screen/show")
async def screen_show_delete(by: Optional[str] = None):
    S["screen_show"] = None
    return {"ok": True}


@app.post("/api/screen/window")
async def screen_window():
    return {"ok": True, "note": "mock: no Chrome was touched"}


@app.get("/api/screen/look")
async def screen_look(at: str = "page"):
    return {"ok": True, "description": "Mock screen: the stage with his scene, his words and his thinking."}


# ---------------------------------------------------------------------------
# Voice websocket (minimal)
# ---------------------------------------------------------------------------

# Edward for Mac's update: the changelog's newest version. The build itself only
# when EDWARD_MOCK_DMG names a file (a pretend app, so an update can be tried).
@app.get("/api/desktop/release")
async def desktop_release():
    log = json.loads((HERE.parents[2] / "desktop" / "changelog.json").read_text())
    return {"available": True, "version": os.environ.get("EDWARD_MOCK_MAC_VERSION") or log[0]["version"], "changelog": log}


@app.get("/api/desktop/download")
async def desktop_download():
    dmg = os.environ.get("EDWARD_MOCK_DMG")
    return Response(Path(dmg).read_bytes(), media_type="application/x-apple-diskimage") if dmg else err(404, "mock: no build")


# What the microphone sent, as numbers only: is live voice really hearing anything?
MIC: Dict[str, Any] = {"sessions": 0, "conversation": None, "open": False, "frames": 0, "rms": []}


def _heard(frame: bytes) -> None:
    pcm = frame[1:1 + (len(frame) - 1) // 2 * 2]  # 0x01, then 16 kHz PCM16
    n = len(pcm) // 2
    if not n:
        return
    MIC["frames"] += 1
    MIC["rms"].append(round(math.sqrt(sum(x * x for x in struct.unpack(f"<{n}h", pcm)) / n)))
    del MIC["rms"][:-400]


@app.get("/__mock/mic")
async def mock_mic():
    return MIC


@app.websocket("/api/voice/ws")
async def voice_ws(ws: WebSocket):
    await ws.accept()
    conv_id = None
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                _heard(msg["bytes"])
                continue
            try:
                data = json.loads(msg.get("text") or "{}")
            except ValueError:
                continue
            kind = data.get("type")
            if kind == "start_session":
                conv_id = data.get("conversation_id") or f"c-voice-{uuid.uuid4().hex[:6]}"
                MIC.update(sessions=MIC["sessions"] + 1, conversation=data.get("conversation_id"), open=True, frames=0, rms=[])
                await ws.send_json({"type": "session_started", "conversation_id": conv_id, "mode": data.get("mode", "auto"),
                                    "sensitivity": data.get("sensitivity", "normal"), "sample_rate_in": 16000,
                                    "sample_rate_out": 24000})
                await ws.send_json({"type": "state", "state": "listening"})
            elif kind == "commit":
                text = "What's left on my list for today?"
                await ws.send_json({"type": "partial_transcript", "text": "What's left on"})
                await asyncio.sleep(0.3)
                await ws.send_json({"type": "transcript", "text": text})
                await ws.send_json({"type": "state", "state": "thinking"})
                await asyncio.sleep(0.8)
                await ws.send_json({"type": "state", "state": "speaking"})
                reply = "Biscuit's evening meds, then Rowan lands at ten past seven."
                for i, w in enumerate(reply.split(" ")):
                    await ws.send_json({"type": "response_text", "text": w + " ", "is_final": False})
                    await asyncio.sleep(0.08)
                await ws.send_json({"type": "response_text", "text": "", "is_final": True})
                await ws.send_json({"type": "response_done"})
                await ws.send_json({"type": "state", "state": "listening"})
            elif kind == "interrupt":
                await ws.send_json({"type": "state", "state": "listening", "reason": "interrupt"})
            elif kind == "end_session":
                await ws.close()
                break
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        MIC["open"] = False


# ---------------------------------------------------------------------------
# Anything else: record it so a tester can see what is not mocked
# ---------------------------------------------------------------------------

@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def not_mocked(path: str, request: Request):
    request.state.miss = True
    MISSES.append({"at": iso_now(), "method": request.method, "path": "/api/" + path, "query": request.url.query})
    return err(404, f"mock: /api/{path} is not mocked")


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8100)
    args = ap.parse_args()
    if args.port in (8000, 3000):
        raise SystemExit("refusing to bind a production port")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
