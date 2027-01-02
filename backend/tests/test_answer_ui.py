"""An answer that is an interface (services/answer_ui.py): Edward is told he can draw one exactly when the
client Ellis writes from draws them, and nothing that wants his words is handed the markup."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from services import answer_ui, message_text
from services.chat_detached import push_text_for
from tests.fixtures.tool_loop import FakeGraph, ai, base_kwargs, patch_loop_io, run_stream
from tests.test_chat_sse_headers import _build_test_app

DRAWN = "Two flights fit.\n\n```ui\n<div class=\"card\">9:40</div>\n<script>let a = `x`;</script>\n```\n\nThe first is cheaper."


@pytest.mark.parametrize("draws", [True, False])
@pytest.mark.asyncio
async def test_he_is_told_only_when_the_client_draws(monkeypatch, draws):
    loop = patch_loop_io(monkeypatch, tools=[], script=[ai("Here.")])
    await run_stream(message="hi", **base_kwargs(FakeGraph(), draws_ui=draws))
    system = str(loop.calls[0]["messages"][0].content)
    assert ("```ui" in system) is draws


@pytest.mark.parametrize("headers, draws", [({"X-Edward-Draws": "ui"}, True), ({}, False), ({"X-Edward-Draws": "maps"}, False)])
def test_the_chat_route_passes_on_what_the_client_said(monkeypatch, headers, draws):
    app = _build_test_app(monkeypatch)
    seen = {}

    async def turn(*args, **kwargs):
        seen.update(kwargs)
        yield {"type": "done", "conversation_id": "c"}

    monkeypatch.setattr("routers.chat.stream_with_memory_events", turn)
    TestClient(app).post("/api/chat", json={"message": "hi", "conversation_id": "c"}, headers=headers)
    assert seen["draws_ui"] is draws


def test_his_words_without_the_markup():
    assert answer_ui.without_ui(DRAWN, "[x]") == "Two flights fit.\n\n[x]\n\nThe first is cheaper."
    # Cut off inside the block; and an ordinary code block is left alone.
    assert answer_ui.without_ui("Here:\n```ui\n<p>half") == "Here:\n"
    assert answer_ui.without_ui("```python\nui = 1\n```") == "```python\nui = 1\n```"


def test_a_notification_and_the_memory_extractor_read_his_words():
    assert push_text_for("```ui\n<p>hi</p>\n```\nTwo flights fit.")[1] == "Two flights fit."
    assert push_text_for("```ui\n<p>hi</p>\n```")[1] == "Done. The answer is in our chat."
    text = message_text.format_conversation([{"role": "assistant", "content": DRAWN}])
    assert "Two flights fit." in text and "The first is cheaper." in text
    assert "<div" not in text and "<script" not in text
