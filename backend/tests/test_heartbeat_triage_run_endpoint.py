"""Operator endpoint: ask the running heartbeat loop for an immediate cycle."""

from __future__ import annotations


async def test_run_triage_now_requests_a_cycle(monkeypatch):
    import services.heartbeat.heartbeat_service as hs
    from routers import heartbeat as router_module

    reasons = []
    monkeypatch.setattr(hs, "request_triage", lambda reason: reasons.append(reason))

    body = await router_module.run_triage_now()

    assert reasons == ["operator request"]
    assert body["requested"] is True


def test_run_triage_now_is_a_post_route():
    from routers import heartbeat as router_module

    routes = {(r.path, tuple(sorted(r.methods))) for r in router_module.router.routes}
    assert ("/heartbeat/triage/run", ("POST",)) in routes
