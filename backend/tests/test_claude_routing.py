"""Which model serves what (``services/claude_routing``)."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

pytestmark = pytest.mark.unit


@pytest.fixture
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("EDWARD_CLAUDE_") or key in ("EDWARD_LLM_PROVIDER", "EDWARD_SPEAK_MODEL"):
            monkeypatch.delenv(key, raising=False)
    return monkeypatch


@pytest.fixture
def anthropic(clean_env):
    return clean_env


def test_a_leftover_provider_switch_changes_nothing(clean_env):
    """``EDWARD_LLM_PROVIDER`` chose Codex or Claude; an old ``.env`` may still say either."""
    from services import llm_utils
    from services.claude_chat_model import ChatClaude

    for left in ("codex", "anthropic", "gemini"):
        clean_env.setenv("EDWARD_LLM_PROVIDER", left)
        for llm in (llm_utils.build_chat_llm(model="gpt-6-astra"), llm_utils.build_background_llm()):
            assert isinstance(llm, ChatClaude) and llm.model.startswith("claude-")


class TestTheTable:
    @pytest.mark.parametrize("turn_source,model,effort", [
        ("chat", "claude-sonnet-5-6", "medium"),
        ("scheduled_event", "claude-sonnet-5-6", "medium"),
        ("heartbeat", "claude-sonnet-5-6", "medium"),
        ("mind", "claude-sonnet-5-6", "high"),
        ("pulse", "claude-haiku-5-5", "high"),
        ("voice", "claude-sonnet-5-6", "low"),
        ("hub_voice", "claude-sonnet-5-6", "low"),
    ])
    def test_chat_builder_routes_by_turn(self, anthropic, turn_source, model, effort):
        from services import llm_utils
        from services.claude_chat_model import ChatClaude

        llm = llm_utils.build_chat_llm(model="gpt-6-astra", turn_source=turn_source)
        assert isinstance(llm, ChatClaude)
        assert (llm.model, llm.effort) == (model, effort)
        assert llm.priority == "interactive"

    def test_chat_and_mind_get_room_to_think_and_a_short_cache(self, anthropic):
        """The conversation tail caches for 5 minutes (it covers the calls inside a turn); the
        shared static block for an hour, since turns are 15-180 minutes apart and it is the same
        bytes on every route."""
        from services import llm_utils

        chat = llm_utils.build_chat_llm(model="gpt-6-astra", turn_source="chat")
        assert chat.max_tokens >= 32000
        assert chat.thinking_display == "summarized"
        assert (chat.cache_ttl, chat.tail_cache_ttl) == ("1h", "5m")
        voice = llm_utils.build_chat_llm(model="gpt-5.6-luna", turn_source="voice")
        assert voice.max_tokens < chat.max_tokens

    def test_background_is_haiku_at_high_and_names_its_caller(self, anthropic):
        from services import llm_utils
        from services.claude_chat_model import ChatClaude

        llm = llm_utils.build_background_llm(max_tokens=100)
        assert isinstance(llm, ChatClaude)
        assert (llm.model, llm.effort) == ("claude-haiku-5-5", "high")
        assert llm.priority == "background"
        assert llm.purpose
        # 100 output tokens would be eaten by thinking: the table's floor wins.
        assert llm.max_tokens >= 16000

    def test_a_larger_caller_cap_is_kept(self, anthropic):
        from services import llm_utils

        assert llm_utils.build_chat_llm(model="gpt-6-astra", max_tokens=64000).max_tokens == 64000

    def test_a_judge_route(self, anthropic):
        from services import llm_utils

        llm = llm_utils.build_background_llm(route="judge")
        assert llm.model == "claude-opus-5-6"

    def test_env_overrides(self, anthropic):
        from services import llm_utils

        anthropic.setenv("EDWARD_CLAUDE_CHAT_MODEL", "claude-sonnet-5-5")
        anthropic.setenv("EDWARD_CLAUDE_CHAT_EFFORT", "high")
        anthropic.setenv("EDWARD_CLAUDE_BACKGROUND_MODEL", "claude-opus-5-5")
        anthropic.setenv("EDWARD_CLAUDE_BACKGROUND_MAX_TOKENS", "20000")
        chat = llm_utils.build_chat_llm(model="gpt-6-astra", turn_source="chat")
        assert (chat.model, chat.effort) == ("claude-sonnet-5-5", "high")
        bg = llm_utils.build_background_llm()
        assert bg.model == "claude-opus-5-5" and bg.max_tokens == 20000

    def test_bad_overrides_are_ignored(self, anthropic):
        from services import llm_utils

        anthropic.setenv("EDWARD_CLAUDE_CHAT_MODEL", "gpt-6-astra")
        anthropic.setenv("EDWARD_CLAUDE_CHAT_EFFORT", "turbo")
        anthropic.setenv("EDWARD_CLAUDE_CHAT_MAX_TOKENS", "lots")
        chat = llm_utils.build_chat_llm(model="gpt-6-astra", turn_source="chat")
        assert (chat.model, chat.effort) == ("claude-sonnet-5-6", "medium")
        assert chat.max_tokens == 32000

    @pytest.mark.parametrize("stale", ["gpt-5.4", "gpt-6-astra", "claude-3-opus-20240229", "claude-sonnet-4-5", "", None])
    def test_stale_ids_never_reach_anthropic(self, anthropic, stale):
        from services import llm_utils

        assert llm_utils.build_chat_llm(model=stale, turn_source="chat").model == "claude-sonnet-5-6"
        assert llm_utils.build_background_llm(model=stale).model == "claude-haiku-5-5"

    def test_a_current_claude_id_from_the_table_is_honoured(self, anthropic):
        from services import llm_utils

        assert llm_utils.build_chat_llm(model="claude-sonnet-5-5", turn_source="chat").model == "claude-sonnet-5-5"
        assert llm_utils.build_background_llm(model="claude-opus-5-5").model == "claude-opus-5-5"

    @pytest.mark.parametrize("purpose,before", [("chat", "claude-sonnet-5-5"), ("mind", "claude-sonnet-5-5"),
                                                ("voice", "claude-sonnet-5-5"), ("judge", "claude-opus-5-5")])
    def test_one_env_line_puts_a_route_back_on_5_5(self, anthropic, purpose, before):
        """The 5.6 models came out the day the routes moved to them."""
        from services.claude_routing import DEFAULT_ROUTES, build_claude_llm, claude_route

        anthropic.setenv(f"EDWARD_CLAUDE_{purpose.upper()}_MODEL", before)
        assert build_claude_llm(purpose).model == before
        assert claude_route(purpose) == replace(DEFAULT_ROUTES[purpose], model=before)  # Nothing else moves


class TestTheBenchmarkRoutes:

    @pytest.mark.parametrize("purpose,model,effort,ttl", [
        ("chat", "claude-sonnet-5-6", "medium", "5m"),  # Medium: Ellis's turns want latency
        ("mind", "claude-sonnet-5-6", "high", "5m"),  # High (the loops eval)
        ("pulse", "claude-haiku-5-5", "high", "5m"),  # Haiku (the cost fix)
        ("background", "claude-haiku-5-5", "high", "5m"),
        ("voice", "claude-sonnet-5-6", "low", "1h"),
        ("judge", "claude-opus-5-6", "high", "5m"),
    ])
    def test_the_table(self, clean_env, purpose, model, effort, ttl):
        from services.claude_routing import claude_route

        route = claude_route(purpose)
        assert (route.model, route.effort, route.cache_ttl) == (model, effort, ttl)

    @pytest.mark.parametrize("turn_source", ["chat", "ping", "ping_owner", "scheduled_event", "heartbeat"])
    def test_chat_and_ping_replies_are_sonnet_at_medium(self, anthropic, turn_source):
        from services import llm_utils

        llm = llm_utils.build_chat_llm(model="gpt-6-astra", turn_source=turn_source)
        assert (llm.model, llm.effort, llm.tail_cache_ttl) == ("claude-sonnet-5-6", "medium", "5m")

    @pytest.mark.parametrize("reason", ["self", "mention", "speak", "nightly", "free", "manual"])
    def test_every_wake_and_the_speaker_follow_the_mind_route(self, anthropic, reason):
        from services import mind_service

        assert mind_service.model_for_wake(reason, "mind") == "claude-sonnet-5-6"

    def test_the_speaker_still_takes_its_own_knob(self, anthropic):
        from services import mind_service

        anthropic.setenv("EDWARD_SPEAK_MODEL", "claude-opus-5-5")
        assert mind_service.model_for_wake("speak", "mind") == "claude-opus-5-5"
        assert mind_service.model_for_wake("self", "mind") == "claude-sonnet-5-6"

    def test_the_pulse_is_haiku_at_high(self, anthropic):
        from services import mind_service

        assert mind_service.model_for_wake("surfaces", "pulse") == "claude-haiku-5-5"
        llm = __import__("services.llm_utils", fromlist=["x"]).build_chat_llm(model="gpt-6-astra", turn_source="pulse")
        assert (llm.model, llm.effort) == ("claude-haiku-5-5", "high")

    def test_the_noticer_and_photo_descriptions_ride_the_background(self, anthropic, monkeypatch):
        """No media route exists: the describer and the noticer build the
        background route (Haiku 5.5 at high)."""
        from services import llm_utils

        monkeypatch.delenv("EDWARD_NOTICE_MODEL", raising=False)
        noticer = llm_utils.build_background_llm(route="background", priority="interactive", model=None)
        assert (noticer.model, noticer.effort) == ("claude-haiku-5-5", "high")
        seeing = llm_utils.build_background_llm(max_tokens=200, priority="interactive")
        assert (seeing.model, seeing.effort) == ("claude-haiku-5-5", "high")

    def test_voice_is_sonnet_low(self, anthropic):
        from services import llm_utils

        llm = llm_utils.build_chat_llm(model="gpt-5.6-luna", turn_source="voice")
        assert (llm.model, llm.effort, llm.cache_ttl) == ("claude-sonnet-5-6", "low", "1h")
        assert llm_utils.voice_model() == "claude-sonnet-5-6"

    def test_the_hubs_voice_takes_the_voice_route_at_interactive_priority(self, anthropic):
        """The household hub's live voice is not
        Ellis, but someone is standing there waiting to hear the answer: the
        voice route, and never background priority."""
        from services import claude_routing, llm_utils

        assert claude_routing.purpose_for_turn("hub_voice") == "voice"
        llm = llm_utils.build_chat_llm(model="gpt-5.6-luna", turn_source="hub_voice")
        owners = llm_utils.build_chat_llm(model="gpt-5.6-luna", turn_source="voice")
        knobs = lambda m: (m.model, m.effort, m.cache_ttl, m.max_tokens, m.thinking_display)  # noqa: E731
        assert knobs(llm) == knobs(owners)
        assert (llm.effort, llm.cache_ttl) == ("low", "1h")
        assert llm.priority == "interactive"

    def test_the_judge_is_opus_high(self, anthropic):
        from services import llm_utils

        llm = llm_utils.build_background_llm(route="judge")
        assert (llm.model, llm.effort) == ("claude-opus-5-6", "high")

    def test_env_still_overrides_the_new_defaults(self, anthropic):
        from services.claude_routing import claude_route

        anthropic.setenv("EDWARD_CLAUDE_MIND_MODEL", "claude-opus-5-5")
        anthropic.setenv("EDWARD_CLAUDE_MIND_EFFORT", "low")
        anthropic.setenv("EDWARD_CLAUDE_CHAT_CACHE_TTL", "1h")
        anthropic.setenv("EDWARD_CLAUDE_VOICE_CACHE_TTL", "off")
        assert (claude_route("mind").model, claude_route("mind").effort) == ("claude-opus-5-5", "low")
        assert claude_route("chat").cache_ttl == "1h"
        assert claude_route("voice").cache_ttl is None


class TestDerivedAnswers:
    def test_turn_model_for(self, anthropic):
        from services import llm_utils

        assert llm_utils.turn_model_for("gpt-6-astra", "chat") == "claude-sonnet-5-6"
        assert llm_utils.turn_model_for("gpt-5.6-luna", "voice") == "claude-sonnet-5-6"
        assert llm_utils.turn_model_for("gpt-6-astra", "pulse") == "claude-haiku-5-5"
        assert llm_utils.turn_model_for("claude-haiku-5-5", "mind") == "claude-haiku-5-5"

    def test_the_named_tiers(self, anthropic):
        from services import llm_utils

        assert llm_utils.background_model() == "claude-haiku-5-5"
        assert llm_utils.voice_model() == "claude-sonnet-5-6"

    def test_the_routing_summary_shows_claude(self, anthropic, monkeypatch):
        from services import mind_service

        out = mind_service.routing_summary()
        assert out["chat_model"] == "claude-sonnet-5-6" and out["chat_effort"] == "medium"
        assert out["mind_model"] == "claude-sonnet-5-6" and out["mind_effort"] == "high"
        assert out["pulse_model"] == "claude-haiku-5-5"
        assert set(out["mind_efforts"].values()) == {"high"}


class TestTheTurn:
    async def test_the_stream_runs_on_claude_with_the_split_prompt(self, anthropic, monkeypatch):
        from services.claude_chat_model import STATIC_DYNAMIC_SPLIT
        from tests.fixtures.tool_loop import FakeGraph, ai, base_kwargs, patch_loop_io, run_stream

        usage = {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12}
        h = patch_loop_io(monkeypatch, tools=[], script=[ai("hello", usage_metadata=usage)])
        await run_stream(message="hi", **base_kwargs(FakeGraph()))
        assert h.builds[0]["model"] == "claude-sonnet-5-6"
        system = h.calls[0]["messages"][0].content
        static, dynamic = system.split(STATIC_DYNAMIC_SPLIT, 1)
        assert static.startswith("be edward")
        assert "Current date and time" in dynamic
        assert h.usage[0]["provider"] == "anthropic" and h.usage[0]["model"] == "claude-sonnet-5-6"

    async def test_a_pulse_turn_builds_the_pulse_route(self, anthropic, monkeypatch):
        from services.graph import streaming
        from tests.fixtures.tool_loop import FakeGraph, ai, base_kwargs, patch_loop_io

        h = patch_loop_io(monkeypatch, tools=[], script=[ai("ok")])
        await streaming.chat_with_memory(message="pack", turn_source="pulse", skip_extraction=True,
                                         **base_kwargs(FakeGraph()))
        assert h.builds[0]["model"] == "claude-haiku-5-5"

    async def test_a_tool_round_replays_the_thinking_and_the_checkpoint_drops_it(self, anthropic, monkeypatch):
        """End to end through the streaming loop with the real adapter and a
        fake Anthropic client: the second request carries the first
        response's thinking block verbatim (signature and all) and the
        dynamic context right after Ellis's message; the checkpoint keeps no
        signature from a finished turn's final answer."""
        from services.claude_chat_model import ChatClaude
        from services.graph import streaming
        from tests.fixtures.fake_anthropic import FakeAnthropic, message, text, thinking, tool_use
        from tests.fixtures.tool_loop import FakeGraph, FakeTool, base_kwargs, patch_loop_io, run_stream

        client = FakeAnthropic([
            message([thinking("Look it up.", "sig-round-1"), tool_use("toolu_1", "web_search", {"query": "tide"})],
                    stop_reason="tool_use"),
            message([thinking("Got it.", "sig-round-2"), text("High tide is at 6.")]),
        ])
        tool = FakeTool("web_search", result="high tide 6pm")
        h = patch_loop_io(monkeypatch, tools=[tool], script=[])

        def _build(model, turn_source=None, **kw):
            h.builds.append({"model": model, "turn_source": turn_source, **kw})
            return ChatClaude(model=model, effort="medium", client=client)

        monkeypatch.setattr(streaming, "_build_llm", _build)
        graph = FakeGraph()
        events = await run_stream(message="when is high tide?", **base_kwargs(graph))
        assert any(e.get("type") == "reasoning" for e in events)
        assert tool.calls == [{"query": "tide"}]
        second = client.calls[1]["messages"]
        roles = [m["role"] for m in second]
        assert roles == ["user", "system", "assistant", "user"]
        assert second[2]["content"][0] == {"type": "thinking", "thinking": "Look it up.", "signature": "sig-round-1"}
        assert second[3]["content"][0]["tool_use_id"] == "toolu_1"
        saved = graph.messages
        assert "sig-round-2" not in repr(saved)
        assert isinstance(saved[-1], AIMessage) and saved[-1].content == "High tide is at 6."
        assert any(isinstance(m, HumanMessage) for m in saved)


class TestTheClosingSummaryCall:
    """When a turn runs out of rounds (or time) the loop makes one last call with no tools to say what
    it did."""

    def _endless(self, monkeypatch):
        from tests.fixtures.tool_loop import FakeTool, ai, call, patch_loop_io

        tool = FakeTool("web_search", lambda a: f"results for {a.get('query')}")
        script = [ai("", call("web_search", query=f"q{i}")) for i in range(3)] + [ai("Here is what I found.")]
        return patch_loop_io(monkeypatch, tools=[tool], script=script)

    async def test_streaming(self, anthropic, monkeypatch):
        from tests.fixtures.tool_loop import FakeGraph, base_kwargs, run_stream

        h = self._endless(monkeypatch)
        await run_stream(message="look it up", max_tool_iterations=3, **base_kwargs(FakeGraph()))
        last = h.calls[-1]
        assert last["tool_choice"] == "none" and last["tools"] == ["web_search"]

    async def test_non_streaming(self, anthropic, monkeypatch):
        from services.graph import streaming
        from tests.fixtures.tool_loop import FakeGraph, base_kwargs

        h = self._endless(monkeypatch)
        await streaming.chat_with_memory(message="look it up", turn_source="mind", skip_extraction=True,
                                         max_tool_iterations=3, **base_kwargs(FakeGraph()))
        last = h.calls[-1]
        assert last["tool_choice"] == "none" and last["tools"] == ["web_search"]
