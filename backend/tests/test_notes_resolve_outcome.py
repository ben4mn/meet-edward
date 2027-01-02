"""Edward resolves his answered Today notes, with an outcome."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

NOW = datetime.now(timezone.utc)
UUID_A = "3f2a9c1e-7b44-4c1d-9a0e-111111111111"
UUID_B = "3f2a9c1e-0000-4c1d-9a0e-222222222222"   # Shares A's first 8
UUID_C = "8be01d77-5a10-4e3b-8c2f-333333333333"


def _naive(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _ns(nid, **kw):
    base = dict(id=nid, kind="mind", title="Which is right?", body="Dentist: Dr. Novak or Dr. Park?",
                needs_you=True, created_at=NOW - timedelta(hours=1), expires_at=NOW + timedelta(hours=20),
                dismissed_at=None, resolved_at=None, resolved_reason=None, resolution=None)
    base.update(kw)
    return SimpleNamespace(**base)


# ------------------------------------------------------------- the pack --

@pytest.mark.unit
def test_the_pack_names_an_open_note_by_a_short_stable_id():
    from services.notes_service import format_notes_for_pack, short_note_id

    assert short_note_id(UUID_C) == "8be01d77"
    text = format_notes_for_pack([_ns(UUID_C)], now=NOW)
    assert "(note_id: 8be01d77)" in text
    assert UUID_C not in text


@pytest.mark.unit
def test_the_pack_never_prints_a_closed_note_as_open():
    from services.notes_service import format_notes_for_pack

    resolved = _ns(UUID_A, title="Gym day?", created_at=NOW - timedelta(minutes=5),
                   resolved_at=_naive(NOW), resolved_reason="edward", resolution="Ellis said Thursday",
                   expires_at=NOW - timedelta(minutes=1))
    answered = _ns("ans-0001-x", title="Dinner at 7?", resolved_at=_naive(NOW), resolved_reason="answered",
                   expires_at=NOW - timedelta(minutes=1))
    done = _ns("don-0001-x", title="Passport", dismissed_at=_naive(NOW), expires_at=NOW - timedelta(minutes=1))
    expired = _ns("exp-0001-x", title="Old ask", expires_at=NOW - timedelta(minutes=1))
    still = _ns(UUID_C, title="Car colour?", created_at=NOW - timedelta(hours=3))
    lines = format_notes_for_pack([resolved, answered, done, expired, still], now=NOW).splitlines()

    assert "Car colour?" in lines[0] and "(note_id: 8be01d77)" in lines[0], "open notes come first"
    closed = {ln.split(" · ")[1].split(" — ")[0]: ln for ln in lines[1:]}
    assert "resolved by you: Ellis said Thursday" in closed["Gym day?"]
    assert "Ellis answered it" in closed["Dinner at 7?"]
    assert "Ellis pressed Done" in closed["Passport"]
    assert "expired" in closed["Old ask"]
    for ln in closed.values():
        assert "note_id" not in ln and "needs Ellis" not in ln, ln


# ------------------------------------------------------- the tool, the row --

async def _note(nid, *, title="Which is right?", needs_you=True, created=None):
    from services.database import EdwardNoteModel, async_session

    async with async_session() as s:
        s.add(EdwardNoteModel(id=nid, kind="mind", title=title, body="Dentist: Dr. Novak or Dr. Park?",
                              url="/settings/memories", needs_you=needs_you,
                              created_at=_naive(created or NOW - timedelta(hours=2)),
                              expires_at=_naive(NOW + timedelta(hours=20))))
        await s.commit()


async def _get(nid):
    from services.database import EdwardNoteModel, async_session

    async with async_session() as s:
        return await s.get(EdwardNoteModel, nid)


async def _count():
    from sqlalchemy import func, select

    from services.database import EdwardNoteModel, async_session

    async with async_session() as s:
        return (await s.execute(select(func.count()).select_from(EdwardNoteModel))).scalar()


@pytest.mark.integration
async def test_he_resolves_his_note_by_its_short_id_with_an_outcome(clean_db):
    from services.toolset.tell_owner import tell_owner_impl

    await _note(UUID_C)
    out = await tell_owner_impl(message="Ellis picked Dr. Park", resolve="8be01d77")
    assert "8be01d77" in out and "Ellis picked Dr. Park" in out
    n = await _get(UUID_C)
    assert n.resolved_reason == "edward" and n.resolution == "Ellis picked Dr. Park"
    assert n.dismissed_at is None, "never Ellis's Done"
    assert n.expires_at <= _naive(datetime.now(timezone.utc)) + timedelta(seconds=1)
    assert await _count() == 1, "the outcome is kept on the note; no new note is written"


@pytest.mark.integration
async def test_an_ambiguous_or_unknown_short_id_is_a_fact_not_a_guess(clean_db):
    from services.toolset.result import ToolFailure
    from services.toolset.tell_owner import tell_owner_impl

    await _note(UUID_A, title="Gym day?")
    await _note(UUID_B, title="Car colour?")
    with pytest.raises(ToolFailure) as amb:
        await tell_owner_impl(message="", resolve="3f2a9c1e")
    assert "Gym day?" in str(amb.value) and "Car colour?" in str(amb.value)
    assert (await _get(UUID_A)).resolved_at is None and (await _get(UUID_B)).resolved_at is None
    with pytest.raises(ToolFailure):
        await tell_owner_impl(message="", resolve="ffffffff")
    # The full id still works.
    await tell_owner_impl(message="", resolve=UUID_B)
    assert (await _get(UUID_B)).resolved_reason == "edward"


@pytest.mark.integration
async def test_a_resolved_note_leaves_todays_needs_and_reads_resolved_in_the_next_pack(clean_db):
    from services import notes_service, today_service
    from services.toolset.tell_owner import tell_owner_impl

    await _note(UUID_A, title="Gym day?")
    await _note(UUID_C, title="Car colour?")
    await tell_owner_impl(message="Ellis said Thursday", resolve=notes_service.short_note_id(UUID_A))

    notes = [notes_service.note_dict(n) for n in await notes_service.recent_notes(hours=24, limit=60)]
    needs, _ = today_service._note_needs(notes, datetime.now(timezone.utc))
    assert [n["title"] for n in needs] == ["Car colour?"]
    assert next(n for n in notes if n["id"] == UUID_A)["resolution"] == "Ellis said Thursday"

    pack = await notes_service.recent_notes_text(hours=24, limit=12)
    gym = next(ln for ln in pack.splitlines() if "Gym day?" in ln)
    assert "resolved by you: Ellis said Thursday" in gym and "note_id" not in gym
    assert "(note_id: 8be01d77)" in next(ln for ln in pack.splitlines() if "Car colour?" in ln)
    assert await _count() == 2, "history kept: nothing deleted"


@pytest.mark.unit
def test_a_note_marked_resolved_is_never_a_need_even_before_its_expiry():
    from services.today_service import _note_needs

    note = {"id": "x1", "kind": "mind", "title": "Gym day?", "body": "", "href": "/today", "needs_you": True,
            "created_at": NOW.isoformat().replace("+00:00", "Z"),
            "expires_at": (NOW + timedelta(hours=5)).isoformat().replace("+00:00", "Z"), "resolved": "edward"}
    assert _note_needs([note], NOW)[0] == []


@pytest.mark.unit
def test_the_rail_summarises_a_resolve():
    from services.graph.streaming import _summarize_tool_args

    assert _summarize_tool_args("tell_owner", {"message": "Ellis picked Dr. Park", "resolve": "8be01d77"}) \
        == "resolve: Ellis picked Dr. Park"
    assert _summarize_tool_args("tell_owner", {"message": "", "resolve": "8be01d77"}) == "resolve: 8be01d77"
