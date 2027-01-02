"""Several Gmail accounts."""

from __future__ import annotations

import inspect
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text

from services import gmail_service
from tests.fixtures.fake_mail import FakeGmail, hours_ago, install_gmail_accounts

A = "owner@gmail.example"
B = "owner.work@example.com"
CALLBACK = "/api/gmail/oauth/callback"


@pytest.fixture(autouse=True)
def _nothing_reaches_google(monkeypatch):
    import httplib2
    import requests.adapters

    def refuse(*_a, **_k):
        raise AssertionError("a Gmail test tried to reach the network")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", refuse)
    monkeypatch.setattr(httplib2.Http, "request", refuse)
    monkeypatch.setattr(gmail_service, "GMAIL_CLIENT_ID", "edward-test.apps.googleusercontent.com")
    monkeypatch.setattr(gmail_service, "GMAIL_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setattr(gmail_service, "GMAIL_REDIRECT_URI", "https://edward.test/api/gmail/oauth/callback")
    monkeypatch.delenv("GMAIL_ACCOUNT", raising=False)
    gmail_service._pending_oauth.clear()
    monkeypatch.setattr(gmail_service, "_refresh_errors", {})  # Restored after: never leaks into the next file
    monkeypatch.setattr(gmail_service, "_last_refresh_error", None)


@pytest.fixture
async def gmail_db(clean_db):
    from services.database import GmailCredentialsModel, async_session

    async def wipe():
        async with async_session() as session:
            await session.execute(delete(GmailCredentialsModel))
            await session.commit()

    await wipe()
    yield
    await wipe()


async def _add_row(id_, address, token, *, cursor=None, label=None):
    from services.database import GmailCredentialsModel, async_session

    async with async_session() as session:
        row = GmailCredentialsModel(id=id_, access_token=token, refresh_token=f"1//refresh-{token}",
                                    token_expiry=None, email_address=address, last_history_id=cursor)
        if label is not None:
            row.label = label
        session.add(row)
        await session.commit()


async def _row(id_):
    from services.database import GmailCredentialsModel, async_session

    async with async_session() as session:
        return (await session.execute(select(GmailCredentialsModel).where(GmailCredentialsModel.id == id_))
                ).scalar_one_or_none()


@pytest.fixture
async def two(gmail_db, monkeypatch):
    """Two connected accounts in the database: A (the migrated ``default`` row, cursor 100) and B
    (``acct-b``, labelled work, cursor 200); each account's API is its own FakeGmail, chosen by its
    access token."""
    fakes = {"tok-a": FakeGmail(A), "tok-b": FakeGmail(B)}
    await _add_row("default", A, "tok-a", cursor="100")
    await _add_row("acct-b", B, "tok-b", cursor="200", label="work")
    monkeypatch.setattr(gmail_service, "_build_service", lambda creds: fakes[creds.token])
    return SimpleNamespace(a=fakes["tok-a"], b=fakes["tok-b"])


# ------------------------------------------------------------- migration --

@pytest.mark.integration
async def test_the_single_account_migrates_in_place(gmail_db):
    from services import database
    from services.database import engine

    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE gmail_credentials DROP COLUMN IF EXISTS label"))
        await conn.execute(text("ALTER TABLE gmail_credentials DROP COLUMN IF EXISTS last_sync_at"))
        await conn.execute(text(
            "INSERT INTO gmail_credentials (id, access_token, refresh_token, email_address, last_history_id) "
            "VALUES ('default', 'tok-a', '1//refresh-a', :a, '12790342')"), {"a": A})
    async with engine.begin() as conn:
        await database.migrate_gmail_accounts(conn)
    assert "migrate_gmail_accounts" in inspect.getsource(database.init_db)

    accounts = await gmail_service.account_list()
    assert [(x["id"], x["address"], x["primary"], x["label"]) for x in accounts] == [("default", A, True, None)]
    assert await gmail_service.get_last_history_id() == "12790342"
    assert await gmail_service.get_last_history_id(account=A) == "12790342"
    row = await _row("default")
    assert row.refresh_token == "1//refresh-a" and row.access_token == "tok-a"


@pytest.mark.integration
async def test_gmail_account_names_the_primary(two, monkeypatch):
    assert [x["address"] for x in await gmail_service.account_list()] == [A, B]
    monkeypatch.setenv("GMAIL_ACCOUNT", B.upper())
    accounts = await gmail_service.account_list()
    assert [x["address"] for x in accounts] == [B, A] and accounts[0]["primary"]
    assert await gmail_service.get_email_address() == B


# --------------------------------------------------------------- listener --

def _added(*ids, labels=("INBOX", "UNREAD")):
    return [{"messagesAdded": [{"message": {"id": i, "threadId": f"t-{i}", "labelIds": list(labels)}}]}
            for i in ids]


@pytest.fixture
def listener(monkeypatch):
    from services import watch_service
    from services.heartbeat import listener_gmail as G

    async def identity(**_kw):
        return SimpleNamespace(person_key="alias:test", display_label="someone", provenance="raw_fallback",
                               alias_key=None)

    monkeypatch.setattr(G, "resolve_contact_identity", identity)
    monkeypatch.setattr(G, "append_identity_raw_data", lambda raw, _i: raw)
    monkeypatch.setattr(watch_service, "kick", lambda ids: None)
    G._states.clear()
    yield G
    G._states.clear()


async def _events():
    import json

    from services.database import HeartbeatEventModel, async_session

    async with async_session() as session:
        rows = (await session.execute(select(HeartbeatEventModel).where(HeartbeatEventModel.source == "gmail"))
                ).scalars().all()
    return {r.source_id: {**json.loads(r.raw_data or "{}"), "summary": r.summary} for r in rows}


@pytest.mark.integration
async def test_two_accounts_poll_independently(two, listener):
    G = listener
    two.a.add("a1", sender="Electric Co <bills@power.example>", subject="Your bill", to=A,
              internal_date=hours_ago(0.1))
    two.a.history_records, two.a.history_id = _added("a1"), "150"
    two.b.add("b1", sender="Facebook <notification@facebookmail.com>", subject="New message about Couch",
              to=B, internal_date=hours_ago(0.1))
    two.b.history_records, two.b.history_id = _added("b1"), "300"

    await G._poll_once()

    events = await _events()
    assert set(events) == {"gmail:a1", "gmail:acct-b:b1"}
    assert events["gmail:a1"]["account"] == A and events["gmail:a1"]["mail_id"] == "gmail:a1"
    assert events["gmail:acct-b:b1"]["account"] == B
    assert events["gmail:acct-b:b1"]["mail_id"] == f"gmail:{B}:b1"
    assert "work" in events["gmail:acct-b:b1"]["summary"], "a second account's mail says which account"
    assert ("history", "100") in two.a.calls and ("history", "200") in two.b.calls, "each from its own cursor"
    assert (await _row("default")).last_history_id == "150"
    assert (await _row("acct-b")).last_history_id == "300"
    assert (await _row("acct-b")).last_sync_at is not None

    # A fails; B keeps going and A's cursor stays where it was.
    from tests.fixtures.fake_mail import FakeHttpError

    two.a.history_error = FakeHttpError(503, "Service Unavailable")
    two.b.add("b2", sender="Seller <s@example.com>", subject="Still available?", to=B,
              internal_date=hours_ago(0.05))
    two.b.history_records, two.b.history_id = _added("b1", "b2"), "310"
    await G._poll_once()
    assert "gmail:acct-b:b2" in await _events()
    assert (await _row("default")).last_history_id == "150"
    assert (await _row("acct-b")).last_history_id == "310"
    state = G.listener_state()["accounts"]
    assert "503" in (state["default"]["last_error"] or "") and state["acct-b"]["last_error"] is None
    assert state["acct-b"]["address"] == B and state["acct-b"]["last_ok_at"]


@pytest.mark.integration
async def test_an_account_connected_while_running_is_polled(two, listener, monkeypatch):
    """A new account needs no restart: the next poll seeds it from Gmail's current history id and stores
    nothing old."""
    G = listener
    fakes = {"tok-a": two.a, "tok-b": two.b, "tok-c": FakeGmail("third@example.com")}
    monkeypatch.setattr(gmail_service, "_build_service", lambda creds: fakes[creds.token])
    await _add_row("acct-c", "third@example.com", "tok-c")
    fakes["tok-c"].history_id = "777"
    await G._poll_once()
    assert (await _row("acct-c")).last_history_id == "777"
    assert not [k for k in await _events() if "acct-c" in k]


# ------------------------------------------------------------- the tools --

@pytest.fixture
def mail_world(monkeypatch):
    """No database: two Gmail accounts as fakes, A the primary."""
    a, b = FakeGmail(A), FakeGmail(B)
    install_gmail_accounts(monkeypatch, [("default", a, None), ("acct-b", b, "work")])
    from services import mail_service

    async def owners():
        return [A, B]

    monkeypatch.setattr(mail_service, "owner_addresses", owners)
    return SimpleNamespace(a=a, b=b)


@pytest.mark.unit
async def test_mail_search_covers_every_account_or_the_one_named(mail_world):
    from services.toolset import mail

    mail_world.a.add("a1", sender="Electric Co <bills@power.example>", subject="Your bill", to=A,
                     internal_date=hours_ago(2))
    mail_world.b.add("b1", thread="tb", sender="Facebook <notification@facebookmail.com>",
                     subject="New message about Couch", to=B, internal_date=hours_ago(1))
    out = await mail.mail_search(None, "gmail", None, False, None)
    assert "id=gmail:a1" in out and f"id=gmail:{B}:b1" in out
    assert f"(thread gmail:{B}:thread:tb)" in out
    assert A in out and B in out

    only_b = await mail.mail_search(None, "work", None, False, None)
    assert f"id=gmail:{B}:b1" in only_b and "gmail:a1" not in only_b
    assert f"id=gmail:{B}:b1" in await mail.mail_search(None, B, None, False, None)


@pytest.mark.unit
async def test_qualified_and_unqualified_ids_read_from_the_right_account(mail_world):
    from services.toolset import mail

    assert mail.parse_mail_ref(f"gmail:{B}:b1") == ("gmail", "b1", B)
    assert mail.parse_mail_ref(f"gmail:{B}:thread:tb") == ("gmail_thread", "tb", B)
    assert mail.parse_mail_ref("gmail:thread:t1") == ("gmail_thread", "t1", None)
    assert mail.parse_mail_id("gmail:g1") == ("gmail", "g1")

    mail_world.b.add("b1", thread="tb", sender="Seller <s@example.com>", subject="Couch", to=B)
    qualified = await mail.mail_read(f"gmail:{B}:b1")
    assert "Subject: Couch" in qualified and B in qualified
    unqualified = await mail.mail_read("gmail:b1")  # Not in A: found in B
    assert "Subject: Couch" in unqualified
    assert f'send_message(chat_id="gmail:{B}:b1"' in unqualified
    thread = await mail.mail_read("gmail:thread:tb")
    assert "Couch" in thread


@pytest.mark.unit
async def test_a_reply_goes_from_the_threads_account(mail_world, monkeypatch):
    from services.toolset import mail
    from services.toolset import policy as P
    from services.graph import tools as legacy

    legacy._SEND_HISTORY.clear()

    async def send_and_note(_key, _text, coro, delivered=None):
        return await coro

    monkeypatch.setattr(legacy, "_send_and_note", send_and_note)
    monkeypatch.setattr(legacy, "get_current_conversation_id", lambda: None)
    mail_world.b.add("b1", thread="tb", sender="Seller <seller@example.com>", subject="Couch", to=B,
                     message_id_header="<b1@x>")
    owner = P.TurnPolicy(source="chat", owner_asked=True, may_reach_people=True, may_push=True)

    for chat_id in ("gmail:thread:tb", f"gmail:{B}:b1"):
        address, who, ctx = await mail.resolve_email_target(chat_id, None)
        assert address == "seller@example.com" and ctx["account"] == "acct-b"
        out = await mail.send_email(owner, address=address, who=who, text=f"Still available? {chat_id}",
                                    subject=None, paths=[], reply_ctx=ctx)
        assert f"from {B}" in out
    assert len(mail_world.b.sent) == 2 and mail_world.a.sent == []
    assert mail_world.b.sent[0]["body"] == {"threadId": "tb"}

    # A new email (no thread) goes from the primary.
    address, who, ctx = await mail.resolve_email_target(None, "parker@example.com")
    await mail.send_email(owner, address=address, who=who, text="Hi", subject="Hello", paths=[], reply_ctx=ctx)
    assert len(mail_world.a.sent) == 1


# ------------------------------------------------------------------ OAuth --

@pytest.fixture
def google(monkeypatch):
    """Google's token endpoint and getProfile, stubbed: each exchange mints a fresh access token;
    ``profile`` is whoever Ellis signs in as."""
    from requests_oauthlib import OAuth2Session

    calls: list = []
    profile = {"emailAddress": A}
    fakes: dict = {}

    def fake_fetch_token(self, token_url, **kwargs):
        calls.append({"token_url": token_url, **kwargs})
        tok = f"ya29.new-{len(calls)}"
        fakes[tok] = FakeGmail(profile["emailAddress"])
        self.token = {"access_token": tok, "refresh_token": f"1//new-refresh-{len(calls)}", "token_type": "Bearer",
                      "expires_in": 3600, "expires_at": time.time() + 3600,
                      "scope": list(gmail_service.GMAIL_SCOPES)}
        return self.token

    def build(creds):
        return fakes.get(creds.token) or FakeGmail({"tok-a": A, "tok-b": B}.get(creds.token, "?"))

    monkeypatch.setattr(OAuth2Session, "fetch_token", fake_fetch_token)
    monkeypatch.setattr(gmail_service, "_build_service", build)
    revoked: list = []

    async def revoke(token):
        revoked.append(token)

    monkeypatch.setattr(gmail_service, "_revoke_token", revoke, raising=False)

    async def no_refresh():
        return None

    from services import tool_registry

    monkeypatch.setattr(tool_registry, "refresh_registry", no_refresh)
    from services.heartbeat import listener_gmail

    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(listener_gmail, "ensure_started", nothing)
    monkeypatch.setattr(listener_gmail, "stop_gmail_listener", nothing)
    return SimpleNamespace(calls=calls, profile=profile, revoked=revoked)


@pytest.fixture
async def client():
    from routers import gmail
    from services.auth_service import COOKIE_NAME, create_access_token

    app = FastAPI()
    app.include_router(gmail.router, prefix="/api")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://edward.test") as c:
        c.cookies.set(COOKIE_NAME, create_access_token(), domain="edward.test")
        yield c


async def _start(client, **params) -> dict:
    r = await client.get("/api/gmail/oauth/url", params=params)
    assert r.status_code == 200, r.text
    return {k: v[0] for k, v in parse_qs(urlparse(r.json()["url"]).query).items()}


async def _finish(client, start, code="4/owner-code"):
    return await client.get(CALLBACK, params={"code": code, "state": start["state"]})


@pytest.mark.integration
async def test_adding_a_second_account_leaves_the_first_alone(gmail_db, google, client):
    await _add_row("default", A, "tok-a", cursor="100")
    google.profile["emailAddress"] = B
    r = await _finish(client, await _start(client, label="work"))
    assert r.status_code in (302, 307) and r.headers["location"].endswith("gmail=connected")

    first = await _row("default")
    assert first.access_token == "tok-a" and first.refresh_token == "1//refresh-tok-a"
    assert first.last_history_id == "100"
    accounts = await gmail_service.account_list()
    assert [x["address"] for x in accounts] == [A, B]
    added = accounts[1]
    assert added["label"] == "work" and added["id"] != "default"

    status = (await client.get("/api/gmail/status")).json()
    assert status["configured"] is True and status["email_address"] == A
    assert [x["email_address"] for x in status["accounts"]] == [A, B]
    assert "refresh_token" not in str(status) and "tok-a" not in str(status)


@pytest.mark.integration
async def test_signing_in_again_as_a_connected_account_reconnects_it(gmail_db, google, client):
    await _add_row("default", A, "tok-a", cursor="100")
    await _add_row("acct-b", B, "tok-b", cursor="200", label="work")
    google.profile["emailAddress"] = B.upper()
    r = await _finish(client, await _start(client, account="acct-b"))
    assert r.status_code in (302, 307)
    b = await _row("acct-b")
    assert b.access_token.startswith("ya29.new-") and b.last_history_id == "200" and b.label == "work"
    assert (await _row("default")).access_token == "tok-a"
    assert len(await gmail_service.account_list()) == 2


@pytest.mark.integration
async def test_a_reconnect_for_one_account_refuses_another(gmail_db, google, client):
    await _add_row("default", A, "tok-a")
    await _add_row("acct-b", B, "tok-b", label="work")
    google.profile["emailAddress"] = "someone.else@example.com"
    r = await _finish(client, await _start(client, account="acct-b"))
    assert r.status_code == 400
    assert "someone.else@example.com" in r.json()["error"] and B in r.json()["error"]
    assert (await _row("acct-b")).access_token == "tok-b"
    assert len(await gmail_service.account_list()) == 2


@pytest.mark.integration
async def test_a_callback_from_another_browser_is_refused(gmail_db, google, client):
    """The state is bound to the browser session that pressed Add: a callback without that browser's
    binding cookie exchanges nothing."""
    from routers import gmail
    from services.auth_service import COOKIE_NAME, create_access_token

    start = await _start(client)
    app = FastAPI()
    app.include_router(gmail.router, prefix="/api")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://edward.test") as other:
        other.cookies.set(COOKIE_NAME, create_access_token(), domain="edward.test")
        r = await _finish(other, start)
    assert r.status_code == 400
    assert google.calls == [] and await gmail_service.account_list() == []
    # …and the state was spent: the right browser can't use it afterwards either.
    assert (await _finish(client, start)).status_code == 400


@pytest.mark.integration
async def test_a_callback_without_owners_session_is_refused(gmail_db, google, client):
    from services.auth_service import COOKIE_NAME

    start = await _start(client)
    client.cookies.delete(COOKIE_NAME, domain="edward.test")
    r = await _finish(client, start)
    assert r.status_code == 400
    assert google.calls == [] and await gmail_service.account_list() == []


@pytest.mark.integration
async def test_the_url_route_sets_a_binding_cookie_safely(gmail_db, google, client):
    r = await client.get("/api/gmail/oauth/url")
    cookie = r.headers.get("set-cookie", "")
    assert "edward_gmail_oauth_" in cookie
    low = cookie.lower()
    assert "httponly" in low and "secure" in low and "samesite=lax" in low and "path=/api/gmail/oauth" in low
    value = cookie.split("=", 1)[1].split(";", 1)[0]
    assert value and value not in str(gmail_service._pending_oauth), "only a hash of the binding is kept"


@pytest.mark.integration
async def test_disconnecting_one_account_keeps_the_other(gmail_db, google, client):
    await _add_row("default", A, "tok-a", cursor="100")
    await _add_row("acct-b", B, "tok-b", cursor="200", label="work")

    r = await client.post("/api/gmail/disconnect")
    assert r.status_code == 400, "with two connected, a disconnect names its account"
    assert len(await gmail_service.account_list()) == 2

    r = await client.post("/api/gmail/disconnect", params={"account": "acct-b"})
    assert r.status_code == 200
    assert google.revoked == ["1//refresh-tok-b"], "the grant is revoked by its refresh token"
    assert [x["address"] for x in await gmail_service.account_list()] == [A]
    assert (await _row("default")).last_history_id == "100"


# ----------------------------------------------------------- the report --

@pytest.mark.unit
async def test_the_health_report_lists_each_account(mail_world, monkeypatch):
    from datetime import datetime, timezone

    from services import mail_service
    from services.heartbeat import listener_gmail

    now = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(listener_gmail, "listener_state", lambda: {
        "status": "running", "last_ok_at": now, "started_at": now, "last_error": None, "last_poll": {},
        "accounts": {"default": {"address": A, "last_ok_at": now, "last_error": None, "last_poll": {}},
                     "acct-b": {"address": B, "last_ok_at": now, "last_error": None, "last_poll": {}}}})

    async def tracks():
        return {"email_enabled": False, "gmail_enabled": True, "gmail_poll_seconds": 120}

    monkeypatch.setattr(mail_service, "_listener_tracks", tracks)

    async def icloud():
        return {"mail_app_running": True, "index_readable": True, "index_age_hours": 0.1}

    monkeypatch.setattr(mail_service, "icloud_status", icloud)
    gmail_service._refresh_errors["acct-b"] = "RefreshError: invalid_grant"
    block = await mail_service.email_block()
    accounts = block["gmail"]["accounts"]
    assert [a["address"] for a in accounts] == [A, B]
    assert accounts[0]["signed_in"] is True and accounts[1]["signed_in"] is False
    assert accounts[1]["label"] == "work" and accounts[1]["last_sync_at"] == now
    assert any("reconnect" in w.lower() for w in block["warnings"])
    assert all(B not in w and A not in w for w in block["warnings"]), "warnings stay free of addresses"


async def test_a_failed_token_save_never_carries_the_token_into_status_or_logs(gmail_db, monkeypatch, capsys):
    """B12 review: a refresh that worked but could not be saved (a database error whose text carries the
    statement's parameters — the new tokens) is recorded by its type only."""
    from google.oauth2.credentials import Credentials

    await _add_row("default", A, "tok-a")
    leaked = "ya29.LEAKED-ACCESS-TOKEN"

    def fake_refresh(self, _request):
        self.token = leaked

    async def failing_save(*_a, **_k):
        raise RuntimeError(f"(asyncpg) update failed [parameters: ('{leaked}', '1//refresh-tok-a')]")

    monkeypatch.setattr(Credentials, "valid", property(lambda self: False))
    monkeypatch.setattr(Credentials, "refresh", fake_refresh)
    monkeypatch.setattr(gmail_service, "_save_credentials", failing_save)

    await gmail_service._get_credentials()

    why = gmail_service.token_refresh_failed("default") or ""
    assert leaked not in why and "1//refresh" not in why
    assert why, "the failure is still recorded, by its type"
    out = capsys.readouterr().out
    assert leaked not in out and "1//refresh" not in out


class _FakeTokenEndpoint:
    """Google's token endpoint at the transport ``creds.refresh`` is handed
    (``google.auth.transport.requests.Request``): a fresh access token for an hour."""

    calls: list = []

    def __init__(self, *_a, **_k):
        pass

    def __call__(self, url, method="GET", body=None, headers=None, **_k):
        import json as _json

        type(self).calls.append(url)
        return SimpleNamespace(status=200, headers={},
                               data=_json.dumps({"access_token": f"ya29.fresh-{len(type(self).calls)}",
                                                 "expires_in": 3600, "token_type": "Bearer"}).encode())


@pytest.fixture
def token_endpoint(monkeypatch):
    import google.auth.transport.requests as gtr

    _FakeTokenEndpoint.calls = []
    monkeypatch.setattr(gtr, "Request", _FakeTokenEndpoint)
    return _FakeTokenEndpoint


async def _set_expiry(id_, when):
    from services.database import GmailCredentialsModel, async_session

    async with async_session() as session:
        row = (await session.execute(select(GmailCredentialsModel).where(GmailCredentialsModel.id == id_))
               ).scalar_one()
        row.token_expiry = when
        await session.commit()


async def test_an_expired_token_is_refreshed_and_saved_back_per_account(gmail_db, token_endpoint, capsys):
    from datetime import datetime, timedelta

    await _add_row("default", A, "tok-a")
    await _add_row("acct-b", B, "tok-b")
    stale = datetime(2026, 10, 12, 18, 0)
    await _set_expiry("default", stale)
    await _set_expiry("acct-b", stale)

    creds = await gmail_service._get_credentials(B)
    assert len(token_endpoint.calls) == 1, "refreshed before use"
    assert creds.token == "ya29.fresh-1"
    b, a = await _row("acct-b"), await _row("default")
    assert b.access_token == "ya29.fresh-1", "the new access token is saved"
    now = datetime.utcnow()
    assert b.token_expiry and now + timedelta(minutes=50) < b.token_expiry < now + timedelta(minutes=70)
    assert b.refresh_token == "1//refresh-tok-b", "the refresh token is kept"
    assert a.access_token == "tok-a" and a.token_expiry == stale, "the other account is untouched"
    assert gmail_service.token_refresh_failed("acct-b") is None
    out = capsys.readouterr().out
    assert "ya29" not in out and "1//refresh" not in out, "never a token in the log"


async def test_a_token_still_good_is_used_as_is(gmail_db, token_endpoint):
    from datetime import datetime, timedelta

    await _add_row("default", A, "tok-a")
    later = datetime.utcnow() + timedelta(minutes=40)
    await _set_expiry("default", later)
    creds = await gmail_service._get_credentials()
    assert token_endpoint.calls == [] and creds.token == "tok-a"
    assert (await _row("default")).token_expiry == later
