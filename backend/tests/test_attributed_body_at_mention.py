"""An ``@Edward`` tap-mention keeps its leading ``@`` when read from ``attributedBody``, so the
mention is detected."""

from services.heartbeat.imessage_decoder import decode_attributed_body
from tests.fixtures.fake_chatdb import attributed_body

_MENTION = "@Edward you there? Can you answer Jordan’s question above about Sunday"


def test_the_fixture_has_the_shape_of_a_tap_mention():
    utf = _MENTION.encode("utf-8")
    assert len(utf) < 0x80 and len(utf) != len(_MENTION)  # one-byte length, multi-byte text
    assert attributed_body(_MENTION).count(bytes([len(utf)]) + utf) == 1


def test_tap_mention_preserves_leading_at_sign():
    decoded = decode_attributed_body(attributed_body(_MENTION))

    assert decoded is not None
    assert decoded.startswith("@Edward"), (
        f"Tap-mention must decode with the '@' intact so MENTION_PATTERN "
        f"matches. Got: {decoded!r}"
    )
    # Sanity-check the rest of the body survived too.
    assert decoded == _MENTION
    assert "question above" in decoded
