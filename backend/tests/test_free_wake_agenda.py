"""Free wakes with an agenda."""

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from services import mind_service as ms
from services import wake_floor

NOW = datetime(2026, 10, 31, 15, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------ the floor --

@pytest.mark.unit
@pytest.mark.parametrize("source,tools,expect", [
    ("free", [], True),
    ("manual", ["schedule"], True),
    ("self", ["schedule"], False),
    ("self", ["messages", "schedule", "memory"], False),
    ("self", ["web_search", "schedule"], True),
    ("self", ["bash"], True),
    ("nightly", ["memory", "web_search"], False),           # Sleep, not his time
    ("speak", ["web_search"], False),
    ("surfaces", ["screen"], False),
])
def test_only_real_work_resets_the_floor(source, tools, expect):
    assert wake_floor.is_real_work(source, tools) is expect


@pytest.mark.unit
async def test_a_pending_check_in_no_longer_holds_the_floor(monkeypatch):
    from services import timezone_utils, wake_state

    asked = []
    wake_floor._reset_for_tests()
    monkeypatch.setattr(ms, "pending_wake_due", lambda: None)
    monkeypatch.setattr(ms, "request_wake", lambda reason, **kw: asked.append(reason) or True)
    monkeypatch.setattr(wake_state, "current", lambda: None)
    monkeypatch.setattr(timezone_utils, "get_user_tz", lambda: ZoneInfo("America/Chicago"))

    async def scheduled(now):
        return True

    async def last(now=None):
        return NOW - timedelta(hours=13)

    monkeypatch.setattr(wake_floor, "own_wake_scheduled", scheduled)
    monkeypatch.setattr(wake_floor, "last_own_wake_at", last)
    out = await wake_floor.check(NOW)
    assert out["decision"] == "wake" and asked == ["free"]


@pytest.mark.integration
async def test_last_own_wake_skips_check_ins_and_the_nightly(clean_db):
    from services.database import LedgerEventModel, async_session

    base = datetime(2026, 10, 30, 8, 0)
    rows = [("free", ["web_search"], 0), ("self", ["schedule"], 1), ("nightly", ["memory"], 2),
            ("self", ["messages", "schedule"], 3)]
    async with async_session() as s:
        for src, tools, h in rows:
            s.add(LedgerEventModel(kind="mind", source=src, outcome="acted", created_at=base + timedelta(hours=h),
                                   detail_json=json.dumps({"tools": tools})))
        await s.commit()
    assert await wake_floor.last_own_wake_at() == base.replace(tzinfo=timezone.utc)
    async with async_session() as s:
        s.add(LedgerEventModel(kind="mind", source="self", outcome="acted", created_at=base + timedelta(hours=4),
                               detail_json=json.dumps({"tools": ["browser", "schedule"]})))
        await s.commit()
    assert await wake_floor.last_own_wake_at() == (base + timedelta(hours=4)).replace(tzinfo=timezone.utc)


# ----------------------------------------------------------- the agenda --

def _pack(**over):
    base = dict(now=NOW, reason="free", last_wake_at=None, attention={}, messages=[], calendar=[],
                board="", notes="", pushes="", thoughts=[], actions=[], surfaces={})
    base.update(over)
    return ms.MindPack(**base)


@pytest.mark.unit
def test_agenda_lines_are_bounded_and_say_when_empty():
    lines = ms.agenda_lines(events=[f"Sun Nov 8: Oslo {i}" for i in range(5)],
                            commitments=[f"- [edward] look up {i}" for i in range(9)],
                            projects=["x" * 900])
    assert sum(1 for x in lines if "Oslo" in x) == 3
    assert sum(1 for x in lines if "look up" in x) == ms.AGENDA_MAX_COMMITMENTS
    assert all(len(x) <= ms.AGENDA_LINE_CHARS + 8 for x in lines)
    empty = ms.agenda_lines(events=[], commitments=[], projects=[])
    assert any("nothing on the calendar" in x for x in empty)


@pytest.mark.unit
def test_a_free_pack_opens_with_the_agenda_and_other_wakes_do_not():
    agenda = ms.agenda_lines(events=["Sun Nov 8 – Thu Nov 12: Oslo (all day)"], commitments=[], projects=[])
    text = ms.render_pack(_pack(agenda=agenda))
    assert "Your agenda" in text and "Oslo" in text
    assert text.index("Your agenda") < text.index("Coming up")
    assert "Your agenda" not in ms.render_pack(_pack(reason="self", agenda=agenda))


@pytest.mark.unit
async def test_the_agenda_source_reads_the_calendar_commitments_and_projects(monkeypatch):
    from services import calendar_service, commitment_service
    from services.calendar_service import CalEvent

    tz = ZoneInfo("America/Chicago")
    trip = CalEvent(id="cal-g", title="Oslo", start=datetime(2026, 11, 8, tzinfo=tz),
                    end=datetime(2026, 11, 13, tzinfo=tz), all_day=True)

    async def between(start, end, query=None):
        assert end - start == timedelta(days=7)
        return [trip]

    async def commitments(**kw):
        assert kw.get("owner") == "edward" and kw.get("status") == "open"
        return [{"owner": "edward", "what": "send Ellis the Oslo weather", "due": None}]

    async def projects(now):
        return ["Ellis is building a small synth"]

    monkeypatch.setattr(calendar_service, "events_between", between)
    monkeypatch.setattr(commitment_service, "list_commitments", commitments)
    monkeypatch.setattr(ms, "_active_projects", projects)
    lines = await ms._agenda_source(NOW)
    text = "\n".join(lines)
    assert "Oslo" in text and "send Ellis the Oslo weather" in text and "small synth" in text


@pytest.mark.unit
async def test_an_unreadable_calendar_in_the_agenda_says_so(monkeypatch):
    from services import calendar_service, commitment_service

    async def broken(start, end, query=None):
        raise calendar_service.CalendarUnavailable("no calendar database")

    async def none(**kw):
        return []

    async def no_projects(now):
        return []

    monkeypatch.setattr(calendar_service, "events_between", broken)
    monkeypatch.setattr(commitment_service, "list_commitments", none)
    monkeypatch.setattr(ms, "_active_projects", no_projects)
    text = "\n".join(await ms._agenda_source(NOW))
    assert "could not be read" in text and "nothing on the calendar" not in text


@pytest.mark.integration
async def test_active_projects_are_owners_live_rows_newest_first(clean_db):
    from services.database import MemoryModel, async_session

    base = datetime(2026, 10, 20, 9, 0)
    async with async_session() as s:
        s.add(MemoryModel(id="p1", content="Ellis is working on the Tiny Islands beta", memory_type="context",
                          about="owner", origin="heard", created_at=base))
        s.add(MemoryModel(id="p2", content="Ellis's side project: a small synth", memory_type="context",
                          about="owner", origin="heard", created_at=base + timedelta(days=1)))
        s.add(MemoryModel(id="p3", content="Sam's project is late", memory_type="context", about="contact",
                          origin="read", created_at=base + timedelta(days=2)))
        s.add(MemoryModel(id="p4", content="Ellis's old project", memory_type="context", about="owner",
                          origin="heard", created_at=base + timedelta(days=3), valid_until=base))
        await s.commit()
    got = await ms._active_projects(NOW)
    assert got == ["Ellis's side project: a small synth", "Ellis is working on the Tiny Islands beta"]


# ----------------------------------------------------------- the prompt --

@pytest.mark.unit
def test_the_close_keeps_the_wording_the_judgement_check_passes_with():
    # "If you choose to do nothing, say what you looked at." was tried and reverted.
    p = ms.MIND_SYSTEM_PROMPT
    assert "If nothing would help right now, say so in a line: that's a choice, not the default." in p
    assert "say what you looked at" not in p
    assert "## Your job" in p and "a trip, researched early" in p
