"""No test reaches the network beyond this machine."""

import os
import socket

import httpcore
import httpx
import pytest


class _PoolReached(Exception):
    pass


@pytest.fixture
def fake_pool(monkeypatch):
    reached = []

    def _url(request) -> str:
        u = request.url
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


@pytest.mark.parametrize("url", [
    "https://api.elevenlabs.io/v1/user/subscription",
    "https://api.twilio.com/2010-04-01/Accounts.json",
    "https://huggingface.co/api/models/sentence-transformers/all-MiniLM-L6-v2",
    "http://192.168.1.20:8080/",
])
async def test_an_outside_host_is_refused_at_the_transport(url, fake_pool, network_guard):
    with pytest.raises(Exception) as exc:
        async with httpx.AsyncClient() as client:
            await client.get(url)
    assert fake_pool == [], "the request got past the transport"
    assert "real_network" in str(exc.value)
    assert [a["target"] for a in network_guard.attempts] == [url]
    network_guard.attempts.clear()


def test_a_sync_request_outside_is_refused_too(fake_pool, network_guard):
    with pytest.raises(Exception):
        httpx.get("https://api.twilio.com/")
    assert fake_pool == []
    assert len(network_guard.attempts) == 1
    network_guard.attempts.clear()


@pytest.mark.parametrize("url", ["http://127.0.0.1:9/health", "http://localhost:9/x", "http://[::1]:9/x",
                                 "http://edward.localhost:9/x"])
async def test_loopback_is_not_the_guards_business(url, fake_pool, network_guard):
    with pytest.raises(_PoolReached):
        async with httpx.AsyncClient() as client:
            await client.get(url)
    assert len(fake_pool) == 1, "a loopback request reaches the pool"
    assert network_guard.attempts == []


def test_a_raw_socket_to_an_outside_address_is_refused(network_guard):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1.0)
    try:
        with pytest.raises(ConnectionRefusedError, match="real_network"):
            s.connect(("203.0.113.7", 443))  # TEST-NET-3: never routable
        assert s.connect_ex(("203.0.113.7", 443)) != 0
    finally:
        s.close()
    assert [a["target"] for a in network_guard.attempts] == ["203.0.113.7:443", "203.0.113.7:443"]
    network_guard.attempts.clear()


async def test_an_asyncio_connection_outside_is_refused(network_guard):
    import asyncio

    with pytest.raises(OSError):
        await asyncio.wait_for(asyncio.open_connection("203.0.113.7", 443), 3)
    assert network_guard.attempts and network_guard.attempts[0]["target"] == "203.0.113.7:443"
    network_guard.attempts.clear()


def test_a_swallowed_attempt_is_still_recorded_for_teardown(network_guard):
    import urllib.request

    try:
        urllib.request.urlopen("http://203.0.113.7/", timeout=1)
    except Exception:  # noqa: BLE001 — what the code under test does
        pass
    assert network_guard.attempts
    network_guard.attempts.clear()


def test_a_loopback_socket_still_connects(network_guard):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        c.connect(srv.getsockname())
    finally:
        c.close()
        srv.close()
    assert network_guard.attempts == []


@pytest.mark.real_network
async def test_real_network_lets_a_test_out(fake_pool, network_guard):
    with pytest.raises(_PoolReached):
        async with httpx.AsyncClient() as client:
            await client.get("https://api.elevenlabs.io/v1/user")
    assert fake_pool == ["https://api.elevenlabs.io/v1/user"]
    assert network_guard.attempts == []


def test_the_embedding_model_loads_from_the_cache_only():
    """The real all-MiniLM-L6-v2 (on the host Mac) asked huggingface.co at load."""
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    assert os.environ.get("TRANSFORMERS_OFFLINE") == "1"


def test_the_marker_is_registered(pytestconfig):
    assert any(m.startswith("real_network") for m in pytestconfig.getini("markers"))
