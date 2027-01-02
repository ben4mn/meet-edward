"""The device record: every surface Edward is on, whose it is, when it was last
seen, and where it is (2026-12-29).

He can tell one surface from another: which it is, and where. The row is the device's presence beacon (``presence_beacons``), which
every surface already keeps under its own id and the owner's name for it. This adds:

* **owner** — owner or house (the household screen, this Mac).
* **where**, one of two ways. A screen that stands somewhere has a ``set_place``
  in words. A phone or a Mac may share its location: the latest fix only, no
  history.
* **Sharing is a choice per device, made on that device's own session.** Only
  its owner's session turns it on, pauses it or turns it off. Pausing or turning
  off wipes the position at once, and a report that arrives then is refused.
* **The device of a turn** — a client names itself in the ``X-Edward-Device``
  header (Edward for Mac's window in its user agent), so a turn knows which
  surface the owner is writing from instead of guessing from the freshest beacon.
"""

from __future__ import annotations

import asyncio
import math
import re
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select

from services.database import PresenceBeaconModel, async_session
from services.presence_logic import ACTIVE_IDLE_MAX_SECONDS
from services.owner import owner_name

OWNERS = ("owner", "house")
HOUSE_KINDS = frozenset({"display", "pi-hub"})
HOUSE_IDS = frozenset({"host-mac"})
STATES = ("on", "paused", "off")
MAX_PAUSE = timedelta(days=30)
LISTED_FOR = timedelta(days=60)
IN_USE_S = 90
FRESH_WAIT_S = 25.0
_POLL_S = 1.0

#: Turns a person wrote on a device; anything they set off later is not one.
WRITTEN_SOURCES = frozenset({"chat", "voice"})
HEADER = "x-edward-device"
_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,120}")
_UA_RE = re.compile(r"\bEdwardDevice/([A-Za-z0-9._-]{1,120})")

#: The device the current request came from; a detached turn's task keeps it.
current_device: ContextVar[Optional[str]] = ContextVar("edward_device", default=None)


class NotSharing(Exception):
    """A report from a device that is not sharing."""


class NotYours(Exception):
    """A device that belongs to somebody else."""


def _now() -> datetime:
    """Naive UTC, as every stored time is; tests replace it."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def is_id(value: Any) -> bool:
    return bool(_ID_RE.fullmatch(str(value or "")))


def device_from(headers: Any) -> Optional[str]:
    """The id a request names itself by, or None. Pure."""
    named = str(headers.get(HEADER) or "").strip()
    if _ID_RE.fullmatch(named):
        return named
    m = _UA_RE.search(str(headers.get("user-agent") or ""))
    return m.group(1) if m else None


# ---------------------------------------------------------------- the row --

def owner_of(row: PresenceBeaconModel) -> str:
    if row.owner in OWNERS:
        return row.owner
    return "house" if row.kind in HOUSE_KINDS or row.device_id in HOUSE_IDS else "owner"


def name_of(row: PresenceBeaconModel) -> str:
    return row.alias or row.device_name or row.device_id


def sharing_of(row: PresenceBeaconModel, now: datetime) -> str:
    """on | paused | off as of now: a pause with an end lifts itself. Pure."""
    if row.sharing == "paused" and row.paused_until is not None and row.paused_until <= now:
        return "on"
    return row.sharing if row.sharing in STATES else "off"


def _wipe(row: PresenceBeaconModel) -> None:
    row.lat = row.lon = row.accuracy_m = row.place = row.fix_at = row.received_at = None


def as_dict(row: PresenceBeaconModel, now: datetime) -> Dict[str, Any]:
    iso = lambda d: d.isoformat() + "Z" if d else None  # noqa: E731
    sharing = sharing_of(row, now)
    fix = None
    if sharing == "on" and row.lat is not None:
        fix = {"lat": row.lat, "lon": row.lon, "accuracy_m": row.accuracy_m, "place": row.place,
               "at": iso(row.fix_at), "received_at": iso(row.received_at)}
    return {"device_id": row.device_id, "name": name_of(row), "owner": owner_of(row), "kind": row.kind,
            "app": row.app, "state": row.state, "idle_seconds": row.idle_seconds or 0, "account": row.account,
            "last_seen_at": iso(row.last_seen_at), "set_place": row.set_place, "sharing": sharing,
            "paused_until": iso(row.paused_until) if sharing == "paused" else None, "fix": fix}


async def new_row_facts(session: Any, row: PresenceBeaconModel) -> None:
    """A device seen for the first time. The household screen gets a new id
    whenever its browser is reset, so a house screen takes the name and the
    place of the last one of its kind."""
    if row.kind not in HOUSE_KINDS:
        return
    old = (await session.execute(
        select(PresenceBeaconModel).where(PresenceBeaconModel.kind == row.kind,
                                          PresenceBeaconModel.device_id != row.device_id)
        .order_by(PresenceBeaconModel.last_seen_at.desc()).limit(1))).scalar_one_or_none()
    if old is not None:
        row.set_place, row.alias = old.set_place, old.alias


async def listing(owners: Sequence[str] = OWNERS) -> List[Dict[str, Any]]:
    """The devices seen lately, newest first; one of each name, kind and
    owner (a reinstalled app or a reset browser leaves its old row behind),
    and always every one that shares or paused."""
    now = _now()
    async with async_session() as s:
        rows = (await s.execute(select(PresenceBeaconModel).order_by(
            PresenceBeaconModel.last_seen_at.desc()))).scalars().all()
    out, seen = [], set()
    for row in rows:
        d = as_dict(row, now)
        key = (d["name"], d["kind"], d["owner"])
        if d["owner"] not in owners:
            continue
        if d["sharing"] == "off" and (key in seen or row.last_seen_at < now - LISTED_FOR):
            continue
        seen.add(key)
        out.append(d)
    return out


async def owners_beacons() -> tuple[Dict[str, Any], Dict[str, str]]:
    """The owner's devices for the one line every turn carries
    (``presence_service.where_owner_is``): each one's last beacon, and where it
    is, by id."""
    from services.presence_logic import Beacon, _ago

    now, beacons, places = _now(), {}, {}
    for d in await listing(("owner",)):
        seen = datetime.fromisoformat(d["last_seen_at"][:-1]).replace(tzinfo=timezone.utc)
        beacons[d["device_id"]] = Beacon(d["device_id"], d["name"], d["kind"], d["state"], d["idle_seconds"], seen,
                                         app=d["app"], account=d["account"])
        fix = d["fix"]
        if fix:
            ago = _ago((now - datetime.fromisoformat(fix["at"][:-1])).total_seconds())
            places[d["device_id"]] = f"at {fix.get('place') or 'an unnamed place'} {ago}"
    return beacons, places


async def describe_one(device_id: str, *, by: str) -> Optional[Dict[str, Any]]:
    async with async_session() as s:
        row = await s.get(PresenceBeaconModel, device_id)
        return as_dict(row, _now()) if row is not None and _may_change(row, by) else None


def _may_change(row: PresenceBeaconModel, by: str) -> bool:
    """The owner's session speaks for their devices and the house's."""
    owner = owner_of(row)
    return owner == by or (by == "owner" and owner == "house")


# ------------------------------------------------------------ the changes --

async def rename(device_id: str, *, by: str, name: Optional[str] = None,
                 set_place: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """What a device is called and where it stands; "" clears one, None leaves
    it. None when there is no such device."""
    from services import presence_service

    async with async_session() as s:
        row = await s.get(PresenceBeaconModel, device_id, with_for_update=True)
        if row is None:
            return None
        if not _may_change(row, by):
            raise NotYours(device_id)
        if set_place is not None:
            row.set_place = " ".join(set_place.split())[:300] or None
        await s.commit()
    if name is not None:
        await presence_service.set_alias(device_id, name)
    return await describe_one(device_id, by=by)


async def set_sharing(device_id: str, sharing: str, *, by: str, paused_until: Optional[datetime] = None,
                      name: Optional[str] = None, kind: str = "iphone-pwa", app: Optional[str] = None,
                      apns_token: Optional[str] = None, apns_topic: Optional[str] = None,
                      apns_env: Optional[str] = None) -> Dict[str, Any]:
    from services.presence_logic import KINDS

    if sharing not in STATES:
        raise ValueError("sharing is on, paused or off")
    if not _ID_RE.fullmatch(device_id or "") or kind not in KINDS:
        raise ValueError("not a device")
    now = _now()
    until = _naive(paused_until) if sharing == "paused" and paused_until else None
    if until is not None and not now < until <= now + MAX_PAUSE:
        raise ValueError("a pause ends later than now and within 30 days")
    async with async_session() as s:
        row = await s.get(PresenceBeaconModel, device_id, with_for_update=True)
        if row is None:
            row = PresenceBeaconModel(device_id=device_id, device_name=(name or device_id)[:120], kind=kind,
                                      state="hidden", idle_seconds=0, app=app, last_seen_at=now, owner=by)
            s.add(row)
        elif not _may_change(row, by):
            raise NotYours(device_id)
        if sharing != "on":
            _wipe(row)
        # Said again while already on (the app does on every launch) is not a
        # new start: fixes still on their way keep counting.
        if not (sharing == "on" and row.sharing == "on"):
            row.sharing_changed_at = now
        row.sharing, row.paused_until = sharing, until
        if sharing == "on" and apns_token:
            row.apns_token, row.apns_topic, row.apns_env = apns_token, apns_topic, apns_env
        elif sharing == "off":
            row.apns_token = row.apns_topic = row.apns_env = None
        await s.commit()
        return as_dict(row, now)


async def report(device_id: str, *, by: str, lat: float, lon: float, accuracy_m: Optional[float], at: datetime,
                 place: Optional[str] = None) -> Dict[str, Any]:
    """A fix from the device. One older than the one held, or from before
    sharing began or resumed, changes nothing."""
    if not (math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180):
        raise ValueError("not a place on Earth")
    now, fix_at = _now(), _naive(at)
    if fix_at > now + timedelta(minutes=5):
        fix_at = now
    async with async_session() as s:
        row = await s.get(PresenceBeaconModel, device_id, with_for_update=True)
        if row is not None and not _may_change(row, by):
            raise NotYours(device_id)
        if row is None or sharing_of(row, now) != "on":
            raise NotSharing("Location sharing isn't on for this device.")
        if row.sharing == "paused":  # its end has passed
            row.sharing, row.sharing_changed_at, row.paused_until = "on", row.paused_until, None
        began = row.sharing_changed_at
        if (began is None or fix_at >= began) and (row.fix_at is None or fix_at >= row.fix_at):
            row.lat, row.lon, row.accuracy_m = lat, lon, accuracy_m
            row.place = " ".join(str(place or "").split())[:300] or None
            row.fix_at, row.received_at = fix_at, now
        await s.commit()
        return as_dict(row, now)


async def ask_where(device_id: str, *, wait_s: Optional[float] = None) -> str:
    """Ask a sharing device where it is now and wait. ``""`` when a fix came,
    else why there is none newer."""
    from services import push_apns

    wait_s = FRESH_WAIT_S if wait_s is None else wait_s
    asked = _now()
    async with async_session() as s:
        row = await s.get(PresenceBeaconModel, device_id)
        if row is None or sharing_of(row, asked) != "on":
            return ""
        token, topic, env = row.apns_token, row.apns_topic, row.apns_env
    if not token:
        return "it can't be asked for a fresh one, only wait for its next"
    outcome = await push_apns.ask_location(token, topic=topic, environment=env)
    if not outcome.ok:
        return f"it couldn't be asked for a fresh one: {outcome.reason}"
    loop = asyncio.get_running_loop()
    end = loop.time() + wait_s
    while loop.time() < end:
        await asyncio.sleep(_POLL_S)
        async with async_session() as s:
            row = await s.get(PresenceBeaconModel, device_id)
            if row is None or sharing_of(row, _now()) != "on":
                return ""
            if row.received_at is not None and row.received_at >= asked:
                return ""
    return f"asked for a fresh one, no answer in {wait_s:g} s; this is the last it sent"


# -------------------------------------------------------------- the words --

_WHOSE = {"owner": f"{owner_name()}'s", "house": "the house's"}


def _age(at: datetime, now: datetime) -> str:
    mins = max(int((now - at).total_seconds() // 60), 0)
    if mins < 2:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    return f"{mins // 60} h {mins % 60} min ago" if mins < 48 * 60 else f"{mins // 1440} days ago"


def _where(d: Dict[str, Any], now: datetime, note: str) -> str:
    from services.timezone_utils import clock_words

    tail = f" ({note})" if note else ""
    if d["sharing"] == "paused":
        until = d["paused_until"]
        when = f" until {clock_words(datetime.fromisoformat(until[:-1]), now)}" if until else ""
        return f"location paused{when}, only its owner can resume it"
    if d["sharing"] == "on":
        fix = d["fix"]
        if not fix:
            return "shares its location, none has arrived yet" + tail
        at = datetime.fromisoformat(fix["at"][:-1])
        acc = f", within {fix['accuracy_m']:.0f} m" if fix.get("accuracy_m") is not None else ""
        return (f"at {fix.get('place') or 'an unnamed place'} ({fix['lat']:.5f}, {fix['lon']:.5f}{acc}), recorded "
                f"{_age(at, now)} ({clock_words(at, now)})" + tail)
    return f"stands at {d['set_place']}" if d["set_place"] else "location not shared"


def line(d: Dict[str, Any], now: datetime, note: str = "", *, here: bool = False) -> str:
    """One device: whose, what, when seen, where. Pure."""
    seen = datetime.fromisoformat(d["last_seen_at"][:-1])
    fresh = (now - seen).total_seconds() <= IN_USE_S
    if not fresh or d["state"] == "hidden":
        use = f"last seen {_age(seen, now)}"
    elif d["kind"] in HOUSE_KINDS:  # a lit screen is not a person at it
        use = "on now"
    elif d["state"] == "active" and d["idle_seconds"] < ACTIVE_IDLE_MAX_SECONDS:
        use = "in use now"
    else:
        use = "on, " + ("locked" if d["state"] == "locked" else "idle") + f" for {max(d['idle_seconds'] // 60, 1)} min"
    if d["account"]:
        use += f", signed in as {d['account']}" + ("" if fresh else " then")
    name = d["name"]
    whose = "" if re.match(d["owner"] + r"\b", name.lower()) else f" ({_WHOSE[d['owner']]})"
    return f"{name}{whose}: {use}; {_where(d, now, note)}." + (" This turn came from it." if here else "")


# What an old time means, by how the device reports (is it a Mac?).
HOW_IT_REPORTS = {
    False: "A phone reports after moving about 500 m: an old time can mean it stayed put, or that it is off or offline.",
    True: "A Mac reports every 15 minutes while it is awake: an older time means it is asleep, off or offline, and may "
          "have moved since.",
}


async def look(who: Optional[str] = None, fresh: bool = False) -> str:
    """The devices as he reads them: all, one owner's, or those whose name has
    the words."""
    want = " ".join(str(who or "").lower().split())
    rows = await listing()
    if want in OWNERS:
        rows = [d for d in rows if d["owner"] == want]
    elif want:
        rows = [d for d in rows if want in d["name"].lower()]
    if not rows:
        return f"No device of {want!r}." if want else "No device has been seen."
    asked = [d["device_id"] for d in rows if fresh and d["sharing"] == "on"]
    notes = dict(zip(asked, await asyncio.gather(*(ask_where(i) for i in asked))))
    if asked:
        again = {d["device_id"]: d for d in await listing()}
        rows = [again.get(d["device_id"], d) for d in rows]
    now, here = _now(), current_device.get()
    out = [line(d, now, notes.get(d["device_id"], ""), here=d["device_id"] == here) for d in rows]
    if any(d["fix"] for d in rows):
        out.extend(HOW_IT_REPORTS[mac] for mac in sorted({d["kind"] == "mac" for d in rows if d["fix"]}))
        out.append(f"A location is shared with you and {owner_name()}.")
    return "\n".join(out)


async def this_turn_line() -> str:
    """"Written on: the owner's Work MacBook Pro …" for a turn whose client named
    its device; ``""`` otherwise. Never costs a turn."""
    device_id = current_device.get()
    if not device_id:
        return ""
    try:
        async with async_session() as s:
            row = await s.get(PresenceBeaconModel, device_id)
            if row is None:
                return ""
            d = as_dict(row, _now())
    except Exception:  # noqa: BLE001
        return ""
    fix = d["fix"] or {}
    where = fix.get("place") or d["set_place"]
    if where and fix.get("at"):
        where += f", as of {_age(datetime.fromisoformat(fix['at'][:-1]), _now())}"
    return f"\nThis message was written on: {d['name']} ({_WHOSE[d['owner']]})" + (f", at {where}" if where else "") + "."
