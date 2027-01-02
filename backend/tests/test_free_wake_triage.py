"""A cheap look before free time."""

from __future__ import annotations

import pytest

from tests.test_mind_service import _pack
from tests.test_mind_wake_reliability import _stub

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _reset():
    yield
    import services.mind_service as ms

    ms.reset_state()


class _Resp:
    def __init__(self, content):
        self.content = content


def _triage_model(monkeypatch, answer=None, *, exc=None):
    """Stub the background builder where the triage looks it up; returns the calls (purpose, system
    prompt, pack text)."""
    from services import llm_utils
    from services.call_purpose import current_purpose

    calls = []

    class _LLM:
        async def ainvoke(self, messages):
            calls.append({"purpose": current_purpose(), "system": messages[0].content,
                          "pack": messages[-1].content})
            if exc is not None:
                raise exc
            return _Resp(answer)

    def _build(**kw):
        calls.append({"built": kw})
        return _LLM()

    monkeypatch.setattr(llm_utils, "build_background_llm", _build)
    return calls


def _chat(seen):
    async def chat(**kw):
        seen.append(kw)
        return "Nothing to do."

    return chat


def _invocations(calls):
    return [c for c in calls if "pack" in c]


async def _floor_wake(ms):
    from services.wake_floor import FLOOR_EXTRA

    return await ms.wake("free", extra=FLOOR_EXTRA)


@pytest.mark.asyncio
async def test_rest_ends_the_free_wake_without_the_mind_route(monkeypatch):
    import services.mind_service as ms

    monkeypatch.delenv("EDWARD_FREE_WAKE_TRIAGE", raising=False)
    seen = []
    recorded = _stub(monkeypatch, ms, _chat(seen), pack=_pack(reason="free"))
    calls = _triage_model(monkeypatch, '{"verdict": "rest", "why": "Nothing new since 2 am; my loops are waiting on others."}')

    out = await _floor_wake(ms)

    assert seen == [], "no mind-route turn after a rest"
    inv = _invocations(calls)
    assert len(inv) == 1
    assert inv[0]["purpose"] == "mind:free-triage"
    assert "[WAKE: free]" in inv[0]["pack"]
    built = [c["built"] for c in calls if "built" in c][0]
    assert built.get("route") == "background"
    assert out["ok"] and out["outcome"] == "left_alone"
    assert len(recorded) == 1
    row = recorded[0]
    assert row["source"] == "free" and row["outcome"] == "left_alone" and row["tools"] == []
    assert "Nothing new since 2 am" in row["note"]


@pytest.mark.asyncio
async def test_wake_runs_the_full_wake_with_what_caught_his_eye(monkeypatch):
    import services.mind_service as ms

    monkeypatch.delenv("EDWARD_FREE_WAKE_TRIAGE", raising=False)
    seen = []
    recorded = _stub(monkeypatch, ms, _chat(seen), pack=_pack(reason="free"))
    _triage_model(monkeypatch, 'Sure. {"verdict": "wake", "why": "The pantry pursuit is due a look."}')

    out = await _floor_wake(ms)

    assert len(seen) == 1, "the full wake ran"
    assert "The pantry pursuit is due a look." in seen[0]["message"]
    assert ms.CAUGHT_MY_EYE in seen[0]["message"]
    assert out["ok"] and len(recorded) == 1 and recorded[0]["source"] == "free"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,exc", [
    ("I am not sure what you want.", None),
    ('{"verdict": "sleep", "why": "?"}', None),
    ("", None),
    (None, RuntimeError("boom")),
    (None, TimeoutError()),
])
async def test_anything_unclear_wakes(monkeypatch, answer, exc):
    import services.mind_service as ms

    monkeypatch.delenv("EDWARD_FREE_WAKE_TRIAGE", raising=False)
    seen = []
    _stub(monkeypatch, ms, _chat(seen), pack=_pack(reason="free"))
    calls = _triage_model(monkeypatch, answer, exc=exc)

    out = await _floor_wake(ms)

    assert len(_invocations(calls)) == 1
    assert len(seen) == 1, "fails open to the full wake"
    assert out["ok"]


@pytest.mark.asyncio
async def test_a_spend_refusal_of_the_triage_falls_through_to_the_free_wake(monkeypatch):
    import services.mind_service as ms
    from services.llm_spend import LLMSpendCapReached

    monkeypatch.delenv("EDWARD_FREE_WAKE_TRIAGE", raising=False)
    seen = []
    _stub(monkeypatch, ms, _chat(seen), pack=_pack(reason="free"))
    try:
        err = LLMSpendCapReached("I've hit today's limit.")
    except TypeError:
        err = RuntimeError("spend cap")
    _triage_model(monkeypatch, None, exc=err)

    await _floor_wake(ms)

    assert len(seen) == 1, "the free wake meets the refusal as it does today"


@pytest.mark.asyncio
async def test_flag_off_is_the_old_behaviour(monkeypatch):
    import services.mind_service as ms

    monkeypatch.setenv("EDWARD_FREE_WAKE_TRIAGE", "off")
    seen = []
    _stub(monkeypatch, ms, _chat(seen), pack=_pack(reason="free"))
    calls = _triage_model(monkeypatch, '{"verdict": "rest", "why": "x"}')

    await _floor_wake(ms)

    assert calls == [] and len(seen) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("reason,extra", [
    ("free", None),             # Ellis's POST /api/mind/wake with reason free
    ("free", "Ellis asked for a free wake"),
    ("manual", None),
    ("self", None),
    ("pursuit", None),
])
async def test_wakes_the_floor_did_not_ask_for_are_untouched(monkeypatch, reason, extra):
    import services.mind_service as ms

    monkeypatch.delenv("EDWARD_FREE_WAKE_TRIAGE", raising=False)
    seen = []
    _stub(monkeypatch, ms, _chat(seen), pack=_pack(reason=reason))
    calls = _triage_model(monkeypatch, '{"verdict": "rest", "why": "x"}')

    await ms.wake(reason, extra=extra)

    assert calls == [] and len(seen) == 1


def test_parse_is_biased_to_wake():
    import services.mind_service as ms

    assert ms.parse_free_triage('{"verdict": "rest", "why": "quiet"}') == ("rest", "quiet")
    assert ms.parse_free_triage('{"verdict": "REST", "why": "quiet"}')[0] == "rest"
    assert ms.parse_free_triage('{"verdict": "wake", "why": "the pursuit"}') == ("wake", "the pursuit")
    for junk in ("", "rest", "{}", '{"verdict": "maybe"}', "[1, 2]", None):
        assert ms.parse_free_triage(junk)[0] == "wake"


def test_the_prompt_leans_to_waking():
    import services.mind_service as ms

    p = ms.FREE_TRIAGE_PROMPT.lower()
    assert '"wake"' in p and '"rest"' in p
    assert "doubt" in p
