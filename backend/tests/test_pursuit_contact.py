"""With the guard rails on, a wake may write to somebody for a pursuit the owner asked for, and only
for that (``pursuit_links.on_owners_errand``)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services import errands, pursuit_links, pursuit_service
from services.toolset import policy as P

pytestmark = pytest.mark.unit

WAKE = P.TurnPolicy(source="mind", may_reach_people=True, may_push=True)
SELLER = "+12015550144"


def goal(pid="p1", owner="owner", channel=f"imessage {SELLER}", chats=()):
    return SimpleNamespace(id=pid, owner=owner, watch={"chats": list(chats)},
                           counterparties=[{"name": "The seller", "channel": channel}])


@pytest.fixture
def goals(monkeypatch):
    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")
    open_now, asked = [], {"p1"}

    async def listed(**kw):
        return list(open_now)

    async def by_owner(pid):
        return pid in asked

    monkeypatch.setattr(pursuit_service, "list_pursuits", listed)
    monkeypatch.setattr(errands, "asked_by_owner", by_owner)
    return open_now


@pytest.mark.parametrize("target", [SELLER, "(201) 555-0144"])
async def test_a_counterparty_of_the_owners_errand(goals, target):
    goals.append(goal())
    assert await pursuit_links.on_owners_errand(WAKE, target)


async def test_a_watched_chat_and_an_email(goals):
    goals.append(goal(chats=["chat42"], channel="email shop@example.com"))
    assert await pursuit_links.on_owners_errand(WAKE, "chat42")
    assert await pursuit_links.on_owners_errand(WAKE, "Shop@example.com")


async def test_the_errand_he_names_covers_a_first_message(goals):
    assert await pursuit_links.on_owners_errand(WAKE, "+12015550177", goal())


async def test_nobody_else(goals):
    goals.append(goal())
    assert not await pursuit_links.on_owners_errand(WAKE, "+12015550177")


async def test_not_his_own_goal_nor_a_friends(goals):
    goals.extend([goal(owner="edward"), goal(pid="friends")])
    assert not await pursuit_links.on_owners_errand(WAKE, SELLER)


@pytest.mark.parametrize("policy", [
    P.TurnPolicy(source="ping", may_reach_people=True, third_party=True),
    P.TurnPolicy(source="mind", may_reach_people=True, third_party=True),
    P.TurnPolicy(source="scheduled_event", may_reach_people=True)])
async def test_only_a_wake_of_his_own(goals, policy):
    goals.append(goal())
    assert not await pursuit_links.on_owners_errand(policy, SELLER)


async def test_it_counts_against_the_daily_breaker(monkeypatch):
    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")

    async def no(*a, **k):
        return False

    sent = {"n": 0}

    async def today():
        return sent["n"]

    monkeypatch.setattr(P, "proactive_sends_today", today)
    ask = dict(addressed=no, conversation=no)
    refused, _ = await P.recipient_check(SELLER, WAKE, **ask)
    assert refused
    assert await P.recipient_check(SELLER, WAKE, errand=True, **ask) == (None, True)
    sent["n"] = P.proactive_send_max()
    refused, unprompted = await P.recipient_check(SELLER, WAKE, errand=True, **ask)
    assert refused and not unprompted
