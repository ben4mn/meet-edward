"""Verifying a request to the classic custom skill, per Amazon's "Host a custom skill as a web
service": the certificate URL's shape, the chain to a trusted root, the signing certificate's dates
and its SAN ``echo-api.amazon.com``, the ``Signature-256`` header over the raw body, the timestamp
within 150 s and the skill id. Real certificates and signatures (a throwaway CA); only the download
is stubbed."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from services import alexa_skill_verify as v
from tests.alexa_skill_certs import CERT_URL, SKILL_ID, Authority, request_body

pytestmark = pytest.mark.unit


@pytest.fixture
def ca(monkeypatch):
    authority = Authority()
    signer = authority.leaf()
    fetched = []

    async def fetch(url):
        fetched.append(url)
        return fetch.pem

    fetch.pem = signer.chain_pem()
    monkeypatch.setattr(v, "_fetch_chain", fetch)
    monkeypatch.setattr(v, "_trust_store", lambda: authority.store())
    v.clear_cache()
    yield authority, signer, fetch, fetched
    v.clear_cache()


@pytest.mark.parametrize("url", [
    "https://s3.amazonaws.com/echo.api/echo-api-cert.pem",
    "https://s3.amazonaws.com:443/echo.api/echo-api-cert.pem",
    "https://s3.amazonaws.com/echo.api/../echo.api/echo-api-cert.pem",
    "HTTPS://S3.AMAZONAWS.COM/echo.api/echo-api-cert.pem",
    "https://s3.amazonaws.com//echo.api//echo-api-cert.pem",
])
def test_good_certificate_urls(url):
    assert v.normalised_cert_url(url) is not None


@pytest.mark.parametrize("url", [
    "http://s3.amazonaws.com/echo.api/echo-api-cert.pem",
    "https://notamazon.com/echo.api/echo-api-cert.pem",
    "https://s3.amazonaws.com/EcHo.aPi/echo-api-cert.pem",
    "https://s3.amazonaws.com/invalid.path/echo-api-cert.pem",
    "https://s3.amazonaws.com:563/echo.api/echo-api-cert.pem",
    "https://s3.amazonaws.com/echo.api/../evil/cert.pem",
    "https://user@s3.amazonaws.com/echo.api/echo-api-cert.pem",
    "", None,
])
def test_bad_certificate_urls(url):
    assert v.normalised_cert_url(url) is None


async def test_a_good_request_verifies_and_the_chain_is_cached(ca):
    _, signer, _, fetched = ca
    raw, body = request_body("LaunchRequest")
    got = await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    assert got == body
    raw2, _ = request_body("IntentRequest", "ReadGroceryIntent")
    await v.verify(signer.headers(raw2), raw2, skill_id=SKILL_ID)
    assert fetched == [CERT_URL]  # downloaded once


async def test_a_tampered_body_is_refused(ca):
    _, signer, _, _ = ca
    raw, _ = request_body("IntentRequest", "ReadGroceryIntent")
    headers = signer.headers(raw)
    with pytest.raises(v.Rejected):
        await v.verify(headers, raw.replace(b"ReadGrocery", b"AskEdward_xx"), skill_id=SKILL_ID)


async def test_a_missing_or_garbled_signature_is_refused(ca):
    _, signer, _, _ = ca
    raw, _ = request_body("LaunchRequest")
    for headers in ({"SignatureCertChainUrl": CERT_URL}, {"Signature-256": signer.sign(raw)},
                    {"SignatureCertChainUrl": CERT_URL, "Signature-256": "!!notbase64"},
                    {"SignatureCertChainUrl": CERT_URL, "Signature": signer.sign(raw)}):
        with pytest.raises(v.Rejected):
            await v.verify(headers, raw, skill_id=SKILL_ID)


async def test_a_chain_signed_by_someone_else_is_refused(ca):
    _, signer, fetch, _ = ca
    stranger = Authority().leaf()
    fetch.pem = stranger.chain_pem()
    raw, _ = request_body("LaunchRequest")
    with pytest.raises(v.Rejected):
        await v.verify(stranger.headers(raw), raw, skill_id=SKILL_ID)


async def test_the_wrong_san_is_refused(ca):
    authority, _, fetch, _ = ca
    wrong = authority.leaf(san="echo-api.amazon.com.evil.example")
    fetch.pem = wrong.chain_pem()
    raw, _ = request_body("LaunchRequest")
    with pytest.raises(v.Rejected):
        await v.verify(wrong.headers(raw), raw, skill_id=SKILL_ID)


async def test_an_expired_certificate_is_refused(ca):
    authority, _, fetch, _ = ca
    old = authority.leaf(expired=True)
    fetch.pem = old.chain_pem()
    raw, _ = request_body("LaunchRequest")
    with pytest.raises(v.Rejected):
        await v.verify(old.headers(raw), raw, skill_id=SKILL_ID)


async def test_a_bad_url_is_refused_before_anything_is_fetched(ca):
    _, signer, _, fetched = ca
    raw, _ = request_body("LaunchRequest")
    with pytest.raises(v.Rejected):
        await v.verify(signer.headers(raw, url="https://evil.example/echo.api/cert.pem"), raw, skill_id=SKILL_ID)
    assert fetched == []


async def test_a_stale_or_future_timestamp_is_refused(ca):
    _, signer, _, _ = ca
    for at in (datetime.now(timezone.utc) - timedelta(seconds=151), datetime.now(timezone.utc) + timedelta(seconds=151)):
        raw, _ = request_body("LaunchRequest", at=at)
        with pytest.raises(v.Rejected):
            await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    raw, _ = request_body("LaunchRequest", at=datetime.now(timezone.utc) - timedelta(seconds=140))
    await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)


async def test_another_skills_request_is_refused(ca):
    _, signer, _, _ = ca
    raw, _ = request_body("LaunchRequest", skill_id="amzn1.ask.skill.someone-else")
    with pytest.raises(v.Rejected):
        await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    # Both places must agree when both are given.
    raw, body = request_body("LaunchRequest")
    body["session"]["application"]["applicationId"] = "amzn1.ask.skill.someone-else"
    raw = json.dumps(body).encode()
    with pytest.raises(v.Rejected):
        await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)


async def test_a_download_that_fails_or_is_garbage_is_refused(ca):
    _, signer, fetch, _ = ca
    raw, _ = request_body("LaunchRequest")

    async def broken(url):
        raise TimeoutError("slow")

    fetch.pem = b"not a certificate"
    with pytest.raises(v.Rejected):
        await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    v._fetch_chain = broken  # noqa: the fixture restores it
    with pytest.raises(v.Rejected):
        await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)


def test_the_default_trust_store_loads_the_system_roots():
    store = v._trust_store()
    assert store is not None


# ---- second review -------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://s3.amazonaws.com/echo.api/echo-api-cert.pem?x=1",
    "https://s3.amazonaws.com/echo.api/echo-api-cert.pem#frag",
    "https://s3.amazonaws.com/echo.api/echo-api-cert.pem?",
])
def test_a_query_or_fragment_is_refused(url):
    assert v.normalised_cert_url(url) is None


async def test_the_cache_is_a_small_lru(ca, monkeypatch):
    _, signer, _, fetched = ca
    monkeypatch.setattr(v, "MAX_CACHED", 2)
    urls = [f"https://s3.amazonaws.com/echo.api/cert-{i}.pem" for i in range(3)]
    raw, _ = request_body("LaunchRequest")
    for u in (urls[0], urls[1], urls[0], urls[2], urls[0]):
        raw, _ = request_body("LaunchRequest")
        await v.verify(signer.headers(raw, url=u), raw, skill_id=SKILL_ID)
    # 0 stays (recently used), 1 is evicted by 2, 0 is never fetched twice.
    assert fetched == [urls[0], urls[1], urls[2]]
    raw, _ = request_body("LaunchRequest")
    await v.verify(signer.headers(raw, url=urls[1]), raw, skill_id=SKILL_ID)
    assert fetched[-1] == urls[1] and len(fetched) == 4


async def test_a_failed_download_is_not_retried_for_a_minute(ca):
    _, signer, fetch, fetched = ca
    fetch.pem = b"garbage"
    raw, _ = request_body("LaunchRequest")
    for _ in range(3):
        with pytest.raises(v.Rejected):
            await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    assert len(fetched) == 1


async def test_downloads_run_one_at_a_time(ca, monkeypatch):
    import asyncio

    _, signer, _, _ = ca
    running = {"now": 0, "max": 0}

    async def slow(url):
        running["now"] += 1
        running["max"] = max(running["max"], running["now"])
        await asyncio.sleep(0.05)
        running["now"] -= 1
        return signer.chain_pem()

    monkeypatch.setattr(v, "_fetch_chain", slow)
    reqs = []
    for i in range(4):
        raw, _ = request_body("LaunchRequest")
        reqs.append(v.verify(signer.headers(raw, url=f"https://s3.amazonaws.com/echo.api/c{i}.pem"), raw,
                             skill_id=SKILL_ID))
    await asyncio.gather(*reqs)
    assert running["max"] == 1


async def test_the_whole_cached_chain_is_rechecked(monkeypatch):
    """A cached chain whose root lapses before its leaf is refused once the
    root has lapsed, even though the leaf is still in date."""
    authority = Authority(valid_days=10)
    signer = authority.leaf()  # in date for 60 days
    fetched = []

    async def fetch(url):
        fetched.append(url)
        return signer.chain_pem()

    monkeypatch.setattr(v, "_fetch_chain", fetch)
    monkeypatch.setattr(v, "_trust_store", lambda: authority.store())
    v.clear_cache()
    raw, body = request_body("LaunchRequest")
    await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    later = datetime.now(timezone.utc) + timedelta(days=11)
    body["request"]["timestamp"] = later.strftime("%Y-%m-%dT%H:%M:%SZ")
    body["request"]["requestId"] = "amzn1.echo-api.request.later"
    raw = json.dumps(body).encode()
    with pytest.raises(v.Rejected):
        await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID, now=later)
    assert len(fetched) == 2  # the cached chain was not trusted past the root's end
    v.clear_cache()


async def test_a_replayed_request_id_is_refused(ca):
    _, signer, _, _ = ca
    raw, _ = request_body("LaunchRequest")
    await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    with pytest.raises(v.Rejected) as e:
        await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
    assert "replay" in str(e.value)


# ---- a certificate whose serial is not positive -------------------------

def _odd_chain(monkeypatch, pem_for):
    authority = Authority()
    signer = authority.leaf()
    pem = pem_for(authority, signer)

    async def fetch(url):
        return pem

    monkeypatch.setattr(v, "_fetch_chain", fetch)
    monkeypatch.setattr(v, "_trust_store", lambda: authority.store())
    v.clear_cache()
    return signer


async def _verify_quietly(signer):
    import warnings

    raw, _ = request_body("LaunchRequest")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            await v.verify(signer.headers(raw), raw, skill_id=SKILL_ID)
        finally:
            v.clear_cache()
    assert not [w for w in caught if "serial number" in str(w.message)], [str(w.message) for w in caught]


async def test_a_zero_serial_signing_certificate_still_verifies_and_warns_nobody(monkeypatch):
    """Amazon's real chain has a certificate whose serial is not positive:
    ``cryptography`` (46.0.7, pinned) loads it with a
    CryptographyDeprecationWarning saying a future release will refuse it
    (42.0.0's changelog announced that for 43.0.0; not shipped as of
    50.0.2). This pins what the door depends on — if an upgrade makes it
    raise, this fails: hold the pin (docs/architecture/integrations.md)."""
    from tests.alexa_skill_certs import with_serial

    holder = {}

    def pem(authority, signer):
        holder["odd"] = with_serial(signer, 0x00)
        assert holder["odd"].cert.serial_number == 0
        return holder["odd"].chain_pem()

    _odd_chain(monkeypatch, pem)
    await _verify_quietly(holder["odd"])


async def test_a_negative_serial_certificate_beside_the_chain_still_verifies(monkeypatch):
    from cryptography.hazmat.primitives import serialization

    from tests.alexa_skill_certs import with_serial

    def pem(authority, signer):
        stray = with_serial(Authority().leaf(), 0xFF)
        assert stray.cert.serial_number < 0
        return signer.chain_pem() + stray.cert.public_bytes(serialization.Encoding.PEM)

    signer = _odd_chain(monkeypatch, pem)
    await _verify_quietly(signer)


async def test_a_negative_serial_signing_certificate_is_refused(monkeypatch):
    """``cryptography``'s verifier refuses a negative serial in the path
    itself; Amazon's real chain verifies, so its odd certificate is not that."""
    from tests.alexa_skill_certs import with_serial

    holder = {}

    def pem(authority, signer):
        holder["odd"] = with_serial(signer, 0xFF)
        return holder["odd"].chain_pem()

    _odd_chain(monkeypatch, pem)
    with pytest.raises(v.Rejected):
        await _verify_quietly(holder["odd"])


def test_the_installed_cryptography_still_loads_non_positive_serials():
    import cryptography

    major = int(cryptography.__version__.split(".")[0])
    assert major >= 42
    # The pin in backend/constraints.txt is what the test above ran against.
    from pathlib import Path

    pin = [ln for ln in (Path(__file__).resolve().parents[1] / "constraints.txt").read_text().splitlines()
           if ln.startswith("cryptography==")]
    assert pin == [f"cryptography=={cryptography.__version__}"], (pin, cryptography.__version__)
