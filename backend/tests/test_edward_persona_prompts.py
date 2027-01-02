"""Edward persona prompt contract."""

import pytest


# ---------------------------------------------------------------------------
# S1 — system prompt code default (live DB row is patched separately)
# ---------------------------------------------------------------------------


def test_system_prompt_default_is_the_generic_owner_voice():
    from models.schemas import DEFAULT_SYSTEM_PROMPT
    from services.database import SettingsModel

    default = SettingsModel.__table__.columns["system_prompt"].default.arg
    # one source of truth: the column default is the schema's default
    assert default == DEFAULT_SYSTEM_PROMPT
    assert "Routine Decisions" not in default, "corporate acronym prompt must be gone"
    # the owner is named through the {OWNER} placeholder, never a literal
    assert "{OWNER}" in default
    assert "dry, warm, first person, brief" in default
    assert "act first" in default.lower()
    # No tool it does not have.
    from models.schemas import Settings

    for text in (default, Settings.model_fields["system_prompt"].default):
        assert "schedule_event" not in text
    # persona_service's best line is absorbed here
    assert "fawn" in default or "moralize" in default


@pytest.mark.integration
async def test_a_saved_identity_prompt_names_the_tool_he_has(clean_db):
    """The live row is Ellis's own text: only the retired tool's name changes."""
    from services.database import SettingsModel, async_session, init_db

    async with async_session() as s:
        s.add(SettingsModel(id="default", system_prompt="Mine. Book it yourself via schedule_event, always."))
        await s.commit()
    await init_db()
    await init_db()
    async with async_session() as s:
        row = await s.get(SettingsModel, "default")
    assert row.system_prompt == "Mine. Book it yourself via schedule, always."


# ---------------------------------------------------------------------------
# S4 — the morning is a wake, not a briefing template
# ---------------------------------------------------------------------------


def test_morning_briefing_template_is_gone():
    from pathlib import Path

    assert not (Path(__file__).resolve().parents[1] / "services" / "proactive" / "morning_briefing.py").exists()
    from services.mind_service import MIND_SYSTEM_PROMPT

    assert "dry, warm, specific, brief" in MIND_SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# S5 — the mind: leaving it alone is a real outcome, and so is quiet initiative
# ---------------------------------------------------------------------------


def test_mind_prompt_encourages_quiet_initiative():
    from services.mind_service import MIND_SYSTEM_PROMPT

    # His job, not triage — doing nothing is a choice, not the default; he picks his next look.
    low = MIND_SYSTEM_PROMPT.lower()
    assert "## your job" in low
    assert "a choice, not the default" in low
    # He closes on a loop of his own — his choice of kind — not a bare wake_me.
    assert "loop of your own" in low and "your choice" in low and "intentions" in low


# ---------------------------------------------------------------------------
# S6 — dead persona_service is gone (its voice lives in S1/S2 now)
# ---------------------------------------------------------------------------


def test_persona_service_is_deleted():
    import importlib.util

    assert importlib.util.find_spec("services.persona_service") is None
