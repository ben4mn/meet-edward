"""Voice turns get a spoken-style system prompt."""


def test_voice_prompt_appends_spoken_guidance_once():
    from services.voice.prompt import VOICE_STYLE_PROMPT, voice_system_prompt

    base = "You are Edward."
    out = voice_system_prompt(base)
    assert out.startswith(base)
    assert VOICE_STYLE_PROMPT in out
    assert out.count(VOICE_STYLE_PROMPT) == 1
    assert voice_system_prompt(out).count(VOICE_STYLE_PROMPT) == 1
    assert "aloud" in VOICE_STYLE_PROMPT.lower()
    assert "markdown" in VOICE_STYLE_PROMPT.lower()
