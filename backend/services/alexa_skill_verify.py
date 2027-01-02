"""Is this request really from Alexa, for our skill? (2026-11-10)

The classic custom skill's webhook (``POST /api/alexa``) is public, so every
request is verified the way Amazon's "Host a custom skill as a web service"
requires, and anything that fails is refused (400) before it is read:

1. ``SignatureCertChainUrl``, normalised (dot segments, duplicate slashes):
   ``https``, host ``s3.amazonaws.com``, path starting ``/echo.api/``
   (case-sensitive), port 443 if given, no user info, and no query or
   fragment at all (so the cache key is the path alone).
2. The PEM chain it names, downloaded through ``netguard.guarded_get``
   (public addresses only, 3 s, 64 KB, no redirects), one download at a
   time, a failed URL not tried again for 60 s, and kept in a small LRU by
   URL: it must build to a trusted root (``certifi``'s roots through
   ``cryptography``'s verifier), every certificate of the verified chain
   must be inside its dates (re-checked on every cached use), and
   ``echo-api.amazon.com`` must be one of the leaf's SANs.
3. ``Signature-256`` (base64; RSA PKCS#1 v1.5 over SHA-256 of the raw body)
   checked with that certificate's key. The SHA-1 ``Signature`` header is
   not accepted.
4. ``request.timestamp`` within 150 s of now, either way.
5. The skill id — ``context.System.application.applicationId`` and
   ``session.application.applicationId`` wherever present — equal to
   ``ALEXA_SKILL_ID``.
6. ``request.requestId`` not seen in the last 150 s: a replay is refused.
"""

from __future__ import annotations

import asyncio
import base64
import json
import posixpath
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

SAN = "echo-api.amazon.com"
TOLERANCE_S = 150
FETCH_TIMEOUT_S = 3.0
MAX_CHAIN_BYTES = 64 * 1024
MAX_CACHED = 8


class Rejected(Exception):
    """Not a verified request for this skill; the message says why (logs only)."""


# ---- 1. the certificate URL ---------------------------------------------------------

def normalised_cert_url(url: Optional[str]) -> Optional[str]:
    if not url or not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or (parts.hostname or "").lower() != "s3.amazonaws.com":
        return None
    if parts.username or parts.password or (port is not None and port != 443):
        return None
    path = parts.path or ""
    while "//" in path:
        path = path.replace("//", "/")
    path = posixpath.normpath(path) if path else ""
    if not path.startswith("/echo.api/"):
        return None
    if parts.query or parts.fragment or "?" in url or "#" in url:
        return None  # the cache key is the path alone
    return urlunsplit(("https", "s3.amazonaws.com", path, "", ""))


# ---- 2. the chain -------------------------------------------------------------------

# Verified chains by URL, least recently used first: (key, the latest
# not-before and the earliest not-after across the whole chain).
_cache: "OrderedDict[str, Tuple[Any, datetime, datetime]]" = OrderedDict()
# A URL whose download or verification failed is not fetched again for a
# minute, and downloads run one at a time: an unauthenticated request must
# not be able to make this Mac fetch on demand.
NEGATIVE_S = 60.0
_failed: Dict[str, float] = {}
_locks: Dict[int, asyncio.Semaphore] = {}
# requestIds seen (verified) in the last 150 s: a replay is refused.
_seen: "OrderedDict[str, float]" = OrderedDict()
MAX_SEEN = 2000


def clear_cache() -> None:
    _cache.clear()
    _failed.clear()
    _seen.clear()


def _download_slot() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _locks.get(id(loop))
    if sem is None:
        _locks.clear()
        sem = _locks[id(loop)] = asyncio.Semaphore(1)
    return sem


_STORE = None


def _trust_store():
    """The public roots (``certifi``, already in the venv through httpx)."""
    global _STORE
    if _STORE is None:
        import certifi
        from cryptography import x509
        from cryptography.x509.verification import Store

        with open(certifi.where(), "rb") as f:
            _STORE = Store(x509.load_pem_x509_certificates(f.read()))
    return _STORE


async def _fetch_chain(url: str) -> bytes:
    """The one network call: through the house's guarded fetch."""
    from services import netguard

    fetched = await netguard.guarded_get(url, max_bytes=MAX_CHAIN_BYTES, timeout_s=FETCH_TIMEOUT_S, max_redirects=0)
    if fetched.status != 200 or fetched.truncated:
        raise Rejected(f"certificate download answered {fetched.status}" + (" (too large)" if fetched.truncated else ""))
    return fetched.content


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# Amazon's real chain carries a certificate whose serial is not positive
# cryptography (46.0.7, pinned in constraints.txt) loads
# it with a CryptographyDeprecationWarning: "Loading this certificate will
# cause an exception in a future release" (42.0.0 announced it for 43.0.0;
# not shipped as of 50.0.2). Only that warning is silenced, only here; an
# upgrade that makes loading raise turns every Alexa request into a 400 —
# tests/test_alexa_skill_verify.py's serial tests catch it first.
_SERIAL_WARNING = r"Parsed a serial number which wasn't positive"


def _load_chain(pem: bytes):
    import warnings

    from cryptography import x509
    from cryptography.utils import CryptographyDeprecationWarning

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=_SERIAL_WARNING, category=CryptographyDeprecationWarning)
        return x509.load_pem_x509_certificates(pem)


def verify_chain(pem: bytes, now: datetime):
    """The signing certificate's public key and its dates, or Rejected."""
    from cryptography import x509
    from cryptography.x509.verification import PolicyBuilder, VerificationError

    try:
        certs = _load_chain(pem)
    except ValueError as exc:
        raise Rejected(f"certificate chain unreadable ({exc})") from exc
    if not certs:
        raise Rejected("empty certificate chain")
    leaf, rest = certs[0], certs[1:]
    start, end = _utc(leaf.not_valid_before_utc), _utc(leaf.not_valid_after_utc)
    if not (start <= now <= end):
        raise Rejected("signing certificate outside its validity dates")
    try:
        sans = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName)
    except x509.ExtensionNotFound as exc:
        raise Rejected("signing certificate has no SAN") from exc
    if SAN not in sans:
        raise Rejected(f"signing certificate is not for {SAN}")
    try:
        verifier = PolicyBuilder().store(_trust_store()).time(now).build_server_verifier(x509.DNSName(SAN))
        chain = verifier.verify(leaf, rest)
    except VerificationError as exc:
        raise Rejected(f"certificate chain does not verify ({exc})") from exc
    for cert in chain or [leaf]:
        start = max(start, _utc(cert.not_valid_before_utc))
        end = min(end, _utc(cert.not_valid_after_utc))
    return leaf.public_key(), start, end


async def _signing_key(url: str, now: datetime):
    hit = _cache.get(url)
    if hit is not None and hit[1] <= now <= hit[2]:
        _cache.move_to_end(url)
        return hit[0]
    clock = time.monotonic()
    if _failed.get(url, 0.0) > clock:
        raise Rejected("that certificate URL failed a minute ago")
    async with _download_slot():
        hit = _cache.get(url)  # another request may have fetched it meanwhile
        if hit is not None and hit[1] <= now <= hit[2]:
            _cache.move_to_end(url)
            return hit[0]
        try:
            pem = await asyncio.wait_for(_fetch_chain(url), FETCH_TIMEOUT_S + 1.0)
            key, start, end = verify_chain(pem, now)
        except Rejected:
            _failed[url] = time.monotonic() + NEGATIVE_S
            raise
        except Exception as exc:  # noqa: BLE001 — a download that fails is a refusal
            _failed[url] = time.monotonic() + NEGATIVE_S
            raise Rejected(f"certificate download failed ({type(exc).__name__})") from exc
    _cache[url] = (key, start, end)
    _cache.move_to_end(url)
    while len(_cache) > MAX_CACHED:
        _cache.popitem(last=False)
    return key


# ---- 3–5 ---------------------------------------------------------------------------

def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    for k, value in headers.items():
        if k.lower() == name.lower():
            return value
    return None


def check_signature(key, signature_b64: Optional[str], raw: bytes) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    if not signature_b64:
        raise Rejected("no Signature-256 header")
    try:
        signature = base64.b64decode(signature_b64, validate=True)
    except ValueError as exc:
        raise Rejected("Signature-256 is not base64") from exc
    try:
        key.verify(signature, raw, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, TypeError, ValueError) as exc:
        raise Rejected("signature does not match the body") from exc


def timestamp_ok(stamp: Any, now: datetime) -> bool:
    if not isinstance(stamp, str):
        return False
    try:
        at = _utc(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
    except ValueError:
        return False
    return abs((now - at).total_seconds()) <= TOLERANCE_S


def skill_id_ok(body: Dict[str, Any], skill_id: str) -> bool:
    found = []
    ctx = (((body.get("context") or {}).get("System") or {}).get("application") or {}).get("applicationId")
    ses = ((body.get("session") or {}).get("application") or {}).get("applicationId")
    for value in (ctx, ses):
        if value is not None:
            found.append(value)
    return bool(found) and bool(skill_id) and all(v == skill_id for v in found)


async def verify(headers: Mapping[str, str], raw: bytes, *, skill_id: str,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    """The request body, verified; raises Rejected otherwise."""
    now = _utc(now or datetime.now(timezone.utc))
    url = normalised_cert_url(_header(headers, "SignatureCertChainUrl"))
    if url is None:
        raise Rejected("bad or missing SignatureCertChainUrl")
    signature = _header(headers, "Signature-256")
    if not signature:
        raise Rejected("no Signature-256 header")
    key = await _signing_key(url, now)
    check_signature(key, signature, raw)
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise Rejected("body is not JSON") from exc
    if not isinstance(body, dict):
        raise Rejected("body is not an object")
    if not timestamp_ok((body.get("request") or {}).get("timestamp"), now):
        raise Rejected("timestamp outside 150 seconds")
    if not skill_id_ok(body, skill_id):
        raise Rejected("request is for another skill")
    _not_a_replay((body.get("request") or {}).get("requestId"))
    return body


def _not_a_replay(request_id: Any) -> None:
    """Each verified requestId once in 150 s (the timestamp window)."""
    if not isinstance(request_id, str) or not request_id:
        raise Rejected("no requestId")
    clock = time.monotonic()
    while _seen and next(iter(_seen.values())) <= clock:
        _seen.popitem(last=False)
    if request_id in _seen:
        raise Rejected("replay of a request already answered")
    _seen[request_id] = clock + TOLERANCE_S
    while len(_seen) > MAX_SEEN:
        _seen.popitem(last=False)
