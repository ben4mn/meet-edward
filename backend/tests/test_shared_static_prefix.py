"""One shared static prefix, byte-identical on every route of a model, cached for an hour. 86 % of the spend
was prompt-cache writes."""

from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage

IDENTITY = "You are Edward, Ellis's assistant. " * 30
MANUAL = "## Your computer and your tools\n- bash: a shell\n" * 20


def _route_prompts():
    from services import expression_service, mind_service, noticing_service
    from services.pings import runner

    return {
        "chat": "",
        "mind:free": mind_service.mind_system_prompt("free"),
        "mind:speak": noticing_service.SPEAK_SYSTEM_PROMPT,
        "mind:self": mind_service.mind_system_prompt("self"),
        "pulse": expression_service.EXPRESSION_SYSTEM_PROMPT,
        "ping": runner._system_prompt({"must_answer": True}),
    }


def _claude_system(route: str, *, memory="## Memories\n- x", when="7:34 pm"):
    from services.claude_chat_model import to_anthropic_messages
    from services.graph.streaming import compose_system_prompt, with_route_prompt

    base = with_route_prompt(route, IDENTITY) if route else IDENTITY
    text = compose_system_prompt(base=base, memory_context=memory, time_context=f"\n\nNow: {when}",
                                 tool_manual=MANUAL)
    return to_anthropic_messages([SystemMessage(content=text), HumanMessage(content="pack")],
                                 model="claude-sonnet-5-5", cache_ttl="1h", tail_cache_ttl="5m")


class TestTheSharedBlock:
    def test_the_first_system_block_is_byte_identical_on_every_route(self):
        firsts = {}
        for i, (name, route) in enumerate(_route_prompts().items()):
            # Memories and the time differ per turn: none of them may reach the shared block.
            system, _ = _claude_system(route, memory=f"## Memories\n- {name}", when=f"{i}:00 pm")
            firsts[name] = json.dumps(system[0], sort_keys=True)
        assert len(set(firsts.values())) == 1, firsts.keys()

    def test_it_is_the_identity_the_manual_and_the_state_directive_and_carries_the_hour(self):
        from services.graph.streaming import STATE_DOCUMENT_DIRECTIVE

        system, _ = _claude_system(_route_prompts()["mind:free"])
        shared = system[0]
        assert shared["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert shared["text"].startswith(IDENTITY)
        assert MANUAL in shared["text"]
        assert STATE_DOCUMENT_DIRECTIVE.strip() in shared["text"]
        assert "Your own time" not in shared["text"]

    def test_the_route_prompt_is_the_second_block_without_a_breakpoint(self):
        from services import mind_service

        system, msgs = _claude_system(mind_service.mind_system_prompt("free"))
        assert len(system) == 2
        assert "cache_control" not in system[1]
        assert system[1]["text"].strip() == mind_service.mind_system_prompt("free").strip()
        # The per-turn context still follows Ellis's (here: the pack's) message.
        assert msgs[-1]["role"] == "system" and "Now: 7:34 pm" in msgs[-1]["content"]
        assert "Memories" not in json.dumps(system)

    def test_chat_has_only_the_shared_block(self):
        system, _ = _claude_system("")
        assert len(system) == 1


class TestBreakpoints:
    def _request(self, purpose: str):
        from services.claude_routing import build_claude_llm
        from services.graph.streaming import compose_system_prompt, with_route_prompt

        text = compose_system_prompt(base=with_route_prompt("ROUTE " * 50, IDENTITY), tool_manual=MANUAL,
                                     memory_context="m")
        llm = build_claude_llm(purpose)
        return llm._request_kwargs([SystemMessage(content=text), HumanMessage(content="hi")])

    def test_at_most_four_breakpoints_and_the_hour_comes_first(self, monkeypatch):
        monkeypatch.delenv("EDWARD_CLAUDE_MIND_STATIC_TTL", raising=False)
        kwargs = self._request("mind")
        found = [b["cache_control"] for b in kwargs["system"] if "cache_control" in b]
        for m in kwargs["messages"]:
            if isinstance(m.get("content"), list):
                found += [b["cache_control"] for b in m["content"] if "cache_control" in b]
        if "cache_control" in kwargs["extra_body"]:
            found.append(kwargs["extra_body"]["cache_control"])
        assert len(found) <= 4
        ttls = [c.get("ttl", "5m") for c in found]
        assert ttls[0] == "1h"
        assert ttls == sorted(ttls, key=lambda t: 0 if t == "1h" else 1), ttls


class TestRoutes:
    def test_every_route_has_a_one_hour_static_ttl_and_a_five_minute_tail(self, monkeypatch):
        from services.claude_routing import PURPOSES, claude_route

        for p in PURPOSES:
            monkeypatch.delenv(f"EDWARD_CLAUDE_{p.upper()}_STATIC_TTL", raising=False)
            monkeypatch.delenv(f"EDWARD_CLAUDE_{p.upper()}_CACHE_TTL", raising=False)
        for p in ("chat", "mind", "pulse", "background", "judge"):
            route = claude_route(p)
            assert (route.static_ttl, route.cache_ttl) == ("1h", "5m"), p
        assert claude_route("voice").static_ttl == "1h"

    def test_the_static_ttl_reaches_the_model_and_is_overridable(self, monkeypatch):
        from services.claude_routing import build_claude_llm, claude_route

        llm = build_claude_llm("mind")
        assert (llm.cache_ttl, llm.tail_cache_ttl) == ("1h", "5m")
        monkeypatch.setenv("EDWARD_CLAUDE_MIND_STATIC_TTL", "5m")
        assert claude_route("mind").static_ttl == "5m"
        monkeypatch.setenv("EDWARD_CLAUDE_MIND_STATIC_TTL", "off")
        assert claude_route("mind").static_ttl is None

    def test_the_static_text_is_shared_while_chat_keeps_its_own_effort(self, monkeypatch):
        from services.claude_routing import PURPOSES, claude_route

        for p in PURPOSES:
            for knob in ("MODEL", "EFFORT", "THINKING_DISPLAY"):
                monkeypatch.delenv(f"EDWARD_CLAUDE_{p.upper()}_{knob}", raising=False)
        assert claude_route("chat").effort == "medium"
        assert claude_route("mind").effort == "high"
        assert claude_route("chat").model == claude_route("mind").model
        assert claude_route("chat").thinking_display == claude_route("mind").thinking_display
        assert claude_route("chat").static_ttl == claude_route("mind").static_ttl == "1h"


class TestTheCallersMarkTheirRoutePrompt:
    async def test_a_wake_sends_its_prompt_as_the_route_and_owner_s_identity_as_the_shared_text(self, monkeypatch):
        import services.mind_service as ms
        from services.claude_chat_model import ROUTE_PROMPT_SPLIT
        from tests.test_mind_service import _stub

        calls = []

        async def chat(**kw):
            calls.append(kw)
            return "Left everything alone."

        _stub(monkeypatch, ms, chat)
        await ms.wake("manual")
        route, identity = calls[0]["system_prompt"].split(ROUTE_PROMPT_SPLIT, 1)
        assert route.startswith(ms.MIND_SYSTEM_PROMPT)
        assert ms.MIND_SYSTEM_PROMPT not in identity
