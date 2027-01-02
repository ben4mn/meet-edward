"""Continuity for his own loops: every wake — the speak wake included."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from services import mind_service, noticing_service
from services.pursuit_logic import Pursuit

NOW = datetime(2026, 11, 18, 1, 10, tzinfo=timezone.utc)


def _pack(reason, **kw):
    base = dict(now=NOW, reason=reason, last_wake_at=NOW - timedelta(hours=1), attention={}, messages=[],
                calendar=[], board="", notes="", pushes="", thoughts=[], actions=[], surfaces={})
    base.update(kw)
    return mind_service.MindPack(**base)


def _loop(**kw):
    base = dict(id="p1", title="Priya's Harbor deck", goal="Ellis's feedback reached Priya before Friday",
                next_check_at=NOW + timedelta(hours=5),
                notes=("[2026-11-17 03:50] drafted feedback, saved as a doc", "[2026-11-17 03:51] told Ellis"))
    base.update(kw)
    return Pursuit(**base)


def _msg(text, who="Priya", chat="chat-trail", minutes=30, from_me=False):
    return {"text": text, "is_from_me": from_me, "chat_identifier": chat, "chat_name": "Trail crew",
            "sender": who, "timestamp": (NOW - timedelta(minutes=minutes)).isoformat()}


def test_his_own_time_shows_owners_messages_as_raw_lines():
    text = mind_service.render_pack(_pack("free", messages=[_msg("I'll work on an ROI slide tonight.")]))
    assert "I'll work on an ROI slide tonight." in text
    assert "not this wake's" not in text


def test_his_own_time_bounds_the_messages_by_size_keeping_the_newest():
    msgs = [_msg(f"line {i} " + "x" * 180, minutes=600 - i) for i in range(200)]
    text = mind_service.render_pack(_pack("free", messages=msgs))
    assert "line 199" in text and "line 0 " not in text


def test_every_wake_shows_an_open_loop_with_its_goal_and_the_end_of_its_log():
    text = mind_service.render_pack(_pack("self", pursuits_open=[_loop()]))
    assert "Priya's Harbor deck" in text
    assert "Done when: Ellis's feedback reached Priya before Friday" in text
    assert "drafted feedback, saved as a doc" in text


def test_the_speak_pack_shows_his_loops():
    n = SimpleNamespace(claim="Sam replied-all with a review", closes_at=None, kind="unanswered",
                        category="social", who=("Sam",))
    d = SimpleNamespace(channel="note", reason="gate", advice="", also=())
    text = noticing_service.render_speak_pack(
        n=n, d=d, sources=[], chats={}, owner_lines=[], said_today=[], digest_lines=[], instructions=[], now=NOW,
        loops=["  - [p1] Priya's Harbor deck — next look in 5h"])
    assert "## Your loops" in text and "[p1] Priya's Harbor deck" in text


def test_the_speak_pack_says_when_he_has_no_loops():
    n = SimpleNamespace(claim="c", closes_at=None, kind="unanswered", category="social", who=())
    d = SimpleNamespace(channel="note", reason="gate", advice="", also=())
    text = noticing_service.render_speak_pack(n=n, d=d, sources=[], chats={}, owner_lines=[], said_today=[],
                                              digest_lines=[], instructions=[], now=NOW, loops=[])
    assert "## Your loops" in text and "none open" in text


def test_a_speak_turn_has_room_to_do_the_work():
    assert noticing_service.SPEAK_TIMEOUT_S >= 1200
    assert noticing_service.SPEAK_URGENT_TIMEOUT_S >= 600
    assert mind_service.wake_timeout_for("speak") >= 1200


def test_his_own_time_reads_a_day_of_messages():
    assert mind_service.messages_window_for("free") == (24, mind_service.OWN_MESSAGES_LIMIT)
    assert mind_service.messages_window_for("self") == (mind_service.MESSAGE_WINDOW_HOURS,
                                                        mind_service.MAX_MESSAGES_IN_PACK)
