"""Proactive replies into other people's threads."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from services import proactive_reply_service as prs

pytestmark = pytest.mark.integration


# --------------------------------------------------------------- doubles --

class FakeTurn:
    """The look says there is something; the turn ends on one scripted line."""

    def __init__(self, content="REPLY: haha fair", worth_it=True):
        self.content = content
        self.worth_it = worth_it
        self.looks = []
        self.calls = []
        self.rehearsals = []

    async def look(self, context):
        self.looks.append(context)
        return self.worth_it, "you know the answer" if self.worth_it else "they are only chatting"

    async def turn(self, context, c, *, rehearsal):
        self.calls.append(context)
        self.rehearsals.append(rehearsal)
        return self.content


class SendRecorder:
    def __init__(self, result=None):
        self.result = result if result is not None else {"success": True, "message_rowid": 42, "route": "chat"}
        self.calls = []

    async def __call__(self, chat, text):
        self.calls.append({"chat": chat, "text": text})
        return self.result


def _stub_model(monkeypatch, content="REPLY: haha fair", **kw):
    llm = FakeTurn(content, **kw)
    monkeypatch.setattr(prs, "_look", llm.look)
    monkeypatch.setattr(prs, "_turn", llm.turn)
    return llm


def _stub_send(monkeypatch, result=None):
    rec = SendRecorder(result)
    monkeypatch.setattr(prs, "_send_reply", rec)
    return rec


async def _new_noticing(*, chat="chat-crew", claim="the group is deciding where to grab lunch",
                        kind="unanswered", category="social", who=("Sam", "Dana"), sensitive=False):
    from services import noticing_service

    now = datetime.now(timezone.utc)
    nid = await noticing_service.add_noticing(
        kind=kind, claim=claim, category=category, chat_identifier=chat, who=who, sensitive=sensitive,
        suggested="none", sources=[{"ref": "hb:1", "chat": chat, "at": now.isoformat(), "from_me": False}])
    assert nid
    return nid


async def _ledger_rows(kind="proactive_reply"):
    from services.database import LedgerEventModel, async_session

    async with async_session() as s:
        return list((await s.execute(
            select(LedgerEventModel).where(LedgerEventModel.kind == kind)
            .order_by(LedgerEventModel.id))).scalars())


@pytest.fixture(autouse=True)
def _on_by_default(monkeypatch):
    # Most tests want the feature engaged; the off-test flips it back.
    monkeypatch.setenv(prs.MODE_ENV, "on")
    monkeypatch.delenv(prs.PER_CHAT_HOUR_ENV, raising=False)


# ------------------------------------------------------------- the flag --

def test_mode_defaults_off_and_rejects_junk(monkeypatch):
    monkeypatch.delenv(prs.MODE_ENV, raising=False)
    assert prs.mode() == "off"
    monkeypatch.setenv(prs.MODE_ENV, "SHADOW")
    assert prs.mode() == "shadow"
    monkeypatch.setenv(prs.MODE_ENV, "banana")
    assert prs.mode() == "off"


def test_per_chat_limit_default_and_override(monkeypatch):
    monkeypatch.delenv(prs.PER_CHAT_HOUR_ENV, raising=False)
    assert prs.per_chat_hourly_limit() == 1
    monkeypatch.setenv(prs.PER_CHAT_HOUR_ENV, "3")
    assert prs.per_chat_hourly_limit() == 3


# ----------------------------------------------------- the pure classifier --

@pytest.mark.parametrize("text,expected_prefix", [
    ("my grandpa passed away last night", "grief"),
    ("the funeral is on saturday", "grief"),
    ("she starts chemo next week", "health"),
    ("he's in the ICU", "health"),
    ("we broke up and I'm a mess", "conflict"),
    ("are you mad at me??", "conflict"),
    ("i want to kill myself", "self_harm"),
])
def test_sensitive_classifier_flags_hard_cases(text, expected_prefix):
    from services.push_safety_gate import classify_sensitive_thread_text

    cat = classify_sensitive_thread_text(text)
    assert cat and cat.split(".")[0] == expected_prefix


def test_sensitive_classifier_passes_ordinary_banter():
    from services.push_safety_gate import classify_sensitive_thread_text

    assert classify_sensitive_thread_text("lol who's bringing the chips to the party") is None


def test_screen_blocks_and_allows():
    base = dict(nid="n1", kind="unanswered", category="social", chat="chat-x", who=("Sam",))
    ctx = prs.ReplyContext(now=datetime.now(timezone.utc), per_chat_limit=1)
    # Fair game.
    ok = prs.screen(prs.Candidate(claim="where are we eating", sensitive=False, **base), ctx)
    assert ok.ok
    # Sensitive by text: advice for the draft, not a skip.
    grief = prs.screen(prs.Candidate(claim="his mom passed away", sensitive=False, **base), ctx)
    assert grief.ok and grief.sensitive_category
    # Rate limited.
    full = prs.ReplyContext(now=ctx.now, per_chat_limit=1, replies_last_hour=1)
    assert not prs.screen(prs.Candidate(claim="hi", sensitive=False, **base), full).ok


@pytest.mark.parametrize("kind", ["misstatement", "answerable"])
def test_screen_leaves_stand_in_kinds_to_their_own_path(kind):
    """A misstatement or an answerable question has its own, stricter path into the chat (the gate's
    stand-in rules and the speaker); a chime-in on the same noticing would be a second message."""
    c = prs.Candidate(nid="n1", kind=kind, category="social", chat="chat-x", who=("P.",),
                      claim="P. asked for the address", sensitive=False)
    s = prs.screen(c, prs.ReplyContext(now=datetime.now(timezone.utc), per_chat_limit=1))
    assert not s.ok and "stand-in" in s.reason


# ------------------------------------------------------------- off mode --

async def test_off_never_drafts_or_sends(clean_db, monkeypatch):
    monkeypatch.setenv(prs.MODE_ENV, "off")
    llm = _stub_model(monkeypatch)
    send = _stub_send(monkeypatch)
    nid = await _new_noticing()

    out = await prs.consider(nid)

    assert out is None
    assert llm.calls == []           # No model turn
    assert send.calls == []          # Nothing sent
    assert await _ledger_rows() == []  # Nothing recorded


# ----------------------------------------------------------- shadow mode --

async def test_shadow_drafts_logs_and_sends_nothing(clean_db, monkeypatch):
    monkeypatch.setenv(prs.MODE_ENV, "shadow")
    llm = _stub_model(monkeypatch, content="REPLY: taco truck on 5th never misses")
    send = _stub_send(monkeypatch)
    nid = await _new_noticing()

    out = await prs.consider(nid)

    assert out.outcome == "shadow"
    assert out.draft == "taco truck on 5th never misses"
    assert len(llm.calls) == 1       # The turn ran
    assert llm.rehearsals == [True]  # With every outward call recorded, not run
    assert send.calls == []          # But nothing was sent
    rows = await _ledger_rows()
    assert len(rows) == 1
    assert rows[0].outcome == "shadow"
    assert json.loads(rows[0].detail_json)["draft"] == "taco truck on 5th never misses"


# ------------------------------------- hard threads are advice --

@pytest.mark.parametrize("mode", ["shadow", "on"])
@pytest.mark.parametrize("kwargs", [
    {"claim": "Marcus said his dad passed away last night", "kind": "unanswered"},
    {"claim": "she starts chemo on monday, so scared", "kind": "unanswered"},
    {"claim": "these two are really going at it", "kind": "conflict"},
    {"claim": "where should we eat", "sensitive": True},
])
async def test_a_sensitive_thread_is_drafted_with_the_fact_in_front_of_him(clean_db, monkeypatch, mode, kwargs):
    monkeypatch.setenv(prs.MODE_ENV, mode)
    llm = _stub_model(monkeypatch, content="DECLINE: not the moment")
    send = _stub_send(monkeypatch)
    nid = await _new_noticing(**kwargs)

    out = await prs.consider(nid)

    assert out.outcome == "declined"
    assert len(llm.calls) == 1
    assert "Worth weighing" in llm.calls[0] and "Worth weighing" in llm.looks[0]
    assert send.calls == []


async def test_security_noticing_is_left_alone(clean_db, monkeypatch):
    llm = _stub_model(monkeypatch)
    send = _stub_send(monkeypatch)
    nid = await _new_noticing(kind="security", category="security", claim="a key was pasted in the chat")

    out = await prs.consider(nid)

    assert out.outcome == "skipped"
    assert llm.calls == [] and send.calls == []


# ------------------------------------------------ Ellis's stay-out stand-down --

async def test_stood_down_chat_is_off_limits(clean_db, monkeypatch):
    from services.database import ChatStanddownModel, async_session

    llm = _stub_model(monkeypatch)
    send = _stub_send(monkeypatch)
    async with async_session() as s:
        s.add(ChatStanddownModel(chat_identifier="chat-crew", requested_by="Ellis",
                                 expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
        await s.commit()
    nid = await _new_noticing(chat="chat-crew")

    out = await prs.consider(nid)

    assert out.outcome == "skipped"
    assert "stay out" in out.reason
    assert llm.calls == [] and send.calls == []


# -------------------------------------------------------- the rate limit --

async def test_per_chat_rate_limit_holds(clean_db, monkeypatch):
    monkeypatch.setenv(prs.MODE_ENV, "on")
    _stub_model(monkeypatch, content="REPLY: on it")
    send = _stub_send(monkeypatch)

    first = await prs.consider(await _new_noticing(chat="chat-crew", claim="what time are we meeting"))
    second = await prs.consider(await _new_noticing(chat="chat-crew", claim="and where again"))

    assert first.outcome == "sent"
    assert second.outcome == "skipped"
    assert "this hour" in second.reason
    assert len(send.calls) == 1      # The limit stopped the second send


# ----------------------------------------------------------- on: it sends --

async def test_on_sends_once_in_a_helpful_thread(clean_db, monkeypatch):
    monkeypatch.setenv(prs.MODE_ENV, "on")
    _stub_model(monkeypatch, content="REPLY: 7pm at the usual spot works for me")
    send = _stub_send(monkeypatch)
    nid = await _new_noticing(claim="trying to nail down a time for dinner")

    out = await prs.consider(nid)

    assert out.outcome == "sent"
    assert len(send.calls) == 1
    assert send.calls[0]["chat"] == "chat-crew"
    assert "7pm" in send.calls[0]["text"]
    rows = await _ledger_rows()
    assert len(rows) == 1 and rows[0].outcome == "sent"


async def test_on_logs_a_failed_send(clean_db, monkeypatch):
    monkeypatch.setenv(prs.MODE_ENV, "on")
    _stub_model(monkeypatch, content="REPLY: here you go")
    _stub_send(monkeypatch, result={"success": False, "error": "iMessage not available"})
    nid = await _new_noticing()

    out = await prs.consider(nid)

    assert out.outcome == "send_failed"
    rows = await _ledger_rows()
    assert len(rows) == 1 and rows[0].outcome == "send_failed"


# ------------------------------------------------------------- decline --

async def test_decline_records_and_sends_nothing(clean_db, monkeypatch):
    monkeypatch.setenv(prs.MODE_ENV, "on")
    _stub_model(monkeypatch, content="DECLINE: nothing useful to add here")
    send = _stub_send(monkeypatch)
    nid = await _new_noticing()

    out = await prs.consider(nid)

    assert out.outcome == "declined"
    assert send.calls == []
    rows = await _ledger_rows()
    assert len(rows) == 1 and rows[0].outcome == "declined"


def test_parse_draft_keeps_one_short_reply():
    reply, decline = prs.parse_draft('REPLY: "sure, 8 works"')
    assert reply == "sure, 8 works" and decline is None
    r2, d2 = prs.parse_draft("DECLINE: tense thread, staying out")
    assert r2 is None and d2 == "tense thread, staying out"
    long = prs.parse_draft("REPLY: " + "x " * 400)[0]
    assert len(long) <= prs.DRAFT_CHARS


# A noticing from email alone has no chat to reply in.

def _cand(chat=None, sources=()):
    return prs.Candidate(nid="n1", kind="deadline", category="money", claim="a domain renewal is due",
                         chat=chat, who=("Acme Hosting",), sensitive=False, sources=tuple(sources))


def test_an_email_noticing_says_it_came_from_email():
    ctx = prs.ReplyContext(now=datetime.now(timezone.utc))
    sc = prs.screen(_cand(sources=[{"ref": "hb:m1", "chat": None, "from_me": False}]), ctx)
    assert not sc.ok and sc.reason == "it came from email, not a chat"


# A cheap look first, then a whole turn with his tools.

async def test_most_noticings_stop_at_the_look(clean_db, monkeypatch):
    llm = _stub_model(monkeypatch, worth_it=False)
    send = _stub_send(monkeypatch)
    out = await prs.consider(await _new_noticing())
    assert out.outcome == "declined" and out.reason == "at first sight: they are only chatting"
    assert llm.calls == [] and send.calls == []


@pytest.mark.parametrize("said,worth", [
    ('{"worth_it": true, "what": "the game is at 7"}', True), ('{"worth_it": false, "what": "banter"}', False),
    ('{"worth_it": "yes"}', False), ("sure, chime in", False), ("", False), (TimeoutError(), False)])
async def test_an_unclear_look_stays_out(monkeypatch, said, worth):
    from services import mind_service

    async def look(system, message, *, purpose, timeout_s):
        assert system == prs.LOOK_PROMPT and purpose == "mind:reply-look"
        if isinstance(said, Exception):
            raise said
        return said

    monkeypatch.setattr(mind_service, "background_look", look)
    assert (await prs._look("the thread"))[0] is worth


@pytest.mark.parametrize("rehearsal", [True, False])
async def test_the_turn_has_his_tools_and_a_rehearsal_sends_nothing(clean_db, monkeypatch, rehearsal):
    from services import mind_service
    from services.graph import streaming

    seen = {}

    async def chat(**kw):
        seen.update(kw, locked=mind_service.thread_lock(prs.CONVERSATION_ID).locked())
        return "REPLY: ok"

    async def graph():
        return None

    monkeypatch.setattr(streaming, "chat_with_memory", chat)
    monkeypatch.setattr(mind_service, "_graph", graph)
    assert await prs._turn("the thread", _cand(chat="chat-x"), rehearsal=rehearsal) == "REPLY: ok"
    assert prs.CHIME_PROMPT in seen["system_prompt"] and seen["locked"] and seen["max_history_chars"] == 0
    policy = seen["policy"]
    assert policy.dry_run_outward is rehearsal and not policy.owner_asked
    assert prs.CONVERSATION_ID == mind_service.CHIME_CONVERSATION_ID in mind_service.EDWARD_OWN_THREAD_IDS


async def test_what_he_sent_there_himself_is_the_reply(clean_db, monkeypatch):
    from services.database import ImessageOutgoingSendModel, async_session

    _stub_model(monkeypatch)
    send = _stub_send(monkeypatch)

    async def turn(context, c, *, rehearsal):
        async with async_session() as s:
            s.add(ImessageOutgoingSendModel(chat_identifier=c.chat, text_hash="x", ok=True,
                                            sent_at=datetime.now(timezone.utc)))
            await s.commit()
        return "REPLY: sent them the photo"

    monkeypatch.setattr(prs, "_turn", turn)
    out = await prs.consider(await _new_noticing())
    assert out.outcome == "sent" and send.calls == []


@pytest.mark.parametrize("text", ["Sorry, I ran into an error.", "I looked it up and they close at 9.",
                                  "REPLY: x\nDECLINE: Ellis just answered", "REPLY:"])
def test_only_a_reply_line_is_ever_posted(text):
    assert prs.parse_draft(text)[0] is None


def test_work_before_the_line_is_not_part_of_it():
    assert prs.parse_draft("Checked their site.\n\nREPLY: they close at 9 tonight") == ("they close at 9 tonight", None)


def test_a_row_without_its_chat_takes_the_sources_chat():
    class Row:
        id = "n1"; kind = "conflict"; category = "work"; claim = "CI failed"; chat_identifier = None
        who_json = "[]"; sensitive = False
        sources_json = json.dumps([{"ref": "hb:m1", "chat": None, "from_me": False},
                                   {"ref": "hb:b1", "chat": "chat-parker", "from_me": True}])
    assert prs._candidate(Row()).chat == "chat-parker"


@pytest.mark.integration
async def test_a_chime_in_knows_what_he_did_in_that_chat_and_nothing_else(clean_db, monkeypatch):
    """He writes into a chat others read, so he starts from that chat's own lines."""
    from services import recent_self

    asked = []

    async def block(reader, **kw):
        asked.append(reader)
        return "What you did lately in this chat or with them, newest first:\n- Mon 1:00 pm · message to Crew"

    monkeypatch.setattr(recent_self, "recent_self_block", block)
    llm = _stub_model(monkeypatch)
    _stub_send(monkeypatch)
    await prs.consider(await _new_noticing(chat="chat-crew"))
    context = llm.calls[0]
    assert asked == ["chat-crew"]
    assert context.index("What you did lately in this chat") < context.index("Reply or decline.")
    assert "What you did lately" not in prs.CHIME_PROMPT + prs.LOOK_PROMPT, "the same bytes every time"
    assert "Reply or decline." not in llm.looks[0], "the look answers in its own shape"
