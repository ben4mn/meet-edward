"""APNs — the wire to Edward for iPhone (a native client; none ships in this release).

Why: the PWA's Web Push cannot break through a Focus for a late dose, cannot
wake an app to answer Done / Snooze / Deny from the lock screen, and cannot
tell a widget to redraw. The native app can, through Apple's push service.

**Only the wire lives here.** Whether the owner is told at all — quiet hours, one
follow-up, the offer grammar, never a secret on a lock screen — is decided
above, in ``reach_service.tell_owner``, and every push is written to
``push_log`` by ``push_service.send_push_notification``, which is the one
place that picks this transport (a ``kind="ios-native"`` row) or Web Push.
Nothing in this module is called by a sender directly.

What it does:

* HTTP/2 to ``api.push.apple.com`` (or the sandbox host for a development
  build) through httpx — which needs the ``h2`` package for HTTP/2, and says
  so in ``status()`` when it is missing;
* an ES256 provider token signed with the team's ``.p8``, cached and minted
  again inside the hour (Apple refuses one older than 60 min and throttles
  one minted more often than every 20);
* the alert payload: what ``push_service.build_payload`` gives the service
  worker (``url``, ``kind``, ``ledger_id``, ``delivery_id``, ``approval_id``,
  ``conversation_id``) beside an ``aps`` that names the thread, the category
  (the native Done / Snooze, Approve / Deny, or Reply / Done / Snooze
  buttons — ``category_for``) and the interruption
  level — ``time-sensitive`` only for the late-dose alert and travel closing
  inside 3 h;
* Apple's answers: a dead token (410, ``Unregistered``, ``BadDeviceToken``)
  says to turn that device row off; a 429, a 5xx or a timeout is a failure
  that is reported, **never a second request** — it may have reached the
  phone, and a replay could ring it twice;
* the silent widget push (``content-available``), rate-limited, for when
  what the widget shows has changed;
* the ``liveactivity`` push type: ``build_live_payload`` and
  ``send_live`` are the wire for Live Activities — what starts, updates and
  ends one, and when, is ``services/live_activity.py``'s to decide.

**With ``APNS_*`` unset this module does nothing**: ``is_ready()`` is false,
``push_service`` never routes a row here, and Web Push is untouched. The key
does not exist until the owner makes it in the developer portal. The ``.p8``'s
contents are registered with the secret scan the moment they are read, so
Edward's shell (which may read any file) never shows them and no tool can
send them out.

Env, read per call: ``APNS_TEAM_ID``, ``APNS_KEY_ID``, ``APNS_P8_PATH``
(all three required), ``APNS_TOPIC`` (the bundle id; default
``com.meet-edward.ios``), ``APNS_ENV`` (``production`` | ``sandbox``; default
``production``). A device that registered its own bundle id and environment
is sent to with those.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import re
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

KIND = "ios-native"
DEFAULT_TOPIC = "com.meet-edward.ios"
HOSTS = {"production": "api.push.apple.com", "sandbox": "api.sandbox.push.apple.com"}

ENV_TEAM, ENV_KEY, ENV_P8 = "APNS_TEAM_ID", "APNS_KEY_ID", "APNS_P8_PATH"
ENV_TOPIC, ENV_ENVIRONMENT = "APNS_TOPIC", "APNS_ENV"
DRY_RUN_ENV = "EDWARD_DRY_RUN_OUTWARD"

# The categories a native app registers at launch: Done / Snooze 1h,
# Approve / Deny on a held send, and Reply / Done / Snooze on what Edward
# says to the owner.
CATEGORY_DEFAULT = "EDWARD_DEFAULT"
CATEGORY_APPROVAL = "EDWARD_APPROVAL"
CATEGORY_REPLY = "EDWARD_REPLY"
APPROVAL_KIND = "approval"          # push_service.APPROVAL_KIND
DEFAULT_THREAD = "edward"

# Who gets a Reply: Edward speaking to the owner (``reach:*`` — tell_owner, his
# notes' pushes, his questions, the late-dose alert), the "Edward — done"
# push of a turn that outlived the app or a spoken one, and a ping's own
# failure note. A Reply only ever talks to Edward (``POST /api/push/reply``
# starts the owner's turn). **A held send never gets one**: no key ever
# acts on a held send. Anything not listed
# (a resent snooze, which no longer knows its sender; a templated alert)
# keeps Done / Snooze.
REPLY_SOURCES = frozenset({"chat_detached", "voice_handoff", "ping"})
REPLY_SOURCE_PREFIXES = ("reach:",)
NEVER_ACTING_SOURCES = frozenset({APPROVAL_KIND})
# Edward's suggested answers to a question: buttons that send exactly that
# text through the same reply route — text only, never an approve or a
# send (the route and the app hold the same line).
MAX_SUGGESTED_REPLIES = 2
SUGGESTED_REPLY_MAX_CHARS = 40

# What may break through a Focus. The late-dose alert (care_watch) by its
# source; travel closing inside 3 h by the speak scope it is spoken in —
# the same two things quiet hours make an exception for.
TIME_SENSITIVE_SOURCES = frozenset({"reach:care"})
SPOKEN_SOURCES = frozenset({"reach:speak", "reach:fallback"})
TRAVEL_CLOSING_H = 3

JWT_MAX_AGE_S = 50 * 60
MAX_PAYLOAD_BYTES = 4096            # Apple's limit for an alert
REQUEST_TIMEOUT_S = 15.0
# How long Apple keeps an alert for a phone that is off or out of range. A
# dose more than four hours late is "missed" and stops alerting on the hub;
# nothing Edward pushes is worth ringing for after that either.
ALERT_EXPIRY_S = 4 * 3600
DEAD_TOKEN_REASONS = frozenset({"BadDeviceToken", "Unregistered", "ExpiredToken", "DeviceTokenNotForTopic"})

# The silent widget push. WidgetKit gives a widget ~40–70 reloads a day and
# Apple throttles background pushes sent more than a few times an hour, so:
# never the same content twice, at most one per ten minutes, at most 40 in
# any 24 h. A change inside the interval is not queued — the widget's own
# 15-minute timeline picks it up.
#
# The limiter is this process's memory, nothing more: a backend restart
# forgets the last fingerprint, the interval and the day's count, so the
# first change after a restart always sends and a day with many restarts can
# pass 40. That is deliberate — the worst case is a few extra reloads the
# system itself budgets, and a table for it would put a database write on
# the path of every widget store.
WIDGET_MIN_INTERVAL_S = 10 * 60
WIDGET_MAX_PER_DAY = 40
WIDGET_COLLAPSE_ID = "edward-widget"
WIDGET_EXPIRY_S = 3600

# Live Activities (ActivityKit pushes). The topic is the bundle id plus this
# suffix and the push type is its own; Apple's limit for the payload — and
# for an activity's attributes and state together — is the same 4 KB.
LIVE_PUSH_TYPE = "liveactivity"
LIVE_TOPIC_SUFFIX = ".push-type.liveactivity"
LIVE_MAX_PAYLOAD_BYTES = 4096
LIVE_EVENTS = ("start", "update", "end")

_TOKEN_RE = re.compile(r"[0-9a-f]{64,200}")
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_BUNDLE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,119}")


@dataclass(frozen=True)
class Config:
    team_id: str
    key_id: str
    p8_path: str
    topic: str
    environment: str


@dataclass(frozen=True)
class Outcome:
    """How one request to Apple ended. ``deactivate`` means Apple said the
    token is dead and the device row should be turned off."""
    ok: bool
    status: int
    reason: str
    deactivate: bool


# ---------------------------------------------------------------- config --

def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def config() -> Optional[Config]:
    """The APNs settings, or ``None`` when the three required ones are not
    all set. Read per call."""
    team, key, path = _env(ENV_TEAM), _env(ENV_KEY), _env(ENV_P8)
    if not (team and key and path):
        return None
    environment = _env(ENV_ENVIRONMENT).lower()
    if environment not in HOSTS:
        environment = "production"
    return Config(team_id=team, key_id=key, p8_path=os.path.expanduser(path),
                  topic=_env(ENV_TOPIC) or DEFAULT_TOPIC, environment=environment)


def _key_readable(cfg: Config) -> bool:
    return os.path.isfile(cfg.p8_path) and os.access(cfg.p8_path, os.R_OK)


def is_configured() -> bool:
    """The settings are there and the key file can be read."""
    cfg = config()
    return cfg is not None and _key_readable(cfg)


_h2: Dict[str, Optional[bool]] = {"present": None}


def transport_ready() -> bool:
    """httpx speaks HTTP/2 only when ``h2`` is installed, and APNs speaks
    nothing else."""
    if _h2["present"] is None:
        try:
            _h2["present"] = importlib.util.find_spec("h2") is not None
        except (ImportError, ValueError):
            _h2["present"] = False
    return bool(_h2["present"])


def is_ready() -> bool:
    """Can a push actually leave by APNs right now?"""
    return is_configured() and transport_ready()


def status() -> Dict[str, Any]:
    """The truth about this transport, with nothing secret in it — it is
    served on the public ``GET /api/push/status``."""
    cfg = config()
    reason: Optional[str] = None
    if cfg is None:
        reason = "APNs is not configured (APNS_TEAM_ID, APNS_KEY_ID and APNS_P8_PATH are not all set)"
    elif not _key_readable(cfg):
        reason = "the APNs key file is missing or cannot be read"
    elif not transport_ready():
        reason = "the h2 package is not installed (httpx needs it to speak HTTP/2 to Apple)"
    recent = [t for t in _widget["sent"] if t > datetime.now(timezone.utc) - timedelta(hours=24)]
    return {
        "configured": cfg is not None and _key_readable(cfg),
        "ready": reason is None,
        "reason": reason,
        "environment": cfg.environment if cfg else None,
        "widget_refresh": {"sent_24h": len(recent), "budget": WIDGET_MAX_PER_DAY,
                           "last_at": _widget["last_at"].isoformat() if _widget["last_at"] else None},
    }


def _dry_run() -> bool:
    return (os.getenv(DRY_RUN_ENV) or "").strip().lower() in ("1", "on", "true", "yes")


# ---------------------------------------------------- the key and its token --

_key_cache: Dict[str, Any] = {"sig": None, "pem": None}
_jwt: Dict[str, Any] = {"sig": None, "token": None, "issued": 0.0}


def _register_with_secret_scan(pem: str) -> None:
    """The key's contents, as a file (``cat`` prints it line by line) and
    as one string, become secrets the scan redacts and blocks."""
    try:
        from services import secret_scan

        lines = [ln.strip() for ln in pem.splitlines() if ln.strip() and not ln.strip().startswith("-----")]
        secret_scan.register_known_secret("APNS_P8", "".join(lines))
        secret_scan.register_known_secret("APNS_P8_FILE", pem.strip())
        for i, line in enumerate(lines, 1):
            secret_scan.register_known_secret(f"APNS_P8_LINE_{i}", line)
    except Exception as exc:  # noqa: BLE001 — a scan that cannot learn the key must not stop a push
        logger.warning("could not register the APNs key with the secret scan: %s", type(exc).__name__)


def _load_key(cfg: Config) -> str:
    """The ``.p8``'s text, re-read when the file changes, registered with
    the secret scan each time it is read."""
    st = os.stat(cfg.p8_path)
    sig = (cfg.p8_path, st.st_mtime_ns, st.st_size)
    if _key_cache["sig"] != sig:
        with open(cfg.p8_path, "r", encoding="utf-8") as fh:
            pem = fh.read()
        _register_with_secret_scan(pem)
        _key_cache.update(sig=sig, pem=pem)
    return _key_cache["pem"]


def provider_token(cfg: Config, now: Optional[float] = None) -> str:
    """The ES256 provider token (``iss`` = the team, ``kid`` = the key),
    one for ``JWT_MAX_AGE_S``."""
    stamp = time.time() if now is None else float(now)
    pem = _load_key(cfg)
    sig = (cfg.team_id, cfg.key_id, _key_cache["sig"])
    if _jwt["sig"] == sig and _jwt["token"] and 0 <= stamp - _jwt["issued"] < JWT_MAX_AGE_S:
        return _jwt["token"]
    from jose import jwt

    token = jwt.encode({"iss": cfg.team_id, "iat": int(stamp)}, pem, algorithm="ES256",
                       headers={"kid": cfg.key_id})
    _jwt.update(sig=sig, token=token, issued=stamp)
    return token


def _forget_provider_token() -> None:
    _jwt.update(sig=None, token=None, issued=0.0)


# ------------------------------------------------------------ the payload --

def normalize_device_token(raw: Any) -> Optional[str]:
    """A device token as lowercase hex (iOS's ``<a1b2 c3d4 …>`` description
    included), or ``None`` when it is not one. It goes into a URL path."""
    text = re.sub(r"[\s<>]", "", str(raw or "")).lower()
    return text if _TOKEN_RE.fullmatch(text) else None


def valid_bundle_id(raw: Any) -> bool:
    return bool(_BUNDLE_RE.fullmatch(str(raw or "")))


def is_time_sensitive(source: Optional[str], *, category: Optional[str] = None,
                      closes_at: Optional[datetime] = None, now: Optional[datetime] = None) -> bool:
    """May this push break through a Focus? Only the late-dose alert, and
    what the speaker says about travel closing inside ``TRAVEL_CLOSING_H``
    hours (``category`` and ``closes_at`` are the speak scope's). Pure."""
    s = (source or "").strip().lower()
    if s in TIME_SENSITIVE_SOURCES:
        return True
    if s not in SPOKEN_SOURCES or (category or "").strip().lower() != "travel" or closes_at is None:
        return False
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if closes_at.tzinfo is None:
        closes_at = closes_at.replace(tzinfo=timezone.utc)
    return timedelta(0) <= closes_at - now < timedelta(hours=TRAVEL_CLOSING_H)


def _now() -> datetime:
    """Aware UTC; tests replace it."""
    return datetime.now(timezone.utc)


def alert_expiry(now: Optional[datetime] = None, *, time_sensitive: bool = False) -> int:
    """When Apple should give up on an alert it could not deliver, as the
    ``apns-expiration`` epoch: ``ALERT_EXPIRY_S`` from now, **and never past
    the start of quiet hours in the owner's zone** unless the push is
    time-sensitive.

    Why: Apple keeps an alert for a phone that is off or
    out of range. ``reach_service`` decides at send time that 9:50 pm is not
    quiet hours — and a four-hour life would let Apple ring the phone at
    1 am when it comes back. So an ordinary push dies at 10 pm. A push sent
    *inside* quiet hours got there because its sender is exempt (the owner asked,
    a ping failed, a dose is late), so it keeps its four hours, as does
    anything time-sensitive. An unreadable zone leaves the plain four
    hours rather than failing a push."""
    now = now or _now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    limit = now + timedelta(seconds=ALERT_EXPIRY_S)
    if not time_sensitive:
        try:
            from services import quiet_hours
            from services.timezone_utils import utc_to_local

            local = utc_to_local(now)
            start, end = quiet_hours.window()
            if start != end and not quiet_hours.inside(local.hour):
                quiet_from = local.replace(hour=start, minute=0, second=0, microsecond=0)
                if quiet_from <= local:
                    quiet_from += timedelta(days=1)
                limit = min(limit, quiet_from.astimezone(timezone.utc))
        except Exception:  # noqa: BLE001
            pass
    return int(limit.timestamp())


def _encoded(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _fit(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Inside Apple's 4 KB: the body gives way (then the title), never the
    fields the buttons and the tap need."""
    alert = payload["aps"]["alert"]
    for field_name in ("body", "title"):
        for _ in range(64):
            over = len(_encoded(payload)) - MAX_PAYLOAD_BYTES
            if over <= 0:
                return payload
            raw = str(alert.get(field_name) or "").rstrip("…").encode("utf-8")
            if not raw:
                break
            kept = raw[: max(0, len(raw) - over - 8)].decode("utf-8", "ignore").rstrip()
            alert[field_name] = (kept + "…") if kept else ""
    return payload


def may_reply(source: Optional[str], url: Optional[str] = None) -> bool:
    """May this push carry a Reply (and Edward's suggested answers)? Only
    the senders in ``REPLY_SOURCES`` / ``REPLY_SOURCE_PREFIXES``, never a
    held send. ``routers/push`` asks the same before it starts a turn. Pure."""
    s = (source or "").strip().lower()
    if s in NEVER_ACTING_SOURCES:
        return False
    return s in REPLY_SOURCES or s.startswith(REPLY_SOURCE_PREFIXES)


def category_for(source: Optional[str], url: Optional[str] = None) -> str:
    """``aps.category`` for a push: Approve / Deny for a held send, Reply /
    Done / Snooze for what may be answered, else Done / Snooze. Pure."""
    if (source or "").strip().lower() == APPROVAL_KIND:
        return CATEGORY_APPROVAL
    return CATEGORY_REPLY if may_reply(source, url) else CATEGORY_DEFAULT


def clean_suggested_replies(raw: Any) -> List[str]:
    """At most ``MAX_SUGGESTED_REPLIES`` short answers, each one line of at
    most ``SUGGESTED_REPLY_MAX_CHARS`` (a longer one is left out, not
    clipped — half an answer can be another answer), distinct, and never
    one with a secret in it: they are drawn on a lock screen. Pure but for
    the secret scan's known values; unsure is not safe to show."""
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        text = " ".join(item.split())
        if not text or len(text) > SUGGESTED_REPLY_MAX_CHARS or text in out:
            continue
        try:
            from services import secret_scan

            _redacted, kinds = secret_scan.redact_secrets(text, secret_scan.known_secrets())
        except Exception:  # noqa: BLE001
            kinds = ["unknown"]
        if kinds:
            continue
        out.append(text)
        if len(out) >= MAX_SUGGESTED_REPLIES:
            break
    return out


def build_alert_payload(*, title: str, body: str, url: Optional[str], tag: Optional[str], source: str,
                        delivery_id: Optional[str], ledger_id: Optional[str],
                        approval_id: Optional[int] = None, conversation_id: Optional[str] = None,
                        time_sensitive: bool = False,
                        suggested_replies: Optional[List[str]] = None) -> Dict[str, Any]:
    """What the phone receives. The top-level keys are the service worker's
    (``push_service.build_payload``), so a tap, Done, Snooze, Approve and
    Deny mean the same on both transports; ``aps`` is iOS's. ``tag`` becomes
    the thread (iOS groups by it; it does not replace). Only a held send
    (``source="approval"``) gets the Approve / Deny category and its
    ``approval_id``. What may be answered (``may_reply``) gets the
    Reply category, and Edward's ``suggested_replies`` ride beside it as
    ``replies`` (with ``mutable-content``, so a notification service
    extension can draw them as buttons); any other push drops them. A null
    is left out. Pure."""
    kind = source or "unknown"
    approval = kind == APPROVAL_KIND
    category = category_for(kind, url)
    aps: Dict[str, Any] = {
        "alert": {"title": title or "Edward", "body": body or ""},
        "sound": "default",
        "thread-id": tag or DEFAULT_THREAD,
        "category": category,
        "interruption-level": "time-sensitive" if time_sensitive else "active",
    }
    if time_sensitive:
        aps["relevance-score"] = 1.0
    payload: Dict[str, Any] = {"aps": aps, "url": url or "/", "kind": kind}
    replies = clean_suggested_replies(suggested_replies) if category == CATEGORY_REPLY else []
    if replies:
        payload["replies"] = replies
        aps["mutable-content"] = 1
    if ledger_id:
        payload["ledger_id"] = ledger_id
    if delivery_id:
        payload["delivery_id"] = delivery_id
    if conversation_id:
        payload["conversation_id"] = conversation_id
    if approval and approval_id is not None:
        payload["approval_id"] = approval_id
    return _fit(payload)


def build_background_payload(kind: str = "widget") -> Dict[str, Any]:
    """The silent push: no alert, no sound, no badge — the app is woken to
    refresh the widget's shared store and reload its timelines, or (kind
    ``location``) to report where it is."""
    return {"aps": {"content-available": 1}, "kind": kind}


async def ask_location(token: str, *, topic: Optional[str] = None, environment: Optional[str] = None) -> Outcome:
    """Wake a phone that shares its location for a fresh fix
    (``location_service``). iOS may hold or drop it, so it is asked once and
    expires in a minute."""
    return await _send(token, build_background_payload("location"), push_type="background", priority=5,
                       expires_at=int(_now().timestamp()) + 60, topic=topic, environment=environment,
                       collapse_id="edward-location")


# -------------------------------------------------------------- the wire --

async def _post(url: str, headers: Dict[str, str], body: bytes, timeout: float) -> Tuple[int, Dict[str, str], str]:
    """One HTTP/2 request to Apple. Tests replace this (and conftest refuses
    it), so nothing in the suite can reach Apple. A fresh connection per
    request: Edward pushes a handful of times a day, and a connection kept
    for hours dies silently — which would turn into a failed push that must
    not be replayed."""
    import httpx

    async with httpx.AsyncClient(http2=True, timeout=timeout) as client:
        response = await client.post(url, headers=headers, content=body)
        return response.status_code, dict(response.headers), response.text


def _reason(text: str) -> str:
    try:
        return str((json.loads(text) or {}).get("reason") or "")
    except (TypeError, ValueError, AttributeError):
        return ""


async def _send(token: str, payload: Dict[str, Any], *, push_type: str, priority: int, expires_at: int,
                topic: Optional[str] = None, environment: Optional[str] = None,
                apns_id: Optional[str] = None, collapse_id: Optional[str] = None) -> Outcome:
    cfg = config()
    if cfg is None or not _key_readable(cfg):
        return Outcome(False, 0, "APNs is not configured", False)
    if not transport_ready():
        return Outcome(False, 0, "h2 is not installed", False)
    if _dry_run():
        return Outcome(False, 0, f"dry run ({DRY_RUN_ENV})", False)
    device = normalize_device_token(token)
    if device is None or device != token:
        return Outcome(False, 0, "BadDeviceToken (not a device token)", True)
    host = HOSTS.get((environment or "").strip().lower()) or HOSTS[cfg.environment]
    url = f"https://{host}/3/device/{device}"
    body = _encoded(payload)
    for attempt in (0, 1):
        try:
            headers = {
                "authorization": f"bearer {provider_token(cfg)}",
                "apns-topic": topic if topic and valid_bundle_id(topic) else cfg.topic,
                "apns-push-type": push_type,
                "apns-priority": str(priority),
                "apns-expiration": str(int(expires_at)),
            }
            if apns_id and _UUID_RE.fullmatch(apns_id):
                headers["apns-id"] = apns_id
            if collapse_id:
                headers["apns-collapse-id"] = collapse_id
            status, _headers, text = await _post(url, headers, body, REQUEST_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 — a timeout, a reset, a key that will not sign
            return Outcome(False, 0, f"{type(exc).__name__}: {exc}"[:200], False)
        if status == 200:
            return Outcome(True, 200, "", False)
        reason = _reason(text)
        if status == 403 and reason == "ExpiredProviderToken":
            # Only this 403 is about the token's age. Any other (a revoked
            # key, the wrong team: ``InvalidProviderToken``) would be the
            # same with a new one, and minting one per push adds Apple's
            # ``TooManyProviderTokenUpdates`` to the trouble. Apple refused
            # the request outright — nothing was
            # delivered — so one more try with a fresh token is not a replay.
            _forget_provider_token()
            if attempt == 0:
                continue
        return Outcome(False, int(status), reason or f"HTTP {status}", status == 410 or reason in DEAD_TOKEN_REASONS)
    return Outcome(False, 403, "ExpiredProviderToken", False)


async def send_alert(token: str, payload: Dict[str, Any], *, topic: Optional[str] = None,
                     environment: Optional[str] = None, apns_id: Optional[str] = None) -> Outcome:
    """One notification to one device. Called only by
    ``push_service.send_push_notification`` — never by a sender. How long
    Apple may hold it for a phone that is off is ``alert_expiry``; whether
    it is time-sensitive is what the payload already says."""
    time_sensitive = (payload.get("aps") or {}).get("interruption-level") == "time-sensitive"
    return await _send(token, payload, push_type="alert", priority=10,
                       expires_at=alert_expiry(time_sensitive=time_sensitive),
                       topic=topic, environment=environment, apns_id=apns_id)


# ------------------------------------------------------- Live Activities --

def live_topic(bundle_id: Optional[str]) -> Optional[str]:
    """``<bundle id>.push-type.liveactivity`` — the topic an ActivityKit
    push must name. ``None`` when ``bundle_id`` is not a bundle id (the
    caller then falls back to the configured one). Pure."""
    if not bundle_id or not valid_bundle_id(bundle_id):
        return None
    base = bundle_id[: -len(LIVE_TOPIC_SUFFIX)] if bundle_id.endswith(LIVE_TOPIC_SUFFIX) else bundle_id
    return f"{base}{LIVE_TOPIC_SUFFIX}"


def build_live_payload(event: str, content_state: Dict[str, Any], *, timestamp: int,
                       attributes_type: Optional[str] = None, attributes: Optional[Dict[str, Any]] = None,
                       alert: Optional[Dict[str, str]] = None, stale_date: Optional[int] = None,
                       dismissal_date: Optional[int] = None, relevance_score: Optional[float] = None,
                       input_push_token: bool = False) -> Dict[str, Any]:
    """One ActivityKit push. ``event`` is ``start`` | ``update`` | ``end``;
    ``timestamp`` (Unix seconds) is how the phone keeps only the newest;
    ``content_state`` must decode into the app's ``ContentState`` with a
    plain ``JSONDecoder`` — so a date in it is a number, never an ISO string.

    A ``start`` must carry ``attributes_type`` (the Swift struct's name),
    ``attributes`` and an ``alert`` — Apple requires the alert so nobody is
    surprised by an activity appearing — and asks for the activity's own
    update token with ``input-push-token`` (iOS 18+; ignored before).
    ``stale_date`` is when the phone should stop believing the state;
    ``dismissal_date`` (on an ``end``) when it leaves the lock screen.
    Everything is inside ``aps``; nothing rides beside it. Raises
    ``ValueError`` for a payload Apple would refuse (a wrong event, a start
    with a piece missing, more than ``LIVE_MAX_PAYLOAD_BYTES``). Pure."""
    if event not in LIVE_EVENTS:
        raise ValueError(f"event must be one of {LIVE_EVENTS}")
    aps: Dict[str, Any] = {"timestamp": int(timestamp), "event": event, "content-state": dict(content_state)}
    if event == "start":
        if not (attributes_type and attributes and alert and alert.get("title") and alert.get("body")):
            raise ValueError("a start needs attributes_type, attributes and an alert with a title and a body")
        aps["attributes-type"] = attributes_type
        aps["attributes"] = dict(attributes)
        if input_push_token:
            aps["input-push-token"] = 1
    if alert:
        aps["alert"] = {k: v for k, v in alert.items() if k in ("title", "body", "sound") and v}
    if stale_date is not None:
        aps["stale-date"] = int(stale_date)
    if dismissal_date is not None and event == "end":
        aps["dismissal-date"] = int(dismissal_date)
    if relevance_score is not None:
        aps["relevance-score"] = relevance_score
    payload = {"aps": aps}
    size = len(_encoded(payload))
    if size > LIVE_MAX_PAYLOAD_BYTES:
        raise ValueError(f"a Live Activity payload of {size} bytes is over Apple's {LIVE_MAX_PAYLOAD_BYTES}")
    return payload


async def send_live(token: str, payload: Dict[str, Any], *, priority: int = 5, expires_at: Optional[int] = None,
                    topic: Optional[str] = None, environment: Optional[str] = None) -> Outcome:
    """One ActivityKit push to one token — a phone's push-to-start token, or
    one activity's update token. Called only by ``services/live_activity``.
    ``topic`` is the device's bundle id (the suffix is added here). Priority
    5 is Apple's "when convenient" and is not counted against the hourly
    budget; 10 is delivered at once and is. Like every push here: a failure
    is reported, never sent twice."""
    cfg = config()
    base = topic if topic and valid_bundle_id(topic) else (cfg.topic if cfg else DEFAULT_TOPIC)
    if expires_at is None:
        expires_at = int(_now().timestamp()) + 60
    return await _send(token, payload, push_type=LIVE_PUSH_TYPE, priority=10 if int(priority) >= 10 else 5,
                       expires_at=int(expires_at), topic=live_topic(base), environment=environment)


# ------------------------------------------------ the silent widget push --

_widget: Dict[str, Any] = {"last_at": None, "last_fp": None, "sent": deque(maxlen=WIDGET_MAX_PER_DAY * 2)}
_tasks: set = set()


async def _native_devices() -> List[Dict[str, Any]]:
    """Every live native device, muted or not — a muted device does not
    ring, but its widget is still Edward's to redraw."""
    from sqlalchemy import select

    from services.database import PushSubscriptionModel, async_session

    async with async_session() as session:
        rows = (await session.execute(select(PushSubscriptionModel).where(
            PushSubscriptionModel.kind == KIND, PushSubscriptionModel.is_active.is_(True)))).scalars().all()
    return [{"id": r.id, "token": r.endpoint, "topic": r.apns_topic, "environment": r.apns_env} for r in rows]


async def _deactivate(row_id: str, reason: str) -> None:
    from services import push_service

    await push_service._deactivate_subscription(row_id, reason)


async def notify_widget_changed(fingerprint: Optional[str] = None, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Tell the native app its widget's content changed. Never raises (the
    surfaces pulse is what writes the widget, and nothing here may reach
    back into it); says what it did: ``{"sent": n}`` or ``{"sent": 0,
    "skipped": why}``. Not a notification, so not in ``push_log``. The
    limiter is in memory and resets when the backend restarts."""
    try:
        if not is_ready():
            return {"sent": 0, "skipped": "not configured"}
        if _dry_run():
            return {"sent": 0, "skipped": "dry run"}
        now = now or _now()
        if fingerprint and fingerprint == _widget["last_fp"]:
            return {"sent": 0, "skipped": "unchanged"}
        last: Optional[datetime] = _widget["last_at"]
        if last is not None and 0 <= (now - last).total_seconds() < WIDGET_MIN_INTERVAL_S:
            return {"sent": 0, "skipped": "too soon"}
        sent_log: Deque[datetime] = _widget["sent"]
        while sent_log and sent_log[0] <= now - timedelta(hours=24):
            sent_log.popleft()
        if len(sent_log) >= WIDGET_MAX_PER_DAY:
            return {"sent": 0, "skipped": "daily budget"}
        # The slot — the interval, the fingerprint, one of the day's 40 —
        # is taken HERE, before the first await. One pulse stores a picture
        # and then its sections: two tasks, and with the claim after the
        # device lookup both passed every check above and both sent. Nothing between the checks and this line yields.
        previous_at, previous_fp = _widget["last_at"], _widget["last_fp"]
        _widget.update(last_at=now, last_fp=fingerprint)
        sent_log.append(now)

        def hand_back() -> None:
            # Nobody to tell after all: the slot was never used.
            if _widget["last_at"] is now:
                _widget.update(last_at=previous_at, last_fp=previous_fp)
            try:
                sent_log.remove(now)
            except ValueError:
                pass

        try:
            devices = await _native_devices()
        except BaseException:
            hand_back()
            raise
        if not devices:
            hand_back()
            return {"sent": 0, "skipped": "no native device"}
        sent = failed = 0
        expires_at = int(_now().timestamp()) + WIDGET_EXPIRY_S
        for device in devices:
            outcome = await _send(device["token"], build_background_payload(), push_type="background", priority=5,
                                  expires_at=expires_at, topic=device.get("topic"),
                                  environment=device.get("environment"), collapse_id=WIDGET_COLLAPSE_ID)
            if outcome.ok:
                sent += 1
                continue
            failed += 1
            if outcome.deactivate:
                await _deactivate(device["id"], outcome.reason)
            print(f"[apns] widget refresh not delivered: {outcome.reason}")
        if not sent:
            # Nothing landed: the same content may be tried again later
            # (after the interval — the slot stays spent).
            _widget["last_fp"] = previous_fp
        else:
            print(f"[apns] widget refresh → {sent} device(s)")
        return {"sent": sent, "failed": failed}
    except Exception as exc:  # noqa: BLE001
        logger.warning("widget refresh push failed: %s: %s", type(exc).__name__, exc)
        return {"sent": 0, "error": f"{type(exc).__name__}"}


def widget_changed(fingerprint: Optional[str] = None) -> None:
    """The hook ``widget_service`` calls after it stores a new widget:
    fire-and-forget, costs nothing when APNs is not configured, and never
    raises — a failure here must not reach the pulse."""
    try:
        if not is_ready():
            return
        loop = asyncio.get_running_loop()
        task = loop.create_task(notify_widget_changed(fingerprint))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    except Exception:  # noqa: BLE001 — no running loop, or anything else
        return


def reset_for_tests() -> None:
    _key_cache.update(sig=None, pem=None)
    _forget_provider_token()
    _widget.update(last_at=None, last_fp=None)
    _widget["sent"].clear()
    _h2["present"] = None


# The key is a secret from the moment the process can read it, not from the
# first push: learn it at import when APNs is configured.
try:
    _cfg = config()
    if _cfg is not None and _key_readable(_cfg):
        _load_key(_cfg)
except Exception as _exc:  # noqa: BLE001
    logger.warning("could not read the APNs key at import: %s", type(_exc).__name__)
