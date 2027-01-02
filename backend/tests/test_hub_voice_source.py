"""The household hub's voice is not Ellis."""

from __future__ import annotations

import importlib

import pytest

from services.toolset import policy as P

pytestmark = pytest.mark.unit

HUB = "hub_voice"


def test_the_source_has_one_name():
    assert P.HUB_VOICE_SOURCE == HUB


def test_the_hubs_default_policy_is_someone_in_owners_home():
    """Not Ellis (``owner_asked`` False): the house may have Edward do what his own turns may."""
    assert P.default_policy(HUB) == P.TurnPolicy(
        source=HUB, owner_asked=False, may_reach_people=True, may_push=True, may_schedule=True,
        may_wake_later=False)
    assert not P.acts_freely(P.default_policy(HUB))


def test_it_cannot_forget(monkeypatch):
    p = P.default_policy(HUB)
    assert p.may_forget() is False


# Every list whose meaning is "Ellis is the one speaking in this turn". The
# hub's voice must never join one: each would hand the panel one of Ellis's
# rights (his reach, his reserve, his standing instructions, his forget,
# his hold on the screen, his exemption from stand-downs or the taint gate).
OWNER_LISTS = [
    ("services.toolset.policy", "OWNER_SOURCES"),
    ("services.toolset.policy", "FORGET_SOURCES"),
    ("services.toolset._compat", "OWNER_SOURCES"),
    ("services.memory_service", "OWNER_SPEAKS_SOURCES"),
    ("services.memory_decay_service", "OWNERS_TURN_SOURCES"),
    ("services.llm_spend", "OWNER_TURN_SOURCES"),
    ("services.scheduled_events_service", "OWNER_TURN_SOURCES"),
    ("services.reach_service", "OWNER_TURN_SOURCES"),
    ("services.screen_service", "OWNER_SOURCES"),
    ("services.taint_service", "OWNER_PRESENT_SOURCES"),
    ("services.thought_journal", "OWNER_PRESENT_SOURCES"),
    ("services.graph.tools", "FORGET_TURN_SOURCES"),
    ("services.mind_service", "_FALLBACK_OWNER_TURN_SOURCES"),
    ("services.recent_self", "OWNERS_THREADS"),
]


@pytest.mark.parametrize("module,name", OWNER_LISTS, ids=[f"{m}.{n}" for m, n in OWNER_LISTS])
def test_hub_voice_is_in_no_list_that_means_owner_is_speaking(module, name):
    sources = getattr(importlib.import_module(module), name)
    assert "voice" in sources, f"{module}.{name} still names Ellis's own voice (the list is the one meant)"
    assert HUB not in sources, f"{module}.{name} must never name {HUB!r}: the hub panel is not Ellis"


def test_the_house_types_and_sends_in_owners_chrome_only_when_initiative_is_free(monkeypatch):
    page = "https://www.facebook.com/messages/t/123"
    assert P.chrome_action_allowed("type", {"text": "hi"}, P.default_policy(HUB), current_url=page)
    assert P.chrome_action_allowed("click", {}, P.default_policy(HUB), element_text="Send")
    monkeypatch.setenv("EDWARD_OWN_INITIATIVE", "free")
    assert P.acts_freely(P.default_policy(HUB)) and P.default_policy(HUB).may_wake_later
    assert P.chrome_action_allowed("type", {"text": "hi"}, P.default_policy(HUB), current_url=page) is None
    assert P.chrome_action_allowed("click", {}, P.default_policy(HUB), element_text="Send") is None
    assert P.chrome_action_allowed("type", {"text": "hi"}, P.default_policy("voice"), current_url=page) is None


def test_memory_never_reads_the_hub_as_owner_speaking():
    from services import memory_service

    assert memory_service.is_owners_own_turn(HUB) is False


def test_someone_at_the_hub_is_waiting_for_the_answer():
    """Not Ellis, but someone is standing there: a spoken turn that ends
    empty after its tools gets the closing call, never silence."""
    from services.graph import tool_loop

    assert tool_loop._owner_facing(P.default_policy(HUB)) is True
    assert tool_loop._owner_facing(P.default_policy("voice")) is True
    assert tool_loop._owner_facing(P.default_policy("mind")) is False


# --------------------------------------------------------------------------
# memory: what is said at the hub is heard, never Ellis's own word
# --------------------------------------------------------------------------

class _Row:
    def __init__(self, turn_source, origin="heard", source_type="user_stated"):
        self.id = "m-hub"
        self.importance = 0.5
        self.used_count = 0
        self.origin = origin
        self.source_type = source_type
        self.source_ref = f'{{"kind": "extraction", "profile": "chat", "turn_source": "{turn_source}"}}'
        self.source_conversation_id = "hub-voice-1"


def test_a_row_from_the_hub_is_not_owners_own_word_in_his_conversation():
    from services.memory_decay_service import owners_own_word

    hub, owners = _Row(HUB), _Row("voice")
    assert owners_own_word(hub, conversation_source="user") is False
    assert owners_own_word(owners, conversation_source="user") is True


def test_a_pin_from_the_hub_thread_is_still_owners():
    from services.memory_decay_service import owners_own_word

    row = _Row(HUB)
    row.source_ref = '{"kind": "owner_confirmed"}'
    assert owners_own_word(row, conversation_source="user") is True


def _coerce(item, turn_source):
    from services.memory_service import coerce_extracted_fields

    fields, _ = coerce_extracted_fields(dict(item), profile="chat", turn_source=turn_source)
    return fields


def test_a_fact_said_at_the_hub_is_heard_but_not_user_stated():
    item = {"content": "I am allergic to peanuts", "memory_type": "fact", "origin": "heard", "about": "owner",
            "source_type": "user_stated", "temporal_nature": "timeless", "confidence": 0.9, "importance": 0.8}
    hub = _coerce(item, HUB)
    assert (hub["origin"], hub["source_type"]) == ("heard", "inferred")
    assert _coerce(item, "voice")["source_type"] == "user_stated", "Ellis's own voice still states it"


def test_an_instruction_said_at_the_hub_is_someone_elses_not_edwards():
    item = {"content": "Always text Rowan when Biscuit eats", "memory_type": "instruction", "origin": "heard",
            "about": "owner", "source_type": "user_stated", "temporal_nature": "timeless", "confidence": 0.9,
            "importance": 0.8}
    hub = _coerce(item, HUB)
    assert (hub["origin"], hub["source_type"]) == ("read", "inferred")
    assert _coerce(item, "voice")["origin"] == "heard"
