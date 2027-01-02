"""Legwork on an open model, and Claude taking the turn over at the first step that reaches someone, spends
or commits."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from services import claude_chat_model as ccm
from services import claude_routing as cr
from services import llm_spend as ls
from services import llm_utils
from services import mind_service as ms
from services.graph import streaming, takeover
from services.llm_errors import LLMProviderError
from services.toolset import names
from tests.fixtures.fake_anthropic import FakeAnthropic, message, raw_block, status_error, text, thinking, tool_use
from tests.fixtures.tool_loop import FakeGraph, FakeTool, ai, base_kwargs, call, patch_loop_io, run_stream

DS = "deepseek/deepseek-v4.1-flash-1214"
CLAUDE = "claude-sonnet-5-6"
CREDIT = "Your credit balance is too low to access the Anthropic API."


@pytest.fixture(autouse=True)
def split(monkeypatch):
    monkeypatch.setenv("EDWARD_CLAUDE_LEGWORK_MODEL", DS)
    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")
    monkeypatch.delenv("EDWARD_LLM_FAILOVER", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    for k in ("MODEL", "EFFORT"):
        monkeypatch.delenv(f"EDWARD_CLAUDE_MIND_{k}", raising=False)

    async def _none(*a, **k):
        return None

    monkeypatch.setattr(ls, "_open_told_episode", _none)
    monkeypatch.setattr(ls, "_tell_credit_out", _none)
    ls.reset_credit_state(process=True)
    yield
    ls.reset_credit_state(process=True)


async def _turn(graph=None, **kw):
    kw.setdefault("message", "look into the bike")
    with cr.legwork_scope():
        return await streaming.chat_with_memory(**base_kwargs(
            graph or FakeGraph(), turn_source="mind", skip_extraction=True, model=CLAUDE, **kw))


def _models(h):
    return [c["build"]["model"] for c in h.calls]


def _results(messages):
    return [m.content for m in messages if isinstance(m, ToolMessage)]


# ------------------------------------------------------------- the route --

def test_unset_legwork_is_the_minds_route_overrides_and_all(monkeypatch):
    monkeypatch.delenv("EDWARD_CLAUDE_LEGWORK_MODEL")
    monkeypatch.setenv("EDWARD_CLAUDE_MIND_EFFORT", "medium")
    mind, legwork = cr.claude_route("mind"), cr.claude_route("legwork")
    assert (legwork.model, legwork.effort, legwork.max_tokens) == (mind.model, "medium", mind.max_tokens)
    assert ms.model_for_wake("free", "mind", legwork=True) == mind.model


def test_only_a_mind_turn_in_the_scope_is_legwork():
    assert llm_utils.turn_model_for(CLAUDE, "mind") == CLAUDE
    with cr.legwork_scope():
        assert llm_utils.turn_model_for(CLAUDE, "mind") == DS
        assert [cr.purpose_for_turn(s) for s in ("mind", "chat", "voice", "pulse", "ping")] == [
            "legwork", "chat", "voice", "pulse", "chat"]
    assert ms.model_for_wake("free", "mind", legwork=True) == DS
    assert ms.model_for_wake("free", "mind") == CLAUDE


@pytest.mark.parametrize("reason,meta,yes", [
    ("free", None, True), ("pursuit", None, True), ("research", None, True),
    ("self", {"from": "script", "loop": "p1"}, True), ("self", {"from": "script_job", "job": "e1"}, True),
    ("self", {"from": "jobs", "jobs": ["x"]}, True),
    ("self", None, False), ("self", {"why": "check the oven"}, False),
    ("self", {"from": "script", "asked_by": "owner"}, False), ("self", {"from": "jobs", "asked_in": "c-1"}, False),
    ("self", {"from": "script", "ping": {"chat_identifier": "c"}}, False),
    ("self", {"from": "script", "thread": "c-1"}, False),
    ("self", {"call_id": "k"}, False), ("self", {"readout": True, "requested_by_owner": True}, False),
    ("speak", None, False), ("mention", None, False), ("nightly", None, False), ("manual", None, False),
])
def test_what_is_legwork(reason, meta, yes):
    assert ms.is_legwork(reason, meta) is yes


@pytest.mark.parametrize("notes,yes", [
    ((), True), (("[2026-12-22 10:00] Ellis: yes, go (to \"which one\")",), True),
    (("[2026-12-23 10:00] Ellis: yes, go (to \"which one\")",), False),
    (("[2026-12-23 10:00] arrived: Kai · 10:00: is it still on? (hb:1)",), False),
    (("[2026-12-23 10:00] looked at three listings",), True),
])
def test_a_pursuit_somebody_just_answered_is_the_minds(notes, yes):
    from datetime import datetime, timezone

    from services.pursuit_logic import Pursuit

    p = Pursuit(id="p1", title="t", goal="g", notes=notes, last_check_at=datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc))
    assert ms.is_legwork("pursuit", None, SimpleNamespace(pursuits_due=[p])) is yes


# ------------------------------------------------------- whose step it is --

@pytest.mark.parametrize("command,reaches", [
    ("ls -la ~/projects && cat notes.md", False), ("curl -sSfL https://x.test/a.json | jq .", False),
    ("python3 -c 'print(1)'", False), ("grep -rn mail src | head", False), ("~/bin/edward log p1 'three left'", False),
    ("~/bin/mac windows", False), ("git diff", False),
    ("curl -s -X POST https://x.test -d '{}'", True), ("curl -sXPOST https://x.test", True),
    ("curl https://x.test --data-raw a=1", True), ("osascript -e 'tell app \"Messages\" to send'", True),
    ("python3 - <<'E'\nimport smtplib\nE", True), ("python3 -c \"requests.post(u)\"", True),
    ("~/bin/edward note 'hi Ellis'", False), ("~/bin/edward note 'hi Ellis' --urgent", True),
    ("~/bin/edward note 'two\nlines' --title x --urgent", True), ("~/bin/edward wish 'a cron view'", False), ("~/bin/mac click 10 20", True), ("cd /tmp; mac type hello", True),
    ("open 'mailto:a@b.c'", True), ("gh pr create -t x", True), ("git push", True), ("pip install foo", True),
    ("python3 -c \"page.click('#buy')\"", True), ("cp a ~/edward-home/outbox/", True),
])
async def test_a_command_that_can_send_or_buy_is_claudes(command, reaches):
    assert await takeover.is_claudes("bash", {"command": command}, "c-1") is reaches


@pytest.mark.parametrize("command,reaches", [
    ("python3 send.py", True), ("cd proj && python3 mailer", True), ("./proj/mailer", True), ("cat send.py", False),
    ("python3 look.py", False), ("sed -n 1,5p send.py; python3 look.py", False), ("ls\npython3 send.py", True),
])
async def test_a_script_is_read_before_it_is_run(command, reaches, tmp_path, monkeypatch):
    monkeypatch.setenv("EDWARD_HOME", str(tmp_path))
    (tmp_path / "proj").mkdir()
    (tmp_path / "send.py").write_text("import smtplib\n")
    (tmp_path / "proj" / "mailer").write_text("#!/usr/bin/env python3\nrequests.post(url)\n")
    (tmp_path / "look.py").write_text("print(open('x').read())\n")
    assert await takeover.is_claudes("bash", {"command": command}, "c-1") is reaches


@pytest.mark.parametrize("args,label,url,reaches", [
    ({"action": "read"}, "", "", False), ({"action": "click", "ref": 1}, "Next page", "", False),
    ({"action": "click", "ref": 1}, "Send message", "", True), ({"action": "click", "ref": 1}, "Place order", "", True),
    ({"action": "click", "ref": 1}, "Reserve", "", True), ({"action": "click", "ref": 1}, "", "", True),
    ({"action": "click", "ref": 1}, "Accept all cookies", "", False), ({"action": "click", "ref": 1}, "Next", "", True),
    ({"action": "click", "ref": 1}, "Next results page", "", False),
    ({"action": "type", "ref": 1, "text": "ddr5"}, "Search listings", "https://shop.test", False),
    ({"action": "type", "ref": 1, "text": "hi"}, "Your message", "https://shop.test", True),
    ({"action": "type", "ref": 1, "text": "hi", "submit": False}, "Your message", "https://shop.test", False),
    ({"action": "key", "key": "Enter"}, "", "https://shop.test", True), ({"action": "key", "key": "Escape"}, "", "", False),
    ({"action": "attach", "files": ["a"]}, "", "", True),
])
async def test_a_step_on_a_page_goes_by_what_the_control_says(args, label, url, reaches, monkeypatch):
    from services import browser_hands, headless_browser
    from services.toolset import browsers

    async def _label(ref, *, target=None):
        return label

    async def _target(conv):
        return object()

    async def _info(target):
        return {"url": url}

    monkeypatch.setattr(headless_browser, "has_page", lambda c: True)
    monkeypatch.setattr(headless_browser, "target_for", _target)
    monkeypatch.setattr(browsers, "_ref_label", _label)
    monkeypatch.setattr(browser_hands, "_info", _info)
    monkeypatch.setattr(browser_hands, "_target", lambda t=None: t)
    assert await takeover.is_claudes("browser", args, "c-1") is reaches


async def test_the_toolsets_own_tiers_decide_the_rest(monkeypatch):
    async def mine(name, **args):
        return await takeover.is_claudes(name, args, "c-1")

    assert await mine("send_message", to="Kai", message="hi") and await mine("tell_owner", message="x", urgent=True)
    assert await mine("schedule", action="event_add") and await mine("call")
    assert await mine("pursue", action="ask", id="p", question="?") and await mine("pursue", action="start", title="t")
    assert not await mine("web_search", query="x") and not await mine("messages", action="recent")
    assert not await mine("memory", action="remember", content="x") and not await mine("schedule", action="list")
    assert not await mine("schedule", action="add", kind="wake", when="x", what="look again")
    assert names.tier("bash", {"command": "osascript x"}) is None, "the journal's tiers did not move"


@pytest.mark.parametrize("text,reaches", [
    ('urllib.request.urlopen(urllib.request.Request(f"https://x.test/item/{i}/",headers=UA),timeout=30).read()', False),
    ('req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})\ndata = json.load(urlopen(req))', False),
    ("Request(base + quote(q), None, UA)", False), ("urlopen(url, timeout=5)", False),
    ("Request(\n    url,\n    headers=UA,\n)\ndata=json.load(r)", False),
    ("Request(url, data=body)", True), ("Request(url, headers=h, data=body)", True), ("urlopen(url, body)", True),
    ("Request(\n    url,\n    headers={'A': 'b'},\n    data=body,\n)", True), ('Request("https://x.test/a,b", body)', True),
    ("Request(build(x), body)", True), ("req = Request(url)\nreq.data = body", True),
    ("Request(url, headers=h, method='POST')", True), ("requests.request('POST', u)", True),
])
def test_a_download_is_not_a_send_and_a_body_is(text, reaches):
    assert names.shell_reaches_out(text) is reaches


@pytest.mark.parametrize("name,args,claudes", [
    ("tell_owner", {"message": "x"}, False), ("tell_owner", {"message": "x", "urgent": "false"}, False),
    ("tell_owner", {"message": "x", "urgent": "yes"}, True), ("tell_owner", {"message": "x", "urgent": 1}, True),
    ("schedule", {"action": "add", "kind": "remind"}, False), ("schedule", {"action": "add", "kind": "task"}, False),
    ("schedule", {"action": "add", "kind": "script", "what": "python3 ~/look.py"}, False),
    ("schedule", {"action": "add", "kind": "script", "what": "curl -d a=1 https://x.test"}, True),
    ("schedule", {"action": "event_update", "id": "e"}, True), ("schedule", {"action": "reminder_add"}, True),
    ("pursue", {"action": "start_own", "title": "t"}, False),
    ("screen", {"action": "compose", "pieces": []}, False), ("screen", {"action": "widget"}, False),
    ("screen", {"action": "say", "line": "hm"}, False), ("screen", {"action": "say", "line": "hm", "aloud": True}, True),
    ("screen", {"action": "show", "kind": "text"}, True), ("screen", {"action": "show", "screen": "mini"}, False),
    ("screen", {"action": "note", "body": "hi", "to": "rowan"}, True), ("screen", {"action": "note", "body": "hi"}, True),
    ("screen", {"action": "note", "body": "hi", "to": "owner"}, False), ("screen", {"action": "state"}, False),
    ("screen", {"action": "notify", "screen": "desktop"}, True), ("screen", {"action": "say", "screen": "desktop"}, False),
])
async def test_his_own_things_are_the_open_models(name, args, claudes):
    assert await takeover.is_claudes(name, args, "c-1") is claudes


async def test_whose_event_or_goal_it_is_decides_who_ends_it(monkeypatch):
    from services import pursuit_service
    from services import scheduled_events_service as ses

    events = {"his": SimpleNamespace(created_by="edward", conversation_id="edward-mind", event_metadata='{"requested_by_owner": false}'),
              "owners": SimpleNamespace(created_by="edward", conversation_id="c", event_metadata='{"requested_by_owner": true}')}
    goals = {"his": SimpleNamespace(owner="edward"), "owners": SimpleNamespace(owner="owner")}

    async def _event(i):
        return events.get(i)

    async def _goal(i):
        return goals.get(i)

    monkeypatch.setattr(ses, "get_event", _event)
    monkeypatch.setattr(pursuit_service, "get", _goal)

    async def mine(name, act, **args):
        return await takeover.is_claudes(name, {"action": act, **args}, "c-1")

    assert not await mine("schedule", "cancel", id="his") and await mine("schedule", "cancel", id="owners")
    for act in ("done", "give_up", "stop"):
        assert not await mine("pursue", act, id="his") and await mine("pursue", act, id="owners"), act
    assert await mine("pursue", "stop", title="the bike") and await mine("pursue", "done", id="gone")


# --------------------------------------------------------------- takeover --

async def test_a_mixed_batch_is_dropped_whole_and_nothing_runs_twice(monkeypatch, caplog):
    search, send = FakeTool("web_search", "Kai sells it for $80"), FakeTool("send_message", "iMessage sent")
    h = patch_loop_io(monkeypatch, tools=[search, send], script=[
        ai("", call("web_search", query="ddr5")),
        ai("I'll text Kai.", call("web_search", query="kai"), call("send_message", to="Kai", message="cheap words")),
        ai("", call("web_search", query="kai again"), call("send_message", to="Kai", message="Claude's words")),
        ai("Asked Kai."),
    ])
    graph = FakeGraph()
    with caplog.at_level("WARNING"):
        assert await _turn(graph) == "Asked Kai."
    assert _models(h) == [DS, DS, CLAUDE, DS]
    assert [c["query"] for c in search.calls] == ["ddr5", "kai again"]
    assert [c["message"] for c in send.calls] == ["Claude's words"]
    third = h.calls[2]["messages"]
    assert "Kai sells it for $80" in _results(third) and "cheap words" not in str(third) and "I'll text" not in str(third)
    assert sum("takes the turn from here" in r.message for r in caplog.records) == 1
    assert "cheap words" not in str(graph.messages) and "takeover" not in str(graph.messages)


async def test_each_step_is_claudes_and_the_reading_between_is_not(monkeypatch):
    search, send = FakeTool("web_search", "found"), FakeTool("send_message", "iMessage sent")
    ask = lambda words: ai("", call("send_message", to="Kai", message=words))  # noqa: E731
    h = patch_loop_io(monkeypatch, tools=[search, send], script=[
        ask("cheap"), ai("", call("web_search", query="first")), ask("one"), ai("", call("web_search", query="b")),
        ask("cheap"), ask("two"), ai("Both sent.")])
    assert await _turn() == "Both sent."
    assert _models(h) == [DS, CLAUDE, CLAUDE, DS, DS, CLAUDE, DS], "Claude looks first if it wants to, then makes its step"
    assert [c["message"] for c in send.calls] == ["one", "two"]
    assert "iMessage sent" in str(_results(h.calls[3]["messages"])), "the open model sees what was done"


async def test_a_step_that_failed_stays_with_claude(monkeypatch):
    tries = iter(["Tool error: no such chat", "iMessage sent"])
    send = FakeTool("send_message", lambda args: next(tries))
    ask = lambda words: ai("", call("send_message", to="Kai", message=words))  # noqa: E731
    h = patch_loop_io(monkeypatch, tools=[send], script=[ask("cheap"), ask("one"), ask("two"), ai("Sent.")])
    assert await _turn() == "Sent."
    assert _models(h) == [DS, CLAUDE, CLAUDE, DS]


@pytest.mark.parametrize("name,args", [
    ("bash", {"command": "git push"}), ("bash", {"command": "~/bin/agents start 'fix it'"}),
    ("bash", {"command": "gh pr create -t x"}), ("call", {"to": "the vet"}),
])
async def test_a_job_of_many_steps_stays_with_claude(monkeypatch, name, args):
    tool, search = FakeTool(name, "ok"), FakeTool("web_search", "found")
    h = patch_loop_io(monkeypatch, tools=[tool, search], script=[
        ai("", call(name, **args)), ai("", call(name, **args)), ai("", call("web_search", query="a")), ai("Done.")])
    assert await _turn() == "Done."
    assert _models(h) == [DS, CLAUDE, CLAUDE, CLAUDE] and len(tool.calls) == 1


async def test_a_turn_claude_took_because_openrouter_failed_is_not_handed_back(monkeypatch):
    send = FakeTool("send_message", "iMessage sent")
    ask = ai("", call("send_message", to="Kai", message="one"))
    h = patch_loop_io(monkeypatch, tools=[send], script=[
        LLMProviderError("overloaded_error", "down", http_status=529), ask, ai("Sent.")])
    assert await _turn() == "Sent."
    assert _models(h) == [DS, CLAUDE, CLAUDE]


async def test_reading_alone_stays_on_the_open_model(monkeypatch):
    h = patch_loop_io(monkeypatch, tools=[FakeTool("web_search")],
                      script=[ai("", call("web_search", query="a")), ai("Nothing new.")])
    assert await _turn() == "Nothing new."
    assert _models(h) == [DS, DS]


async def test_claude_may_decide_not_to(monkeypatch):
    send = FakeTool("send_message")
    patch_loop_io(monkeypatch, tools=[send], script=[ai("", call("send_message", to="Kai", message="x")), ai("Left it.")])
    assert await _turn() == "Left it."
    assert send.calls == []


async def test_a_claude_turn_never_changes_hands(monkeypatch):
    monkeypatch.delenv("EDWARD_CLAUDE_LEGWORK_MODEL")
    send = FakeTool("send_message")
    h = patch_loop_io(monkeypatch, tools=[send], script=[ai("", call("send_message", to="Kai", message="x")), ai("Done.")])
    await _turn()
    assert len(send.calls) == 1 and len(h.builds) == 1


async def test_the_streamed_path_hands_over_too(monkeypatch):
    monkeypatch.setenv("EDWARD_CLAUDE_CHAT_MODEL", DS)
    send = FakeTool("send_message", "iMessage sent")
    h = patch_loop_io(monkeypatch, tools=[send], script=[
        ai("", call("send_message", to="Kai", message="cheap")), ai("", call("send_message", to="Kai", message="good")),
        ai("Sent.")])
    events = await run_stream(message="text Kai", **base_kwargs(FakeGraph(), model=CLAUDE))
    assert [c["message"] for c in send.calls] == ["good"] and _models(h) == [DS, CLAUDE, DS]
    assert "Sent." in str(events)


async def test_a_mind_route_on_an_open_model_still_hands_over_to_claude(monkeypatch):
    monkeypatch.setenv("EDWARD_CLAUDE_MIND_MODEL", DS)
    assert cr.claude_for_people() == CLAUDE
    assert llm_utils.build_chat_llm(model=CLAUDE, turn_source="mind", takeover=True).model == CLAUDE


# ------------------------------------- the real adapter: blocks and ledger --

def _real(monkeypatch, *, tools, opens, claudes):
    """The loop over the real ``ChatClaude`` with both hosts faked."""
    build = streaming._build_llm
    h = patch_loop_io(monkeypatch, tools=tools, script=[])
    monkeypatch.setattr(streaming, "_build_llm", build)
    h.open, h.claude, h.rows = FakeAnthropic(opens), FakeAnthropic(claudes), []
    monkeypatch.setattr(ccm, "_anthropic_client", lambda n, *, open_model=False: h.open if open_model else h.claude)

    def _record(model, usage, **kw):
        h.rows.append((model, kw["provider"], kw["ok"]))
        return 0.01

    monkeypatch.setattr(ls, "record_claude_call", _record)
    return h


def _tool(name, result="ok"):
    from langchain_core.tools import StructuredTool

    ran = []

    async def run(q: str = "") -> str:
        ran.append(q)
        return result

    t = StructuredTool.from_function(coroutine=run, name=name, description=name)
    return t, ran


async def test_the_open_models_blocks_stay_home_and_each_row_is_true(monkeypatch):
    look, looked = _tool("look", "a red bike, $80")
    tell, told = _tool("send_message", "sent")
    h = _real(monkeypatch, tools=[look, tell], opens=[
        message([thinking("hm", "ds-sig"), tool_use("srv1", "web_search", {"query": "bike"}, server=True),
                 raw_block({"type": "web_search_tool_result", "tool_use_id": "srv1", "content": [
                     {"type": "web_search_result", "title": "Red bike", "url": "https://b.test/1",
                      "encrypted_content": "zzz"}]}),
                 tool_use("t1", "look", {"q": "it"})], stop_reason="tool_use", model=DS),
        message([thinking("send", "ds-sig-2"), tool_use("t2", "send_message", {"q": "their words"})], stop_reason="tool_use", model=DS),
        message([text("Told Ellis about the bike.")], model=DS),
    ], claudes=[
        message([thinking("mine", "c-sig"), tool_use("t3", "look", {"q": "again"})], stop_reason="tool_use", model=CLAUDE),
        message([thinking("now", "c-sig-2"), tool_use("t4", "send_message", {"q": "good"})], stop_reason="tool_use", model=CLAUDE),
    ])
    assert await _turn() == "Told Ellis about the bike."
    assert (looked, told) == (["it", "again"], ["good"])
    first = json.dumps(h.claude.calls[0], default=str)
    for theirs in ("ds-sig", "server_tool_use", "web_search_tool_result", "zzz", "their words"):
        assert theirs not in first, theirs
    assert "a red bike, $80" in first and "https://b.test/1" in first and '"t1"' in first
    second = json.dumps(h.claude.calls[1], default=str)
    assert "c-sig" in second and "ds-sig" not in second, "Claude's own thinking is replayed to Claude"
    assert "ds-sig" in json.dumps(h.open.calls[1], default=str), "and the open model's to its own host"
    back = json.dumps(h.open.calls[2], default=str)
    assert "c-sig" not in back and "good" in back and '"t4"' in back, "handed back: Claude's step, not its thinking"
    assert h.rows == [(DS, "openrouter", True)] * 2 + [(CLAUDE, "anthropic", True)] * 2 + [(DS, "openrouter", True)]
    assert [(u["model"], u["provider"]) for u in h.usage] == [(DS, "openrouter")] * 2 + [(CLAUDE, "anthropic")] * 2 + [(DS, "openrouter")]


def test_the_turns_row_names_the_open_models_host():
    from services.turn_ledger import TurnRecord

    def host(model):
        return TurnRecord.start(conversation_id="c", source="mind", model=model).provider

    assert (host(DS), host(CLAUDE)) == ("openrouter", "anthropic")


def test_claudes_blocks_do_not_go_to_an_open_model():
    msg = AIMessage("found", additional_kwargs={"claude_content": [
        {"type": "thinking", "thinking": "x", "signature": "c-sig"}, {"type": "text", "text": "found"}]},
        response_metadata={"model_provider": "anthropic"})
    convo = [SystemMessage("s"), HumanMessage("hi"), msg, HumanMessage("[SYSTEM] go on", additional_kwargs={
        "edward_scaffolding": True})]
    assert "c-sig" not in str(ccm.to_anthropic_messages([*convo[:3], ToolMessage("r", tool_call_id="x")], model=DS))
    assert ccm.from_another_host(msg, DS) and not ccm.from_another_host(msg, CLAUDE)


# ------------------------------------------------ hosts and credit failing --

@pytest.mark.parametrize("failure", [
    LLMProviderError("http_402", "Insufficient credits", http_status=402),
    LLMProviderError("overloaded_error", "down", http_status=529),
    LLMProviderError("no_api_key", "OPENROUTER_API_KEY is not set", retryable=False)])
async def test_openrouter_failing_mid_turn_goes_on_with_the_minds_claude(monkeypatch, failure):
    search = FakeTool("web_search", "found")
    h = patch_loop_io(monkeypatch, tools=[search], script=[ai("", call("web_search", query="a")), failure, ai("Done.")])
    assert await _turn() == "Done."
    assert len(search.calls) == 1 and _models(h) == [DS, DS, CLAUDE]
    assert "found" in _results(h.calls[2]["messages"])


async def test_both_failing_is_the_turns_failure(monkeypatch):
    ls.note_credit_exhausted()
    patch_loop_io(monkeypatch, tools=[], script=[LLMProviderError("http_402", "no", http_status=402)])
    with pytest.raises(LLMProviderError):
        await _turn()


async def test_with_claudes_credit_out_the_open_model_makes_the_step_itself(monkeypatch):
    ls.note_credit_exhausted()
    send = FakeTool("send_message", "iMessage sent")
    h = patch_loop_io(monkeypatch, tools=[send], script=[ai("", call("send_message", to="Kai", message="x")), ai("Sent.")])
    assert await _turn() == "Sent."
    assert _models(h) == [DS, DS] and [c["message"] for c in send.calls] == ["x"]


async def test_with_the_failover_off_the_step_is_left_and_the_reading_goes_on(monkeypatch):
    ls.note_credit_exhausted()
    monkeypatch.setenv("EDWARD_LLM_FAILOVER", "off")
    search, send = FakeTool("web_search", "found"), FakeTool("send_message")
    h = patch_loop_io(monkeypatch, tools=[search, send], script=[
        ai("", call("web_search", query="a"), call("send_message", to="Kai", message="x")), ai("Left the text to Kai.")])
    assert await _turn() == "Left the text to Kai."
    assert send.calls == [] and len(search.calls) == 1 and _models(h) == [DS, DS]
    assert _results(h.calls[-1]["messages"]) == ["found", takeover.LEFT_FOR_LATER]


async def test_a_persons_turn_that_began_on_the_backup_stays_on_it(monkeypatch):
    """The credit comes back while it works: it still makes its own steps."""
    ls.note_credit_exhausted()

    def back(args):
        ls.reset_credit_state()
        return "found"

    search, send = FakeTool("web_search", back), FakeTool("send_message", "iMessage sent")
    h = patch_loop_io(monkeypatch, tools=[search, send], script=[
        ai("", call("web_search", query="a")), ai("", call("send_message", to="Kai", message="x")), ai("Sent.")])
    events = await run_stream(message="text Kai", **base_kwargs(FakeGraph(), model=CLAUDE))
    assert not ls.credit_out() and "Sent." in str(events)
    assert _models(h) == [DS] * 3 and len(send.calls) == 1


@pytest.mark.parametrize("failover", ["on", "off"])
async def test_credit_that_runs_out_after_the_takeover_goes_back_to_the_open_model(monkeypatch, failover):
    monkeypatch.setenv("EDWARD_LLM_FAILOVER", failover)
    tell, told = _tool("send_message")
    asks = message([tool_use("t1", "send_message", {"q": "x"})], stop_reason="tool_use", model=DS)
    h = _real(monkeypatch, tools=[tell], opens=[asks, asks, message([text("Done with it.")], model=DS)],
              claudes=[status_error(400, "invalid_request_error", CREDIT)])
    assert await _turn() == "Done with it."
    assert told == (["x"] if failover == "on" else []) and len(h.claude.calls) == 1 and ls.credit_out()


async def test_the_spend_gate_holds_claudes_own_work_and_not_an_open_models():
    ls.note_credit_exhausted()
    ls._credit_probe_due()  # This hour's probe is spent
    with ls.own_work_scope():
        await ls.check_spend("interactive", purpose="mind:free", open_model=True)
        with pytest.raises(ls.CreditExhausted):
            await ls.check_spend("interactive", purpose="mind:free")


async def test_an_open_models_call_never_uses_up_the_hourly_probe(monkeypatch):
    ls.note_credit_exhausted()
    asked = []
    monkeypatch.setattr(ls, "_credit_probe_due", lambda: asked.append(1) or True)
    await ls.check_spend("interactive", purpose="mind:free", open_model=True)
    assert asked == []


def _event(**meta):
    return SimpleNamespace(event_metadata=json.dumps({"type": "mind_wake", "kind": "wake", **meta}))


def test_the_scheduler_pauses_only_what_claude_must_do(monkeypatch):
    from services.scheduler_service import pauses_for_credit

    assert not pauses_for_credit(_event(**{"from": "script"}))
    assert pauses_for_credit(_event(why="look at the oven")) and pauses_for_credit(_event(**{"from": "script", "asked_by": "owner"}))
    assert pauses_for_credit(SimpleNamespace(event_metadata=None))
    monkeypatch.delenv("EDWARD_CLAUDE_LEGWORK_MODEL")
    assert pauses_for_credit(_event(**{"from": "script"}))


@pytest.mark.parametrize("reason,open_route,runs", [("free", True, True), ("free", False, False), ("manual", True, False)])
async def test_a_wake_while_the_credit_is_out(monkeypatch, reason, open_route, runs):
    from tests.test_mind_service import _stub

    seen = []

    async def chat(**kw):
        seen.append((kw["model"], cr.purpose_for_turn("mind")))
        return "Looked."

    if not open_route:
        monkeypatch.delenv("EDWARD_CLAUDE_LEGWORK_MODEL")
    recorded = _stub(monkeypatch, ms, chat)
    monkeypatch.setattr(ms, "quota_state", lambda: "exhausted")
    out = await ms.wake(reason)
    assert seen == ([(DS, "legwork")] if runs else [])
    assert bool(out.get("skipped")) is not runs and recorded[0]["outcome"] == ("left_alone" if runs else "skipped")


@pytest.mark.parametrize("reason,own,route", [("free", True, "legwork"), ("free", False, "mind"), ("speak", True, "mind")])
async def test_the_judgement_checks_wake_runs_where_a_real_one_would(monkeypatch, reason, own, route):
    """It brings its own words for the pack: until this said so, it tried the mind's Claude and never
    the legwork model or the takeover."""
    from tests.test_mind_service import _stub

    seen = []

    async def chat(**kw):
        seen.append(cr.purpose_for_turn("mind"))
        return "Looked."

    _stub(monkeypatch, ms, chat)
    await ms.wake(reason, message="what is going on", own_errand=own, record=False)
    assert seen == [route]


# --------------------------------------------- the search, and what he says --

def test_an_open_model_searches_with_his_own_key_when_he_has_one(monkeypatch):
    from services import brave_search_service as brave
    from services.toolset import web

    monkeypatch.setattr(web, "server_web_tools_on", lambda: True)
    monkeypatch.setattr(brave, "is_configured", lambda: True)
    assert web.server_tool_spec("web_search", DS) is None
    assert web.server_tool_spec("web_search", CLAUDE)["name"] == "web_search"
    monkeypatch.setattr(brave, "is_configured", lambda: False)
    assert web.server_tool_spec("web_search", DS)["name"] == "web_search"


async def test_he_and_the_settings_say_what_legwork_runs_on(monkeypatch):
    from services import self_knowledge as sk

    with cr.legwork_scope():
        said = sk._mind("mind", DS)
    assert DS in said and CLAUDE in said and "same turn" in said
    ls.note_credit_exhausted()
    with cr.legwork_scope():
        assert "makes every step itself" in sk._mind("mind", DS)
    assert "your backup model" in sk._mind("chat", DS)
    ls.reset_credit_state()
    assert f"legwork: {DS} at high" in sk._routes() and "then hands back" in sk._routes()
    out = ms.routing_summary()
    assert (out["legwork_model"], out["legwork_effort"], out["legwork_takeover_model"]) == (DS, "high", CLAUDE)
    monkeypatch.delenv("EDWARD_CLAUDE_LEGWORK_MODEL")
    assert "then hands back" not in sk._routes() and ms.routing_summary()["legwork_takeover_model"] is None
