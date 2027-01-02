"""Edward signs every send once."""

from __future__ import annotations

import pytest

from utils.message_signature import SIGNATURE, ensure_message_signature

BODY = "He'll bring the book back when he sees you."


@pytest.mark.parametrize("tail", [
    " – Edward",
    " — Edward",
    "\n\n— Edward 💙",
    "\n\n— Edward 🤖💚",
    "\n\n- Edward 😊",
    "\n\n—Edward",
    "\n\nEdward 🤖",
    " - Edward 🤖",
    "\n\n- Edward 🤖",
    " – Edward\n\n- Edward 🤖",   # An already-doubled one is mended
])
def test_one_canonical_signature_whatever_the_model_wrote(tail):
    out = ensure_message_signature(BODY + tail)
    assert out == f"{BODY}\n\n{SIGNATURE}"
    assert out.count("Edward") == 1


def test_signing_is_idempotent():
    once = ensure_message_signature(BODY)
    assert once == f"{BODY}\n\n{SIGNATURE}"
    assert ensure_message_signature(once) == once
    assert ensure_message_signature(ensure_message_signature(BODY + " – Edward")) == once


@pytest.mark.parametrize("body", [
    "Ask Edward",                    # His name in a sentence, not a sign-off
    "The site is mr-Edward.com",
    "Tell Edward-bot hi",
])
def test_his_name_in_the_text_is_not_taken_for_a_signature(body):
    assert ensure_message_signature(body) == f"{body}\n\n{SIGNATURE}"


def test_a_message_that_is_only_a_signature():
    assert ensure_message_signature("– Edward") == SIGNATURE
