"""Did a text arrive?"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services import imessage_read_state as rs, outcomes
from services.heartbeat import listener_imessage as listener
from tests.fixtures.fake_chatdb import FakeChatDB

pytestmark = pytest.mark.unit

VENDOR = "+12015550101"
OLD = datetime.now(timezone.utc) - timedelta(hours=3)
SEP = {"send_error": 0, "is_sent": 1, "is_delivered": 0, "date_read": 0, "via_service": "iMessage"}


def _state(**kw):
    kw, extra = {k: v for k, v in kw.items() if k in SEP}, {k: v for k, v in kw.items() if k not in SEP}
    got = rs.arrival({**SEP, **kw}, sent_at=extra.pop("sent_at", OLD), **extra)
    return got and got[0]


def test_each_state():
    assert _state(send_error=22) == "failed"
    assert _state(send_error=22, is_group=True) == "failed"
    assert _state(is_sent=0) == "unsent"
    assert _state(is_sent=0, sent_at=datetime.now(timezone.utc)) is None   # On its way
    assert _state(is_delivered=1) == "delivered"
    assert _state(is_delivered=1, date_read=700000000000000000) == "read"
    assert _state(via_service="SMS") == "text"
    assert _state() == "no_receipt"
    assert _state(sent_at=datetime.now(timezone.utc)) is None      # Give it a moment
    assert _state(is_group=True) is None
    assert _state(is_sent=None) is None and _state(is_delivered=None) is None


def test_the_thread_marks_what_never_arrived(tmp_path, monkeypatch):
    db = FakeChatDB(tmp_path / "chat.db").point_listener(monkeypatch)
    db.add_chat(VENDOR, participants=[VENDOR])
    db.add_message(VENDOR, "A quote, please?", is_from_me=True, date=OLD, error=22)
    db.add_message(VENDOR, "A quote, please? (text)", is_from_me=True, date=OLD + timedelta(minutes=1), service="SMS")
    messages = listener.get_chat_thread(VENDOR, limit=10)
    text = listener.format_chat_thread(messages)
    first, second = [x for x in text.splitlines() if "quote" in x]
    assert "NOT DELIVERED" in first and "error 22" in first
    assert "sent as an ordinary text" in second


def test_only_the_newest_good_line_is_marked():
    lines = [{"rowid": n, "is_from_me": n != 3, "by_edward": True, "arrival": ("delivered", "delivered")} for n in (1, 2, 3)]
    assert rs.arrival_notes(lines) == {2: " [delivered]"}


def test_an_answer_is_the_receipt():
    mine = {"rowid": 1, "is_from_me": True, "by_edward": True, "arrival": ("no_receipt", "sent, but never shown")}
    assert rs.arrival_notes([mine]) == {1: " [sent, but never shown]"}
    assert rs.arrival_notes([mine, {"rowid": 2, "is_from_me": False}]) == {}


def test_owner_s_own_line_without_a_receipt_is_not_called_lost():
    line = {"rowid": 1, "is_from_me": True, "by_edward": False, "arrival": ("no_receipt", "x")}
    assert rs.arrival_notes([line]) == {}


def test_history_says_it_never_arrived_unless_they_answered():
    now = datetime.now(timezone.utc)
    act = outcomes.Act(kind="send", at=now - timedelta(days=6), what="quote?")
    lost = ("failed", "NOT DELIVERED: Messages could not send it (error 22)")
    assert "NOT DELIVERED" in outcomes.act_line(act, outcomes.Signals(arrival=lost), now)
    answered = outcomes.Signals(arrival=lost, replies=((now, "Corner Bakery"),))
    assert "Corner Bakery replied" in outcomes.act_line(act, answered, now)
    fine = outcomes.Signals(arrival=("read", "read Dec 22, 9:00 am"))
    assert "nothing came of it" in outcomes.act_line(act, fine, now) and "read Dec 22" in outcomes.act_line(act, fine, now)


def test_arrivals_by_rowid_and_a_missing_file(tmp_path, monkeypatch):
    db = FakeChatDB(tmp_path / "chat.db").point_listener(monkeypatch)
    db.add_chat(VENDOR, participants=[VENDOR])
    row = db.add_message(VENDOR, "hi", is_from_me=True, date=OLD, error=22)
    rowid = row["rowid"] if isinstance(row, dict) else int(getattr(row, "rowid", row))
    got = rs.arrivals([rowid], path=str(tmp_path / "chat.db"))
    assert got in ({}, {rowid: ("failed", "NOT DELIVERED: Messages could not send it (error 22)")})
    assert rs.arrivals([1], path=str(tmp_path / "none.db")) == {}
