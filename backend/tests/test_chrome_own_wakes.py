"""Chrome in Edward's own turns and the household's, with
``EDWARD_OWN_INITIATIVE=free``; by default they wait for the owner to ask."""

from __future__ import annotations

import json

import pytest

from services.toolset import browsers as bt
from services.toolset import policy as P
from services.toolset._compat import ToolFailure

WAKE = P.TurnPolicy(source="mind", may_reach_people=True, may_push=True)
PING = P.TurnPolicy(source="ping", third_party=True, may_reach_people=True)
PULSE = P.TurnPolicy(source="pulse")
MENTION = P.TurnPolicy(source="mind", may_reach_people=True)
NONE = P.default_policy(None)
PURPOSE = "Kai asked Ellis on Friday for the venue's address before Saturday's party"

FORM = "https://www.dmv.example.gov/renewal/form"
MAIL = "https://mail.google.com/mail/u/0/#inbox?compose=new"


@pytest.fixture(autouse=True)
def _free(monkeypatch):
    monkeypatch.delenv("EDWARD_CHROME_OWN_WAKES", raising=False)
    monkeypatch.setenv("EDWARD_OWN_INITIATIVE", "free")
    monkeypatch.setenv("EDWARD_CHROME_HANDS", "on")


# ------------------------------------------------------------------ pure --

@pytest.mark.unit
def test_the_mode_reads_the_env_per_call(monkeypatch):
    assert P.chrome_own_wakes_mode() == "free"
    monkeypatch.setenv("EDWARD_CHROME_OWN_WAKES", "search_only")
    assert P.chrome_own_wakes_mode() == "search_only"
    monkeypatch.setenv("EDWARD_CHROME_OWN_WAKES", "bogus")
    assert P.chrome_own_wakes_mode() == "free"


@pytest.mark.unit
def test_the_free_set_is_free():
    for p in (WAKE, PULSE, MENTION, P.TurnPolicy(source="hub_voice"), P.TurnPolicy(source="scheduled_event")):
        assert P.own_wake_chrome_free(p), p
    for p in (PING, NONE, P.TurnPolicy(source="mind", third_party=True), P.TurnPolicy(source="twilio")):
        assert not P.own_wake_chrome_free(p), p


@pytest.mark.unit
def test_by_default_his_own_turns_wait_for_an_ask(monkeypatch):
    monkeypatch.delenv("EDWARD_OWN_INITIATIVE")
    for p in (WAKE, PULSE, P.default_policy("hub_voice")):
        assert not P.own_wake_chrome_free(p), p
    assert "acts as Ellis" in P.chrome_action_allowed("type", {"text": "x"}, WAKE, current_url=FORM)


@pytest.mark.unit
def test_a_wake_may_type_and_click_on_any_site():
    assert P.chrome_action_allowed("type", {"text": "Ellis Reed"}, WAKE, current_url=FORM) is None
    for label in ("Submit", "Confirm", "Accept", "Delete", "Unsubscribe", "Decline", "Archive", "Send", "Post"):
        assert P.chrome_action_allowed("click", {}, WAKE, current_url=FORM, element_text=label) is None, label
    assert P.chrome_action_allowed("type", {"text": "Hi Lisa"}, WAKE, current_url=MAIL) is None
    assert P.chrome_action_allowed("type", {"text": "Hi"}, WAKE) is None
    steps = {"steps": [{"action": "open", "url": MAIL}, {"action": "type", "text": "Hi"},
                       {"action": "click", "label": "Send"}, {"action": "type", "text": "more"}]}
    assert P.chrome_action_allowed("steps", steps, WAKE) is None


@pytest.mark.unit
@pytest.mark.parametrize("policy", [PING, NONE])
def test_other_turns_keep_todays_rails(policy):
    out = P.chrome_action_allowed("type", {"text": "x"}, policy, current_url=FORM)
    assert out and out.startswith("Tool error: typing into")
    assert P.chrome_action_allowed("click", {}, policy, current_url=FORM, element_text="Submit")


@pytest.mark.unit
def test_search_only_is_todays_rule(monkeypatch):
    monkeypatch.setenv("EDWARD_CHROME_OWN_WAKES", "search_only")
    assert P.chrome_action_allowed("type", {"text": "x"}, WAKE, current_url=FORM)
    assert P.chrome_action_allowed("click", {}, WAKE, current_url=FORM, element_text="Submit")
    assert P.chrome_action_allowed("type", {"text": "x"}, WAKE, current_url="https://www.kayak.com/flights") is None


@pytest.mark.unit
def test_payments_and_card_numbers_stay_refused():
    for label in ("Pay now", "Transfer $200"):
        assert P.chrome_action_allowed("click", {}, WAKE, current_url=FORM, element_text=label) == P.PAYMENT_REFUSAL
    assert P.chrome_action_allowed("type", {"text": "4111 1111 1111 1111"}, WAKE, current_url=FORM) == P.CARD_REFUSAL


@pytest.mark.unit
@pytest.mark.parametrize("url", ["https://mail.google.com/", "https://www.messenger.com/t/1", "https://x.com/home",
                                 "https://www.linkedin.com/messaging/", "https://web.whatsapp.com/",
                                 "https://app.slack.com/client/T1", "https://www.reddit.com/r/x/submit",
                                 "https://outlook.live.com/mail/0/"])
def test_messaging_hosts(url):
    assert P.is_messaging_page(url)


@pytest.mark.unit
@pytest.mark.parametrize("url", [FORM, "https://www.opentable.com/r/x", "https://mail.google.com.evil.example/"])
def test_not_messaging_hosts(url):
    assert not P.is_messaging_page(url)


# ------------------------------------------------------------- the tool --

@pytest.fixture
def chrome(monkeypatch):
    from services import browser_ext_service as bx
    from services import browser_hands as bh

    calls, url, recorded = [], [FORM], []
    labels = {1: "Full name", 2: "Send", 3: "Place order", 5: "Submit"}
    monkeypatch.setattr(bx, "connected", lambda: True)

    async def ref_label(ref, *, target=None):
        return labels.get(int(ref), "")

    async def current_url():
        return url[0]

    async def click(ref, *, target=None):
        calls.append(("click", ref))
        return {"tab_id": 7, "url": url[0], "title": "T"}

    async def type_text(text, *, ref=None, submit=True, target=None):
        calls.append(("type", text))
        return {"tab_id": 7, "url": url[0], "title": "T"}

    async def press_key(key, *, target=None):
        calls.append(("key", key))
        return {"tab_id": 7, "url": url[0], "title": "T"}

    async def run_steps(steps):
        calls.append(("steps", steps))
        return "1. ok"

    async def record_now(**kw):
        recorded.append(kw)
        return 1

    monkeypatch.setattr(bt, "_ref_label", ref_label)
    monkeypatch.setattr(bt, "_chrome_url", current_url)
    monkeypatch.setattr(bh, "click", click)
    monkeypatch.setattr(bh, "type_text", type_text)
    monkeypatch.setattr(bh, "press_key", press_key)
    monkeypatch.setattr(bh, "run_steps", run_steps)
    from services import event_ledger

    monkeypatch.setattr(event_ledger, "record_event_now", record_now)

    async def no_sends_yet():
        return 0
    monkeypatch.setattr(P, "proactive_sends_today", no_sends_yet)
    return calls, url, recorded


async def call(tool, **kw):
    return await tool.ainvoke(kw)


async def test_a_wake_fills_a_form_and_the_ledger_has_host_and_label_never_the_text(chrome):
    calls, url, recorded = chrome
    with P.policy_scope(WAKE):
        await call(bt.chrome, action="type", text="Ellis Reed, 1 Main St", ref=1)
        await call(bt.chrome, action="click", ref=5)
        await call(bt.chrome, action="key", key="Enter")
    assert ("type", "Ellis Reed, 1 Main St") in calls and ("click", 5) in calls and ("key", "Enter") in calls
    browser = [r for r in recorded if r["kind"] == "browser"]
    assert [r["detail"]["action"] for r in browser] == ["type", "click", "key"]
    assert all(r["detail"]["host"] == "www.dmv.example.gov" for r in browser)
    assert browser[0]["detail"]["label"] == "Full name" and browser[1]["detail"]["label"] == "Submit"
    assert "Ellis Reed" not in json.dumps(recorded)


async def test_a_message_through_a_page_is_ledgered_as_an_unprompted_send(chrome):
    calls, url, recorded = chrome
    url[0] = MAIL
    with P.policy_scope(WAKE):
        await call(bt.chrome, action="type", text="Hi Lisa", ref=1)
        await call(bt.chrome, action="click", ref=2, purpose=PURPOSE)
    assert ("type", "Hi Lisa") in calls and ("click", 2) in calls
    reach = [r for r in recorded if r["kind"] == "reach"]
    assert reach and reach[-1]["source"] == "purpose" and reach[-1]["reason"] == PURPOSE
    assert "Hi Lisa" not in json.dumps(recorded)


async def test_the_daily_breaker_applies_to_messages_through_a_page(chrome, monkeypatch):
    calls, url, recorded = chrome
    url[0] = MAIL

    async def many():
        return 99
    monkeypatch.setattr(P, "proactive_sends_today", many)
    with P.policy_scope(WAKE):
        with pytest.raises(ToolFailure, match="limit"):
            await call(bt.chrome, action="click", ref=2, purpose=PURPOSE)
    assert not calls


async def test_a_wake_neither_pays_nor_types_a_card_number(chrome):
    calls, url, recorded = chrome
    with P.policy_scope(WAKE):
        with pytest.raises(ToolFailure, match="card"):
            await call(bt.chrome, action="type", text="4111 1111 1111 1111", ref=1)
        with pytest.raises(ToolFailure, match="payment"):
            await call(bt.chrome, action="click", ref=3, purpose=PURPOSE)
    assert not calls


@pytest.mark.parametrize("policy", [PING])
async def test_a_friends_ping_keeps_todays_rails(chrome, policy):
    calls, url, recorded = chrome
    with P.policy_scope(policy):
        with pytest.raises(ToolFailure, match="acts as Ellis"):
            await call(bt.chrome, action="type", text="x", ref=1, purpose=PURPOSE)
        with pytest.raises(ToolFailure, match="acts as Ellis"):
            await call(bt.chrome, action="click", ref=5, purpose=PURPOSE)
    assert not calls and not recorded


async def test_steps_in_a_wake(chrome):
    calls, url, recorded = chrome
    steps = [{"action": "open", "url": FORM}, {"action": "type", "text": "60601", "ref": 1},
             {"action": "click", "ref": 5}]
    with P.policy_scope(WAKE):
        await call(bt.chrome, action="steps", steps=steps)
        more = steps + [{"action": "type", "text": "hello", "ref": 1}]
        await call(bt.chrome, action="steps", steps=more)
    assert sum(1 for c in calls if c[0] == "steps") == 2


async def test_search_only_restores_todays_rule_in_the_tool(chrome, monkeypatch):
    calls, url, recorded = chrome
    monkeypatch.setenv("EDWARD_CHROME_OWN_WAKES", "search_only")
    with P.policy_scope(WAKE):
        with pytest.raises(ToolFailure, match="acts as Ellis"):
            await call(bt.chrome, action="type", text="x", ref=1)
    assert not calls


async def test_steps_that_fail_partway_still_ledger_the_steps_that_ran(chrome, monkeypatch):
    calls, url, recorded = chrome
    from services import browser_hands as bh

    async def run_steps(steps):
        calls.append(("steps", steps))
        return ("1. open https://www.dmv.example.gov/renewal/form — T\n2. type '60601' — T\n"
                "3. click failed: the element is gone\n(1 later step not run)")

    monkeypatch.setattr(bh, "run_steps", run_steps)
    steps = [{"action": "open", "url": FORM}, {"action": "type", "text": "60601", "ref": 1},
             {"action": "click", "ref": 5}, {"action": "type", "text": "more", "ref": 1}]
    with P.policy_scope(WAKE):
        with pytest.raises(ToolFailure, match="failed"):
            await call(bt.chrome, action="steps", steps=steps, purpose=PURPOSE)
    browser = [r for r in recorded if r["kind"] == "browser"]
    assert [r["detail"]["action"] for r in browser] == ["type"]
    assert "60601" not in json.dumps(recorded)
