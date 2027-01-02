"""A read token for audits on the health report (2026-12-19).

Audits on this Mac could not read ``GET /api/health/report`` or ``GET
/api/health/spend`` without minting a session cookie, so they rebuilt the
report from the database. Now ``$EDWARD_HEALTH_STATE/audit.token`` (default
``~/.edward-health/audit.token``, 0600, made at every boot when missing by
``computer.startup``; never rotated by a boot) opens exactly those two
routes, sent as ``Authorization: Bearer <token>`` — and only from a loopback
peer with no proxy header at all (``client_ip.is_direct_loopback``, the
Edward extension socket's test). The same header through Next's rewrite,
the tunnel or the LAN is the ordinary 401. Every other route, and the
cookie, are unchanged (``middleware/auth.py``).

    curl -H "Authorization: Bearer $(cat ~/.edward-health/audit.token)" \\
         http://127.0.0.1:8000/api/health/report

To rotate it: delete the file and kickstart the backend.
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
from pathlib import Path
from typing import Any, Optional

from services.client_ip import is_direct_loopback

logger = logging.getLogger(__name__)

FILENAME = "audit.token"
# The only routes the token opens.
AUDIT_ROUTES = frozenset({"/api/health/report", "/api/health/spend"})
_MIN_CHARS = 32


def token_path() -> Path:
    state = os.path.expanduser(os.getenv("EDWARD_HEALTH_STATE", "~/.edward-health"))
    return Path(state) / FILENAME


def ensure_token() -> Path:
    """Make the token file when missing (0600); keep an existing one, made
    owner-only if it was not. Raises on an unwritable directory (the boot
    hook catches it)."""
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if os.stat(path).st_mode & 0o077:
            os.chmod(path, 0o600)
        return path
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(secrets.token_urlsafe(32) + "\n")
    os.chmod(path, 0o600)  # whatever the umask did
    logger.info("audit token written to %s", path)
    return path


def read_token() -> Optional[str]:
    try:
        value = token_path().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value if len(value) >= _MIN_CHARS else None


def _bearer(conn: Any) -> Optional[str]:
    raw = conn.headers.get("authorization") or ""
    scheme, _, value = raw.strip().partition(" ")
    if scheme.lower() != "bearer":
        return None
    value = value.strip()
    return value or None


def accepts(conn: Any) -> bool:
    """An audit route, straight from this Mac, with the right bearer token."""
    if conn.url.path not in AUDIT_ROUTES:
        return False
    sent = _bearer(conn)
    if not sent or not is_direct_loopback(conn):
        return False
    expected = read_token()
    if not expected:
        return False
    return hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8"))
