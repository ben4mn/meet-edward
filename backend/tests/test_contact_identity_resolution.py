import json

import pytest
from sqlalchemy import select


@pytest.fixture(autouse=True)
def _disable_contacts_lookup(monkeypatch):
    from services import contacts_service

    for name in ("lookup_phone", "lookup_handle"):
        monkeypatch.setattr(
            contacts_service,
            name,
            lambda _handle: {"success": True, "matches": []},
        )


@pytest.mark.asyncio
async def test_phone_only_inbound_uses_historical_name_for_push_subject(clean_db):
    from services.contact_identity_service import resolve_contact_identity
    from services.database import HeartbeatEventModel, async_session
    from services.contact_identity_service import sender_label

    async with async_session() as session:
        session.add(HeartbeatEventModel(
            source="imessage",
            event_type="message_received",
            sender="+18065550123",
            contact_name="Avery Chen",
            person_key="person:avery-chen:test",
            display_label="Avery Chen",
            identity_provenance="address_book_match",
            chat_identifier="iMessage;-;+18065550123",
            summary="Earlier named event",
            raw_data=json.dumps({"full_text": "Earlier named event"}),
            is_from_user=False,
        ))
        await session.commit()

    identity = await resolve_contact_identity(
        sender="+18065550123",
        chat_identifier="iMessage;-;+18065550123",
        source="imessage",
    )
    assert identity.display_label == "Avery Chen"
    assert identity.provenance == "thread_name_match"

    event = HeartbeatEventModel(
        source="imessage",
        event_type="message_received",
        sender="+18065550123",
        person_key=identity.person_key,
        display_label=identity.display_label,
        identity_provenance=identity.provenance,
        chat_identifier="iMessage;-;+18065550123",
        summary="Can you call me?",
        is_from_user=False,
    )
    assert sender_label(event) == "Avery Chen"


@pytest.mark.asyncio
async def test_multiple_aliases_merge_to_one_stable_person_key(clean_db):
    from services.contact_identity_service import resolve_contact_identity
    from services.database import ContactIdentityAliasModel, ExternalContactModel, async_session

    async with async_session() as session:
        session.add(ExternalContactModel(
            phone_number="+18065550123",
            conversation_id="conv-avery",
            contact_name="Avery Chen",
            platform="sms",
        ))
        await session.commit()

    phone_identity = await resolve_contact_identity(
        sender="+18065550123",
        source="imessage",
    )
    email_identity = await resolve_contact_identity(
        sender="avery@example.com",
        contact_name="Avery Chen",
        source="gmail",
    )

    assert phone_identity.display_label == "Avery Chen"
    assert email_identity.display_label == "Avery Chen"
    assert phone_identity.person_key == email_identity.person_key

    async with async_session() as session:
        aliases = list((await session.execute(
            select(ContactIdentityAliasModel).where(
                ContactIdentityAliasModel.person_key == phone_identity.person_key
            )
        )).scalars().all())
    assert {alias.alias_type for alias in aliases} == {"phone", "email"}


@pytest.mark.asyncio
async def test_the_identity_log_masks_numbers_addresses_and_names(clean_db, caplog, monkeypatch):
    """``contact_identity_resolved``
    logged every sender's full phone number and the name-derived person key
    at INFO (405 lines in one day's log). The person key keeps its hash, a
    phone its last four digits, an address its first letter and domain."""
    import logging
    import re

    from services import contacts_service
    from services.contact_identity_service import resolve_contact_identity

    def unreachable(_phone):
        raise RuntimeError("Contacts unreachable")

    monkeypatch.setattr(contacts_service, "lookup_phone", unreachable)
    monkeypatch.setattr(contacts_service, "lookup_handle", unreachable)
    caplog.set_level(logging.DEBUG, logger="services.contact_identity_service")

    phone = await resolve_contact_identity(sender="+18065550123", contact_name="Avery Chen", source="imessage")
    email = await resolve_contact_identity(sender="Jordan Vale <jordan.vale@example.com>", source="email")
    assert phone.person_key.startswith("person:avery-chen:"), "the stored key is unchanged"

    lines = [r.getMessage() for r in caplog.records if r.name == "services.contact_identity_service"]
    resolved = [line for line in lines if "contact_identity_resolved" in line]
    assert len(resolved) == 2
    text = "\n".join(lines).lower()
    for leaked in ("8065550123", "+1806", "avery", "chen", "jordan"):
        assert leaked not in text, leaked
    digest = phone.person_key.rsplit(":", 1)[1]
    assert f"person_key=person:{digest} " in resolved[0] and "alias_key=phone:•••0123 " in resolved[0]
    assert re.search(r"person_key=alias:[0-9a-f]{16} ", resolved[1])
    assert "alias_key=email:j•••@example.com " in resolved[1]


# ------------------------------------------- an unknown email sender --
#
# both mail listeners passed the subject as ``chat_name``, so an

BANK = "alerts@notify.bank.example"
FIRST_SUBJECT = "You sent money with Zelle"
LATER_SUBJECT = "Overdraft protection transfer"


async def _stored_labels(source: str) -> tuple[list, list, list]:
    """(rows' labels, their raw_data labels, the aliases' labels and name keys)."""
    from services.database import ContactIdentityAliasModel, HeartbeatEventModel, async_session

    async with async_session() as session:
        rows = list((await session.execute(
            select(HeartbeatEventModel).where(HeartbeatEventModel.source == source)
        )).scalars().all())
        aliases = list((await session.execute(select(ContactIdentityAliasModel))).scalars().all())
    return ([r.display_label for r in rows],
            [json.loads(r.raw_data)["display_label"] for r in rows],
            [(a.alias_key, a.display_label, a.display_name_key, a.provenance) for a in aliases])


@pytest.mark.asyncio
async def test_an_unknown_icloud_sender_is_never_named_after_a_subject(clean_db, tmp_path, monkeypatch):
    from services import watch_service
    from services.heartbeat import listener_email as L
    from tests.fixtures.fake_mail import FakeMailStore, hours_ago

    store = FakeMailStore(tmp_path).point(monkeypatch)
    monkeypatch.setattr(watch_service, "kick", lambda _ids: None)
    for name, value in (("_last_rowid", 0), ("_inbox_rowids", []), ("_fetch_limit", 20),
                        ("_last_ok_at", None), ("_last_error", None), ("_last_stats", {})):
        monkeypatch.setattr(L, name, value)

    for subject in (FIRST_SUBJECT, LATER_SUBJECT):
        store.add(BANK, None, subject, received=hours_ago(0.5))
        await L._poll_once()

    label = "Email contact (a...@notify.bank.example)"
    labels, raw_labels, aliases = await _stored_labels("email")
    assert labels == [label, label]
    assert raw_labels == [label, label]
    assert aliases == [(f"email:{BANK}", label, "email contact a notify bank example", "raw_fallback")]


@pytest.mark.asyncio
async def test_an_unknown_gmail_sender_is_never_named_after_a_subject(clean_db, monkeypatch):
    from services import gmail_service, watch_service
    from services.heartbeat import listener_gmail as G
    from tests.fixtures.fake_mail import hours_ago

    subjects = {"m1": FIRST_SUBJECT, "m2": LATER_SUBJECT}
    inbox: list = []

    async def accounts():
        return [{"id": "default", "address": "owner@gmail.example", "label": None, "primary": True}]

    async def history(_since, account=None):
        return [{"message_id": inbox[-1]}]

    async def metadata(mid, account=None):
        return {"sender": BANK, "subject": subjects[mid], "snippet": "", "labels": ["INBOX"],
                "internal_date": int(hours_ago(0.5).timestamp() * 1000)}

    async def current(account=None):
        return "200"

    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(gmail_service, "account_list", accounts)
    monkeypatch.setattr(gmail_service, "get_history", history)
    monkeypatch.setattr(gmail_service, "get_message_metadata", metadata)
    monkeypatch.setattr(gmail_service, "get_current_history_id", current)
    monkeypatch.setattr(gmail_service, "update_last_history_id", nothing)
    monkeypatch.setattr(gmail_service, "record_sync", nothing)
    monkeypatch.setattr(watch_service, "kick", lambda _ids: None)
    monkeypatch.setattr(G, "_states", {})
    G._state("default", "owner@gmail.example")["history_id"] = "100"

    for mid in subjects:
        inbox.append(mid)
        await G._poll_once()

    label = "Gmail contact (a...@notify.bank.example)"
    labels, raw_labels, aliases = await _stored_labels("gmail")
    assert labels == [label, label]
    assert raw_labels == [label, label]
    assert aliases == [(f"email:{BANK}", label, "gmail contact a notify bank example", "raw_fallback")]
