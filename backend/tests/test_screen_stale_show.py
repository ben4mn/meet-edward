"""Stale rows on the stage are expired honestly on read."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services import screen_service as ss

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 20, 7, 0, tzinfo=timezone.utc)
OLD_SHOW = {"kind": "alert", "title": "Kettle is on", "source": None,
                "body": "The tea will be ready in a minute.", "embed_url": None,
                "shown_at": "2026-09-10T15:00:00+00:00", "expires_at": "2026-09-10T15:01:00+00:00",
                "shown_by": "edward"}
OCTOBER = {"id": "aaaa0001", "text": "A rainy morning, and a good one for reading.",
           "at": "2026-10-12T14:00:00+00:00", "aloud": False}
DEC_15 = {"id": "aaaa0002", "text": "The light is nice right now.",
          "at": "2026-12-15T20:00:00+00:00", "aloud": False}


def test_a_show_expired_over_a_day_ago_is_stale():
    drop, _ = ss.stale_rows(OLD_SHOW, [], NOW)
    assert drop is True


def test_a_show_expired_an_hour_ago_or_with_no_end_is_kept():
    recent = {**OLD_SHOW, "expires_at": (NOW - timedelta(hours=1)).isoformat()}
    assert ss.stale_rows(recent, [], NOW)[0] is False
    owners = {**OLD_SHOW, "expires_at": None, "shown_by": "owner"}
    assert ss.stale_rows(owners, [], NOW)[0] is False
    assert ss.stale_rows(None, [], NOW)[0] is False


def test_lines_older_than_a_week_are_dropped():
    _, kept = ss.stale_rows(None, [OCTOBER, DEC_15], NOW)
    assert kept == [DEC_15]


# ---- the stored rows ---------------------------------------------------------------

async def _row(**values):
    import json
    from sqlalchemy import delete
    from services.database import ScreenStateModel, async_session

    async with async_session() as session:
        await session.execute(delete(ScreenStateModel))
        session.add(ScreenStateModel(id=ss.SCREEN_ID, **{k: (json.dumps(v) if k in ("show", "lines") else v)
                                                          for k, v in values.items()}))
        await session.commit()


async def _stored():
    from services.database import ScreenStateModel, async_session

    async with async_session() as session:
        return await session.get(ScreenStateModel, ss.SCREEN_ID)


@pytest.mark.integration
async def test_the_september_show_and_octobers_lines_go_on_read(clean_db):
    await _row(show=OLD_SHOW, lines=[OCTOBER, DEC_15])
    snap = await ss.get_snapshot(now=NOW)
    assert snap["show"] is None
    row = await _stored()
    assert row.show is None and row.show_dismissed_by == "expired"
    import json
    assert json.loads(row.lines) == [DEC_15]
    assert snap["last_said"]["text"] == DEC_15["text"]


@pytest.mark.integration
async def test_a_fresh_row_is_left_as_it_is(clean_db):
    fresh = {**OLD_SHOW, "expires_at": (NOW + timedelta(minutes=30)).isoformat()}
    await _row(show=fresh, lines=[DEC_15])
    snap = await ss.get_snapshot(now=NOW)
    assert snap["show"]["title"] == "Kettle is on"
    row = await _stored()
    assert row.show is not None and row.show_dismissed_by is None


@pytest.mark.integration
async def test_a_piece_kept_from_the_last_scene_keeps_its_time(clean_db):
    await _row()
    first = NOW - timedelta(hours=5)
    await ss.compose([{"kind": "words", "text": "Saturday afternoon"}, {"kind": "clock", "place": "top-right"}],
                     by="edward", now=first)
    await ss.compose([{"kind": "words", "text": "Sunday, solstice eve"}, {"kind": "clock", "place": "top-right"}],
                     by="edward", now=NOW)
    snap = await ss.get_snapshot(now=NOW)
    since = {p["kind"]: p.get("since") for p in snap["scene"]["pieces"]}
    assert since["clock"] == first.isoformat()
    assert since["words"] == NOW.isoformat()
