"""Tests for ``ping owner wrote first``."""
from __future__ import annotations

import os
import tempfile

import pytest

from services.heartbeat import listener_imessage
from services import imessage_sent
from tests.fixtures.fake_chatdb import FakeChatDB, attributed_body

CHAT = "+41764044749"


def _db(monkeypatch) -> FakeChatDB:
    path = os.path.join(tempfile.mkdtemp(prefix="edward-owner-wrote-"), "chat.db")
    return FakeChatDB(path).point_listener(monkeypatch)


def test_owner_wrote_first_counts(monkeypatch):
    db = _db(monkeypatch)
    db.add_message(CHAT, "Hi this is Ellis!!", is_from_me=True)
    ping = db.add_message(CHAT, "@edward who is Ellis?", sender=CHAT)
    assert listener_imessage.owner_wrote_in_chat(CHAT, before_rowid=ping) is True


def test_only_the_stranger_wrote(monkeypatch):
    db = _db(monkeypatch)
    ping = db.add_message(CHAT, "@edward who is Ellis?", sender=CHAT)
    assert listener_imessage.owner_wrote_in_chat(CHAT, before_rowid=ping) is False


def test_owners_line_after_the_ping_does_not_count(monkeypatch):
    db = _db(monkeypatch)
    ping = db.add_message(CHAT, "@edward who is Ellis?", sender=CHAT)
    db.add_message(CHAT, "who's this?", is_from_me=True)
    assert listener_imessage.owner_wrote_in_chat(CHAT, before_rowid=ping) is False


def test_edwards_own_send_does_not_count(monkeypatch):
    db = _db(monkeypatch)
    rid = db.add_message(CHAT, "Hi, I'm Edward.", is_from_me=True)
    monkeypatch.setattr(imessage_sent, "is_edward_rowid", lambda r: r == rid)
    signed = db.add_message(CHAT, "Sure thing.\n— Edward", is_from_me=True)
    ping = db.add_message(CHAT, "@edward again", sender=CHAT)
    assert signed and listener_imessage.owner_wrote_in_chat(CHAT, before_rowid=ping) is False


@pytest.mark.parametrize("mutable", [False, True], ids=["0x94", "0x95"])
def test_edwards_long_send_kept_only_in_its_body_does_not_count(monkeypatch, mutable):
    db = _db(monkeypatch)
    text = "Hi, this is Ellis's assistant. He's running ten minutes late and asked me to tell you. " * 4 + "- Edward 🤖"
    assert (len(text.encode()) & 0xFF) in range(0x20, 0x7F), "a printable length byte is what the regex kept"
    db.add_message(CHAT, None, is_from_me=True, attributed=attributed_body(text, mutable=mutable))
    ping = db.add_message(CHAT, "@edward who is Ellis?", sender=CHAT)
    assert listener_imessage.owner_wrote_in_chat(CHAT, before_rowid=ping) is False


def test_no_chat_db_is_false(monkeypatch):
    monkeypatch.setattr(listener_imessage, "CHAT_DB_PATH", "/nonexistent/chat.db")
    assert listener_imessage.owner_wrote_in_chat(CHAT, before_rowid=10) is False
