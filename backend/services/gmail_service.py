"""
Gmail API service for Edward.

Provides OAuth flow, email search/read/delete/archive/label operations,
and incremental history polling for the heartbeat listener.

All Google API calls are synchronous — wrapped with asyncio.to_thread().
"""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select

from services.database import async_session, GmailCredentialsModel
from services.owner import owner_text


# OAuth config
def client_credentials(environ=None) -> tuple:
    """(client id, client secret): the env vars, else Google's downloaded
    client JSON at ``GMAIL_CLIENT_SECRETS_FILE`` (its ``web`` or
    ``installed`` section) — so the secret never has to be pasted into
    ``.env`` by hand. Missing or unreadable is unconfigured."""
    env = os.environ if environ is None else environ
    cid = (env.get("GMAIL_CLIENT_ID") or "").strip()
    secret = (env.get("GMAIL_CLIENT_SECRET") or "").strip()
    path = (env.get("GMAIL_CLIENT_SECRETS_FILE") or "").strip()
    if (cid and secret) or not path:
        return cid, secret
    try:
        with open(os.path.expanduser(path)) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return cid, secret
    section = (data.get("web") or data.get("installed") or {}) if isinstance(data, dict) else {}
    return cid or str(section.get("client_id") or ""), secret or str(section.get("client_secret") or "")


GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET = client_credentials()
GMAIL_REDIRECT_URI = os.getenv("GMAIL_REDIRECT_URI", "http://localhost:3000/api/gmail/oauth/callback")
# gmail.modify covers users.messages.send, threads.get and messages.get/list
# (Google's discovery doc for gmail v1): sending email
# needs no new scope and no re-consent.
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.modify",
]


class GmailError(Exception):
    """A Gmail call that could not be made; the message is for the owner."""


class GmailHistoryExpired(GmailError):
    """The listener's ``historyId`` is too old (or invalid): re-seed."""


class GmailNotConnected(GmailError):
    """No stored credentials."""


class GmailAuthLapsed(GmailError):
    """The stored refresh token no longer works."""


NOT_CONNECTED = owner_text("Gmail isn't connected — {OWNER} connects it in Settings → Gmail.")
AUTH_LAPSED = owner_text("Gmail's sign-in has lapsed — {OWNER} reconnects it in Settings → Gmail.")

# The last token refresh's failure (None after a success), for the health
# report and for an honest "sign-in has lapsed"; per account
# since (``_refresh_errors``: account id → why), ``_last_refresh_error``
# the newest of them.
_last_refresh_error: Optional[str] = None
_refresh_errors: dict[str, str] = {}


def token_refresh_failed(account: Optional[str] = None) -> Optional[str]:
    """Why the last token refresh failed, or None: for one account (its id),
    or with ``account`` None for any of them."""
    if account is not None:
        return _refresh_errors.get(account)
    return _last_refresh_error or next(iter(_refresh_errors.values()), None)


def _note_refresh_error(account_id: str, why: Optional[str]) -> None:
    global _last_refresh_error
    if why:
        _refresh_errors[account_id] = why
        _last_refresh_error = why
    else:
        _refresh_errors.pop(account_id, None)
        _last_refresh_error = next(iter(_refresh_errors.values()), None)


def _clear_refresh_error(account_id: Optional[str] = None) -> None:
    """A reconnect or a disconnect: the old refresh failure no longer says
    anything (it kept the report warning "lapsed")."""
    global _last_refresh_error
    if account_id is None:
        _refresh_errors.clear()
        _last_refresh_error = None
    else:
        _note_refresh_error(account_id, None)


# =====================================================================
# Accounts
# =====================================================================
#
# One ``gmail_credentials`` row per account: its tokens, history cursor,
# label and last sync. The primary — ``GMAIL_ACCOUNT`` when it names a
# connected account, else the migrated ``default`` row, else the oldest —
# is what ``account=None`` means: its mail ids stay unqualified
# (``gmail:<id>``) and a new email goes from it. Every other account's ids
# carry its address (``gmail:<address>:<id>``).

_PRIMARY_ROW_ID = "default"


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # naive UTC, the column convention


async def _connected_rows() -> list:
    """Every connected account's row, the primary first, then oldest first."""
    async with async_session() as session:
        rows = list((await session.execute(
            select(GmailCredentialsModel).where(GmailCredentialsModel.refresh_token.isnot(None))
        )).scalars().all())
    rows.sort(key=lambda r: (r.created_at or datetime.min, r.id))
    if not rows:
        return rows
    wanted = os.getenv("GMAIL_ACCOUNT", "").strip().lower()
    primary = next((r for r in rows if wanted and (r.email_address or "").strip().lower() == wanted), None)
    primary = primary or next((r for r in rows if r.id == _PRIMARY_ROW_ID), None) or rows[0]
    return [primary] + [r for r in rows if r is not primary]


def _match(row, ref: str) -> bool:
    want = ref.strip().lower()
    return want in (row.id.lower(), (row.email_address or "").strip().lower(), (row.label or "").strip().lower())


async def _resolve_row(account: Optional[str] = None):
    """The connected account ``account`` names — its id, address or label —
    or the primary when it is None or empty; None when there is none."""
    rows = await _connected_rows()
    if not rows:
        return None
    if account is None or not str(account).strip():
        return rows[0]
    return next((r for r in rows if r.id == str(account)), None) or next(
        (r for r in rows if _match(r, str(account))), None)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z") if dt else None


async def account_list() -> list[dict]:
    """The connected accounts, the primary first: ``{"id", "address",
    "label", "primary", "last_sync_at", "needs_reconnect"}`` — never a
    token."""
    rows = await _connected_rows()
    return [{"id": r.id, "address": r.email_address, "label": r.label, "primary": i == 0,
             "last_sync_at": _iso(r.last_sync_at), "needs_reconnect": bool(_refresh_errors.get(r.id))}
            for i, r in enumerate(rows)]


# =====================================================================
# Credential management
# =====================================================================

async def _load_credentials_row(account: Optional[str] = None) -> Optional[GmailCredentialsModel]:
    """One account's stored credentials (the primary by default)."""
    return await _resolve_row(account)


async def _save_credentials(creds, email_address: str = "", *, account_id: Optional[str] = None,
                            label: Optional[str] = None) -> str:
    """Save one account's tokens; returns its id. ``account_id`` names the
    row (a token refresh, a reconnect); else the row with this address; else
    the primary (the single-account callers); else a new row — ``default``
    while no row holds that id, else a fresh ``acct-…``."""
    async with async_session() as session:
        rows = list((await session.execute(select(GmailCredentialsModel))).scalars().all())
        row = None
        if account_id:
            row = next((r for r in rows if r.id == account_id), None)
        elif email_address:
            row = next((r for r in rows if (r.email_address or "").strip().lower() == email_address.lower()), None)
        else:
            primary = await _resolve_row(None)
            row = next((r for r in rows if primary is not None and r.id == primary.id), None)

        expiry = creds.expiry if hasattr(creds, "expiry") and creds.expiry else None

        if row:
            row.access_token = creds.token
            row.refresh_token = creds.refresh_token or row.refresh_token
            row.token_expiry = expiry
            if email_address:
                row.email_address = email_address
            if label:
                row.label = label
            row.updated_at = _naive_utc_now()
        else:
            ids = {r.id for r in rows}
            new_id = _PRIMARY_ROW_ID if _PRIMARY_ROW_ID not in ids else f"acct-{secrets.token_hex(4)}"
            row = GmailCredentialsModel(
                id=new_id,
                access_token=creds.token,
                refresh_token=creds.refresh_token,
                token_expiry=expiry,
                email_address=email_address,
                label=label or None,
            )
            session.add(row)

        await session.commit()
        return row.id


def _build_credentials_from_row(row: GmailCredentialsModel):
    """Build a google.oauth2.credentials.Credentials from DB row — with its
    stored expiry (naive UTC, as google-auth reads it). Without it (until
    S3) the credentials always looked valid: the stale token
    went to Google, the API client refreshed it in memory on the 401, and
    the row kept an October expiry and a dead access token."""
    from google.oauth2.credentials import Credentials

    expiry = row.token_expiry
    if expiry is not None and expiry.tzinfo is not None:
        expiry = expiry.astimezone(timezone.utc).replace(tzinfo=None)
    return Credentials(
        token=row.access_token,
        refresh_token=row.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=GMAIL_CLIENT_ID,
        client_secret=GMAIL_CLIENT_SECRET,
        scopes=GMAIL_SCOPES,
        expiry=expiry,
    )


async def _get_credentials(account: Optional[str] = None):
    """One account's credentials (the primary by default), refreshed and
    saved back when expired. A refresh failure is recorded for that
    account and never logs a token."""
    row = await _load_credentials_row(account)
    if not row or not row.refresh_token:
        return None

    creds = _build_credentials_from_row(row)

    if not creds.valid:
        try:
            from google.auth.transport.requests import Request
            await asyncio.to_thread(creds.refresh, Request())
        except Exception as e:
            why = f"{type(e).__name__}: {e}"[:200]
            _note_refresh_error(row.id, why)
            print(f"[Gmail] Token refresh failed for account {row.id}: {type(e).__name__}")
            return None
        try:
            await _save_credentials(creds, account_id=row.id)
        except Exception as e:
            # A database error's text carries the statement's parameters —
            # the new tokens (B12 review): its type only, here and in status.
            why = f"{type(e).__name__} saving the refreshed token"
            _note_refresh_error(row.id, why)
            print(f"[Gmail] Token refresh failed for account {row.id}: {type(e).__name__}")
            return None
        _note_refresh_error(row.id, None)

    return creds


def _build_service(creds):
    """Build the Gmail API service resource."""
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


async def _get_service(account: Optional[str] = None):
    """An authenticated Gmail API service for one account (the primary by
    default), or None."""
    creds = await _get_credentials(account)
    if not creds:
        return None
    return await asyncio.to_thread(_build_service, creds)


async def _require_service(account: Optional[str] = None):
    """The service, or GmailNotConnected / GmailAuthLapsed with the sentence
    the owner needs."""
    service = await _get_service(account)
    if service is not None:
        return service
    if not await is_configured():
        raise GmailNotConnected(NOT_CONNECTED)
    if account and not await is_configured(account):
        names = ", ".join(a["address"] or a["id"] for a in await account_list())
        raise GmailNotConnected(f"No connected Gmail account is {account} (connected: {names}).")
    raise GmailAuthLapsed(AUTH_LAPSED)


def _internal_date(msg: dict) -> Optional[int]:
    """Gmail's ``internalDate`` (ms since the epoch, a string) as an int."""
    try:
        return int(msg.get("internalDate"))
    except (TypeError, ValueError):
        return None


def _http_status(exc: Exception) -> Optional[int]:
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None) or getattr(exc, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _google_words(exc: Exception) -> str:
    """What Google said about a failed call — the HttpError's reason, its
    details and the response body — never ``str(exc)``, which carries the
    request URI (for ``history.list`` it always says ``startHistoryId``)."""
    parts = [str(getattr(exc, "reason", "") or ""), str(getattr(exc, "error_details", "") or "")]
    content = getattr(exc, "content", b"")
    parts.append(content.decode("utf-8", "replace") if isinstance(content, bytes) else str(content or ""))
    return " ".join(p for p in parts if p)


def history_expired(exc: Exception) -> bool:
    """Is this ``history.list`` failure Gmail saying the start ``historyId``
    is too old or invalid? 404 always (Google's documented answer); 400 only
    when Google's own words name the history id. A 429, a 5xx or a 403 is a
    failing poll, never an expired mark."""
    status = _http_status(exc)
    if status == 404:
        return True
    if status == 400:
        return "historyid" in _google_words(exc).lower().replace("_", "")
    return False


def http_error_text(exc: Exception) -> str:
    """``"<status> <reason>"`` for a googleapiclient HttpError, else the
    exception in one line."""
    status = _http_status(exc)
    reason = getattr(exc, "reason", None) or getattr(getattr(exc, "resp", None), "reason", None)
    if status:
        return f"{status} {reason or ''}".strip()
    return f"{type(exc).__name__}: {exc}"[:200]


# =====================================================================
# Status
# =====================================================================

async def is_configured(account: Optional[str] = None) -> bool:
    """Is a Gmail account connected — any, or the one ``account`` names?"""
    return await _resolve_row(account) is not None


async def get_email_address(account: Optional[str] = None) -> Optional[str]:
    """One connected account's address (the primary by default)."""
    row = await _resolve_row(account)
    return row.email_address if row else None


async def get_status() -> dict:
    """Gmail's connection status: the primary's (the single-account fields
    the panel always read) and ``accounts``, each connected account — no
    token ever."""
    accounts = await account_list()
    primary = accounts[0] if accounts else None
    return {
        "configured": primary is not None,
        "email_address": primary["address"] if primary else None,
        "token_valid": bool(primary) and not primary["needs_reconnect"],
        "accounts": [{"id": a["id"], "email_address": a["address"], "label": a["label"],
                      "primary": a["primary"], "needs_reconnect": a["needs_reconnect"],
                      "last_sync_at": a["last_sync_at"]} for a in accounts],
    }


# =====================================================================
# OAuth flow
# =====================================================================

# Connect flows the owner started and Google has not answered yet: state ->
# {"verifier", "redirect_uri", "created_at", "binding", "account_id",
# "label"}. The callback is public, so
# a code is exchanged only with a state minted here behind the owner's login, once,
# within ten minutes, with that state's own PKCE verifier, from the browser
# that started it (``binding``: the SHA-256 of a nonce the URL route set as
# an HttpOnly cookie; the callback must bring the nonce and the owner's session),
# for the account it was started for (``account_id`` when reconnecting one).
# In memory: the backend is one process, and a restart only means pressing
# Add again.
_OAUTH_STATE_TTL_S = 600
_OAUTH_STATES_MAX = 16
_pending_oauth: dict[str, dict] = {}
_clock = time.monotonic

_START_AGAIN = "Start again from Settings → Gmail."


class GmailOAuthRefused(Exception):
    """The callback is refused and nothing is stored; the message is for the owner.

    ``reason`` is a short code for the log, which never carries the
    addresses the message may name.
    """

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


def _oauth_flow(redirect_uri: Optional[str], code_verifier: str, state: Optional[str] = None):
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": GMAIL_CLIENT_ID,
                "client_secret": GMAIL_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=GMAIL_SCOPES,
        state=state,
        code_verifier=code_verifier,
        autogenerate_code_verifier=False,
    )
    flow.redirect_uri = redirect_uri or GMAIL_REDIRECT_URI
    return flow


def binding_hash(nonce: str) -> str:
    """What the server keeps of a flow's browser binding: never the nonce."""
    return hashlib.sha256((nonce or "").encode()).hexdigest()


def _remember_state(state: str, verifier: str, redirect_uri: str, **extra) -> None:
    now = _clock()
    for old in [s for s, p in _pending_oauth.items() if now - p["created_at"] > _OAUTH_STATE_TTL_S]:
        del _pending_oauth[old]
    while len(_pending_oauth) >= _OAUTH_STATES_MAX:
        del _pending_oauth[next(iter(_pending_oauth))]  # the oldest
    _pending_oauth[state] = {"verifier": verifier, "redirect_uri": redirect_uri, "created_at": now, **extra}


def _take_state(state: str, binding: Optional[str] = None, *, session_ok: bool = True) -> dict:
    """The pending flow for ``state``, removed (single use), or
    GmailOAuthRefused: missing, unknown, expired, not from the owner's session, or
    not from the browser that started it (the state is spent either way)."""
    if not state:
        raise GmailOAuthRefused(
            "Google's answer came without a state, so I can't tell it came from my Connect "
            f"button. I saved nothing. {_START_AGAIN}",
            "no_state",
        )
    pending = _pending_oauth.pop(state, None)
    if pending is None:
        raise GmailOAuthRefused(
            "I don't recognise this sign-in: it wasn't started here, or it was already used. "
            f"I saved nothing. {_START_AGAIN}",
            "unknown_state",
        )
    if _clock() - pending["created_at"] > _OAUTH_STATE_TTL_S:
        raise GmailOAuthRefused(
            f"This sign-in took more than {_OAUTH_STATE_TTL_S // 60} minutes and expired. "
            f"I saved nothing. {_START_AGAIN}",
            "expired_state",
        )
    if not session_ok:
        raise GmailOAuthRefused(
            f"This sign-in came back to a browser that isn't signed in to Edward. I saved nothing. {_START_AGAIN}",
            "no_session",
        )
    expected = pending.get("binding") or ""
    if not expected or not hmac.compare_digest(binding_hash(binding or ""), expected):
        raise GmailOAuthRefused(
            "This sign-in came back to a different browser than the one that started it. "
            f"I saved nothing. {_START_AGAIN}",
            "unbound_state",
        )
    return pending


def discard_oauth_state(state: str) -> None:
    """Spend a state whose flow ended without a code (consent declined)."""
    _pending_oauth.pop(state or "", None)


async def _check_account(email_address: str, pending: Optional[dict] = None) -> None:
    """Refuse (GmailOAuthRefused) a Google account that isn't the one to connect.

    A flow started to reconnect one account (``pending["account_id"]``)
    takes only that account's address. A flow that adds one takes any
    account (several are connected; ``GMAIL_ACCOUNT`` now names the
    primary, it no longer limits which); an address already connected is
    signed in again, never duplicated.
    """
    if not email_address:
        raise GmailOAuthRefused(
            f"Google didn't tell me which account that was, so I saved nothing. {_START_AGAIN}",
            "no_account",
        )
    account_id = (pending or {}).get("account_id")
    if not account_id:
        return
    async with async_session() as session:
        row = (await session.execute(
            select(GmailCredentialsModel).where(GmailCredentialsModel.id == account_id)
        )).scalar_one_or_none()
    if row is None:
        raise GmailOAuthRefused(
            f"The account this sign-in was meant to reconnect was disconnected meanwhile. I saved nothing. "
            f"{_START_AGAIN}",
            "account_gone",
        )
    connected = (row.email_address or "").strip()
    if connected.lower() != email_address.lower():
        raise GmailOAuthRefused(
            f"You signed in as {email_address}, but this was to reconnect {connected or 'another account'}. "
            "To add a new account, use Add another account. I saved nothing.",
            "wrong_account",
        )


async def get_oauth_url(redirect_uri: Optional[str] = None, *, binding: str, account: Optional[str] = None,
                        label: Optional[str] = None) -> str:
    """Google's authorization URL with a fresh state and PKCE challenge,
    bound to the browser's nonce (``binding``, kept only as a hash) and to
    the account being reconnected (``account``: its id, address or label)
    or added (``label``, the owner's name for it). GmailError for an unknown
    ``account``."""
    if not binding:
        raise ValueError("a Gmail connect needs its browser binding")
    account_id, hint = None, None
    if account:
        row = await _resolve_row(account)
        if row is None:
            raise GmailNotConnected(f"No connected Gmail account is {account}.")
        account_id, hint = row.id, row.email_address
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)  # 86 unreserved characters (RFC 7636: 43–128)
    redirect_uri = redirect_uri or GMAIL_REDIRECT_URI
    flow = _oauth_flow(redirect_uri, verifier, state)

    extra = {"login_hint": hint} if hint else {}
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
        **extra,
    )
    clean_label = " ".join(str(label or "").split())[:80] or None
    _remember_state(state, verifier, redirect_uri, binding=binding_hash(binding), account_id=account_id,
                    label=clean_label)
    return auth_url


async def exchange_code(code: str, state: str, *, binding: Optional[str] = None, session_ok: bool = True) -> dict:
    """Exchange an authorization code for tokens and store them as one
    account: the one the flow reconnects, the connected one with that
    address, or a new one.

    Raises GmailOAuthRefused (nothing stored) for a missing, unknown,
    expired or reused ``state``, one not from the owner's session or not from the
    browser that started it, and for an account ``_check_account`` refuses.
    """
    pending = _take_state(state, binding, session_ok=session_ok)
    flow = _oauth_flow(pending["redirect_uri"], pending["verifier"], state)

    await asyncio.to_thread(flow.fetch_token, code=code)
    creds = flow.credentials

    # Get user's email address
    service = await asyncio.to_thread(_build_service, creds)
    profile = await asyncio.to_thread(
        lambda: service.users().getProfile(userId="me").execute()
    )
    email_address = (profile.get("emailAddress") or "").strip()

    await _check_account(email_address, pending)
    account_id = await _save_credentials(creds, email_address, account_id=pending.get("account_id"),
                                         label=pending.get("label"))
    _clear_refresh_error(account_id)  # a fresh sign-in: no longer lapsed

    return {"email_address": email_address, "account_id": account_id, "success": True}


async def _revoke_token(token: str) -> None:
    """Ask Google to revoke a grant. The token goes in the POST body, never
    a URL; a failure is logged by its type only."""
    try:
        import httpx

        async with httpx.AsyncClient(timeout=10) as client:
            await client.post("https://oauth2.googleapis.com/revoke", data={"token": token},
                              headers={"Content-Type": "application/x-www-form-urlencoded"})
    except Exception as e:  # noqa: BLE001
        print(f"[Gmail] Token revocation failed (non-fatal): {type(e).__name__}")


async def revoke_and_disconnect(account: Optional[str] = None) -> Optional[str]:
    """Revoke one account's grant and delete its row; returns its address.

    ``account`` (an id, address or label) names it; None means the only
    connected account — GmailError when several are connected. Nothing
    connected is a no-op. The other accounts are untouched."""
    rows = await _connected_rows()
    if account is None or not str(account).strip():
        if len(rows) > 1:
            raise GmailError("Several Gmail accounts are connected — say which one to disconnect.")
        row = rows[0] if rows else None
    else:
        row = await _resolve_row(account)
        if row is None:
            raise GmailNotConnected(f"No connected Gmail account is {account}.")
    if row is None:
        _clear_refresh_error()
        return None
    token = row.refresh_token or row.access_token
    if token:
        await _revoke_token(token)

    async with async_session() as session:
        found = (await session.execute(
            select(GmailCredentialsModel).where(GmailCredentialsModel.id == row.id)
        )).scalar_one_or_none()
        if found:
            await session.delete(found)
            await session.commit()
    _clear_refresh_error(row.id)  # not connected is said as such, never as lapsed
    return row.email_address


# =====================================================================
# Core operations
# =====================================================================

def _parse_headers(headers: list[dict]) -> dict:
    """Parse Gmail API headers list into a dict."""
    return {h["name"].lower(): h["value"] for h in headers}


def _extract_links(body: str) -> list[str]:
    """Extract URLs from email body text."""
    return re.findall(r"https?://[^\s<>\"')\]]+", body)


async def search_gmail(
    query: str = "",
    max_results: int = 20,
    label_ids: Optional[list[str]] = None,
    account: Optional[str] = None,
) -> list[dict]:
    """Search one account's Gmail messages (the primary by default)."""
    service = await _get_service(account)
    if not service:
        return [{"error": "Gmail not configured"}]

    def _search():
        params = {"userId": "me", "maxResults": min(max_results, 50)}
        if query:
            params["q"] = query
        if label_ids:
            params["labelIds"] = label_ids

        resp = service.users().messages().list(**params).execute()
        message_ids = [m["id"] for m in resp.get("messages", [])]
        if not message_ids:
            return []

        # Batch fetch metadata
        results = []
        for msg_id in message_ids:
            msg = service.users().messages().get(
                userId="me", id=msg_id, format="metadata",
                metadataHeaders=["From", "Subject", "Date", "List-Unsubscribe"],
            ).execute()
            headers = _parse_headers(msg.get("payload", {}).get("headers", []))
            results.append({
                "message_id": msg["id"],
                "thread_id": msg.get("threadId"),
                "sender": headers.get("from", ""),
                "subject": headers.get("subject", "(no subject)"),
                "date": headers.get("date", ""),
                "internal_date": _internal_date(msg),
                "snippet": msg.get("snippet", ""),
                "labels": msg.get("labelIds", []),
                "has_unsubscribe": "list-unsubscribe" in headers,
            })
        return results

    try:
        return await asyncio.to_thread(_search)
    except Exception as e:
        return [{"error": f"Gmail search failed: {e}"}]


def _walk_parts(payload: dict):
    """Every leaf part of a Gmail message payload, depth first."""
    parts = payload.get("parts") or []
    if not parts:
        yield payload
        return
    for part in parts:
        yield from _walk_parts(part)


def _message_view(msg: dict) -> dict:
    """A full Gmail message as Edward reads it: headers, the text body
    (text/plain preferred, else the HTML as text), attachments, links."""
    from services.mail_service import html_links, html_to_text, merge_links

    payload = msg.get("payload", {}) or {}
    headers = _parse_headers(payload.get("headers", []))
    text_body = None
    html_body = None
    attachments = []
    for part in _walk_parts(payload):
        body = part.get("body", {}) or {}
        if part.get("filename"):
            attachments.append({"name": part["filename"], "size": int(body.get("size") or 0)})
            continue
        data = body.get("data")
        if not data:
            continue
        decoded = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
        mime = part.get("mimeType", "")
        if mime == "text/plain" and text_body is None:
            text_body = decoded
        elif mime == "text/html" and html_body is None:
            html_body = decoded
    body = (text_body or "").strip() or (html_to_text(html_body) if html_body else "")
    return {
        "message_id": msg.get("id"),
        "thread_id": msg.get("threadId"),
        "sender": headers.get("from", ""),
        "to": headers.get("to", ""),
        "cc": headers.get("cc", ""),
        "subject": headers.get("subject", "(no subject)"),
        "date": headers.get("date", ""),
        "internal_date": _internal_date(msg),
        "body": body,
        "links": merge_links(_extract_links(body), html_links(html_body)),
        "attachments": attachments,
        "labels": msg.get("labelIds", []),
        "message_id_header": headers.get("message-id", ""),
        "reply_to": headers.get("reply-to", ""),
        "references": headers.get("references", ""),
        "headers": {
            k: v for k, v in headers.items()
            if k in ("list-unsubscribe", "list-unsubscribe-post", "from", "to", "subject", "date")
        },
    }


async def read_gmail(message_id: str, account: Optional[str] = None) -> dict:
    """Read full content of a Gmail message (``_message_view``), or
    ``{"error": …}``; ``not_found`` when Gmail has no such message."""
    service = await _get_service(account)
    if not service:
        return {"error": "Gmail not configured"}

    def _read():
        msg = service.users().messages().get(
            userId="me", id=message_id, format="full",
        ).execute()
        return _message_view(msg)

    try:
        return await asyncio.to_thread(_read)
    except Exception as e:
        return {"error": f"Gmail read failed: {http_error_text(e)}", "not_found": _http_status(e) == 404}


async def read_gmail_thread(thread_id: str, account: Optional[str] = None) -> dict:
    """A whole Gmail thread (``threads.get``, format full): ``{"thread_id",
    "messages": [view, …]}`` oldest first, or ``{"error": …}``."""
    service = await _get_service(account)
    if not service:
        return {"error": "Gmail not configured"}

    def _read():
        thread = service.users().threads().get(userId="me", id=thread_id, format="full").execute()
        views = [_message_view(m) for m in thread.get("messages", [])]
        views.sort(key=lambda v: v.get("internal_date") or 0)
        return {"thread_id": thread.get("id") or thread_id, "messages": views}

    try:
        return await asyncio.to_thread(_read)
    except Exception as e:
        return {"error": f"Gmail read failed: {http_error_text(e)}", "not_found": _http_status(e) == 404}


_REPLY_HEADERS = ["Message-ID", "Reply-To", "From", "To", "Cc", "Subject", "References"]


def _reply_headers(msg: dict, thread_id: Optional[str] = None) -> dict:
    """What a reply needs from one message: its ids, labels (SENT and DRAFT
    say it is the owner's own) and the address headers."""
    headers = _parse_headers(msg.get("payload", {}).get("headers", []))
    return {
        "message_id": msg.get("id"),
        "thread_id": msg.get("threadId") or thread_id,
        "labels": list(msg.get("labelIds") or []),
        "internal_date": _internal_date(msg),
        "message_id_header": headers.get("message-id", ""),
        "reply_to": headers.get("reply-to", ""),
        "from": headers.get("from", ""),
        "to": headers.get("to", ""),
        "cc": headers.get("cc", ""),
        "subject": headers.get("subject", ""),
        "references": headers.get("references", ""),
    }


async def get_message_headers(message_id: str, account: Optional[str] = None) -> dict:
    """What a reply needs from one message (``_reply_headers``). Raises
    GmailError (GmailNotConnected / GmailAuthLapsed included) when it can't
    be read; ``GmailError.not_found`` when Gmail has no such message."""
    service = await _require_service(account)

    def _get():
        msg = service.users().messages().get(
            userId="me", id=message_id, format="metadata", metadataHeaders=_REPLY_HEADERS,
        ).execute()
        return _reply_headers(msg)

    try:
        return await asyncio.to_thread(_get)
    except Exception as e:  # noqa: BLE001
        err = GmailError(f"Gmail couldn't read gmail:{message_id} ({http_error_text(e)})")
        err.not_found = _http_status(e) == 404
        raise err from e


async def thread_headers(thread_id: str, account: Optional[str] = None) -> list[dict]:
    """Every message of a thread, oldest first, as ``_reply_headers`` gives
    it — the reply chooses whom to answer (``toolset.mail._reply_target``).
    Raises GmailError (``not_found`` when Gmail has no such thread)."""
    service = await _require_service(account)

    def _get():
        thread = service.users().threads().get(userId="me", id=thread_id, format="metadata",
                                               metadataHeaders=_REPLY_HEADERS).execute()
        msgs = sorted(thread.get("messages", []), key=lambda m: _internal_date(m) or 0)
        if not msgs:
            raise GmailError(f"Gmail thread {thread_id} is empty")
        return [_reply_headers(m, thread_id) for m in msgs]

    try:
        return await asyncio.to_thread(_get)
    except GmailError:
        raise
    except Exception as e:  # noqa: BLE001
        err = GmailError(f"Gmail couldn't read gmail:thread:{thread_id} ({http_error_text(e)})")
        err.not_found = _http_status(e) == 404
        raise err from e


# Message ids Edward sent from the owner's Gmail lately (``send_gmail``), so the
# listener can tell his sends from the owner's own.
from collections import deque as _deque

EDWARD_SENT_IDS: "_deque[str]" = _deque(maxlen=500)


def history_message_wanted(msg: dict) -> bool:
    """A history entry the listener stores: mail into the inbox, and mail
    the owner sent (his own sent mail is his line, like his texts);
    never a draft, spam or trash. Pure."""
    labels = set(msg.get("labelIds") or [])
    if labels & {"DRAFT", "SPAM", "TRASH"}:
        return False
    return bool(labels & {"INBOX", "SENT"})


async def send_gmail(to: str, subject: str, body: str, *, attachments=(), thread_id: Optional[str] = None,
                     in_reply_to: Optional[str] = None, references: Optional[str] = None,
                     account: Optional[str] = None) -> dict:
    """Send one email from one connected account (``account``; the primary
    by default) (``users.messages.send``,
    covered by gmail.modify). ``{"delivered", "unconfirmed", "id",
    "thread_id", "labels", "from", "error"}``: delivered only when Gmail's
    answer has an id and the SENT label (one ``format=minimal`` get when the
    answer leaves the labels out) — never "sent" on a guess; ``unconfirmed``
    when Gmail took it (an id) but that get failed: it went out, so the
    caller must not resend. From is left to Gmail."""
    import mimetypes
    from email.message import EmailMessage

    try:
        service = await _require_service(account)
    except GmailError as e:
        return {"delivered": False, "unconfirmed": False, "id": None, "thread_id": None, "labels": [], "from": None,
                "error": str(e)}

    def _send():
        from googleapiclient.http import MediaInMemoryUpload

        msg = EmailMessage()
        msg["To"] = to
        msg["Subject"] = subject or ""
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
        if references:
            msg["References"] = references
        # Never 8bit (what short lines would get): googleapiclient's multipart
        # upload can't flatten non-ASCII bytes, and the 🤖 sign-off has them.
        msg.set_content(body or "", charset="utf-8", cte="quoted-printable")
        for path in attachments or ():
            ctype, _ = mimetypes.guess_type(str(path))
            maintype, _, subtype = (ctype or "application/octet-stream").partition("/")
            with open(path, "rb") as fh:
                data = fh.read()
            msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream",
                               filename=os.path.basename(str(path)))
        media = MediaInMemoryUpload(msg.as_bytes(), mimetype="message/rfc822", resumable=False)
        resp = service.users().messages().send(
            userId="me", body={"threadId": thread_id} if thread_id else {}, media_body=media,
        ).execute()
        labels = resp.get("labelIds")
        if labels is None and resp.get("id"):
            # Gmail has taken it: a failure from here on is "unconfirmed",
            # never "not sent" — a retry would send it twice.
            try:
                got = service.users().messages().get(userId="me", id=resp["id"], format="minimal").execute()
            except Exception as e:  # noqa: BLE001
                return {"delivered": False, "unconfirmed": True, "id": resp["id"], "thread_id": resp.get("threadId"),
                        "labels": [], "from": None,
                        "error": f"sent but unconfirmed (id {resp['id']}): {http_error_text(e)}"}
            labels = got.get("labelIds")
        labels = list(labels or [])
        delivered = bool(resp.get("id")) and "SENT" in labels
        return {"delivered": delivered, "unconfirmed": False, "id": resp.get("id"), "thread_id": resp.get("threadId"),
                "labels": labels, "from": None, "error": None if delivered else "Gmail didn't mark it sent"}

    try:
        out = await asyncio.to_thread(_send)
    except Exception as e:  # noqa: BLE001 — an HttpError, a file that vanished
        return {"delivered": False, "unconfirmed": False, "id": None, "thread_id": None, "labels": [], "from": None,
                "error": http_error_text(e)}
    if out.get("id"):
        # Edward's own send from the owner's Gmail: the listener stores it as his
        # echo, never as the owner's line.
        EDWARD_SENT_IDS.append(str(out["id"]))
    try:
        out["from"] = await get_email_address(account)
    except Exception:  # noqa: BLE001
        pass
    return out


# =====================================================================
# History API (for heartbeat polling)
# =====================================================================

async def get_current_history_id(account: Optional[str] = None) -> Optional[str]:
    """Get one account's current historyId from its Gmail profile."""
    service = await _get_service(account)
    if not service:
        return None

    def _get_profile():
        return service.users().getProfile(userId="me").execute()

    try:
        profile = await asyncio.to_thread(_get_profile)
        return str(profile.get("historyId", ""))
    except Exception as e:
        print(f"[Gmail] Failed to get history ID: {http_error_text(e)}")
        return None


async def get_history(start_history_id: str, account: Optional[str] = None) -> list[dict]:
    """New messages added to INBOX — or sent by the owner — since
    ``start_history_id`` (``history_message_wanted``).

    Raises GmailHistoryExpired when Gmail no longer has that history
    (``history_expired``: a 404, or a 400 naming the history id) — the
    caller re-seeds — and GmailError for anything else (a 429, a 5xx, a
    403), so a failing poll is never read as an empty inbox or an expired
    mark."""
    service = await _require_service(account)

    def _fetch_history():
        results = []
        page_token = None

        while True:
            params = {
                "userId": "me",
                "startHistoryId": start_history_id,
                "historyTypes": ["messageAdded"],
            }
            if page_token:
                params["pageToken"] = page_token

            try:
                resp = service.users().history().list(**params).execute()
            except Exception as e:  # noqa: BLE001 — sorted below, by status and Google's words
                if history_expired(e):
                    raise GmailHistoryExpired(f"history {start_history_id} expired ({http_error_text(e)})") from e
                raise GmailError(f"Gmail history failed: {http_error_text(e)}") from e

            for record in resp.get("history", []):
                for added in record.get("messagesAdded", []):
                    msg = added.get("message", {})
                    if history_message_wanted(msg):
                        results.append({
                            "message_id": msg["id"],
                            "thread_id": msg.get("threadId"),
                            "labels": msg.get("labelIds", []),
                        })

            page_token = resp.get("nextPageToken")
            if not page_token:
                break

        return results

    return await asyncio.to_thread(_fetch_history)


async def get_message_metadata(message_id: str, account: Optional[str] = None) -> Optional[dict]:
    """Get sender, subject, snippet, labels for a single message."""
    service = await _get_service(account)
    if not service:
        return None

    def _get():
        msg = service.users().messages().get(
            userId="me", id=message_id, format="metadata",
            metadataHeaders=["From", "To", "Subject", "Date", "List-Unsubscribe"],
        ).execute()
        headers = _parse_headers(msg.get("payload", {}).get("headers", []))
        return {
            "message_id": msg["id"],
            "sender": headers.get("from", ""),
            "to": headers.get("to", ""),
            "subject": headers.get("subject", "(no subject)"),
            "date": headers.get("date", ""),
            "internal_date": _internal_date(msg),
            "snippet": msg.get("snippet", ""),
            "labels": msg.get("labelIds", []),
            "has_unsubscribe": "list-unsubscribe" in headers,
        }

    try:
        return await asyncio.to_thread(_get)
    except Exception as e:
        print(f"[Gmail] Metadata fetch failed for {message_id}: {http_error_text(e)}")
        return None


# =====================================================================
# Audit trail
# =====================================================================

# =====================================================================
# History ID persistence
# =====================================================================

async def get_last_history_id(account: Optional[str] = None) -> Optional[str]:
    """One account's stored history cursor (the primary by default)."""
    row = await _load_credentials_row(account)
    return row.last_history_id if row else None


async def update_last_history_id(history_id: str, account: Optional[str] = None) -> None:
    """Store one account's history cursor (the primary by default)."""
    target = await _resolve_row(account)
    if target is None:
        return
    async with async_session() as session:
        row = (await session.execute(
            select(GmailCredentialsModel).where(GmailCredentialsModel.id == target.id)
        )).scalar_one_or_none()
        if row:
            row.last_history_id = history_id
            row.updated_at = _naive_utc_now()
            await session.commit()


async def record_sync(account: str) -> None:
    """Stamp one account's last clean poll (``last_sync_at``, naive UTC)."""
    async with async_session() as session:
        row = (await session.execute(
            select(GmailCredentialsModel).where(GmailCredentialsModel.id == account)
        )).scalar_one_or_none()
        if row:
            row.last_sync_at = _naive_utc_now()
            await session.commit()
