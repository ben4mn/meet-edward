"""One budgeted free-time run a day."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests.policy_fakes import install_turn_policy

pytestmark = pytest.mark.unit


def test_the_free_tick_is_retired_but_the_reason_keeps_its_bound():
    # Self-paced waking.
    from services import scheduler_service as sched

    assert "free" not in dict(sched.WAKEUP_TICKS)
    assert "free" in sched.RETIRED_WAKEUP_KINDS
    assert sched.wake_reason_for_tick("free") == "free"
    import services.mind_service as ms

    meta = {"type": "wakeup_tick", "kind": "free"}
    assert sched.event_timeout_for(meta) >= ms.wake_timeout_for("free") + ms.PACK_TIMEOUT_SECONDS


def test_free_is_a_reason_with_its_own_thread_window_and_bound():
    import services.mind_service as ms

    assert "free" in ms.REASONS and "free" in ms.WAKE_REASONS
    assert ms.thread_for("free", ms.MIND_CONVERSATION_ID) == ms.FREE_CONVERSATION_ID == "edward-free-time"
    assert ms.FREE_CONVERSATION_ID in ms.EDWARD_OWN_THREAD_IDS
    assert ms.FREE_CONVERSATION_ID not in ms.RETIRED_THREAD_IDS
    assert ms.history_chars_for("free", None) == ms.FREE_MAX_HISTORY_CHARS <= 32_000
    assert ms.wake_timeout_for("free") == ms.FREE_TIMEOUT_SECONDS
    assert "free" not in ms.RETRY_REASONS and not ms.moves_last_wake("free")


def test_free_time_reaches_people_only_with_the_guardrails_off(monkeypatch):
    import services.mind_service as ms

    def reach():
        v = ms.policy_values("free", timeout_s=ms.FREE_TIMEOUT_SECONDS)
        return v["owner_asked"], v["may_reach_people"], v["may_push"], v["reply_to"]

    assert reach() == (False, False, False, ())
    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")
    assert reach() == (False, True, True, ())


def test_the_free_policy_carries_its_room_into_turn_policy(monkeypatch):
    import services.mind_service as ms

    install_turn_policy(monkeypatch)
    p = ms.make_policy(ms.policy_values("free", timeout_s=ms.FREE_TIMEOUT_SECONDS))
    assert p.max_output_tokens == ms.FREE_MAX_OUTPUT_TOKENS


def test_free_time_has_real_room_now():
    """Free time has room to finish something."""
    import services.mind_service as ms

    v = ms.policy_values("free", timeout_s=ms.FREE_TIMEOUT_SECONDS)
    assert v["max_output_tokens"] == ms.FREE_MAX_OUTPUT_TOKENS >= 16_000
    assert "max_turn_usd" not in v


def test_only_free_time_caps_its_output():
    import services.mind_service as ms

    for reason in ("nightly", "speak", "self", "surfaces", "manual"):
        assert "max_output_tokens" not in ms.policy_values(reason, timeout_s=300), reason


def test_the_free_pack_carries_facts_not_asks():
    # The job is in the system prompt; the pack is what he knows — no free-time script, no "one line" close.
    from services.mind_service import render_pack
    from tests.test_mind_service import _pack

    text = render_pack(_pack(reason="free", now=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc)))
    low = text.lower()
    assert "[wake: free]" in low and "coming up" in low
    assert "this is your free time" not in low and "if you leave it, one line" not in low


@pytest.mark.integration
async def test_tell_owner_from_free_time_now_reaches_owner(clean_db, monkeypatch):
    # Free time may tell Ellis what it made or found (a note, or a push when it can't wait).
    from services import reach_service
    from services.call_purpose import purpose_scope

    with purpose_scope("mind:free"):
        out = await reach_service.tell_owner("Built you a little widget that maps your week — it's on your screen.",
                                           title="Week map")
    assert not out.startswith("Tool error:")
    assert "note" in out.lower() or "pushed" in out.lower()


@pytest.mark.integration
async def test_a_line_free_time_says_on_the_stage_is_never_spoken(clean_db):
    from services import screen_service
    from services.call_purpose import purpose_scope

    noon = datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc)
    with purpose_scope("mind:free"):
        out = await screen_service.say("Working on a map of your week.", aloud=True, now=noon)
    assert out["quiet"] is True and out["line"]["aloud"] is False


async def test_a_free_tick_that_fires_before_the_boot_cancelled_it_is_cancelled(monkeypatch):
    # A leftover 13:00 row never runs a wake.
    from services import scheduler_service as sched
    import services.mind_service as ms

    async def wake(reason, **kw):
        pytest.fail("a retired free tick must not wake the mind")

    cancelled = []

    async def cancel(event, why):
        cancelled.append((event.id, why))

    monkeypatch.setattr(ms, "wake", wake)
    monkeypatch.setattr(sched, "_cancel_retired", cancel)
    from types import SimpleNamespace

    ev = SimpleNamespace(id="free-1", event_metadata='{"type": "wakeup_tick", "kind": "free"}',
                         description="Free wake — the mind decides")
    await sched._execute_event(ev)
    assert cancelled == [("free-1", "free")]
