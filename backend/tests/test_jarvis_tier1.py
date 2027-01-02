"""Tier 1 "feel like Jarvis" changes.

Four character/cadence shifts that close the gap between Edward's
plumbing and the felt experience:

  Change 1 — Base system prompt rewritten as a character (dry+anchored
            Jarvis voice), not a CRM tagline.
  Change 2 — Active-chat gate flipped from suppress to interleave for
            escalated heartbeat events.
  Change 3 — Heartbeat briefing rendered as narrative via background LLM
            instead of a bullet list.
  Change 4 — schedule_event tool description encourages self-scheduling
            (Edward books his own follow-ups / recaps / nudges).

Each test is a focused contract guard — small enough that it stays green
as the surrounding code evolves, specific enough that a regression of the
"feel" change shows up here first.
"""

from __future__ import annotations


# ---------------------------------------------------------------------------
# Change 4 — schedule_event docstring encourages self-scheduling
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Change 1 — base persona is a character, not "helpful AI assistant"
# ---------------------------------------------------------------------------


def test_default_system_prompt_is_a_character_not_a_tagline():
    """The schema default for system_prompt must read as a persona
    addressed to the owner, not a generic helpful-assistant tagline.

    This is the single highest-leverage Tier 1 change. If the default
    reverts to the CRM tagline, Edward's voice flattens across every
    surface (chat, voice, scheduled events, heartbeat triage).
    """
    from models.schemas import Settings
    from services.owner import OWNER_TOKEN, owner_text

    default_prompt = Settings.model_fields["system_prompt"].default

    # Negative guards — the old tagline should be gone.
    forbidden = ["helpful AI assistant", "a tad cheeky"]
    for phrase in forbidden:
        assert phrase not in default_prompt, (
            f"default system prompt should no longer contain {phrase!r}"
        )

    # Positive guards — the persona is anchored to the owner and has a stance.
    # The default names the owner with the {OWNER} token, rendered at compose
    # time (so a name change needs no database edit); conftest names them Ellis.
    assert OWNER_TOKEN in default_prompt, "persona should name the principal user ({OWNER})"
    assert "Ellis" in owner_text(default_prompt), "the token renders as the owner's name"
    # Stance signals: at least one of these phrases that mark a Jarvis-like
    # posture should appear.
    stance_signals = ["act first", "anticipate", "colleague", "ambient", "without needing permission"]
    assert any(s.lower() in default_prompt.lower() for s in stance_signals), (
        "persona should include a stance signal (e.g. 'act first', 'anticipate')"
    )


# ---------------------------------------------------------------------------
# Change 3, reversed: the briefing is the bullets
# themselves. The Haiku synthesis cost ~3.2 s before the first model call on


async def test_briefing_is_the_bullets_with_no_model_call(monkeypatch):
    from datetime import datetime, timezone
    from services.heartbeat import heartbeat_service

    class _Event:
        def __init__(self, source, sender, summary, contact_name=None, status="noted"):
            self.id = f"evt_{sender}"
            self.source = source
            self.sender = sender
            self.contact_name = contact_name
            self.summary = summary
            self.triage_status = status
            self.created_at = datetime.now(timezone.utc)

    fake_events = [
        _Event("email", "tom@example.com", "Re: invoice — needs reply", contact_name="Tom"),
        _Event("calendar", None, "Lunch with Sara — 12:30"),
    ]

    async def _fake_fetch():
        return fake_events

    marked = []

    async def _fake_mark(event_ids):
        marked.append(list(event_ids))

    monkeypatch.setattr(heartbeat_service, "_fetch_briefing_events", _fake_fetch, raising=False)
    monkeypatch.setattr(heartbeat_service, "_mark_events_briefed", _fake_mark, raising=False)

    built = []

    def _no_llm(*_args, **_kwargs):
        built.append(_kwargs)  # The synthesis swallows errors, so record it
        raise AssertionError("the briefing must not call a model inside the turn")

    monkeypatch.setattr("services.llm_utils.build_background_llm", _no_llm, raising=False)

    briefing = await heartbeat_service.get_pending_briefing()

    assert briefing is not None
    assert "- [EMAIL] Tom: Re: invoice — needs reply" in briefing
    assert "- [CALENDAR] Lunch with Sara — 12:30" in briefing
    assert built == [], "no model is built for the briefing"
    assert marked == [["evt_tom@example.com", "evt_None"]]


# ---------------------------------------------------------------------------
# Change 2 — escalated events interleave into active chats instead of being
# suppressed
# ---------------------------------------------------------------------------
