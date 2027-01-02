"""T5: the per-turn system prompt carries only the context blocks that apply."""

from __future__ import annotations


def test_compose_always_carries_the_state_directive():
    """It is part of the shared static block: conditional, the block differed by whether this turn found
    a state document."""
    from services.graph.streaming import compose_system_prompt, STATE_DOCUMENT_DIRECTIVE

    assert STATE_DOCUMENT_DIRECTIVE in compose_system_prompt(base="You are Edward.")


def test_compose_drops_briefing_when_empty():
    from services.graph.streaming import compose_system_prompt

    out = compose_system_prompt(
        base="You are Edward.",
        memory_context="",
        briefing_context="",
        session_briefing_context="",
        time_context="",
    )
    # No "Recent Awareness" / briefing markers leaked into the prompt
    assert "Recent Awareness" not in out
    assert "While you were away" not in out


def test_compose_includes_base_and_time_always():
    from services.graph.streaming import compose_system_prompt

    out = compose_system_prompt(
        base="You are Edward.",
        memory_context="",
        briefing_context="",
        session_briefing_context="",
        time_context="\nCurrent date: 2026-05-05",
    )
    assert "You are Edward." in out
    assert "Current date: 2026-05-05" in out


def test_compose_has_no_engine_blocks():
    """The policy, preference and relationship blocks were engine
    output; the composer no longer takes them."""
    import inspect

    from services.graph.streaming import compose_system_prompt

    params = set(inspect.signature(compose_system_prompt).parameters)
    assert not params & {"policy_context", "preference_context", "relationship_context"}, params
    out = compose_system_prompt(base="You are Edward.")
    assert "Recent Awareness" not in out and "Preference Policies" not in out
