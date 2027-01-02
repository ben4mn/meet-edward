"""A send to a contact name resolves to a handle first; a name Messages can't resolve is never
reported as sent."""

import asyncio
import threading

import pytest

from services import imessage_service as imsg
from services.graph import tools as graph_tools


# ---------------------------------------------------------------------------
# handle detector + service-level guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("handle", [
    "+15555550174",
    "555-555-0174",
    "(555) 555 0174",
    "15555550174",
    "owner@example.com",
])
def test_valid_handles_accepted(handle):
    assert imsg.looks_like_imessage_handle(handle) is True


@pytest.mark.parametrize("not_handle", [
    "Nate Brooks",
    "nate brooks",
    "Mom",
    "",
    "123",
    "Nate Brooks +1555",  # mixed junk
])
def test_names_and_junk_rejected(not_handle):
    assert imsg.looks_like_imessage_handle(not_handle) is False


def test_service_send_refuses_name_recipient(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("osascript must not run for a name recipient")

    monkeypatch.setattr(imsg.subprocess, "run", boom)
    monkeypatch.setattr(imsg, "is_available", lambda: True)

    result = imsg.send_imessage("Nate Brooks", "hi")

    assert result["success"] is False
    assert "phone" in result["error"].lower() or "email" in result["error"].lower()


def test_service_send_allows_phone_recipient(monkeypatch):
    class _Ok:
        returncode = 0
        stderr = ""

    monkeypatch.setattr(imsg.subprocess, "run", lambda *a, **kw: _Ok())
    monkeypatch.setattr(imsg, "is_available", lambda: True)

    result = imsg.send_imessage("+15555550174", "hi")

    assert result["success"] is True


# ---------------------------------------------------------------------------
# tool-level name resolution
# ---------------------------------------------------------------------------


@pytest.fixture
def _tool_env(monkeypatch):
    sent = {}

    def fake_send(recipient, message):
        sent["recipient"] = recipient
        sent["thread"] = threading.current_thread()
        return {"success": True, "recipient": recipient}

    monkeypatch.setattr(imsg, "send_imessage", fake_send)
    monkeypatch.setattr(imsg, "is_available", lambda: True)
    return sent
