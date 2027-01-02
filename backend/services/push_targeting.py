"""Which push subscriptions a targeted push goes to — pure.

Moved verbatim out of ``interrupt_logic`` when the interrupt ladder was
retired (proactivity rebuild): ``push_service`` still targets
a push at one device (its ``device_id``) or one kind of device
(``kind:<kind>``, e.g. ``kind:iphone-pwa``); a target that matches nothing
falls back to broadcast there.

It also holds ``plan_delivery``: which rows a broadcast
asks, so the owner's phone rings once while both the PWA and Edward for iPhone
are on it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, List, Optional, Tuple


@dataclass(frozen=True)
class SubscriptionInfo:
    id: str
    device_id: Optional[str] = None
    kind: Optional[str] = None
    last_seen_at: Optional[datetime] = None


def push_target_matches(sub: SubscriptionInfo, target: Optional[str]) -> bool:
    if target is None:
        return True
    if target.startswith("kind:"):
        return sub.kind == target[5:]
    return sub.device_id == target


# ------------------------------------------------ one ring per phone --

NATIVE_KIND = "ios-native"      # Edward for iPhone: an APNs device token
PHONE_WEB_KIND = "iphone-pwa"   # the installed PWA on the same phone


@dataclass(frozen=True)
class DeliveryPlan:
    send: List[Any] = field(default_factory=list)            # asked now
    standby: List[Any] = field(default_factory=list)         # the phone's PWA: asked only if no native device took it
    quiet: List[Any] = field(default_factory=list)           # The owner muted these
    undeliverable: List[Any] = field(default_factory=list)   # their transport is not configured
    # A native device could ring, but none has been seen within NATIVE_FRESH:
    # the PWA is asked as well (the devices list says so).
    native_stale: bool = False


# How long a native device's last registration vouches for it. Apple answers
# 200 for a phone whose notifications were switched off in Settings, for a
# while after the app is deleted, and for an app whose session ended in a 401
# — so "Apple took it" is not "the owner saw it". What Edward does know is when the
# app last registered, which it does every time it comes to the front (and on
# every silent widget push it is woken for), after re-checking that it may
# show an alert. Three days, not seven: the two mistakes
# are not the same size. Too short a window rings a healthy phone twice until
# The owner next opens the app — and tapping any notification opens it. Too long a
# window is days of pushes delivered to nobody. An assistant the owner uses daily
# clears three days without trying; a phone that has not is one nobody can
# vouch for.
NATIVE_FRESH = timedelta(days=3)


def _seen_within(row: Any, now: datetime, window: timedelta) -> bool:
    seen = getattr(row, "last_seen_at", None)
    if seen is None:
        return False
    if seen.tzinfo is not None:
        seen = seen.astimezone(timezone.utc).replace(tzinfo=None)
    return now - seen <= window


def plan_delivery(subscriptions: Iterable[Any], *, native_ready: bool, web_ready: bool,
                  urgent: bool = False, now: Optional[datetime] = None) -> DeliveryPlan:
    """Which rows a broadcast push asks, so the owner's phone rings once — pure.

    Why (Edward for iPhone): a phone may hold two ways in — the installed PWA's Web Push
    subscription (``iphone-pwa``) and the native app's APNs token
    (``ios-native``) — and sending to both rings it twice for everything.
    The simplest honest rule:

    * a row the owner muted (``muted is True``) is never asked;
    * a row whose transport is not configured is left out — not asked, and
      not counted as a failure (three failures deactivate a web row);
    * **while a native device that was seen lately can ring, the phone's PWA
      stands by**: it is not asked, unless no native device takes the push,
      in which case it is asked after all. A PWA row the owner explicitly kept
      (``muted is False``) is always asked. Every other row (a Mac browser,
      a row with no kind) is a different device and is asked as before.

    Standing by trusts Apple's 200, and a 200 is not a notification on a
    screen (see ``NATIVE_FRESH``). So two limits:

    * **a push that cannot wait never stands anything by** (``urgent``: the
      late-dose alert, travel closing inside 3 h — whatever is
      time-sensitive). It rings both wires, always; twice on one phone is
      the price of never losing it to a 200 nobody saw;
    * for everything else the PWA stands by only while some native device's
      ``last_seen_at`` is within ``NATIVE_FRESH`` of ``now`` (naive UTC, the
      column's convention). Past that the app is still asked — it may well
      be there — and the PWA rings too (``native_stale``).

    Why by kind and not by "the same device": the PWA's ``device_id`` is a
    random id in its ``localStorage`` and the app's is ``identifierForVendor``;
    nothing ties the two together, and the owner has one iPhone. Why a tri-state
    ``muted`` and not ``is_active``: ``is_active`` is the transport saying a
    row is dead, the PWA re-saves its subscription whenever it opens (which
    sets it back to true), and the settings panel counts inactive rows as
    lost devices.
    """
    rows = list(subscriptions)
    now = now or datetime.utcnow()
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    ringable = [r for r in rows if native_ready and getattr(r, "kind", None) == NATIVE_KIND
                and getattr(r, "muted", None) is not True]
    fresh = any(_seen_within(r, now, NATIVE_FRESH) for r in ringable)
    stand_by = bool(ringable) and fresh and not urgent
    send: List[Any] = []
    standby: List[Any] = []
    quiet: List[Any] = []
    undeliverable: List[Any] = []
    for row in rows:
        kind = getattr(row, "kind", None)
        muted = getattr(row, "muted", None)
        native = kind == NATIVE_KIND
        if muted is True:
            quiet.append(row)
        elif not (native_ready if native else web_ready):
            undeliverable.append(row)
        elif kind == PHONE_WEB_KIND and muted is None and stand_by:
            standby.append(row)
        else:
            send.append(row)
    return DeliveryPlan(send=send, standby=standby, quiet=quiet, undeliverable=undeliverable,
                        native_stale=bool(ringable) and not fresh)


def ring_state(row: Any, plan: DeliveryPlan) -> Tuple[bool, bool, str]:
    """``(rings, standby, why)`` for one row of a plan, in words the owner can
    read on the devices list. Pure."""
    native = getattr(row, "kind", None) == NATIVE_KIND
    if not getattr(row, "is_active", True):
        return (False, False, "Apple says this app was removed or its token expired; it re-registers when it next opens."
                if native else "This subscription stopped answering and was turned off.")
    if any(row is r for r in plan.quiet):
        return False, False, "You muted this device."
    if any(row is r for r in plan.undeliverable):
        return (False, False, "APNs is not configured yet, so the app cannot ring."
                if native else "Web Push is not configured.")
    if any(row is r for r in plan.standby):
        return (False, True, "Standing by: Edward for iPhone rings this phone. It takes over if the app can't, "
                             "and a late dose or travel closing soon rings both.")
    if getattr(row, "kind", None) == PHONE_WEB_KIND and getattr(row, "muted", None) is False:
        return True, False, "You kept this ringing alongside Edward for iPhone."
    if getattr(row, "kind", None) == PHONE_WEB_KIND and plan.native_stale:
        return (True, False, f"Ringing as well: Edward for iPhone hasn't been opened in {NATIVE_FRESH.days} days, "
                             "so I can't tell it's still there.")
    return True, False, ""
