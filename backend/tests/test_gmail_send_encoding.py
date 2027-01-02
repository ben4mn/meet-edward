"""A short email with non-ASCII text must reach Gmail."""

from __future__ import annotations

import email
import email.policy
import json

import httplib2
import pytest
from googleapiclient.discovery import build

from services import gmail_service

pytestmark = pytest.mark.unit


class RecordingHttp:
    """Takes the request googleapiclient built and answers "sent"."""

    def __init__(self):
        self.requests = []

    def request(self, uri, method="GET", body=None, headers=None, **_kw):
        self.requests.append({"uri": uri, "body": body, "headers": headers})
        answer = {"id": "sent-1", "threadId": "t1", "labelIds": ["SENT"]}
        return httplib2.Response({"status": "200", "content-type": "application/json"}), json.dumps(answer).encode()


@pytest.fixture
def http(monkeypatch):
    http = RecordingHttp()
    service = build("gmail", "v1", http=http, static_discovery=True, cache_discovery=False)

    async def require_service(account=None):
        return service

    async def address(account=None):
        return "owner@gmail.example"

    monkeypatch.setattr(gmail_service, "_require_service", require_service)
    monkeypatch.setattr(gmail_service, "get_email_address", address)
    return http


def uploaded(request):
    """``(metadata, email)`` out of the multipart/related upload."""
    head = f"Content-Type: {request['headers']['content-type']}\r\n\r\n".encode()
    outer = email.message_from_bytes(head + request["body"], policy=email.policy.default)
    metadata, media = outer.iter_parts()
    return json.loads(metadata.get_content()), media.get_content()


@pytest.mark.parametrize("thread_id", [None, "t1"])
@pytest.mark.parametrize("attached", [False, True])
async def test_a_short_email_with_an_emoji_is_sent(http, tmp_path, thread_id, attached):
    body = "Hi — two copies, please.\nCafé pickup at 5.\n\n🤖 Edward"
    paths = []
    if attached:
        path = tmp_path / "résumé.pdf"
        path.write_bytes(b"%PDF-1.4 \xff\x00 bytes")
        paths.append(str(path))

    out = await gmail_service.send_gmail("print@shop.example", "Print job 🖨️", body, attachments=paths,
                                         thread_id=thread_id)

    assert out["error"] is None
    assert out["delivered"] is True
    [request] = http.requests
    metadata, message = uploaded(request)
    assert metadata == ({"threadId": thread_id} if thread_id else {})
    assert message["Subject"] == "Print job 🖨️"
    assert message.get_body(("plain",)).get_content() == body + "\n"
    files = [(a.get_filename(), a.get_content()) for a in message.iter_attachments()]
    assert files == ([("résumé.pdf", b"%PDF-1.4 \xff\x00 bytes")] if attached else [])
