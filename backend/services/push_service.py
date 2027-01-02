"""
Push notification service for Edward.

Manages where a push can land and sends it: Web Push subscriptions through
VAPID (self-hosted; no Firebase), and — Edward for
iPhone's device tokens through APNs (``services/push_apns.py``).
``send_push_notification`` is the one place that picks the wire, by the
row's ``kind``; every sender calls it and nothing calls a transport
directly. With ``APNS_*`` unset there is only Web Push, exactly as before.
"""

import json
import os
from typing import Any, Dict, Optional, List
from datetime import datetime

from pywebpush import webpush, WebPushException
from sqlalchemy import or_, select, update, delete

from services import push_apns
from services.database import async_session, PushSubscriptionModel
from services.push_targeting import NATIVE_KIND, plan_delivery, ring_state


# VAPID keys from environment
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY")

DEFAULT_VAPID_CONTACT = "mailto:admin@localhost"


def vapid_contact(raw: Optional[str] = None) -> str:
    """The VAPID ``sub`` claim: who a push service may contact about this
    sender. ``VAPID_CONTACT_EMAIL`` (an address or a ``mailto:``/``https:``
    URL); unset, ``mailto:admin@localhost``."""
    value = (os.getenv("VAPID_CONTACT_EMAIL") if raw is None else raw) or ""
    value = value.strip()
    if not value:
        return DEFAULT_VAPID_CONTACT
    if value.startswith(("mailto:", "https:")):
        return value
    return f"mailto:{value}"


VAPID_CLAIMS = {"sub": vapid_contact()}

# Max failures before deactivating a subscription
MAX_FAILED_COUNT = 3


def is_configured() -> bool:
    """Check if Web Push is configured (VAPID keys present)."""
    return bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY)


def can_deliver() -> bool:
    """Is there any wire a push can leave by — Web Push or APNs? What a
    caller asks before it tries to ring the owner (``is_configured`` is Web Push
    alone, and the PWA's routes still mean exactly that)."""
    return is_configured() or push_apns.is_ready()


def get_vapid_public_key() -> Optional[str]:
    """Get the VAPID public key for client subscription."""
    return VAPID_PUBLIC_KEY


def get_status() -> dict:
    """
    Get push notification service status for skills integration.

    Returns:
        Dict with status, status_message, and metadata
    """
    if not is_configured():
        return {
            "status": "error",
            "status_message": "VAPID keys not configured",
            "metadata": None,
        }

    # Note: We can't easily get subscription count synchronously here
    # since it requires async DB access. The status_message will show
    # that it's ready, and the actual count is available via /api/push/status
    return {
        "status": "connected",
        "status_message": "Ready to send notifications",
        "metadata": {
            "vapid_configured": True,
        },
    }


def infer_kind(user_agent: Optional[str]) -> Optional[str]:
    """Device kind from the user agent when the client did not send one."""
    ua = user_agent or ""
    if not ua:
        return None
    if "iPhone" in ua or "iPad" in ua or "iPod" in ua:
        return "iphone-pwa"
    if "Macintosh" in ua:
        return "mac-web"
    return "mac-web"


async def backfill_device_kinds() -> int:
    """Fill kind/device_id on subscriptions saved before device identity existed."""
    fixed = 0
    async with async_session() as session:
        rows = (await session.execute(select(PushSubscriptionModel).where(PushSubscriptionModel.kind.is_(None)))).scalars().all()
        for row in rows:
            kind = infer_kind(row.user_agent)
            if not kind:
                continue
            row.kind = kind
            row.device_id = row.device_id or f"{kind}-{row.id[:6]}"
            row.device_name = row.device_name or ("iPhone" if kind == "iphone-pwa" else "Mac browser")
            row.last_seen_at = row.last_seen_at or row.last_used_at
            fixed += 1
        if fixed:
            await session.commit()
    if fixed:
        print(f"[push] backfilled device kind on {fixed} subscription(s)")
    return fixed


async def save_subscription(
    endpoint: str,
    p256dh_key: str,
    auth_key: str,
    user_agent: Optional[str] = None,
    device_id: Optional[str] = None,
    device_name: Optional[str] = None,
    kind: Optional[str] = None,
) -> PushSubscriptionModel:
    """
    Save or update a push subscription.

    If the endpoint already exists, update the keys and reactivate.
    """
    import uuid

    kind = kind or infer_kind(user_agent)
    if kind and not device_id:
        device_id = f"{kind}-{uuid.uuid5(uuid.NAMESPACE_URL, endpoint).hex[:6]}"
        device_name = device_name or ("iPhone" if kind == "iphone-pwa" else "Mac browser")

    async with async_session() as session:
        # Check for existing subscription by endpoint
        result = await session.execute(
            select(PushSubscriptionModel).where(
                PushSubscriptionModel.endpoint == endpoint
            )
        )
        existing = result.scalar_one_or_none()

        if existing:
            # Update existing subscription
            existing.p256dh_key = p256dh_key
            existing.auth_key = auth_key
            existing.user_agent = user_agent
            existing.is_active = True
            existing.failed_count = 0
            existing.last_used_at = datetime.utcnow()
            if device_id:
                existing.device_id = device_id
                existing.device_name = device_name or existing.device_name
                existing.kind = kind or existing.kind
            existing.last_seen_at = datetime.utcnow()
            await session.commit()
            await session.refresh(existing)
            return existing

        # Create new subscription
        subscription = PushSubscriptionModel(
            id=str(uuid.uuid4()),
            endpoint=endpoint,
            p256dh_key=p256dh_key,
            auth_key=auth_key,
            user_agent=user_agent,
            device_id=device_id,
            device_name=device_name,
            kind=kind,
            last_seen_at=datetime.utcnow(),
        )
        session.add(subscription)
        await session.commit()
        await session.refresh(subscription)
        return subscription


async def remove_subscription(endpoint: str) -> bool:
    """Remove a push subscription by endpoint."""
    async with async_session() as session:
        result = await session.execute(
            delete(PushSubscriptionModel).where(
                PushSubscriptionModel.endpoint == endpoint
            )
        )
        await session.commit()
        return result.rowcount > 0


async def get_active_subscriptions() -> List[PushSubscriptionModel]:
    """Get all active push subscriptions."""
    async with async_session() as session:
        result = await session.execute(
            select(PushSubscriptionModel).where(
                PushSubscriptionModel.is_active == True
            )
        )
        return list(result.scalars().all())


def _is_web():
    """Web Push rows: every kind but the native app's (old rows have none)."""
    return or_(PushSubscriptionModel.kind.is_(None), PushSubscriptionModel.kind != NATIVE_KIND)


async def get_subscription_count() -> int:
    """Count of active Web Push subscriptions (the PWA's panel reads it)."""
    async with async_session() as session:
        result = await session.execute(
            select(PushSubscriptionModel).where(
                PushSubscriptionModel.is_active == True, _is_web()
            )
        )
        return len(list(result.scalars().all()))


async def get_dead_subscription_count() -> int:
    """Count of subscriptions auto-deactivated after repeated failures.

    Surfaced to the frontend so the user can notice when devices have
    silently fallen off (otherwise the only signal is pushes stop
    arriving — too easy to miss).
    """
    async with async_session() as session:
        result = await session.execute(
            select(PushSubscriptionModel).where(
                PushSubscriptionModel.is_active == False, _is_web()
            )
        )
        return len(list(result.scalars().all()))


# ---- Edward for iPhone: APNs devices beside the Web Push rows ----

async def save_native_device(
    token: str,
    *,
    bundle_id: Optional[str] = None,
    environment: Optional[str] = None,
    device_id: Optional[str] = None,
    device_name: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> PushSubscriptionModel:
    """Upsert the native app's device: one row per phone, found by its
    device id (``identifierForVendor``) and else by the token. iOS hands out
    a new token after a restore and a new vendor id after a reinstall, and
    two rows for one phone would be two rings — so a token that now belongs
    to this device's row replaces whichever older row held it. The app
    registers on every launch: that revives a row Apple had declared dead
    and never touches ``muted`` (the owner's choice). ``token`` is already
    normalised (``push_apns.normalize_device_token``)."""
    import uuid

    now = datetime.utcnow()
    async with async_session() as session:
        native = PushSubscriptionModel.kind == NATIVE_KIND
        by_token = (await session.execute(
            select(PushSubscriptionModel).where(native, PushSubscriptionModel.endpoint == token)
        )).scalar_one_or_none()
        by_device = None
        if device_id:
            by_device = (await session.execute(
                select(PushSubscriptionModel).where(native, PushSubscriptionModel.device_id == device_id)
                .order_by(PushSubscriptionModel.created_at.desc())
            )).scalars().first()
        row = by_device or by_token
        if by_device is not None and by_token is not None and by_device.id != by_token.id:
            await session.delete(by_token)
            await session.flush()
        if row is None:
            row = PushSubscriptionModel(id=str(uuid.uuid4()), endpoint=token, p256dh_key="", auth_key="",
                                        kind=NATIVE_KIND)
            session.add(row)
        row.endpoint = token
        row.device_id = device_id or row.device_id or f"{NATIVE_KIND}-{token[:6]}"
        row.device_name = device_name or row.device_name or "iPhone"
        row.apns_topic = bundle_id or row.apns_topic
        row.apns_env = environment or row.apns_env
        row.user_agent = user_agent or row.user_agent
        row.is_active = True
        row.failed_count = 0
        row.last_seen_at = now
        row.last_used_at = now
        await session.commit()
        await session.refresh(row)
        return row


async def remove_native_device(*, device_id: Optional[str] = None, token: Optional[str] = None) -> int:
    """Sign-out, or the app turning notifications off: its row goes. Only
    ever a native row — a PWA subscription that happens to share a device
    id is not this route's to delete."""
    if not device_id and not token:
        return 0
    which = []
    if device_id:
        which.append(PushSubscriptionModel.device_id == device_id)
    if token:
        which.append(PushSubscriptionModel.endpoint == token)
    async with async_session() as session:
        result = await session.execute(
            delete(PushSubscriptionModel).where(PushSubscriptionModel.kind == NATIVE_KIND, or_(*which)))
        await session.commit()
        return int(result.rowcount or 0)


async def _deactivate_subscription(subscription_id: str, reason: str = "") -> None:
    """Apple said the token is dead (410, ``Unregistered``,
    ``BadDeviceToken``): the row is turned off at once, not after three
    strikes. The app's next launch registers again and revives it."""
    async with async_session() as session:
        await session.execute(
            update(PushSubscriptionModel).where(PushSubscriptionModel.id == subscription_id)
            .values(is_active=False))
        await session.commit()
    print(f"[push] device {subscription_id} turned off: {reason or 'dead token'}")


def _stamp(dt: Optional[datetime]) -> Optional[str]:
    return (dt.isoformat() + "Z") if dt else None


def _device_view(row: PushSubscriptionModel, plan: Any) -> Dict[str, Any]:
    """One device as the devices list shows it — never its endpoint (a
    device token, or a push-service URL that is a capability)."""
    native = row.kind == NATIVE_KIND
    rings, standby, why = ring_state(row, plan)
    return {
        "id": row.id, "kind": row.kind, "device_id": row.device_id, "device_name": row.device_name,
        "transport": "apns" if native else "web", "is_active": bool(row.is_active),
        "muted": row.muted, "rings": rings, "standby": standby, "why": why,
        "environment": row.apns_env if native else None,
        "last_seen_at": _stamp(row.last_seen_at), "last_used_at": _stamp(row.last_used_at),
    }


async def _all_rows() -> List[PushSubscriptionModel]:
    async with async_session() as session:
        return list((await session.execute(
            select(PushSubscriptionModel).order_by(PushSubscriptionModel.created_at))).scalars().all())


def _plan_for(rows: List[PushSubscriptionModel]) -> Any:
    return plan_delivery([r for r in rows if r.is_active], native_ready=push_apns.is_ready(),
                         web_ready=is_configured())


async def list_devices() -> List[Dict[str, Any]]:
    """Every row and whether a broadcast push would ring it right now, by
    the same plan ``send_push_notification`` uses."""
    rows = await _all_rows()
    plan = _plan_for(rows)
    return [_device_view(r, plan) for r in rows]


async def set_device_muted(subscription_id: str, muted: Optional[bool]) -> Optional[Dict[str, Any]]:
    """The owner's say over one device: ``True`` never ring it, ``False`` always
    ring it (the phone's PWA alongside the native app), ``None`` back to
    the rule. ``None`` when there is no such row."""
    async with async_session() as session:
        row = (await session.execute(
            select(PushSubscriptionModel).where(PushSubscriptionModel.id == subscription_id))).scalar_one_or_none()
        if row is None:
            return None
        row.muted = muted
        await session.commit()
    rows = await _all_rows()
    plan = _plan_for(rows)
    return next((_device_view(r, plan) for r in rows if r.id == subscription_id), None)


async def transport_counts() -> Dict[str, int]:
    """Counts for ``GET /api/push/status`` (public: numbers only)."""
    rows = await _all_rows()
    plan = _plan_for(rows)
    native = [r for r in rows if r.kind == NATIVE_KIND]
    return {
        "native_active": sum(1 for r in native if r.is_active),
        "native_dead": sum(1 for r in native if not r.is_active),
        "standby": len(plan.standby),
        "muted": len(plan.quiet),
    }


async def _mark_subscription_failed(subscription_id: str) -> None:
    """Increment failed count and deactivate if threshold reached."""
    async with async_session() as session:
        result = await session.execute(
            select(PushSubscriptionModel).where(
                PushSubscriptionModel.id == subscription_id
            )
        )
        sub = result.scalar_one_or_none()
        if sub:
            sub.failed_count += 1
            if sub.failed_count >= MAX_FAILED_COUNT:
                sub.is_active = False
            await session.commit()


async def _mark_subscription_used(subscription_id: str) -> None:
    """Update last_used_at timestamp on successful delivery."""
    async with async_session() as session:
        await session.execute(
            update(PushSubscriptionModel)
            .where(PushSubscriptionModel.id == subscription_id)
            .values(last_used_at=datetime.utcnow(), failed_count=0)
        )
        await session.commit()


def _send_to_subscription(
    subscription: PushSubscriptionModel,
    payload: dict,
) -> bool:
    """
    Send a push notification to a single subscription.

    Returns True if successful, False if failed.
    """
    if not is_configured():
        return False

    subscription_info = {
        "endpoint": subscription.endpoint,
        "keys": {
            "p256dh": subscription.p256dh_key,
            "auth": subscription.auth_key,
        }
    }

    try:
        webpush(
            subscription_info=subscription_info,
            data=json.dumps(payload),
            vapid_private_key=VAPID_PRIVATE_KEY,
            vapid_claims=VAPID_CLAIMS,
        )
        return True
    except WebPushException as e:
        # 404 or 410 means subscription is invalid (user unsubscribed)
        if e.response and e.response.status_code in (404, 410):
            print(f"Push subscription expired/invalid: {subscription.id}")
        else:
            print(f"Push failed for {subscription.id}: {e}")
        return False
    except Exception as e:
        print(f"Push error for {subscription.id}: {e}")
        return False


async def send_push_notification(
    title: str,
    body: str,
    url: Optional[str] = None,
    tag: Optional[str] = None,
    icon: Optional[str] = None,
    target: Optional[str] = None,
    delivery_id: Optional[str] = None,
    source: str = "unknown",
    conversation_id: Optional[str] = None,
    respect_quiet_hours: bool = False,
    approval_id: Optional[int] = None,
) -> dict:
    """
    Send a push notification to all active subscriptions — or, with
    ``target`` (a device_id or ``kind:<kind>``), only the matching ones.
    A target that matches nothing falls back to broadcast rather than
    silently dropping the notification. ``delivery_id`` rides in the
    payload so the service worker can acknowledge the click.

    Every call is written to the push ledger (``services.push_ledger``)
    under ``source`` so the judgment paths can see what the whole system
    has already told the owner. ``respect_quiet_hours`` is for the templated
    senders (briefings, reminders, system alerts): inside quiet hours
    (``EDWARD_QUIET_HOURS``, else 22:00-07:00) local the push is held — recorded, not sent — because everything
    they say is on the Today feed anyway. The paths that think
    (dispatcher, interrupt ladder, tool, wake-up ticks) leave it False.

    Two wires: a Web Push row goes out through VAPID and
    an ``ios-native`` row through APNs (``_deliver`` is the one place that
    picks). ``plan_delivery`` keeps it to one ring per phone, and the
    ledger row is the same row with ``transport`` noted. The result adds
    ``apns: {sent, failed}`` when a native device was asked and
    ``yielded`` when the phone's PWA stood by; with ``APNS_*`` unset
    neither appears and nothing else changes.

    Args:
        title: Notification title
        body: Notification body text
        url: Optional URL to open on click — every push should have one
        tag: Optional tag to replace existing notification with same tag
        icon: Optional icon URL (defaults to app icon)
        source: which code path is speaking (ledger column)
        conversation_id: the thread the push points at, when there is one
        approval_id: a held send the owner is asked about (``source="approval"``,
            ``approvals_service``); the payload then carries Approve / Deny

    Returns:
        Dict with sent count, failed count, and total
    """
    from services import push_ledger

    web_ready = is_configured()
    native_ready = push_apns.is_ready()
    if not web_ready and not native_ready:
        return {"error": "Push notifications not configured", "sent": 0, "failed": 0, "total": 0}

    if conversation_id is None and url:
        conversation_id = _conversation_from_url(url)

    held = push_ledger.hold_reason(
        local_hour=_local_hour(), respect_quiet_hours=respect_quiet_hours
    )
    if held:
        print(f"[push] held ({held}): {source} · {title!r}")
        await push_ledger.record(
            source=source, title=title, body=body, url=url, tag=tag,
            conversation_id=conversation_id, delivery_id=delivery_id,
            sent=0, failed=0, held_reason=held,
        )
        return {"sent": 0, "failed": 0, "total": 0, "held": held}

    # Every Mac running Edward for Mac hears it too (a bubble beside him, or a
    # native notification); best effort, never in the way of the push.
    try:
        from services import desktop_link

        desktop = desktop_link.announce(title, body, url, source=source)
    except Exception:  # noqa: BLE001
        desktop = 0

    subscriptions = await get_active_subscriptions()
    if not subscriptions:
        return {"sent": 0, "failed": 0, "total": 0, "desktop": desktop, "message": "No active subscriptions"}

    target_fallback = False
    if target:
        from services.push_targeting import SubscriptionInfo, push_target_matches
        matched = [
            sub for sub in subscriptions
            if push_target_matches(SubscriptionInfo(id=sub.id, device_id=getattr(sub, "device_id", None),
                                                    kind=getattr(sub, "kind", None)), target)
        ]
        if matched:
            subscriptions = matched
        else:
            target_fallback = True

    import uuid as _uuid

    # One ring per phone (push_targeting.plan_delivery): a muted row is
    # never asked, a row whose transport is not configured is left out, and
    # the phone's PWA stands by while a native app seen lately can take the
    # push — except for a push that cannot wait (the late-dose alert, travel
    # closing soon), which rings both wires: Apple's 200 is not a
    # notification on a screen.
    urgent = _time_sensitive(source)
    plan = plan_delivery(subscriptions, native_ready=native_ready, web_ready=web_ready, urgent=urgent)

    ledger_id = str(_uuid.uuid4())
    payload = build_payload(
        title=title, body=body, url=url, tag=tag, icon=icon,
        delivery_id=delivery_id, ledger_id=ledger_id, source=source,
        approval_id=approval_id, conversation_id=conversation_id,
    )
    apns_payload = None
    if any(getattr(sub, "kind", None) == NATIVE_KIND for sub in plan.send):
        apns_payload = push_apns.build_alert_payload(
            title=title, body=body, url=url, tag=tag, source=source,
            delivery_id=delivery_id, ledger_id=ledger_id,
            approval_id=approval_id, conversation_id=conversation_id,
            time_sensitive=urgent,
        )

    counts = {"web": [0, 0], "apns": [0, 0]}   # transport → [sent, failed]

    async def ring(rows) -> None:
        for sub in rows:
            transport, ok = await _deliver(sub, payload, apns_payload, ledger_id)
            counts[transport][0 if ok else 1] += 1

    await ring(plan.send)
    stood_by = len(plan.standby)
    if plan.standby and counts["apns"][0] == 0:
        # No native device took it (Apple busy, a dead token): the phone's
        # PWA is asked after all. Standing by must never cost the owner a push.
        # A timeout Apple did in fact deliver makes this a second ring —
        # the right way round: a rare doubled notification against a
        # push that reached nobody (push-and-notes.md).
        await ring(plan.standby)
        stood_by = 0

    sent = counts["web"][0] + counts["apns"][0]
    failed = counts["web"][1] + counts["apns"][1]
    asked = [name for name in ("web", "apns") if sum(counts[name])]
    result = {"sent": sent, "failed": failed, "total": sent + failed, "desktop": desktop}
    if target_fallback:
        result["target_fallback"] = True
    if sum(counts["apns"]):
        result["apns"] = {"sent": counts["apns"][0], "failed": counts["apns"][1]}
    if stood_by:
        result["yielded"] = stood_by
    held = "muted" if not asked and plan.quiet else None
    wire = (f"web {counts['web'][0]}/{sum(counts['web'])}, apns {counts['apns'][0]}/{sum(counts['apns'])}"
            if sum(counts["apns"]) else f"sent {sent}, failed {failed}")
    print(f"[push] {source} · {title!r} → {url or '/'} ({wire})"
          + (f" · {stood_by} standing by" if stood_by else "") + (" · every device is muted" if held else ""))
    recorded = await push_ledger.record(
        source=source, title=title, body=body, url=url, tag=tag,
        conversation_id=conversation_id, delivery_id=delivery_id,
        sent=sent, failed=failed, held_reason=held, row_id=ledger_id,
        transport="+".join(asked) or None,
    )
    if recorded:
        result["ledger_id"] = recorded
    return result


async def _deliver(sub: PushSubscriptionModel, payload: dict, apns_payload: Optional[dict],
                   ledger_id: str) -> tuple:
    """**The one place a push picks its wire**, by the row's ``kind``:
    ``ios-native`` → APNs (the token is in ``endpoint``), anything else →
    Web Push. Returns ``(transport, delivered)``.

    The two fail differently on purpose. A web row that fails is counted
    (three strikes deactivate it — the push service rarely says why). Apple
    does say why: a dead token turns the row off at once, and anything else
    (a 429, a 5xx, a timeout) is Apple's trouble, not the device's, so it
    is a failed delivery that leaves the row alone — and is not retried."""
    if getattr(sub, "kind", None) == NATIVE_KIND:
        outcome = await push_apns.send_alert(
            sub.endpoint, apns_payload or {}, topic=getattr(sub, "apns_topic", None),
            environment=getattr(sub, "apns_env", None), apns_id=ledger_id)
        if outcome.ok:
            await _mark_subscription_used(sub.id)
        elif outcome.deactivate:
            await _deactivate_subscription(sub.id, outcome.reason)
        else:
            print(f"[push] APNs did not take it for {sub.id}: {outcome.reason}")
        return "apns", bool(outcome.ok)
    success = _send_to_subscription(sub, payload)
    if success:
        await _mark_subscription_used(sub.id)
    else:
        await _mark_subscription_failed(sub.id)
    return "web", bool(success)


def _time_sensitive(source: str) -> bool:
    """May this push break through a Focus on the native app? Decided here,
    from what the sender already is — the late-dose alert's source, or the
    speak scope (travel closing inside 3 h) the push is spoken in — so no
    sender can ask for it (``push_apns.is_time_sensitive``)."""
    category = closes_at = None
    try:
        from services import reach_service

        scope = reach_service.current_scope()
        if scope is not None:
            category, closes_at = scope.category, scope.closes_at
    except Exception:  # noqa: BLE001 — unknown is "no"
        category = closes_at = None
    return push_apns.is_time_sensitive(source, category=category, closes_at=closes_at)


# The three buttons every notification carries. "open" is the tap itself;
# "done" acknowledges without opening; "snooze" brings it back in an hour.
NOTIFICATION_ACTIONS = (
    {"action": "open", "title": "Open"},
    {"action": "done", "title": "Done"},
    {"action": "snooze", "title": "Snooze 1h"},
)

# A held send (taint and approvals): Approve and Deny post
# ``POST /api/approvals/{approval_id}`` from the service worker — the
# owner's answer arrives out of band, never as chat text a page could forge. Open
# (or a tap, on iOS where web-push buttons are not drawn) goes to the thread.
APPROVAL_ACTIONS = (
    {"action": "approve", "title": "Approve"},
    {"action": "deny", "title": "Deny"},
    {"action": "open", "title": "Open"},
)
APPROVAL_KIND = "approval"


def build_payload(
    *,
    title: str,
    body: str,
    url: Optional[str],
    tag: Optional[str],
    icon: Optional[str],
    delivery_id: Optional[str],
    ledger_id: Optional[str],
    source: str,
    approval_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
) -> dict:
    """What the service worker receives. ``kind`` is the sender (the SW
    can pick treatment per source); ``ledger_id`` lets Done / Snooze
    address the ledger row; ``delivery_id`` stops the interrupt ladder.
    An approval (``source="approval"``) carries ``approval_id`` and the
    thread, and Approve / Deny / Open instead of Open / Done / Snooze."""
    payload = {
        "title": title,
        "body": body,
        "url": url or "/",
        "tag": tag,
        "icon": icon or "/icons/icon-192.png",
        "delivery_id": delivery_id,
        "ledger_id": ledger_id,
        "kind": source or "unknown",
        "actions": [dict(a) for a in NOTIFICATION_ACTIONS],
    }
    if source == APPROVAL_KIND:
        payload["actions"] = [dict(a) for a in APPROVAL_ACTIONS]
        payload["approval_id"] = approval_id
        payload["conversation_id"] = conversation_id
    return payload


def _conversation_from_url(url: str) -> Optional[str]:
    """``/chat?c=<id>`` → ``<id>``; anything else → None."""
    try:
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(url)
        if not parsed.path.endswith("/chat"):
            return None
        return parse_qs(parsed.query).get("c", [None])[0]
    except ValueError:
        return None


def _local_hour() -> int:
    try:
        from services.timezone_utils import now_local

        return now_local().hour
    except Exception:  # noqa: BLE001 — never let a tz lookup block a push
        return datetime.now().hour
