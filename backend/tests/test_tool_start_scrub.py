"""The live "tool started" event never carries a secret."""
import pytest

from services.graph import tool_loop
from services.graph import turn_trace as tt

KEY = "sk-proj-" + "Ab3dE9fGh1JkLmN0pQrS7tUvWx2Yz"


async def _starts(tool_call):
    events = []
    async for event in tool_loop.execute_call(tool_call, [], "conv-scrub", policy=None):
        if event.get("type") == "tool_start":
            events.append(event)
    return events


@pytest.mark.asyncio
async def test_a_secret_in_a_command_never_rides_the_live_start_event():
    starts = await _starts({"name": "bash", "args": {"command": f"curl -H 'Authorization: Bearer {KEY}' https://x.test"}, "id": "c1"})
    assert len(starts) == 1
    assert KEY not in str(starts[0]) and KEY[:20] not in str(starts[0]), starts[0]
    # It still says a tool started, and that something was hidden — the rail shows the thinking and the tool
    # use; only the secret is withheld.
    assert starts[0]["tool_name"] == "bash"
    assert starts[0].get("args_summary") == tt.REDACTED


@pytest.mark.asyncio
async def test_a_secret_in_a_fetched_url_never_rides_the_live_start_event():
    starts = await _starts({"name": "fetch_page_content", "args": {"url": f"https://x.test/?k={KEY}"}, "id": "c2"})
    assert KEY not in str(starts[0]), starts[0]
    assert starts[0].get("args_summary") == tt.REDACTED


@pytest.mark.asyncio
async def test_an_ordinary_summary_is_left_exactly_as_it_was():
    starts = await _starts({"name": "fetch_page_content", "args": {"url": "https://example.com/weather"}, "id": "c3"})
    assert starts[0].get("args_summary") == "https://example.com/weather"


def test_a_server_tools_start_event_is_scrubbed_the_same_way():
    # Anthropic's server tools (web_search, web_fetch) are announced from the response, on a second path
    # that builds its own start event.
    assert tool_loop.live_summary("fetch_page_content", {"url": f"https://x.test/?k={KEY}"}) == tt.REDACTED
    assert tool_loop.live_summary("fetch_page_content", {"url": "https://example.com/a"}) == "https://example.com/a"
    import inspect
    src = inspect.getsource(tool_loop._server_tool_events)
    assert "live_summary(" in src and "_summarize_tool_args(" not in src, \
        "the server-tool path must announce through live_summary"


@pytest.mark.asyncio
async def test_a_key_cut_off_by_the_summarys_length_is_still_hidden():
    # The summary is the first 60 characters.
    command = "x" * 50 + " " + KEY
    assert KEY not in (tool_loop._streaming()._summarize_tool_args("bash", {"command": command}) or "")
    starts = await _starts({"name": "bash", "args": {"command": command}, "id": "c4"})
    assert starts[0].get("args_summary") == tt.REDACTED


def test_the_stored_trace_hides_a_cut_off_key_too():
    b = tt.TraceBuilder(summarize=tool_loop._streaming()._summarize_tool_args)
    b.note_tool("bash", {"command": "x" * 50 + " " + KEY}, "ok", 5)
    tool = b.build(memory_hits=None)["tools"][0]
    assert tool["args_summary"] == tt.REDACTED, tool


def test_a_file_edit_that_only_mentions_a_credential_path_keeps_its_summary():
    # Ellis wants to see the tool use.
    args = {"command": "create", "path": "/tmp/notes.md", "file_text": "remember: never commit ~/.env"}
    plain = tool_loop._streaming()._summarize_tool_args("str_replace_based_edit_tool", args)
    assert tool_loop.live_summary("str_replace_based_edit_tool", args) == plain
