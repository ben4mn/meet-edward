"""Gmail OAuth and status endpoints — several accounts (2026-12-20).

``GET /gmail/status`` lists every connected account (never a token).
``GET /gmail/oauth/url`` starts adding one (``label=``, the owner's name for it)
or reconnecting one (``account=``: its id, address or label); it sets a
short-lived HttpOnly cookie whose nonce binds the flow to this browser.
``GET /gmail/oauth/callback`` (public: Google redirects the browser here)
exchanges the code only for a state minted here, once, within ten minutes,
from the browser that started it and with the owner's session cookie.
``POST /gmail/disconnect`` removes one account (``account=``; may be left
out while only one is connected) and leaves the others alone.
"""

import hashlib
import secrets
from typing import Optional
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

router = APIRouter()

# The flow's browser binding: a random nonce in an HttpOnly, Secure,
# SameSite=Lax cookie scoped to the OAuth routes; the server keeps only its
# hash with the state. Lax: Google's redirect back is a top-level GET, which
# carries it (and the owner's session cookie, also Lax). One cookie per flow, named
# after its state, so two Add presses in two tabs both finish.
BINDING_COOKIE = "edward_gmail_oauth"
BINDING_PATH = "/api/gmail/oauth"
BINDING_MAX_AGE = 600


def binding_cookie(state: str) -> str:
    """The binding cookie's name for one flow."""
    return f"{BINDING_COOKIE}_{hashlib.sha256((state or '').encode()).hexdigest()[:16]}"


@router.get("/gmail/status")
async def gmail_status():
    """Gmail's connection status: the primary account and ``accounts``."""
    from services.gmail_service import get_status
    return await get_status()


@router.get("/gmail/oauth/url")
async def gmail_oauth_url(request: Request, account: Optional[str] = None, label: Optional[str] = None):
    """Google's consent URL for adding an account (or reconnecting
    ``account``), bound to this browser."""
    from services.gmail_service import GMAIL_CLIENT_ID, GmailError, get_oauth_url

    if not GMAIL_CLIENT_ID:
        return JSONResponse(
            status_code=400,
            content={"error": "GMAIL_CLIENT_ID not configured"},
        )

    nonce = secrets.token_urlsafe(32)
    try:
        url = await get_oauth_url(binding=nonce, account=account, label=label)
    except GmailError as e:
        return JSONResponse(status_code=404, content={"error": str(e)})
    state = (parse_qs(urlparse(url).query).get("state") or [""])[0]
    response = JSONResponse(content={"url": url})
    response.set_cookie(binding_cookie(state), nonce, max_age=BINDING_MAX_AGE, path=BINDING_PATH, httponly=True,
                        secure=True, samesite="lax")
    return response


def _owners_session(request: Request) -> bool:
    from services.auth_service import COOKIE_NAME, verify_token

    token = request.cookies.get(COOKIE_NAME)
    return bool(token) and verify_token(token)


def _forget_binding(response, state: str):
    response.delete_cookie(binding_cookie(state), path=BINDING_PATH, httponly=True, secure=True, samesite="lax")
    return response


@router.get("/gmail/oauth/callback")
async def gmail_oauth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """Handle Google OAuth callback — exchange code for tokens.

    Public (Google redirects the browser here), so the ``state`` minted by
    the authenticated ``/gmail/oauth/url`` is what proves the flow is
    the owner's: missing, unknown, expired or reused, or from a browser without
    the flow's binding cookie or the owner's session, answers 400 and stores
    nothing. The code, the state and the tokens are never logged (the
    access log redacts ``code`` and ``state``).
    """
    from services.gmail_service import GmailOAuthRefused, discard_oauth_state, exchange_code

    if error or not code:
        discard_oauth_state(state)
        return _forget_binding(RedirectResponse(url="/settings?gmail=error"), state)

    try:
        await exchange_code(code, state, binding=request.cookies.get(binding_cookie(state)),
                            session_ok=_owners_session(request))
    except GmailOAuthRefused as e:
        print(f"[Gmail] OAuth callback refused: {e.reason}")
        return _forget_binding(JSONResponse(status_code=400, content={"error": str(e)}), state)
    except Exception as e:
        print(f"[Gmail] OAuth callback failed: {type(e).__name__}")
        return _forget_binding(RedirectResponse(url="/settings?gmail=error"), state)

    # Refresh tool registry so Gmail tools become available
    try:
        from services.tool_registry import refresh_registry
        await refresh_registry()
    except Exception:
        pass

    # Watch the inbox now if "watch my inbox" is on (2026-10-11): connecting
    # used to leave the listener off until the next restart. A running
    # listener picks a new account up at its next poll.
    from services.heartbeat import listener_gmail
    await listener_gmail.ensure_started()

    return _forget_binding(RedirectResponse(url="/settings?gmail=connected"), state)


@router.post("/gmail/disconnect")
async def gmail_disconnect(account: Optional[str] = None):
    """Revoke one account's grant and forget it; the others stay."""
    from services.gmail_service import GmailError, account_list, revoke_and_disconnect
    from services.heartbeat import listener_gmail

    try:
        address = await revoke_and_disconnect(account)
    except GmailError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    if not await account_list():
        try:
            await listener_gmail.stop_gmail_listener()
        except Exception as e:  # noqa: BLE001 — the disconnect itself is done
            print(f"[Gmail] couldn't stop the listener: {type(e).__name__}")

    # Refresh tool registry
    try:
        from services.tool_registry import refresh_registry
        await refresh_registry()
    except Exception:
        pass

    return {"success": True, "email_address": address}
