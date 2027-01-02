"""What the coding-session tests share: starting a session with the fake ``claude``, its state file, its
transcript, its hooks and the wakes it causes."""

from __future__ import annotations

import json

import pytest
from httpx import ASGITransport, AsyncClient

from tests.test_agents_claude_backend import _repo, env  # noqa: F401 (the fixture)
from tests.test_agents_claude_backend import _run as _run_cli

LOOPBACK = ("127.0.0.1", 50123)


def _run(capsys, *argv):
    capsys.readouterr()  # the backend's own prints are not the CLI's JSON
    return _run_cli(capsys, *argv)


def _state(env):
    return json.loads(env["state"].read_text()) if env["state"].exists() else []


def _set_state(env, ref_or_sid, **fields):
    rows = _state(env)
    for r in rows:
        if ref_or_sid in (r["id"], r["sessionId"]) or ref_or_sid.endswith(":" + r["id"]):
            r.update(fields)
    env["state"].write_text(json.dumps(rows))


def _reg(env):
    return json.loads(env["registry"].read_text())


async def _wake_events():
    from sqlalchemy import select

    from services.database import ScheduledEventModel, async_session

    async with async_session() as s:
        rows = (await s.execute(select(ScheduledEventModel))).scalars().all()
    out = []
    for r in rows:
        meta = json.loads(r.event_metadata or "{}")
        if meta.get("type") == "mind_wake" and meta.get("from") == "agents":
            out.append((r, meta))
    return out


def _start(env, capsys, name="refactor", budget="2", *extra):
    repo = env["tmp"] / f"repo-{name}"
    if not repo.exists():
        _repo(repo)
    code, out = _run(capsys, "start", "--repo", str(repo), "--name", name, "--budget", budget, *extra,
                     f"do the {name}")
    assert code == 0, out
    return out


@pytest.fixture
def agents_env(env, monkeypatch):
    monkeypatch.setenv("AGENTS_SILENT_MINUTES", "30")
    from services.agents import watch

    watch.reset_state()
    return env


def _said(env, sid, *messages):
    """The session's transcript the way Claude Code writes it: one line per block,
    the blocks of one message under one id; thinking and tool calls between."""
    p = env["host_home"] / ".claude" / "projects" / "-said" / f"{sid}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "user", "message": {"role": "user", "content": "look into it"}}]
    for i, text in enumerate(messages):
        head = {"id": f"m{i}", "role": "assistant", "model": "claude-opus-5-6"}
        rows += [{"type": "assistant", "message": dict(head, content=[{"type": "thinking", "thinking": "PRIVATE"}])},
                 {"type": "assistant", "message": dict(head, content=[{"type": "text", "text": text}])},
                 {"type": "assistant", "message": dict(head, content=[{"type": "tool_use", "id": "t", "name": "Read",
                                                                       "input": {"file_path": "TOOL"}}])},
                 {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "RAW"}]}},
                 {"type": "assistant", "isSidechain": True, "message": dict(
                     head, id=f"s{i}", content=[{"type": "text", "text": "A SUBAGENT"}])}]
    rows += [{"type": "assistant", "message": {"id": "empty", "role": "assistant", "content": []}},
             {"type": "system", "subtype": "turn_duration"}]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


async def _hook(body):
    async with _client() as c:
        r = await c.post("/api/agents/event", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _quoted(why):
    """The session's own words in the wake: every line behind its bar."""
    return "\n".join(ln[6:] for ln in why.splitlines() if ln.startswith("    |"))


def _app():
    from fastapi import FastAPI

    from middleware.auth import AuthMiddleware
    from routers import agents as agents_router

    a = FastAPI()
    a.include_router(agents_router.router, prefix="/api")
    a.add_middleware(AuthMiddleware)
    return a


def _client(peer=LOOPBACK):
    return AsyncClient(transport=ASGITransport(app=_app(), client=peer), base_url="http://127.0.0.1:8000")
