"""A route on a model that is not Claude (``services/open_models``)."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from services import claude_routing, llm_pricing, llm_spend, open_models
from services import claude_chat_model as ccm
from services.claude_chat_model import STATIC_DYNAMIC_SPLIT, ChatClaude

DS = "deepseek/deepseek-v4.1-flash-1214"
TOOL = {"name": "look", "description": "d", "input_schema": {"type": "object", "properties": {}}}


def _marks(value):
    if isinstance(value, dict):
        return ("cache_control" in value) + sum(_marks(v) for v in value.values())
    return sum(_marks(v) for v in value) if isinstance(value, list) else 0


@pytest.mark.parametrize("model,yes", [(DS, True), ("mistralai/mistral-5-flash", True), ("claude-sonnet-5-6", False),
                                       ("gpt-5.6-terra", False), ("", False), (None, False), ("a/b/c", False)])
def test_only_a_vendor_and_model_id_is_an_open_model(model, yes):
    assert open_models.is_open_model(model) is yes


def test_a_route_on_an_open_model_wins_over_the_settings_claude(monkeypatch):
    monkeypatch.setenv("EDWARD_CLAUDE_MIND_MODEL", DS)
    assert claude_routing.claude_model_for("mind", "claude-sonnet-5-6") == DS
    assert claude_routing.claude_model_for("chat", "claude-sonnet-5-6") == "claude-sonnet-5-6"
    assert claude_routing.build_claude_llm("mind", model="claude-sonnet-5-6").model == DS


def test_the_request_carries_nothing_only_claude_takes(monkeypatch):
    monkeypatch.setattr(ccm, "_turn_context", lambda: {"conversation_id": "c-1"})
    llm = ChatClaude(model=DS, effort="high").bind_tools([TOOL])
    kw = llm._request_kwargs([SystemMessage(f"who you are{STATIC_DYNAMIC_SPLIT}it is 5 pm"), HumanMessage("hi")])
    assert "extra_headers" not in kw and _marks(kw) == 0
    extra = kw["extra_body"]
    assert extra["thinking"] == {"type": "adaptive"} and extra["output_config"] == {"effort": "high"}
    assert "fallbacks" not in extra and "cache_control" not in extra and extra["session_id"] == "c-1"
    assert extra["provider"]["zdr"] is True and extra["provider"]["data_collection"] == "deny"
    assert "fp4" not in extra["provider"]["quantizations"]


def test_the_moment_rides_after_the_message_so_the_prefix_holds():
    def ask(now):
        return ChatClaude(model=DS)._request_kwargs(
            [SystemMessage(f"who you are{STATIC_DYNAMIC_SPLIT}{now}"), HumanMessage("hi"),
             AIMessage("", tool_calls=[{"name": "look", "args": {}, "id": "t1"}]), ToolMessage("seen", tool_call_id="t1")])

    a, b = ask("it is 5 pm"), ask("it is 6 pm")
    assert a["system"] == b["system"] and [m["role"] for m in a["messages"]] == ["user", "assistant", "user"]
    first = a["messages"][0]["content"]
    assert first[0] == b["messages"][0]["content"][0] == {"type": "text", "text": "hi"}
    assert "it is 5 pm" in first[-1]["text"] and "not written by the sender" in first[-1]["text"]


def test_a_claude_request_is_unchanged():
    kw = ChatClaude(model="claude-sonnet-5-6")._request_kwargs([SystemMessage("s"), HumanMessage("hi")])
    assert "provider" not in kw["extra_body"] and "anthropic-beta" in kw["extra_headers"] and _marks(kw) > 0


def test_the_hosts_env_pins_them(monkeypatch):
    monkeypatch.setenv("EDWARD_OPEN_HOSTS", "deepinfra, fireworks")
    assert open_models.host_rules()["only"] == ["deepinfra", "fireworks"]


def test_the_price_is_what_the_host_billed():
    usage = {"input_tokens": 5000, "output_tokens": 70, "cache_creation": None, "cost": 0.0008}
    p = llm_pricing.price(DS, usage)
    assert (p.total, p.known, p.input_tokens) == (0.0008, True, 5000)
    assert llm_pricing.price("claude-sonnet-5-6", {**usage, "cost": 0.0}).total > 0


async def test_an_open_models_answer_never_says_claude_is_back(monkeypatch):
    said, rows = [], []
    monkeypatch.setattr(llm_spend, "note_claude_success", lambda: said.append(1))
    monkeypatch.setattr(llm_spend, "_schedule_write", lambda row, cost: rows.append(row) or True)
    monkeypatch.setattr(llm_spend, "WRITES_ENABLED", True)
    seg = ccm._Segment()
    seg.usage = {"input_tokens": 1, "output_tokens": 1, "cost": 0.001}
    ChatClaude(model=DS)._record(seg, {}, {"status": "ok"})
    assert not said and rows[-1]["provider"] == "openrouter"
    ChatClaude(model="claude-sonnet-5-6")._record(seg, {}, {"status": "ok"})
    assert said and rows[-1]["provider"] == "anthropic"


async def test_the_open_client_never_carries_anthropics_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-claude")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    client = ChatClaude(model=DS)._client()
    assert str(client.base_url).startswith("https://openrouter.ai/api")
    assert "sk-claude" not in str(client.auth_headers) and "or-key" in str(client.auth_headers)
    assert "anthropic.com" in str(ChatClaude(model="claude-sonnet-5-6")._client().base_url)


def test_an_open_model_gets_edwards_own_shell_and_editor():
    from services.toolset.computer_tools import COMPUTER_TOOLS

    ours = {t["name"]: t for t in ccm.convert_tools(COMPUTER_TOOLS, DS)}
    assert set(ours) == {"bash", "str_replace_based_edit_tool"}
    assert all("type" not in t and t["input_schema"]["properties"] for t in ours.values())
    assert all("type" in t for t in ccm.convert_tools(COMPUTER_TOOLS, "claude-sonnet-5-6"))
