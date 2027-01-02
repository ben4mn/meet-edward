"""No test reaches a real model or reads Ellis's Codex login."""

from pathlib import Path

import httpcore
import httpx
import pytest

REAL_AUTH = (Path.home() / ".codex" / "auth.json").resolve()


class _PoolReached(Exception):
    """Raised by the fake connection pool: the request got past httpx's
    transport, i.e. it would have opened a socket."""


@pytest.fixture
def fake_pool(monkeypatch):
    """Stand in for httpcore's pool (below the transport) so a request the
    guard fails to stop is recorded here instead of leaving the machine."""
    reached = []

    def _url(request) -> str:
        u = request.url  # httpcore's URL: bytes parts
        port = f":{u.port}" if u.port else ""
        return f"{u.scheme.decode()}://{u.host.decode()}{port}{u.target.decode()}"

    async def fake_async(self, request):
        reached.append(_url(request))
        raise _PoolReached(_url(request))

    def fake_sync(self, request):
        reached.append(_url(request))
        raise _PoolReached(_url(request))

    monkeypatch.setattr(httpcore.AsyncConnectionPool, "handle_async_request", fake_async)
    monkeypatch.setattr(httpcore.ConnectionPool, "handle_request", fake_sync)
    return reached


@pytest.mark.parametrize(
    "url",
    [
        "https://chatgpt.com/backend-api/codex/responses",
        "https://chatgpt.com/backend-api/wham/usage",
        "https://auth.openai.com/oauth/token",
        "https://api.openai.com/v1/responses",
        "https://openrouter.ai/api/v1/messages",
    ],
)
async def test_a_request_to_the_model_never_leaves_the_machine(url, fake_pool, llm_network_guard):
    with pytest.raises(Exception) as exc:
        async with httpx.AsyncClient() as client:
            await client.post(url, json={})
    assert fake_pool == [], "the request got past the transport"
    assert "real_llm" in str(exc.value)
    assert [a["url"] for a in llm_network_guard.attempts] == [url]
    llm_network_guard.attempts.clear()


def test_a_sync_request_to_the_model_is_refused_too(fake_pool, llm_network_guard):
    with pytest.raises(Exception):
        httpx.post("https://api.openai.com/v1/chat/completions", json={})
    assert fake_pool == []
    assert len(llm_network_guard.attempts) == 1
    llm_network_guard.attempts.clear()


async def test_a_swallowed_attempt_is_still_recorded_for_teardown(fake_pool, llm_network_guard):
    """Background paths catch every exception and log it (extraction,
    consolidation, reflection); the guard's record is what fails the test
    at teardown when the refusal never surfaces."""
    try:
        async with httpx.AsyncClient() as client:
            await client.post("https://chatgpt.com/backend-api/codex/responses", json={})
    except Exception:  # noqa: BLE001 — what the code under test does
        pass
    assert len(llm_network_guard.attempts) == 1
    llm_network_guard.attempts.clear()


async def test_a_real_model_is_stopped_at_the_seam(fake_pool, llm_network_guard, monkeypatch):
    """The real builder and the real model class: the call gets as far as the transport and no further."""
    from langchain_core.messages import HumanMessage

    from services.llm_utils import build_background_llm

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-key")
    llm = build_background_llm(max_tokens=64, priority="triage")
    llm.max_retries, llm.retry_backoff = 0, (0, 0)
    with pytest.raises(Exception):
        await llm.ainvoke([HumanMessage(content="hello")])
    assert fake_pool == []
    assert llm_network_guard.attempts, "ChatClaude never reached the guarded seam"
    assert all("anthropic.com" in a["url"] for a in llm_network_guard.attempts)
    llm_network_guard.attempts.clear()


async def test_other_hosts_are_not_the_guards_business(fake_pool, llm_network_guard):
    with pytest.raises(_PoolReached):
        async with httpx.AsyncClient() as client:
            await client.get("http://127.0.0.1:9/health")
    assert fake_pool == ["http://127.0.0.1:9/health"]
    assert llm_network_guard.attempts == []


@pytest.mark.real_llm
async def test_a_test_marked_real_llm_is_let_through(fake_pool):
    with pytest.raises(_PoolReached):
        async with httpx.AsyncClient() as client:
            await client.post("https://chatgpt.com/backend-api/codex/responses", json={})
    assert fake_pool == ["https://chatgpt.com/backend-api/codex/responses"]
