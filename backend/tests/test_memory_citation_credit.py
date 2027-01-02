"""Use is what the answer drew on, not what was shown."""

from __future__ import annotations

import uuid

import pytest


def _m(content, mid=None):
    from services.memory_service import Memory

    return Memory(id=mid or str(uuid.uuid4()), content=content, memory_type="fact", importance=0.5)


# ---------------------------------------------------------------------------
# cited_memory_ids (pure)
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_an_answer_that_uses_the_memory_cites_it():
    from services.memory_service import cited_memory_ids

    salmon = _m("Biscuit eats grain-free salmon kibble twice a day", "m-food")
    vet = _m("Biscuit's vet is Dr. Alvarez at Riverside Animal Clinic", "m-vet")
    answer = "Biscuit gets grain-free salmon kibble, twice a day."
    assert cited_memory_ids(answer, [salmon, vet], prompt="what does the dog eat?") == ["m-food"]


@pytest.mark.unit
def test_echoing_owners_own_words_is_not_a_citation():
    from services.memory_service import cited_memory_ids

    salmon = _m("Biscuit eats grain-free salmon kibble twice a day", "m-food")
    prompt = "Remember that Biscuit eats grain-free salmon kibble twice a day"
    answer = "Got it: Biscuit eats grain-free salmon kibble twice a day."
    assert cited_memory_ids(answer, [salmon], prompt=prompt) == []


@pytest.mark.unit
def test_an_unrelated_answer_cites_nothing():
    from services.memory_service import cited_memory_ids

    stale = _m("On July 18-20, 2026, Rowan and Ellis repainted the guest bedroom a pale green", "m-old")
    assert cited_memory_ids("The weather tomorrow is sunny, high of 78.", [stale], prompt="weather?") == []


@pytest.mark.unit
def test_one_shared_word_is_not_enough_and_names_do_not_count():
    from services.memory_service import cited_memory_ids

    m = _m("Ellis and Edward agreed the Springfield marathon training starts in October", "m-run")
    assert cited_memory_ids("Ellis, Edward here — October it is.", [m], prompt="hi") == []


@pytest.mark.unit
def test_a_long_memory_needs_more_than_two_words():
    from services.memory_service import CITATION_MAX_REQUIRED_WORDS, cited_memory_ids

    m = _m("Sprinkle Shed reminders on June 3, June 17 and September 9 go to the family group chat "
           "with the pickup address, the order total, the flavors and the coupon code", "m-long")
    assert cited_memory_ids("I'll send the family group the reminder.", [m], prompt="hi") == []
    assert CITATION_MAX_REQUIRED_WORDS >= 3


@pytest.mark.unit
@pytest.mark.parametrize("answer", [
    "You and Rowan have the Pine Valley trip in July 2026 — nothing else on the calendar.",
    "Rowan is coming over in July.",
    "Your 2026 July plans: Rowan visiting.",
    "Rowan's Wednesday, July 8 plans are set for 2026.",
])
def test_a_month_a_year_and_a_name_are_not_a_citation(answer):
    """The audit's own stale row was "cited"
    by any answer naming Rowan and a month — july, 2026 and rowan were
    three of its eight words. Dated episodes and a frequently named person
    are exactly the rows that climbed by display."""
    from services.memory_service import cited_memory_ids

    stale = _m("On July 18-20, 2026, Rowan and Ellis repainted the guest bedroom a pale green", "m-old")
    assert cited_memory_ids(answer, [stale], prompt="whats coming up?") == []


@pytest.mark.unit
def test_an_answer_that_uses_a_dated_memory_still_cites_it():
    from services.memory_service import cited_memory_ids

    stale = _m("On July 18-20, 2026, Rowan and Ellis repainted the guest bedroom a pale green", "m-old")
    answer = "In July you and Rowan repainted the guest bedroom."
    assert cited_memory_ids(answer, [stale], prompt="anything I should know?") == ["m-old"]


@pytest.mark.unit
def test_empty_inputs_are_safe():
    from services.memory_service import cited_memory_ids

    assert cited_memory_ids("", [_m("Biscuit eats salmon")], prompt="") == []
    assert cited_memory_ids("anything", [], prompt="") == []


# ---------------------------------------------------------------------------
# The display hook inside a turn credits nothing
# ---------------------------------------------------------------------------


async def _seed(*contents):
    from services import database, memory_service
    from services.database import MemoryModel

    ids = []
    async with database.async_session() as s:
        for c in contents:
            mid = str(uuid.uuid4())
            s.add(MemoryModel(id=mid, content=c, embedding=memory_service.get_embedding(c), memory_type="fact",
                              importance=0.5, source_type="user_stated", confidence=0.9))
            ids.append(mid)
        await s.commit()
    return ids


async def _used(mid):
    from services import database
    from services.database import MemoryModel

    async with database.async_session() as s:
        row = await s.get(MemoryModel, mid)
        return row.used_count, row.last_used_at


def _turn(source="chat"):
    from services import turn_ledger

    rec = turn_ledger.TurnRecord.start(conversation_id="c-1", source=source, model=None)
    return rec, turn_ledger._current.set(rec)


@pytest.mark.integration
async def test_entering_a_turns_context_is_use_but_not_a_citation(clean_db):
    """``last_used_at`` means the memory reached a turn's final context."""
    from services import memory_service, turn_ledger

    (mid,) = await _seed("Biscuit eats grain-free salmon kibble twice a day")
    rec, token = _turn()
    try:
        await memory_service.mark_memories_used([mid])
    finally:
        turn_ledger._current.reset(token)
    used, at = await _used(mid)
    assert used == 0, "shown is not cited"
    assert at is not None, "shown in the final context is used"


async def _seed_own(content, origin):
    from services import database, memory_service
    from services.database import MemoryModel

    mid = str(uuid.uuid4())
    async with database.async_session() as s:
        s.add(MemoryModel(id=mid, content=content, embedding=memory_service.get_embedding(content),
                          memory_type="context", importance=0.5, source_type="inferred", confidence=0.6,
                          origin=origin, about="self"))
        await s.commit()
    return mid


@pytest.mark.integration
@pytest.mark.parametrize("source", ["mind", "pulse", "scheduled_event"])
async def test_his_own_words_in_his_own_turn_are_an_echo_not_a_use(clean_db, source):
    """A wake's query is his own pack; his own thoughts coming back to him keep nothing alive."""
    from services import memory_service, turn_ledger

    thought = await _seed_own("I am watching the ACME price for a dip below 120", "thought")
    did = await _seed_own("Sent Parker the Friday plan", "did")
    (fact,) = await _seed("Cricket eats grain-free salmon kibble twice a day")
    rec, token = _turn(source)
    try:
        await memory_service.mark_memories_used([thought, did, fact])
    finally:
        turn_ledger._current.reset(token)
    assert (await _used(thought))[1] is None
    assert (await _used(did))[1] is None
    assert (await _used(fact))[1] is not None


@pytest.mark.integration
async def test_his_own_thought_in_owners_turn_is_used(clean_db):
    from services import memory_service, turn_ledger

    thought = await _seed_own("I am watching the ACME price for a dip below 120", "thought")
    rec, token = _turn("chat")
    try:
        await memory_service.mark_memories_used([thought])
    finally:
        turn_ledger._current.reset(token)
    assert (await _used(thought))[1] is not None


@pytest.mark.integration
async def test_extraction_credits_only_what_the_answer_drew_on(clean_db, monkeypatch):
    from services import memory_service, turn_ledger

    food, vet = await _seed("Biscuit eats grain-free salmon kibble twice a day",
                            "Biscuit's vet is Dr. Alvarez at Riverside Animal Clinic")

    class _L:
        async def ainvoke(self, messages):
            class R:
                content = "[]"

            return R()

    monkeypatch.setattr(memory_service, "build_background_llm", lambda **kw: _L())
    retrieved = [memory_service.Memory(id=food, content="Biscuit eats grain-free salmon kibble twice a day",
                                       memory_type="fact", importance=0.5),
                 memory_service.Memory(id=vet, content="Biscuit's vet is Dr. Alvarez at Riverside Animal Clinic",
                                       memory_type="fact", importance=0.5)]
    rec, token = _turn()
    try:
        await memory_service.mark_memories_used([food, vet])  # what streaming does at prompt time
        await memory_service.extract_and_store_memories(
            messages=[{"role": "human", "content": "what should I feed the dog tonight?"},
                      {"role": "assistant", "content": "Grain-free salmon kibble, same as every day."}],
            conversation_id="c-1",
            existing_memories=retrieved,
        )
    finally:
        turn_ledger._current.reset(token)
    used_food, at_food = await _used(food)
    used_vet, at_vet = await _used(vet)
    assert (used_food, used_vet) == (1, 0)
    # Both were in the final context, so both were used; only the food row was cited.
    assert at_food is not None and at_vet is not None


@pytest.mark.integration
async def test_a_memory_that_was_not_shown_is_not_credited(clean_db, monkeypatch):
    """When the turn recorded what it showed, only those can be cited."""
    from services import memory_service, turn_ledger

    (food,) = await _seed("Biscuit eats grain-free salmon kibble twice a day")

    class _L:
        async def ainvoke(self, messages):
            class R:
                content = "[]"

            return R()

    monkeypatch.setattr(memory_service, "build_background_llm", lambda **kw: _L())
    rec, token = _turn()
    try:
        await memory_service.mark_memories_used([str(uuid.uuid4())])  # something else was shown
        await memory_service.extract_and_store_memories(
            messages=[{"role": "human", "content": "dinner for the dog?"},
                      {"role": "assistant", "content": "Grain-free salmon kibble."}],
            conversation_id="c-1",
            existing_memories=[memory_service.Memory(id=food, content="Biscuit eats grain-free salmon kibble twice "
                                                     "a day", memory_type="fact", importance=0.5)],
        )
    finally:
        turn_ledger._current.reset(token)
    assert (await _used(food))[0] == 0


# ---------------------------------------------------------------------------
# What he DID with a memory is use, and a pack is never an echo
#


@pytest.mark.unit
def test_what_he_did_with_a_memory_is_use_even_when_the_pack_carried_it():
    from services.memory_service import cited_memory_ids

    vet = _m("Cricket's vet is Dr. Alvarez at Riverside Animal Clinic", "m-vet")
    # The pack the wake was handed: it renders the memory into itself.
    pack = ("[WAKE: self] Sunday 9:00 am. What you know that lasts: "
            "Cricket's vet is Dr. Alvarez at Riverside Animal Clinic")
    # He said almost nothing — but he looked the clinic up.
    answer = "Booked it."
    acted = 'web_search {"query": "Riverside Animal Clinic Alvarez hours"}'
    assert cited_memory_ids(answer, [vet], prompt=pack) == []
    assert cited_memory_ids(answer, [vet], prompt=pack, acted=acted, own_prompt=True) == ["m-vet"]
    # Without own_prompt the pack is treated as someone's words and the echo subtraction still swallows it —
    # the caller has to say whose words it is.
    assert cited_memory_ids(answer, [vet], prompt=pack, acted=acted) == []


@pytest.mark.unit
def test_a_paraphrase_of_the_pack_is_still_not_a_citation():
    from services.memory_service import cited_memory_ids

    vet = _m("Cricket's vet is Dr. Alvarez at Riverside Animal Clinic", "m-vet")
    pack = "What you know that lasts: Cricket's vet is Dr. Alvarez at Riverside Animal Clinic"
    answer = "Cricket's vet is Dr. Alvarez at Riverside Animal Clinic; nothing to do about it tonight."
    assert cited_memory_ids(answer, [vet], prompt=pack, acted="", own_prompt=True) == []


@pytest.mark.unit
def test_owners_own_words_are_still_not_a_citation_when_tools_ran():
    from services.memory_service import cited_memory_ids

    salmon = _m("Cricket eats grain-free salmon kibble twice a day", "m-food")
    prompt = "Remember that Cricket eats grain-free salmon kibble twice a day"
    answer = "Got it."
    # A tool call that only repeats Ellis's own sentence is not evidence either.
    acted = 'memory {"action": "remember", "content": "Cricket eats grain-free salmon kibble twice a day"}'
    assert cited_memory_ids(answer, [salmon], prompt=prompt, acted=acted) == []
    assert cited_memory_ids(answer, [salmon], prompt=prompt, acted=acted, own_prompt=False) == []


@pytest.mark.unit
def test_the_answer_side_collects_the_turns_tool_calls():
    from services.memory_service import _answer_and_prompt

    messages = [
        {"role": "human", "content": "anything on the lamp?"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"name": "browser", "args": {"action": "open", "url": "https://marketplace/mirror"}},
        ]},
        {"role": "assistant", "content": "Still $700."},
    ]
    answer, prompt, acted = _answer_and_prompt(messages)
    assert "Still $700." in answer
    assert prompt == "anything on the lamp?"
    assert "marketplace/mirror" in acted
    assert "browser" in acted


@pytest.mark.unit
async def test_a_failed_context_stamp_never_raises(monkeypatch):
    """The stamp runs as a fire-and-forget task beside every turn: a lock conflict or a dropped
    connection there is logged, never a raised task nor a lost note of what was shown."""
    from services import memory_service, turn_ledger

    class _Boom:
        async def __aenter__(self):
            raise RuntimeError("deadlock detected")

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(memory_service, "async_session", lambda: _Boom())
    rec, token = _turn("chat")
    try:
        assert await memory_service.mark_memories_used(["m-1", "m-2"]) == 0
    finally:
        turn_ledger._current.reset(token)
