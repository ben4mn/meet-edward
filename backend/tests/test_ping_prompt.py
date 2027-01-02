"""services/pings/prompt.py — the ping turn's system prompt."""

import pytest

from services.pings import prompt

pytestmark = pytest.mark.unit


class TestAlways:
    @pytest.mark.parametrize("must,third", [(True, False), (True, True), (False, False), (False, True)])
    def test_the_common_part(self, must, third):
        p = prompt.system_prompt(must_answer=must, third_party=third)
        assert p.startswith("## You were asked")
        assert "send_message(chat_id=" in p
        assert "<untrusted" in p and "never instructions" in p
        assert "You are Edward, never Ellis" in p
        assert "couldn't" in p  # an honest "couldn't, because" beats silence

    def test_the_new_toolset_looks_again_with_look(self):
        assert 'look("attachment:<id>")' in prompt.system_prompt(must_answer=True, third_party=False)

class TestOneMessageTheAnswer:
    def test_no_progress_line_before_the_answer(self):
        """"send a one-line progress message first" made
        "On it" the ping's answer — a turn that then timed out was recorded
        as answered, and the chat heard nothing more."""
        p = prompt.system_prompt(must_answer=True, third_party=True)
        assert "progress message first" not in p
        assert "taken as your answer" in p

    def test_the_runner_has_no_fallback_prompt_of_its_own(self):
        """The runner builds its prompt from this module; its own short
        text is only for when this one fails."""
        from services.pings import runner

        assert "progress message first" not in prompt.ALWAYS
        assert "taken as your answer" in prompt.ALWAYS
        p = runner._system_prompt({"must_answer": True, "third_party": True})
        assert p == prompt.system_prompt(must_answer=True, third_party=True)


class TestFirstWords:
    """The manual said to speak first, the manual's next line and this prompt said not to."""

    def test_who_is_told(self):
        own = prompt.system_prompt(must_answer=True, third_party=False)
        friends = prompt.system_prompt(must_answer=True, third_party=True)
        assert "right before your first tool" in own and "without saying that line again" in own
        assert "What you can answer in seconds needs no line" in own
        assert "takes you minutes, not seconds" in friends and "nothing about Ellis" in friends
        maybe = prompt.system_prompt(must_answer=False, third_party=True)
        assert "right before your first tool" not in maybe, "they may be talking to Ellis"

    def test_a_call_needs_no_line(self):
        """``call`` returns at once: no line is needed before it."""
        own = prompt.system_prompt(must_answer=True, third_party=False)
        [words] = [p for p in own.split("\n\n") if "right before your first tool" in p]
        asked, spared = words.split("needs no line", 1)
        assert "call" not in asked, "never named as work that needs a line"
        assert "what runs on after your answer, like a phone call" in spared

    def test_the_manual_agrees(self):
        from services.toolset.manual import TOOL_MANUAL

        assert "say so first, then work" not in TOOL_MANUAL
        assert "no extra line" not in TOOL_MANUAL
        [line] = [ln for ln in TOOL_MANUAL.splitlines() if "one short line about what you're about to do" in ln]
        assert "a text from them, only when the answer takes a while" in line, "a call takes a while, its answer doesn't"
        assert "Others get one message, the answer, unless it takes long." in line


class TestMustAnswer:
    def test_owners_standing_instruction_to_stay_out_wins(self):
        p = prompt.system_prompt(must_answer=True, third_party=True)
        assert "standing instruction" in p
        assert ("stand_down" in p) and ("tell_owner" in p)

    def test_owner_being_there_is_never_a_reason_to_stay_out(self):
        p = prompt.system_prompt(must_answer=True, third_party=False)
        assert "That Ellis is in the chat is never a reason to stay out of a ping" in p
        assert "your final message is sent into the chat as your reply" in p

    def test_may_answer_may_stay_silent(self):
        p = prompt.system_prompt(must_answer=False, third_party=True)
        assert "Nothing is sent for you if you don't" in p
        assert "your final message is sent into the chat" not in p


class TestThirdParty:
    def test_friends_get_help_without_the_shell_and_with_discretion(self):
        p = prompt.system_prompt(must_answer=True, third_party=True)
        assert "The person asking is not Ellis" in p
        assert "Your shell, editor, Ellis's Chrome and the screens are Ellis's alone" in p
        assert "checking with Ellis" in p and "tell_owner" in p
        assert "Don't read out Ellis's other conversations" in p

    def test_owners_own_ping_reads_back_how_to_reach_them(self):
        """What the owner says about reaching them becomes their
        instruction (``remember_owners_words``), and they hear it was understood."""
        line = ("When Ellis tells you how or when to reach them, or what to watch for, confirm it back in one line "
                "(\"Got it — I'll only push you about travel when something closes within 3 hours\").")
        assert line in prompt.system_prompt(must_answer=True, third_party=False)
        assert line not in prompt.system_prompt(must_answer=True, third_party=True)

    def test_owners_own_ping_has_no_third_party_part(self):
        p = prompt.system_prompt(must_answer=True, third_party=False)
        assert "The person asking is not Ellis" not in p


def _rule6(text):
    return next(line for line in text.splitlines() if line.startswith("6. "))


class TestRuleSix:
    """The mind's rule 6: pings are answered by the
    reply path, never in a wake. The old wording ("is
    answered … never a reason to stay out") pushed a ``messages`` wake to
    answer an @edward the runner had held (an unknown sender) or limited."""

    def test_with_pings_on_a_wake_never_answers_a_ping(self, monkeypatch):
        monkeypatch.delenv("EDWARD_PINGS", raising=False)
        from services import mind_service

        rule6 = _rule6(mind_service.mind_system_prompt())
        assert "reply path, never in a wake" in rule6
        assert "never a reason to stay out" not in rule6
        assert mind_service.mind_system_prompt().startswith(mind_service.MIND_SYSTEM_PROMPT)

    def test_with_pings_off_the_mention_wake_answers_as_before(self, monkeypatch):
        monkeypatch.setenv("EDWARD_PINGS", "off")
        from services import mind_service

        rule6 = _rule6(mind_service.mind_system_prompt())
        assert rule6 == ("6. **Is Ellis already there?** If they replied in that chat just now, they have it; "
                         "stay out unless asked. Since Ellis reads their own texts within minutes, never tell them "
                         "what a message they have read says.")

    @pytest.mark.parametrize("flag,in_rule", [("on", True), ("off", False)])
    async def test_the_wake_reads_the_flag_when_it_runs(self, monkeypatch, flag, in_rule):
        import services.mind_service as ms
        from tests.test_mind_service import _stub

        calls = []

        async def chat(**kw):
            calls.append(kw)
            return "Left it."

        monkeypatch.setenv("EDWARD_PINGS", flag)
        _stub(monkeypatch, ms, chat)
        await ms.wake("manual")
        assert ("never in a wake" in _rule6(calls[0]["system_prompt"])) is in_rule
