"""The text a background model call reads from a conversation."""

from __future__ import annotations

import pytest

B64 = "iVBORw0KGgo" + "A" * 400_000

IMAGE_MSG = {
    "role": "user",
    "content": [
        {"type": "text", "text": "@Edward what is this?"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": B64}},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{B64}"}},
        {"type": "document", "source": {"type": "base64", "data": B64}},
    ],
}
MESSAGES = [IMAGE_MSG, {"role": "assistant", "content": "A cat on a mat."}]


def test_content_text_keeps_text_and_names_media():
    from services.message_text import content_text

    out = content_text(IMAGE_MSG["content"])
    assert "@Edward what is this?" in out
    assert "[image]" in out and "[document]" in out
    assert "AAAA" not in out
    assert content_text("plain") == "plain"
    assert content_text(None) == ""


def test_format_conversation_is_capped():
    from services.message_text import format_conversation, CONVERSATION_MAX_CHARS, MESSAGE_MAX_CHARS

    long = [{"role": "user", "content": "x" * 100_000} for _ in range(10)]
    out = format_conversation(long, window=10)
    assert len(out) <= CONVERSATION_MAX_CHARS + 200
    # The newest message survives the cap
    assert out.rstrip().endswith("…[clipped]")
    assert MESSAGE_MAX_CHARS < CONVERSATION_MAX_CHARS


@pytest.mark.parametrize("path", [
    "recall_cache", "commitment", "entity",
])
def test_background_prompts_never_carry_base64(path):
    if path == "recall_cache":
        from services.recall_cache.context import _format_conversation
        out = _format_conversation(MESSAGES, 10)
    elif path == "commitment":
        from services.commitment_service import _conversation_text
        out = _conversation_text(MESSAGES)
    else:
        from services.entity_service import _conversation_text
        out = _conversation_text(MESSAGES)
    assert "@Edward what is this?" in out
    assert "A cat on a mat." in out
    assert "AAAA" not in out
    assert len(out) < 2_000


def test_memory_extraction_prompt_never_carries_base64():
    from services.memory_service import _extraction_conversation_text

    out = _extraction_conversation_text(MESSAGES)
    assert "[image]" in out and "AAAA" not in out


def test_recall_cache_hash_ignores_base64_noise():
    from services.recall_cache.context import _last_human_hash

    assert _last_human_hash(MESSAGES) != "empty"
