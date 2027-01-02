"""
Gmail listener for Edward's heartbeat system.

Polls Gmail's history API for new inbox messages — every connected account,
each from its own cursor.
Writes HeartbeatEventModel rows to PostgreSQL, deduped by source_id, and
nothing else: an ``@edward`` subject kicks no immediate triage — anyone can
write one, and only an iMessage can ask Edward anything.

A message more than 24 h old (``internalDate``) is
skipped while the mark still advances; an expired ``historyId`` re-seeds
and stores nothing (it used to read as an empty inbox forever); and
``listener_state()`` says when the last clean poll was. The listener runs
when "watch my inbox" is on and Gmail is connected (``ensure_started``:
the connect callback, the Settings switch and startup).
"""

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select

from services.database import async_session, HeartbeatEventModel
from services.contact_identity_service import (
    append_identity_raw_data,
    resolve_contact_identity,
)

_listener_task: asyncio.Task | None = None
_poll_interval: int = 120

# Mail received longer ago than this is not news: skipped, the mark moves on.
STALE_AFTER_S = 24 * 3600

# Each account's poll: account id → its history cursor and what the
# health report reads (``listener_state``). An account connected while the
# listener runs is picked up by the next poll.
_states: dict[str, dict] = {}
_started_at: Optional[datetime] = None


def _state(account_id: str, address: Optional[str] = None) -> dict:
    st = _states.setdefault(account_id, {"history_id": "", "last_ok_at": None, "last_error": None,
                                          "last_stats": {}, "address": address})
    if address:
        st["address"] = address
    return st


def _make_source_id(gmail_id: str, account_id: str = "default") -> str:
    """The dedup source_id: ``gmail:<id>`` for the first (migrated) account,
    as it always was; ``gmail:<account id>:<id>`` for every other."""
    return f"gmail:{gmail_id}" if account_id == "default" else f"gmail:{account_id}:{gmail_id}"


async def _seed(acct: dict, st: dict) -> bool:
    """Set the account's cursor: its stored one, else Gmail's current (only
    new mail from now on). True when polling may go on now."""
    from services import gmail_service

    stored = await gmail_service.get_last_history_id(account=acct["id"])
    if stored:
        st["history_id"] = stored
        print(f"[Heartbeat] Gmail listener ({acct['id']}): restored history_id {stored}")
        return True
    current = await gmail_service.get_current_history_id(account=acct["id"])
    if current:
        st["history_id"] = current
        await gmail_service.update_last_history_id(current, account=acct["id"])
        print(f"[Heartbeat] Gmail listener ({acct['id']}): seeded history_id {current}")
    else:
        print(f"[Heartbeat] Gmail listener ({acct['id']}): could not seed history_id")
    return False


def event_fields(metadata: dict, *, edward_sent: set, message_id: str, account: Optional[dict] = None) -> dict:
    """What one Gmail message becomes as a stored event. Mail in the inbox
    is inbound; mail with the SENT label is the owner's own line, its
    recipients kept so a loop watching them sees it — or Edward's echo, when
    Edward sent it from the owner's Gmail (``gmail_service.EDWARD_SENT_IDS``).
    Every event names its account (``account``, and ``mail_id`` — the
    id the mail tools take); a second account's summary says which. Pure."""
    sender = metadata.get("sender", "Unknown")
    subject = metadata.get("subject", "(no subject)")
    labels = list(metadata.get("labels", []) or [])
    sent = "SENT" in labels and "INBOX" not in labels
    raw = {
        "gmail_id": message_id,
        "subject": subject,
        "sender": sender,
        "snippet": metadata.get("snippet", ""),
        "labels": labels,
        "links": metadata.get("links", [])[:8] if isinstance(metadata.get("links"), list) else [],
        "has_unsubscribe": metadata.get("has_unsubscribe", False),
    }
    where = ""
    if account:
        raw["account"] = account.get("address")
        raw["account_id"] = account.get("id")
        if account.get("label"):
            raw["account_label"] = account["label"]
        primary = account.get("primary", True)
        raw["mail_id"] = (f"gmail:{message_id}" if primary or not account.get("address")
                          else f"gmail:{account['address']}:{message_id}")
        if not primary:
            where = f" [{account.get('label') or account.get('address')}]"
    if metadata.get("to"):
        raw["to"] = metadata["to"]
    if sent and str(message_id) in edward_sent:
        raw["edward_echo"] = {"gmail_id": message_id}
    summary = (f"To {metadata.get('to') or '?'}: {subject}" if sent else f"From {sender}: {subject}") + where
    return {"sender": sender, "summary": summary, "raw": raw, "is_from_user": sent,
            "event_type": "email_sent" if sent else "email_received"}


async def _poll_account(acct: dict) -> None:
    """One account's poll: its new inbox (and sent) mail since its own
    cursor. A failure is recorded for this account only."""
    from services import gmail_service

    st = _state(acct["id"], acct.get("address"))
    if not st["history_id"] and not await _seed(acct, st):
        return

    now = datetime.now(timezone.utc)
    try:
        new_messages = await gmail_service.get_history(st["history_id"], account=acct["id"])
    except gmail_service.GmailHistoryExpired as e:
        current = await gmail_service.get_current_history_id(account=acct["id"])
        if not current:
            # Not a clean poll: the mark is still the expired one.
            st["last_error"] = f"history expired and couldn't re-seed ({e})"[:200]
            print(f"[Heartbeat] Gmail listener ({acct['id']}): history expired and couldn't re-seed — will try again")
            return
        st["history_id"] = current
        await gmail_service.update_last_history_id(current, account=acct["id"])
        st["last_ok_at"], st["last_error"] = now, None
        st["last_stats"] = {"stored": 0, "skipped_stale": 0, "reseeded": True}
        await _record_sync(acct["id"])
        print(f"[Heartbeat] Gmail listener ({acct['id']}): history expired — re-seeded at {current}, stored nothing")
        return
    except Exception as e:  # noqa: BLE001 — recorded for the health report
        st["last_error"] = f"{type(e).__name__}: {e}"[:200]
        print(f"[Heartbeat] Gmail poll error ({acct['id']}): {type(e).__name__}: {e}"[:300])
        return

    stored = 0
    skipped = 0
    stored_ids: list = []
    stale_before_ms = (now.timestamp() - STALE_AFTER_S) * 1000

    if new_messages:
        async with async_session() as session:
            for msg in new_messages:
                msg_id = msg["message_id"]
                source_id = _make_source_id(msg_id, acct["id"])

                # Dedup check
                existing = await session.execute(
                    select(HeartbeatEventModel.id).where(
                        HeartbeatEventModel.source_id == source_id
                    )
                )
                if existing.scalar_one_or_none():
                    continue

                # Fetch metadata for this message
                metadata = await gmail_service.get_message_metadata(msg_id, account=acct["id"])
                if not metadata:
                    continue

                internal_date = metadata.get("internal_date")
                if internal_date and internal_date < stale_before_ms:
                    skipped += 1
                    continue

                fields = event_fields(metadata, edward_sent=set(gmail_service.EDWARD_SENT_IDS),
                                      message_id=msg_id, account=acct)
                sender = fields["sender"]
                summary = fields["summary"]
                raw_data = json.dumps(fields["raw"])
                identity = await resolve_contact_identity(
                    sender=sender,
                    source="gmail",
                    raw_data=raw_data,
                )
                raw_data = append_identity_raw_data(raw_data, identity)
                event_id = str(uuid.uuid4())
                hb_event = HeartbeatEventModel(
                    id=event_id,
                    source="gmail",
                    event_type=fields["event_type"],
                    sender=sender,
                    contact_name=None,
                    person_key=identity.person_key,
                    display_label=identity.display_label,
                    identity_provenance=identity.provenance,
                    chat_identifier=None,
                    chat_name=None,
                    summary=summary[:200],
                    raw_data=raw_data,
                    source_id=source_id,
                    is_from_user=fields["is_from_user"],
                    # The owner's own sent mail (and Edward's echo) is his line, never
                    # triage's.
                    **({"triage_status": "dismissed"} if fields["is_from_user"] else {}),
                )
                session.add(hb_event)
                stored += 1
                stored_ids.append(event_id)

            if stored:
                await session.commit()
        if stored_ids:
            # His loops' watches: what arrived, matched in code.
            from services import watch_service
            watch_service.kick(stored_ids)

        # Update history ID — the current profile history ID, since we've processed everything
        new_history_id = await gmail_service.get_current_history_id(account=acct["id"])
        if new_history_id:
            st["history_id"] = new_history_id
            await gmail_service.update_last_history_id(new_history_id, account=acct["id"])

    st["last_ok_at"], st["last_error"] = now, None
    st["last_stats"] = {"stored": stored, "skipped_stale": skipped}
    await _record_sync(acct["id"])
    if stored or skipped:
        print(f"[Heartbeat] Gmail listener ({acct['id']}): stored {stored}, skipped {skipped} older than 24 h")


async def _record_sync(account_id: str) -> None:
    from services import gmail_service

    try:
        await gmail_service.record_sync(account_id)
    except Exception as e:  # noqa: BLE001 — the poll itself was clean
        print(f"[Heartbeat] Gmail listener ({account_id}): couldn't stamp the sync ({type(e).__name__})")


async def _poll_once() -> None:
    """One poll of every connected account, each on its own: one account's
    failure never stops another's poll or moves its cursor."""
    from services import gmail_service

    accounts = await gmail_service.account_list()
    for gone in [k for k in _states if k not in {a["id"] for a in accounts}]:
        del _states[gone]  # disconnected
    for acct in accounts:
        try:
            await _poll_account(acct)
        except Exception as e:  # noqa: BLE001
            _state(acct["id"])["last_error"] = f"{type(e).__name__}: {e}"[:200]
            print(f"[Heartbeat] Gmail poll error ({acct['id']}): {type(e).__name__}")


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def listener_state() -> dict:
    """The listener as the health report sees it: the whole (its oldest
    clean poll, the first error) and ``accounts``, each account's own."""
    accounts = {aid: {"address": st.get("address"), "last_ok_at": _iso(st["last_ok_at"]),
                      "last_error": st["last_error"], "last_poll": dict(st["last_stats"])}
                for aid, st in _states.items()}
    oks = [st["last_ok_at"] for st in _states.values()]
    errors = [st["last_error"] for st in _states.values() if st["last_error"]]
    return {
        "status": get_gmail_listener_status(),
        "last_ok_at": _iso(min(oks)) if oks and all(oks) else None,
        "started_at": _started_at.isoformat() if _started_at else None,
        "last_error": errors[0] if errors else None,
        "last_poll": {"stored": sum(int(st["last_stats"].get("stored") or 0) for st in _states.values()),
                      "skipped_stale": sum(int(st["last_stats"].get("skipped_stale") or 0)
                                           for st in _states.values())},
        "accounts": accounts,
    }


async def _listener_loop() -> None:
    """Main polling loop: every connected account, each cycle."""
    print(f"[Heartbeat] Gmail listener started (poll every {_poll_interval}s)")

    while True:
        try:
            await _poll_once()
        except Exception as e:
            print(f"[Heartbeat] Gmail poll error: {e}")
        await asyncio.sleep(_poll_interval)


async def start_gmail_listener(config) -> None:
    """Start the Gmail listener with config-driven poll interval."""
    global _listener_task, _poll_interval, _started_at

    if _listener_task is not None:
        return

    # Check if Gmail is configured
    from services.gmail_service import is_configured
    if not await is_configured():
        print("[Heartbeat] Gmail listener skipped: not configured")
        return

    _poll_interval = getattr(config, "gmail_poll_seconds", 120)
    _started_at = datetime.now(timezone.utc)
    _listener_task = asyncio.create_task(_listener_loop())


async def stop_gmail_listener() -> None:
    """Stop the Gmail listener."""
    global _listener_task
    if _listener_task is None:
        return
    _listener_task.cancel()
    try:
        await _listener_task
    except asyncio.CancelledError:
        pass
    _listener_task = None
    print("[Heartbeat] Gmail listener stopped")


async def ensure_started() -> None:
    """Start the listener when "watch my inbox" is on and Gmail is connected
    (the connect callback, the Settings switch). Never raises."""
    try:
        from sqlalchemy import select as _select

        from services.database import HeartbeatConfigModel
        from services import gmail_service

        async with async_session() as session:
            config = (await session.execute(
                _select(HeartbeatConfigModel).where(HeartbeatConfigModel.id == "default")
            )).scalar_one_or_none()
        if config is None or not config.gmail_enabled:
            return
        if not await gmail_service.is_configured():
            return
        await start_gmail_listener(config)
    except Exception as e:  # noqa: BLE001 — a connect must not fail on the listener
        print(f"[Heartbeat] Gmail listener: couldn't start ({type(e).__name__}: {e})")


def get_gmail_listener_status() -> str:
    """Get the current listener status."""
    if _listener_task is None:
        return "stopped"
    if _listener_task.done():
        return "error"
    return "running"
