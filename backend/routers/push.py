"""
Push notification API endpoints.

Web Push subscription management, the native app's APNs registration
(Edward for iPhone, 2026-11-09), the devices list with its per-device mute,
the push ledger's ack / snooze, a reply typed on a notification (``POST
/api/push/reply``, 2026-11-10), and the Live Activity tokens (the last
three routes).
"""

import re
from typing import Any, Optional
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from services import live_activity, pursuit_logic, question_service
from services.notes_service import thread_of
from services.push_service import (
    is_configured,
    get_vapid_public_key,
    save_subscription,
    remove_subscription,
    get_subscription_count,
    send_push_notification,
)

router = APIRouter()


class PushSubscription(BaseModel):
    """Push subscription data from the browser."""
    endpoint: str
    keys: dict  # Contains p256dh and auth
    device_id: Optional[str] = None
    device_name: Optional[str] = None
    kind: Optional[str] = None


class AckRequest(BaseModel):
    delivery_id: Optional[str] = None
    conversation_id: Optional[str] = None
    ledger_id: Optional[str] = None
    source: str = "click"


class SnoozeRequest(BaseModel):
    ledger_id: str
    delivery_id: Optional[str] = None
    minutes: int = 60


class UnsubscribeRequest(BaseModel):
    """Unsubscribe request."""
    endpoint: str


class ApnsRegisterRequest(BaseModel):
    """What Edward for iPhone sends once iOS has given it a device token."""
    device_token: str
    bundle_id: Optional[str] = None     # the APNs topic; default APNS_TOPIC
    environment: Optional[str] = None   # "production" | "sandbox" (a development build)
    device_id: Optional[str] = None     # identifierForVendor
    device_name: Optional[str] = None


class ApnsUnregisterRequest(BaseModel):
    device_token: Optional[str] = None
    device_id: Optional[str] = None


class DeviceMuteRequest(BaseModel):
    # Required, and null is an answer: true = never ring this device,
    # false = always ring it, null = let the rule decide.
    muted: Optional[bool]


class TestNotificationRequest(BaseModel):
    """Test notification request."""
    title: str = "Test Notification"
    body: str = "Hello from Edward!"
    url: Optional[str] = None


@router.get("/push/vapid-key")
async def get_vapid_key():
    """
    Get the VAPID public key for push subscription.

    The client needs this key to subscribe to push notifications.
    """
    if not is_configured():
        raise HTTPException(
            status_code=503,
            detail="Push notifications not configured. Set VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY."
        )

    return {"vapidPublicKey": get_vapid_public_key()}


@router.post("/push/subscribe")
async def subscribe(subscription: PushSubscription, request: Request):
    """
    Subscribe to push notifications.

    Saves the push subscription for later notification delivery.
    """
    print(f"[Push] Subscribe request received: endpoint={subscription.endpoint[:50]}...")

    if not is_configured():
        print("[Push] Error: Push notifications not configured")
        raise HTTPException(
            status_code=503,
            detail="Push notifications not configured"
        )

    # Extract keys from subscription
    keys = subscription.keys
    if "p256dh" not in keys or "auth" not in keys:
        print(f"[Push] Error: Missing keys. Got keys: {list(keys.keys())}")
        raise HTTPException(
            status_code=400,
            detail="Invalid subscription: missing p256dh or auth keys"
        )

    # Get user agent for debugging
    user_agent = request.headers.get("user-agent", "")
    print(f"[Push] Saving subscription with p256dh={keys['p256dh'][:20]}..., auth={keys['auth'][:10]}...")

    try:
        saved = await save_subscription(
            endpoint=subscription.endpoint,
            p256dh_key=keys["p256dh"],
            auth_key=keys["auth"],
            user_agent=user_agent,
            device_id=subscription.device_id,
            device_name=subscription.device_name,
            kind=subscription.kind,
        )
        print(f"[Push] Subscription saved successfully: id={saved.id}")
    except Exception as e:
        print(f"[Push] Error saving subscription: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to save subscription: {str(e)}"
        )

    return {
        "success": True,
        "subscriptionId": saved.id,
        "message": "Subscription saved successfully"
    }


@router.post("/push/unsubscribe")
async def unsubscribe(request: UnsubscribeRequest):
    """
    Unsubscribe from push notifications.

    Removes the push subscription from the database.
    """
    removed = await remove_subscription(request.endpoint)

    return {
        "success": removed,
        "message": "Subscription removed" if removed else "Subscription not found"
    }


@router.get("/push/status")
async def push_status():
    """
    Get push notification configuration status.

    Returns whether push is configured, active subscription count,
    and the number of dead (auto-deactivated) subscriptions so the
    UI can surface "N device(s) lost their push" when nonzero.
    """
    configured = is_configured()
    # Counts are independent of VAPID configuration — even an un-configured
    # service can have subscription rows lingering, and the user needs to
    # see them so they can clean up or re-enable.
    from services import push_apns
    from services.push_service import get_dead_subscription_count, transport_counts
    count = await get_subscription_count()
    dead = await get_dead_subscription_count()
    counts = await transport_counts()

    # Both transports, truthfully (2026-11-09). The top-level fields stay
    # Web Push's — the PWA's panel reads them — and ``apns`` says whether
    # the native app can be rung at all and why not. This route is public:
    # numbers and reasons only, never a token, a device or a path.
    apns = push_apns.status()
    apns["deviceCount"] = counts["native_active"]
    apns["dead_count"] = counts["native_dead"]
    return {
        "configured": configured,
        "subscriptionCount": count,
        "dead_count": dead,
        "vapidPublicKey": get_vapid_public_key() if configured else None,
        "apns": apns,
        # Web Push rows on the phone standing by for the native app, and
        # rows the owner muted (GET /api/push/devices has the list).
        "standby": counts["standby"],
        "muted": counts["muted"],
    }


@router.post("/push/apns/register")
async def apns_register(req: ApnsRegisterRequest, request: Request):
    """Edward for iPhone hands over its APNs device token.

    An upsert by device (``push_service.save_native_device``): the app calls
    this on every launch, and iOS changes the token after a restore, so the
    same phone must stay one row — two rows are two rings. The row is
    ``kind="ios-native"`` with the token in ``endpoint``.

    It is accepted before the APNs key exists on this Mac: the token is
    kept so pushes start the moment the key lands, and ``deliverable`` /
    ``reason`` say plainly that nothing can ring yet.
    """
    from services import push_apns
    from services.push_service import save_native_device

    token = push_apns.normalize_device_token(req.device_token)
    if token is None:
        raise HTTPException(status_code=400, detail="device_token is not an APNs device token")
    environment = (req.environment or "").strip().lower() or None
    if environment is not None and environment not in push_apns.HOSTS:
        raise HTTPException(status_code=400, detail="environment must be production or sandbox")
    bundle_id = (req.bundle_id or "").strip() or None
    if bundle_id is not None and not push_apns.valid_bundle_id(bundle_id):
        raise HTTPException(status_code=400, detail="bundle_id is not a bundle identifier")

    saved = await save_native_device(
        token, bundle_id=bundle_id, environment=environment,
        device_id=(req.device_id or "").strip()[:120] or None,
        device_name=(req.device_name or "").strip()[:120] or None,
        user_agent=request.headers.get("user-agent", "")[:300] or None,
    )
    state = push_apns.status()
    print(f"[Push] APNs device registered: id={saved.id} device={saved.device_id} env={saved.apns_env}")
    return {
        "success": True,
        "subscriptionId": saved.id,
        "deviceId": saved.device_id,
        "muted": saved.muted,
        "deliverable": bool(state["ready"]),
        "reason": state["reason"],
    }


@router.post("/push/apns/unregister")
async def apns_unregister(req: ApnsUnregisterRequest):
    """The native app signing out (or the owner turning its notifications off):
    its row goes, by device id or by token. Never a Web Push row."""
    from services import push_apns
    from services.push_service import remove_native_device

    device_id = (req.device_id or "").strip() or None
    token = push_apns.normalize_device_token(req.device_token) if req.device_token else None
    if not device_id and not token:
        raise HTTPException(status_code=400, detail="device_id or device_token required")
    removed = await remove_native_device(device_id=device_id, token=token)
    return {"success": removed > 0, "removed": removed}


@router.get("/push/devices")
async def push_devices():
    """Every place a push can land, and whether it would ring right now.

    **How the owner never gets a push twice while the PWA is still installed**
    (``push_targeting.plan_delivery``): their phone holds two ways in — the
    PWA's Web Push subscription (``iphone-pwa``) and the native app's token
    (``ios-native``). While a native device that was seen in the last three
    days can ring, the phone's PWA *stands by* (``standby: true``): it is
    not asked — unless no native device takes the push, when it is asked
    after all. A push that cannot wait (a late dose, travel closing soon)
    never stands anything by: it rings both, because Apple's 200 is not a
    notification on a screen. That is the default, with no toggle to find.
    ``PATCH /api/push/devices/{id}`` is the owner's say over one row: ``muted:
    true`` never rings it, ``false`` keeps it ringing alongside the app,
    ``null`` hands it back to the rule.

    Why this and not deleting the web subscription or flipping
    ``is_active``: the PWA re-subscribes whenever it opens (which would
    undo either), ``is_active=false`` is what the panel reports as a lost
    device, and a deleted row cannot be the fallback. Why by kind rather
    than "the same device": nothing ties the PWA's random device id to the
    app's vendor id, and the owner has one iPhone; a Mac browser is another
    device and is never stood by. ``why`` is a sentence for each row; an
    endpoint (a token, a capability URL) is never returned.
    """
    from services import push_apns
    from services.push_service import list_devices

    return {"devices": await list_devices(), "apns": push_apns.status(), "web": {"configured": is_configured()}}


@router.patch("/push/devices/{subscription_id}")
async def mute_device(subscription_id: str, req: DeviceMuteRequest):
    """Quiet one device, keep one ringing, or hand it back to the rule
    (see ``GET /api/push/devices``). Survives the PWA re-subscribing and
    the app re-registering."""
    from services.push_service import set_device_muted

    device = await set_device_muted(subscription_id, req.muted)
    if device is None:
        raise HTTPException(status_code=404, detail="no such device")
    return device


@router.post("/push/test")
async def test_notification(request: Optional[TestNotificationRequest] = None):
    """
    Send a test push notification.

    Useful for verifying push is working correctly.
    """
    from services import push_apns

    if not is_configured() and not push_apns.is_ready():   # Web Push or APNs
        raise HTTPException(
            status_code=503,
            detail="Push notifications not configured"
        )

    request = request or TestNotificationRequest()
    result = await send_push_notification(
        title=request.title,
        body=request.body,
        url=request.url,
        tag="test",
    )

    return result


@router.post("/push/ack")
async def ack_delivery(req: AckRequest):
    """The user saw it: a notification click, or opening the landing
    conversation. Stamps the push ledger (``opened``). The interrupt ladder
    this also stopped is gone (2026-10-11); ``acked`` says the same as
    ``opened`` for old clients."""
    from services import push_ledger

    if req.delivery_id:
        rows = await push_ledger.mark_opened_ids(source=req.source, delivery_id=req.delivery_id)
    elif req.ledger_id:
        rows = await push_ledger.mark_opened_ids(source=req.source, ledger_id=req.ledger_id)
    elif req.conversation_id:
        rows = await push_ledger.mark_opened_ids(source=req.source, conversation_id=req.conversation_id)
    else:
        raise HTTPException(status_code=400, detail="delivery_id or conversation_id required")
    # The same question on the lock screen comes down — for every row this
    # opened (a tap names a delivery, an opened thread a conversation), and
    # for the row named outright even when it was already open.
    _questions_down([*rows, req.ledger_id], "done")
    # Booleans, as this route has always answered: the service worker and the
    # apps read `opened` as a yes or no, not a count.
    opened = bool(rows)
    return {"acked": opened, "opened": opened}


def _questions_down(ledger_ids, how: str) -> None:
    """Tell ``live_activity`` these pushes were answered. Never raises: a
    lock-screen card must not be able to fail Done or Snooze."""
    for ledger_id in {i for i in ledger_ids if i}:
        try:
            live_activity.push_answered(ledger_id, how)
        except Exception as exc:  # noqa: BLE001
            print(f"[Push] live activity hook failed: {type(exc).__name__}")


@router.post("/push/snooze")
async def snooze_push(req: SnoozeRequest):
    """"Snooze 1h" on the notification: bring the push back later."""
    from services import push_ledger

    ok = await push_ledger.snooze(req.ledger_id, minutes=max(1, min(req.minutes, 24 * 60)))
    _questions_down([req.ledger_id], "snooze")
    return {"snoozed": ok, "minutes": req.minutes}


# ---- Answering from the lock screen (2026-11-10; docs/architecture/push-and-notes.md) ----

REPLY_MAX_CHARS = 4000
QUOTE_MAX_CHARS = 300
_CONVERSATION_RE = re.compile(r"[A-Za-z0-9:_.\-]{1,120}")


class ReplyRequest(BaseModel):
    """What the notification's Reply (or one of Edward's suggested answers)
    sends. ``client_id`` is the phone's id for this one answer: a retried
    background request with the same id starts nothing. ``ledger_id`` /
    ``delivery_id`` name the push; ``conversation_id``, ``kind`` and ``url``
    are what the payload said, used only when the ledger has no row."""
    text: str
    client_id: str
    ledger_id: Optional[str] = None
    delivery_id: Optional[str] = None
    conversation_id: Optional[str] = None
    kind: Optional[str] = None
    url: Optional[str] = None
    suggestion: bool = False


def quoted_reply(text: str, title: Optional[str], body: Optional[str]) -> str:
    """The owner's words for a new thread, followed by what they are answering, so
    Edward knows (the lock screen's own words — already scanned, gated and,
    when sensitive, replaced). Pure."""
    head = " ".join(str(title or "").split())
    main = " ".join(str(body or "").split())
    said = main if not head or head in ("Edward", "Edward — done") or head.lower() in main.lower() \
        else (f"{head} — {main}" if main else head)
    if len(said) > QUOTE_MAX_CHARS:
        said = said[: QUOTE_MAX_CHARS - 1].rstrip() + "…"
    return f"{text}\n\n(Answering your notification: “{said}”)" if said else text


def _conversation(raw: Optional[str]) -> Optional[str]:
    value = (raw or "").strip()
    return value if _CONVERSATION_RE.fullmatch(value) else None


async def _push_row(ledger_id: Optional[str], delivery_id: Optional[str]):
    """The ledger row the reply answers, or ``None``."""
    from sqlalchemy import select

    from services.database import PushLogModel, async_session

    if not ledger_id and not delivery_id:
        return None
    try:
        async with async_session() as session:
            stmt = select(PushLogModel)
            stmt = (stmt.where(PushLogModel.id == ledger_id) if ledger_id
                    else stmt.where(PushLogModel.delivery_id == delivery_id).order_by(PushLogModel.sent_at.desc()))
            return (await session.execute(stmt.limit(1))).scalars().first()
    except Exception as exc:  # noqa: BLE001
        print(f"[Push] reply: ledger lookup failed: {type(exc).__name__}")
        return None


async def _pursuit_of(row: Any) -> Any:
    """The pursuit a push's update was about, with where the owner asked;
    None when it names none or it is gone."""
    pursuit_id = getattr(row, "pursuit_id", None) if row is not None else None
    if not pursuit_id:
        return None
    try:
        from services import pursuit_service

        p = await pursuit_service.get(pursuit_id)
        return (await pursuit_service.with_origins([p]))[0] if p is not None else None
    except Exception as exc:  # noqa: BLE001 — the reply still goes to a thread
        print(f"[Push] reply: pursuit lookup failed: {type(exc).__name__}")
        return None


@router.post("/push/reply", status_code=202)
async def push_reply(req: ReplyRequest):
    """The owner answered a notification from the lock screen: their words become
    **their own chat turn** (``question_service.owners_turn``) in the thread the
    push opens — the journal entry a wake's push points at, the chat a
    "done" push names — or, for a note with no thread (or an entry still
    being written), a new one whose message quotes what he is answering. A
    push that asked something (``push_log.note_id``, or the task's open
    question said again) is answered as its card is:
    ``question_service.answer``, where "2" is his second choice
    (2026-12-21). Any other push answers no question that waits, and is
    quoted in a chat that has not seen it. Answers 202 at once: iOS gives a
    background action ~30 s and the tunnel cuts at 100 s, so nothing here
    waits for the turn; the answer arrives as the ordinary detached
    "Edward — done" push.

    **A reply only talks to Edward**: a push that never had a Reply — a held
    send, anything outside
    ``push_apns.may_reply`` — is refused (403) before a turn could start,
    whatever the phone sends. Idempotent on ``client_id`` (a retry answers
    ``already_running`` and records nothing again). A new reply stamps the
    push opened (as ``/ack`` does, ``open_source="reply"``), takes the same
    question off the lock screen, and records a ``push_reply`` signal so
    Edward learns the owner answered — never their words."""
    from services import chat_detached, push_apns, push_ledger

    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="text required")
    text = text[:REPLY_MAX_CHARS]
    client_id = chat_detached.clean_client_id(req.client_id)
    if client_id is None:
        raise HTTPException(status_code=400, detail="client_id required (letters, digits, : _ . -)")

    ledger_id = (req.ledger_id or "").strip()[:64] or None
    delivery_id = (req.delivery_id or "").strip()[:120] or None
    row = await _push_row(ledger_id, delivery_id)
    if row is None and (ledger_id or delivery_id):
        # It names a push the ledger does not have: never answer it on the
        # phone's own word for its kind, link and thread.
        raise HTTPException(status_code=404, detail="I can't find that notification.")
    source = row.source if row is not None else (req.kind or "")
    url = row.url if row is not None else req.url
    if not push_apns.may_reply(source, url):
        raise HTTPException(status_code=403, detail="That one is answered in the app.")

    question = await question_service.of_push(row)
    if question is not None:
        thread = None
        answer = await question_service.answer(question.id, client_id=client_id, text=text, via="reply")
    else:
        named, link = (row.conversation_id, row.url) if row is not None else (req.conversation_id, req.url)
        thread = _conversation(named) or _conversation(thread_of(link))
        # an update about a task is answered on that task — in the chat
        # The owner asked in when it is theirs, else in a new thread whose quote names it.
        task = await _pursuit_of(row)
        if task is not None:
            origin = task.origin or {}
            thread = thread_of(origin.get("link")) if origin.get("owners_chat") else None

        def words(new_thread: bool) -> str:
            # The chat a push opens shows what he answers; anywhere else his words have to say it.
            if row is None or (not new_thread and thread in (_conversation(row.conversation_id), thread_of(row.url))):
                return text
            return quoted_reply(text, pursuit_logic.reply_head(task) if task is not None else row.title, row.body)

        run, status, new_thread = await question_service.owners_turn(
            words, thread, client_id, typed_there=source == chat_detached.PUSH_SOURCE)
        answer = {"status": status, "conversation_id": run.conversation_id, "turn_id": run.id,
                  "client_message_id": client_id, "new_thread": new_thread}
    if answer["status"] != "running":
        return answer   # a retry: the first request already acked and recorded it

    if row is not None:
        opened = await push_ledger.mark_opened_ids(source="reply", ledger_id=row.id)
        _questions_down([*opened, row.id], "done")
    elif thread:
        opened = await push_ledger.mark_opened_ids(source="reply", conversation_id=thread)
        _questions_down(opened, "done")
    try:
        from services import user_signals_service as signals

        kind, detail = signals.normalize_signal("push_reply", {
            "push_source": source or None, "suggestion": bool(req.suggestion), "new_thread": answer["new_thread"]})
        await signals.record_signal(kind, detail, conversation_id=answer["conversation_id"],
                                    ref_id=(row.id if row is not None else None))
    except Exception as exc:  # noqa: BLE001 — the turn is running; a lost signal must not fail it
        print(f"[Push] reply signal failed: {type(exc).__name__}")
    print(f"[Push] reply → {'new thread' if answer['new_thread'] else 'thread'} {answer['conversation_id']} "
          f"({source or 'no row'})")
    return answer


@router.get("/push/log")
async def push_log(hours: float = 24, limit: int = 50):
    """The push ledger: what reached the owner's phone, from whom, and whether they opened it."""
    from services import push_ledger

    # Everything that went to the phone, Live Activity pushes included — the
    # mind's own "what I pushed" leaves those out (push_ledger.recent).
    rows = await push_ledger.recent(hours=hours, limit=min(max(limit, 1), 200), include_live=True)
    return {"hours": hours, "pushes": [push_ledger.serialize(r) for r in rows]}


# ---- Live Activities (2026-11-09; services/live_activity.py) ----

class LiveStartTokenRequest(BaseModel):
    """The phone's ActivityKit push-to-start token. ``token: null`` takes it
    away (Live Activities were switched off for the app)."""
    device_id: str
    token: Optional[str] = None


class LiveActivityTokenRequest(BaseModel):
    """One running activity's update token. ``token: null`` says the
    activity is gone from that phone (ended, or swiped away)."""
    device_id: str
    activity_id: str
    token: Optional[str] = None


def _live_token(raw: Optional[str]) -> Optional[str]:
    """A token as the service stores it, ``None`` for null, or a 400."""
    if raw is None:
        return None
    token = live_activity.normalize_token(raw)
    if token is None:
        raise HTTPException(status_code=400, detail="token is not an ActivityKit push token")
    return token


@router.post("/push/live/start-token")
async def live_start_token(req: LiveStartTokenRequest):
    """Edward for iPhone hands over its push-to-start token — what lets
    Edward start a Live Activity while the app is closed. Kept on the
    phone's own device row, so it needs that row first
    (``POST /api/push/apns/register``): ``saved: false`` means Edward does
    not know this phone yet and the app should try again after registering.

    Accepted whatever ``EDWARD_LIVE_ACTIVITIES`` says, so the token is there
    the day the flag is turned on; ``mode`` (``off`` | ``working`` | ``on``)
    tells the app whether Edward will keep an activity true — with ``off``
    the app does not start one of its own either."""
    token = _live_token(req.token)
    saved = await live_activity.save_start_token(req.device_id.strip()[:120], token)
    return {"saved": saved, "mode": live_activity.mode()}


@router.post("/push/live/activity-token")
async def live_activity_token(req: LiveActivityTokenRequest):
    """One activity's update token, each time ActivityKit mints or changes
    it: an upsert per (phone, activity), and whatever was waiting for the
    token — the latest line, or the end — is sent at once."""
    token = _live_token(req.token)
    activity_id = req.activity_id.strip()
    if not live_activity.valid_activity_id(activity_id):
        raise HTTPException(status_code=400, detail="activity_id is not an activity id")
    saved = await live_activity.save_activity_token(req.device_id.strip()[:120], activity_id, token)
    if saved and token is not None:
        await live_activity.token_registered(activity_id)
    return {"saved": saved}


@router.get("/push/live")
async def live_activities():
    """What Edward considers live right now. The app asks whenever it runs
    and ends any activity on the phone that is not listed — he ended it and
    the push was lost, or he restarted and no longer knows it. A chat turn
    he is following but has not shown yet is listed ``pending`` so the app
    keeps the activity it started for that turn itself."""
    return {"mode": live_activity.mode(), "activities": live_activity.live_now()}
