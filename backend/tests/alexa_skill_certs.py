"""A throwaway CA and signing certificate for the classic skill's request
verification tests: real chains, real RSA signatures over real bodies."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CERT_URL = "https://s3.amazonaws.com/echo.api/echo-api-cert-12.pem"
SKILL_ID = "amzn1.ask.skill.test-0000"


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


class Authority:
    def __init__(self, valid_days: int = 3650) -> None:
        now = datetime.now(timezone.utc)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.cert = (
            x509.CertificateBuilder().subject_name(_name("Test Root CA")).issuer_name(_name("Test Root CA"))
            .public_key(self.key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=30)).not_valid_after(now + timedelta(days=valid_days))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(self.key.public_key()), critical=False)
            .sign(self.key, hashes.SHA256())
        )

    def leaf(self, *, san: str = "echo-api.amazon.com", expired: bool = False) -> "Signer":
        now = datetime.now(timezone.utc)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        start, end = (now - timedelta(days=60), now - timedelta(days=1)) if expired else \
            (now - timedelta(days=1), now + timedelta(days=60))
        cert = (
            x509.CertificateBuilder().subject_name(_name(san)).issuer_name(self.cert.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(end)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(san)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=True,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key()), critical=False)
            .sign(self.key, hashes.SHA256())
        )
        return Signer(key, cert, self)

    def store(self):
        from cryptography.x509.verification import Store

        return Store([self.cert])


class Signer:
    def __init__(self, key, cert, authority: Authority) -> None:
        self.key, self.cert, self.authority = key, cert, authority

    def chain_pem(self) -> bytes:
        return self.cert.public_bytes(serialization.Encoding.PEM) + \
            self.authority.cert.public_bytes(serialization.Encoding.PEM)

    def sign(self, raw: bytes) -> str:
        return base64.b64encode(self.key.sign(raw, padding.PKCS1v15(), hashes.SHA256())).decode()

    def headers(self, raw: bytes, url: str = CERT_URL) -> dict:
        return {"SignatureCertChainUrl": url, "Signature-256": self.sign(raw), "Content-Type": "application/json"}


def request_body(kind: str = "IntentRequest", intent: Optional[str] = None, slots: Optional[dict] = None, *,
                 skill_id: str = SKILL_ID, at: Optional[datetime] = None, new: bool = True,
                 attributes: Optional[dict] = None, request_id: Optional[str] = None) -> Tuple[bytes, dict]:
    stamp = (at or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    import uuid

    req = {"type": kind, "requestId": request_id or f"amzn1.echo-api.request.{uuid.uuid4()}", "timestamp": stamp, "locale": "en-US"}
    if intent:
        req["intent"] = {"name": intent, "confirmationStatus": "NONE",
                         "slots": {k: {"name": k, "value": v} for k, v in (slots or {}).items()}}
    body = {"version": "1.0",
            "session": {"new": new, "sessionId": "s1", "application": {"applicationId": skill_id},
                        "attributes": attributes or {}, "user": {"userId": "amzn1.ask.account.x"}},
            "context": {"System": {"application": {"applicationId": skill_id}, "user": {"userId": "u"}}},
            "request": req}
    raw = json.dumps(body).encode()
    return raw, body


def with_serial(signer: "Signer", serial_byte: int) -> "Signer":
    """The same leaf re-signed with a one-byte serial (0x00 = zero, 0xFF =
    -1): Amazon's real chain has a certificate whose serial is not positive,
    and ``cryptography``'s builder refuses to make one, so the DER is edited.
    The builder gives a one-byte serial a two-byte form only when its high
    bit is set; this starts from serial 1."""
    from cryptography.hazmat.primitives.asymmetric import padding as _padding

    now = datetime.now(timezone.utc)
    issuer = signer.authority
    cert = (
        x509.CertificateBuilder().subject_name(signer.cert.subject).issuer_name(issuer.cert.subject)
        .public_key(signer.key.public_key()).serial_number(1)
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=60))
    )
    for ext in signer.cert.extensions:
        cert = cert.add_extension(ext.value, critical=ext.critical)
    cert = cert.sign(issuer.key, hashes.SHA256())
    der = cert.public_bytes(serialization.Encoding.DER)
    tbs = cert.tbs_certificate_bytes
    marker = b"\xa0\x03\x02\x01\x02\x02\x01\x01"  # version v3, then INTEGER 1
    assert tbs.count(marker) == 1
    new_tbs = tbs.replace(marker, marker[:-1] + bytes([serial_byte]))
    new_sig = issuer.key.sign(new_tbs, _padding.PKCS1v15(), hashes.SHA256())
    assert len(new_sig) == len(cert.signature)
    new_der = der.replace(tbs, new_tbs).replace(cert.signature, new_sig)
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        odd = x509.load_der_x509_certificate(new_der)
    return Signer(signer.key, odd, issuer)
