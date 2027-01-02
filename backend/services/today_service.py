"""Today — the feed Edward curates for the app's front door.

Three bands:

  needs          things with an action for the owner, ranked
  did            a digest of what Edward did today (not a log)
  conversations  the owner's recent threads (Edward's own are counted, not listed)

``compose_today`` is pure: plain dicts in, plain dicts out, ranked by rules
that are pinned in ``tests/test_today_service.py``. ``get_today`` gathers
the inputs from the existing services, each behind its own try/except so
one broken source degrades the feed instead of taking it down.

Ranking (highest first):
  1. overdue *timed* pet dose         (warn)   free-fed items never appear
  2. a text the owner missed, an email      (warn)   what they missed is Edward's call
  3. open loop, not snoozed, >= .5    (warn)   by priority, max 3
  4. one-shot event in next 24h       (info)   recurring housekeeping never
  5. timed dose due within 45 min     (info)

The digest also carries what Edward put on his list of changes to himself
today (``wishes``): he builds them himself, so a row is news, never a decision.

And every wake that chose to act in the last 24 h (``actions``, the
thought journal, 2026-09-25): one row per entry, titled like the entry,
the first thing it did as the detail, linking to the entry itself.

UX pass (2026-09-25, from an audit of a live day):

* Needs never flood. Notes sharing a title are one card with a ``count``
  (seven identical "Which is right?" cards landed within 41 s); at most
  ``MAX_NOTE_NEEDS`` note cards and ``MAX_HEARTBEAT_NEEDS`` threads, the
  rest counted in ``overflow``. Every note and message card has a
  mutating "Done" (a note expires now; a message thread is stamped as
  seen, the mark the mind already uses). A note that still links to a
  contradiction flag (``?flag=``) is dropped: the flags left with the
  old consolidation loop (2026-10-25).
* A text is a card only when Edward says the owner missed it (2026-12-29,
  ``services/missed_texts.py``). It used to be one while no pass had read it
  yet, so every new text said "<name> needs a reply" for a minute or two.
* A calendar row is a ``calendar`` need ("Dentist in 25 min"), never
  "someone needs a reply" — ``calendar_urgent`` from the old triage, or any
  row from the calendar listener (the mind path escalates those too).
* "What I did" is one window (``did_since``: local midnight or 18 h ago,
  whichever is earlier), every row with its ``at``; scheduler plumbing
  (pulse, surplus, ticks, self-wakes) never appears, the mind's wakes are
  one folded row, and notes sharing a title are one row with a ``count``
  (a dismissed question is history, once).
* ``presence`` says what Edward is listening to and when his mind last
  woke and will wake next; ``status`` is only the two fields the page
  used to read, not the heartbeat's 80-key config.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, urlsplit
from zoneinfo import ZoneInfo

from services.owner import household

logger = logging.getLogger(__name__)

# Recurring events are Edward's housekeeping. They fire on their own and
# never need the owner, however soon the next fire is.
MAX_OPEN_LOOPS = 3
MAX_EVENTS = 3
MAX_SESSIONS = 3
SESSION_DONE_HOURS = 12
MAX_CONVERSATIONS = 8
MAX_DID = 12
ACTION_WINDOW_HOURS = 24
# Goals and Edward's ideas had their own lists on Today (2026-09-24); both
# went with the proactivity rebuild (2026-10-11: 0 goals and 1 idea in two
# weeks). An old idea note is still
# neither a need nor history.
IDEA_KIND = "idea"
OPEN_LOOP_MIN_PRIORITY = 0.5
# A question of Edward's comes before the open loops (rank 3): one tap answers
# it, and the page shows five cards before "Show N more" (2026-12-21).
ASK_RANK = 2.7
DOSE_HEADS_UP_MINUTES = 45
# The flood caps (UX pass 2026-09-25): past these the rest is a count.
MAX_NOTE_NEEDS = 4
MAX_HEARTBEAT_NEEDS = 5
HEARTBEAT_READ_ROWS = 60
# "What I did": since local midnight, or this many hours back when that is
# earlier (so a 7 am open still shows last evening).
DID_MIN_HOURS = 18
# A starting-soon calendar event stops being a need this long after it began.
CALENDAR_STALE_MINUTES = 60
CALENDAR_SOON_PREFIX = "[STARTING SOON]"
CALENDAR_STARTS_AT = " — starts at "
CALENDAR_SEP = " — "
CALENDAR_SPAN_TO = " to "
CALENDAR_HREF = "/hub/today"

# Scheduled events that are Edward's own plumbing: the pulse, the sweep, the
# old surplus tick, the nightly and the wakes he asked for. They are never a need
# and never a "what I did" row (the mind's wakes are one folded row from
# its ledger instead). Every type ``scheduler_service.event_route`` routes
# is here (pinned by a test).
PLUMBING_EVENT_TYPES = frozenset({"expression_pulse", "widget_refresh", "mind_wake", "wakeup_tick", "surplus_tick",
                                  "proactive_sweep"})
WAKE_EVENT_TYPES = ("wakeup_tick", "mind_wake")
LISTEN_TRACKS = ("imessage", "email", "gmail")

# The owner said "Done" on a message card: stamped like a wake that considered it.
OWNER_DONE_BATCH_ID = "owner:done"

OWNER_SOURCES = ("user", "external_message")


@dataclass
class TodayInputs:
    board: Dict[str, Any] = field(default_factory=dict)
    heartbeat: List[Dict[str, Any]] = field(default_factory=list)
    open_loops: List[Dict[str, Any]] = field(default_factory=list)
    events: List[Dict[str, Any]] = field(default_factory=list)
    fired_events: List[Dict[str, Any]] = field(default_factory=list)
    triage_counts: Dict[str, int] = field(default_factory=dict)
    conversations: List[Dict[str, Any]] = field(default_factory=list)
    status: Dict[str, Any] = field(default_factory=dict)
    # Edward's wishlist: the changes to himself he put on his list in the
    # last 24h, shown in the digest for the owner to read.
    wishes: List[Dict[str, Any]] = field(default_factory=list)
    # Edward's notes (2026-09-12): the templated services speak here now.
    # A note that needs the owner and has not expired is a need; the rest is digest.
    notes: List[Dict[str, Any]] = field(default_factory=list)
    # Sends held for the owner's approval (taint gate, 2026-09-24): pending rows.
    approvals: List[Dict[str, Any]] = field(default_factory=list)
    # The thought journal (2026-09-25): wakes that chose to act, each with
    # its entry (thought_journal.recent_action_entries): ledger_id,
    # thought_id, title, first_line, at.
    actions: List[Dict[str, Any]] = field(default_factory=list)
    # The mind's ledger (mind_service.recent): id, at, source (the reason),
    # outcome, note (his closing line). Newest first.
    wakes: List[Dict[str, Any]] = field(default_factory=list)
    # What he is working at over days (2026-11-08): open pursuits, newest
    # first, each already rendered by ``pursuit_logic.today_card``.
    pursuits: List[Dict[str, Any]] = field(default_factory=list)
    # Phone calls that ended today (2026-12-20): one "What I did" row each,
    # linking to the call and its transcript.
    calls: List[Dict[str, Any]] = field(default_factory=list)
    # Coding sessions: ``sessions_view.shape`` rows from the cached
    # listing, each with ``asked_by_owner``. None = no listing yet.
    sessions: Optional[List[Dict[str, Any]]] = None
    # Dollars since local midnight, for the home's one glance line. None = unread.
    spent_today: Optional[float] = None


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _parse(ts: Any) -> Optional[datetime]:
    if ts is None:
        return None
    if isinstance(ts, datetime):
        dt = ts
    else:
        try:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _action(id_: str, label: str, method: str, url: str, body: Optional[dict] = None, primary: bool = False) -> dict:
    a = {"id": id_, "label": label, "method": method, "url": url, "primary": primary}
    if body is not None:
        a["body"] = body
    return a


def _open_link(id_: str, href: str, label: str = "Open") -> dict:
    return {"id": id_, "label": label, "method": "GET", "url": href, "primary": False}


def _next_morning(now: datetime, tz: ZoneInfo) -> datetime:
    local = now.astimezone(tz)
    morning = (local + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
    return morning.astimezone(timezone.utc)


def _clock(dt: datetime) -> str:
    """"7:34 pm" — the one clock format on Today (review 2026-09-26: it
    showed "Due 18:00", "Starts at 7:34 PM" and "6:32 pm" on one screen)."""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'am' if dt.hour < 12 else 'pm'}"


def _clock_hhmm(value: Any) -> str:
    """"18:00" → "6:00 pm"; anything unparseable as it came."""
    try:
        hh, mm = str(value).split(":")[:2]
        return _clock(datetime(2000, 1, 1, int(hh), int(mm)))
    except (ValueError, TypeError):
        return str(value)


def _humanize_minutes(m: Optional[int]) -> str:
    if m is None:
        return ""
    if m < 60:
        return f"{m} min"
    h, r = divmod(m, 60)
    return f"{h}h {r:02d}m" if r else f"{h}h"


# --------------------------------------------------------------------------
# needs
# --------------------------------------------------------------------------

def _dose_needs(board: Dict[str, Any], now: datetime, tz: ZoneInfo) -> List[dict]:
    out: List[dict] = []
    for pet in board.get("pets") or []:
        for med in pet.get("meds") or []:
            status = med.get("status")
            name = med.get("name") or "dose"
            dose = f" {med['dose']}" if med.get("dose") else ""
            # The care day it is for: a feed cached last night and tapped
            # after the 3 am roll-over is refused by the hub route (409),
            # never logged against today (review 2026-09-26).
            log = _action("log", "Log given", "POST", f"/api/hub/care/{med.get('id')}/log",
                          {"given_by": household()[0], "status": "given", "for_care_day": board.get("care_day")},
                          primary=True)
            board_link = _open_link("board", "/hub/pets", "Open board")
            if status == "overdue":
                late = _humanize_minutes(med.get("minutes_late"))
                out.append({
                    "id": f"dose:{med.get('id')}",
                    "kind": "dose",
                    "tone": "warn",
                    "rank": 1,
                    "priority": 1.0,
                    "title": f"{pet.get('name')} · {name}{dose}",
                    "detail": (f"Due {_clock_hhmm(med.get('at_time'))}, {late} late." if late and med.get("at_time")
                               else f"{late} late." if late else "Overdue."),
                    "href": "/hub/pets",
                    "actions": [log, board_link],
                })
            elif status == "due" and med.get("at_time"):
                # Timed dose coming up: a heads-up, not an alarm.
                try:
                    hh, mm = str(med["at_time"]).split(":")
                    local_now = now.astimezone(tz)
                    due = local_now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
                    mins = int((due - local_now).total_seconds() // 60)
                except (ValueError, TypeError):
                    continue
                if 0 <= mins <= DOSE_HEADS_UP_MINUTES:
                    out.append({
                        "id": f"dose:{med.get('id')}",
                        "kind": "dose",
                        "tone": "info",
                        "rank": 7,
                        "priority": 0.2,
                        "title": f"{pet.get('name')} · {name}{dose}",
                        "detail": f"Due at {_clock_hhmm(med.get('at_time'))}, in {mins} min.",
                        "href": "/hub/pets",
                        "actions": [log, board_link],
                    })
    return out


# The mind stamps what it considered (``notified_at``, batch "mind:<ledger
# id>"): it pushed, replied, noted or chose to leave it, and the owner can read
# that in the Thoughts panel. With mind_enabled every surviving inbound
# message is escalated, so without this busy threads flooded Today. What the
# mind gave up on after three failed wakes nobody judged — that stays.
GAVE_UP_BATCH_ID = "mind:gave-up"


def _unseen_by_the_mind(e: Dict[str, Any]) -> bool:
    return not e.get("notified_at") or e.get("notification_batch_id") == GAVE_UP_BATCH_ID


def _done(url: str, others: List[Any], primary: bool = True) -> dict:
    """The "Done" on a card that stands for several rows: the card's own id
    is in the URL, the rest ride in ``also`` (so a row that arrives after
    Today loaded is a new card, never silently cleared)."""
    also = [str(o) for o in others]
    return _action("done", "Done", "POST", url, {"also": also} if also else None, primary=primary)


def _is_calendar(e: Dict[str, Any]) -> bool:
    """A calendar row, whatever triage called it: the old path marks a
    starting-soon one ``calendar_urgent``; the mind path (``mind_enabled``)
    marks every surviving event ``escalated``, calendar ones included."""
    return e.get("triage_status") == "calendar_urgent" or e.get("source") == "calendar"


def _is_text(e: Dict[str, Any]) -> bool:
    return not _is_calendar(e) and e.get("source") not in EMAIL_SOURCES


def _live_escalations(events: List[Dict[str, Any]], now: datetime, statuses: Tuple[str, ...],
                      calendar: bool = False) -> List[tuple]:
    """Unseen rows in ``statuses`` from the last 24 h, newest first: only
    calendar rows when ``calendar``, never them otherwise."""
    cutoff = now - timedelta(hours=24)
    live: List[tuple] = []
    for e in events:
        if ("missed" not in e and e.get("triage_status") not in statuses) or _is_calendar(e) != calendar:
            continue
        if "missed" in e:
            pass    # Edward read it and says the owner missed it: ``missed_texts.current`` keeps its own time
        elif not _unseen_by_the_mind(e) or (_is_text(e) and e.get("triage_status") == "escalated"):
            continue
        at = _parse(e.get("created_at"))
        if at is None or (at < cutoff and "missed" not in e):
            continue
        live.append((at, e))
    live.sort(key=lambda pair: pair[0], reverse=True)
    return live


EMAIL_SOURCES = ("email", "gmail")
EMAIL_NO_SUBJECT = "(no subject)"
NEED_TITLE_MAX = 140


def email_title(e: Dict[str, Any]) -> str:
    """An escalated email's card title: "<sender> emailed you: <subject>".
    The listeners store no contact and no thread for mail, only the sender
    and ``summary = "From <sender>: <subject>"``; a "Name <address>" sender
    shows the name. No subject, no colon. Clipped to the card. Pure."""
    sender = str(e.get("sender") or "").strip()
    name, _, _addr = sender.partition("<")
    who = e.get("contact_name") or (name.strip().strip('"') if name.strip() else sender) or "Someone"
    summary = str(e.get("summary") or "").strip()
    prefix = f"From {sender}: "
    if sender and summary.startswith(prefix):
        subject = summary[len(prefix):]
    elif summary.startswith("From ") and ": " in summary:
        subject = summary.partition(": ")[2]
    else:
        subject = summary
    subject = " ".join(subject.split())
    if subject == EMAIL_NO_SUBJECT:
        subject = ""
    title = f"{who} emailed you" + (f": {subject}" if subject else "")
    if len(title) > NEED_TITLE_MAX:
        title = title[:NEED_TITLE_MAX - 1].rstrip() + "…"
    return title


def message_title(e: Dict[str, Any], who: str) -> str:
    """A text's card title. The other kind is an ``@edward`` that waits for his
    own answer (only while ``EDWARD_PINGS`` is off). Pure."""
    return f"You may have missed {who}" if "missed" in e else f"{who} asked for me"


def message_detail(e: Dict[str, Any]) -> str:
    """What they want, in Edward's words, and in which group; else the text. Pure."""
    want = str(e.get("missed") or "").strip()
    if not want:
        return (e.get("summary") or "")[:140]
    want = want[0].upper() + want[1:]
    group = e.get("chat_name")
    return (f"{group}: {want}" if group and group != e.get("contact_name") else want)[:140]


def _heartbeat_needs(events: List[Dict[str, Any]], now: datetime) -> Tuple[List[dict], int]:
    """One need per *thread*, carried by its newest escalated message.

    A busy group chat escalates every line (2026-09-21: 31 from one person, 28
    from another in a day) and Today showed the same person five times.
    Messages sharing a conversation — or, without one, a chat identifier —
    fold into the newest, and the count is in the detail. At most
    ``MAX_HEARTBEAT_NEEDS`` threads; returns (needs, how many more).
    """
    live = _live_escalations(events, now, ("escalated", "mention"))

    out: List[dict] = []
    members: Dict[str, List[Any]] = {}
    need_by_key: Dict[str, dict] = {}
    for at, e in live:
        key = e.get("conversation_id") or e.get("chat_identifier") or f"event:{e.get('id')}"
        if key in need_by_key:
            members[key].append(e.get("id"))
            continue
        who = e.get("contact_name") or e.get("chat_name") or e.get("sender") or "Someone"
        conv = e.get("conversation_id")
        href = f"/chat?c={conv}" if conv else "/settings/heartbeat"
        # An email's summary is only the subject again (2026-09-26).
        is_email = e.get("source") in EMAIL_SOURCES
        need = {
            "id": f"heartbeat:{e.get('id')}",
            "kind": "email" if is_email else "heartbeat",
            "tone": "warn",
            "rank": 2,
            "priority": 0.9,
            "title": email_title(e) if is_email else message_title(e, who),
            "detail": "" if is_email else message_detail(e),
            "href": href,
            "at": _iso(at),
            "actions": [_open_link("open", href, "Open thread")],
        }
        need_by_key[key] = need
        members[key] = [e.get("id")]
        out.append(need)
    for key, need in need_by_key.items():
        ids = members[key]
        need["count"] = len(ids)
        need["actions"].append(_done(f"/api/today/heartbeat/{ids[0]}/done", ids[1:]))
        if len(ids) > 1:
            summary = (need["detail"] or "").strip()
            need["detail"] = f"{len(ids)} messages" + (f" · {summary}"[:126] if summary else "")
    return out[:MAX_HEARTBEAT_NEEDS], max(0, len(out) - MAX_HEARTBEAT_NEEDS)


def calendar_title_and_start(summary: Optional[str]) -> Tuple[str, Optional[datetime]]:
    """The calendar listener's summary back to (title, start). Two forms:
    "[STARTING SOON] Dentist — starts at <iso>" and "Dentist — <iso> to
    <iso>". Pure; a start that does not parse is None (a naive one is UTC,
    as the listener reads it), and the title is then the whole summary."""
    s = (summary or "").strip()
    if s.startswith(CALENDAR_SOON_PREFIX):
        s = s[len(CALENDAR_SOON_PREFIX):].strip()
    title, sep, rest = s.partition(CALENDAR_STARTS_AT)
    if sep:
        start = _parse(rest.strip()) if rest.strip() else None
        return (title.strip() or "Calendar event"), start
    # The listener's other form: "Title — <start> to <end>".
    head, sep, span = s.rpartition(CALENDAR_SEP)
    start_text, to, _end = span.partition(CALENDAR_SPAN_TO)
    start = _parse(start_text.strip()) if sep and to else None
    if start is not None:
        return (head.strip() or "Calendar event"), start
    return (s or "Calendar event"), None


def _calendar_needs(events: List[Dict[str, Any]], now: datetime, tz: ZoneInfo) -> List[dict]:
    """A calendar event about to start is an event, not a message: "Dentist
    in 25 min", its local start time, and Done. Gone an hour after it began."""
    out: List[dict] = []
    for created, e in _live_escalations(events, now, ("calendar_urgent", "escalated", "mention"), calendar=True):
        title, start = calendar_title_and_start(e.get("summary"))
        detail = ""
        if start is not None:
            mins = int(round((start - now).total_seconds() / 60))
            if mins < -CALENDAR_STALE_MINUTES:
                continue
            if mins > 0:
                headline = f"{title} in {_humanize_minutes(mins)}"
            elif mins >= -5:
                headline = f"{title} now"
            else:
                headline = f"{title} started {_humanize_minutes(-mins)} ago"
            local = start.astimezone(tz)
            detail = f"{'Starts' if mins > 0 else 'Started'} at {_clock(local)}"
        else:
            if created < now - timedelta(minutes=CALENDAR_STALE_MINUTES):
                continue
            headline = title
        out.append({
            "id": f"calendar:{e.get('id')}",
            "kind": "calendar",
            "tone": "info",
            "rank": 2,
            "priority": 0.95,
            "title": headline[:140],
            "detail": detail,
            "href": CALENDAR_HREF,
            "at": _iso(start or created),
            "count": 1,
            "actions": [_open_link("open", CALENDAR_HREF, "Open calendar"),
                        _done(f"/api/today/heartbeat/{e.get('id')}/done", [])],
        })
    return out


def waiting_events(events: List[Dict[str, Any]], now: datetime, tz: ZoneInfo) -> List[Dict[str, Any]]:
    """The rows behind Today's message and calendar cards, uncapped: what
    /screen counts as "needs you" (``stage_facts.listening``). Pure."""
    said = [e for _at, e in _live_escalations(events, now, ("escalated", "mention"))]
    soon = [e for e in events if _is_calendar(e) and _calendar_needs([e], now, tz)]
    return said + soon


def _open_loop_needs(loops: List[Dict[str, Any]], now: datetime, tz: ZoneInfo) -> List[dict]:
    live: List[Dict[str, Any]] = []
    for l in loops:
        if (l.get("status") or "open") != "open":
            continue
        snooze = _parse(l.get("snooze_until"))
        if snooze is not None and snooze > now:
            continue
        if float(l.get("priority") or 0) < OPEN_LOOP_MIN_PRIORITY:
            continue
        live.append(l)
    # Fresh loops first: one nudged 20 times is one the owner has been declining
    # for months, and it should not sit above something new.
    live.sort(key=lambda l: (int(l.get("nudge_count") or 0), -float(l.get("priority") or 0)))
    out: List[dict] = []
    snooze_until = _iso(_next_morning(now, tz))
    for i, l in enumerate(live[:MAX_OPEN_LOOPS]):
        conv = l.get("source_conversation_id")
        href = f"/chat?c={conv}" if conv else "/settings/proactive"
        out.append({
            "id": f"open_loop:{l['id']}",
            "kind": "open_loop",
            "tone": "warn",
            "rank": 3,
            # Position-based so the fresh-first order survives the global sort.
            "priority": 0.85 - i * 0.01,
            "title": (l.get("description") or "Open loop")[:140],
            "detail": "Still open." if not l.get("nudge_count") else f"Nudged {l['nudge_count']}×.",
            "href": href,
            "actions": [
                _open_link("open", href, "Open thread"),
                _action("snooze", "Snooze", "PATCH", f"/api/proactive/open-loops/{l['id']}",
                        {"status": "snoozed", "snooze_until": snooze_until}),
                _action("done", "Done", "PATCH", f"/api/proactive/open-loops/{l['id']}",
                        {"status": "resolved"}, primary=True),
            ],
        })
    return out


def _event_needs(events: List[Dict[str, Any]], now: datetime) -> List[dict]:
    horizon = now + timedelta(hours=24)
    soon: List[tuple] = []
    for e in events:
        if e.get("recurrence_pattern"):
            continue
        if e.get("type") in PLUMBING_EVENT_TYPES:
            continue  # a wake Edward asked for is his, not the owner's
        if (e.get("status") or "pending") != "pending":
            continue
        if e.get("today_done_at"):
            continue  # The owner's "Done": off Today; the reminder still fires
        at = _parse(e.get("next_fire_at"))
        if at is None or at > horizon or at < now - timedelta(minutes=5):
            continue
        soon.append((at, e))
    soon.sort(key=lambda p: p[0])
    out: List[dict] = []
    for at, e in soon[:MAX_EVENTS]:
        mins = int((at - now).total_seconds() // 60)
        when = "now" if mins <= 0 else f"in {_humanize_minutes(mins)}"
        out.append({
            "id": f"event:{e['id']}",
            "kind": "event",
            "tone": "info",
            "rank": 4,
            "priority": 0.5,
            "title": (e.get("description") or "Scheduled")[:140],
            "detail": f"Scheduled {when}.",
            "href": "/settings/events",
            "at": _iso(at),
            # Every need ships with its Done (2026-12-20: a reminder he set
            # sat in the tab bar's count for a day with only "Open events").
            # Done hides the card; it never cancels the reminder.
            "actions": [_open_link("open", "/settings/events", "Open events"),
                        _action("done", "Done", "POST", f"/api/today/event/{quote(str(e['id']), safe='')}/done",
                                primary=True)],
        })
    return out


# A coding session of Edward's reaches the owner only for what only the owner can give
# it: a login, a key, a password. Anything else it asks, Edward
# answers himself. The owner's own sessions waiting on them are always theirs.
_ONLY_OWNER = re.compile(r"/login|log ?in|sign ?in|authenticat|password|api key|token|credential|secret|"
                       r"verification code|2fa|one-time code|passkey", re.I)


def _session_needs(sessions: Optional[List[Dict[str, Any]]], now: datetime) -> List[dict]:
    """One card per session that needs the owner, or that finished something they
    asked for (12 h, until their Done). Never a running one, never a stale
    listing (the Air asleep: old news). Pure."""
    from urllib.parse import quote

    out: List[dict] = []
    seen: set = set()
    for s in sessions or []:
        ref = s.get("ref")
        if not ref or ref in seen or s.get("stale"):
            continue
        name = (s.get("name") or s.get("task") or "a session")[:80]
        task = (s.get("task") or name)[:110]
        owners = s.get("owner") == "owner"
        here = f"/settings/room/work?session={quote(str(ref), safe='')}"
        if s.get("state") == "blocked":
            asks = " ".join(str(s.get("waiting_for") or s.get("last_line") or "").split())
            if not owners and not _ONLY_OWNER.search(f"{s.get('waiting_for') or ''} {s.get('last_line') or ''}"):
                continue
            if s.get("today_done_asks") is not None and s["today_done_asks"] == asks:
                continue  # The owner put this question away; a new one is a new card
            seen.add(ref)
            who = "Your session" if owners else "My coding session"
            prompt = quote(f"About the {name} session ({ref}): ", safe="")
            out.append({
                "id": f"session:{ref}",
                "kind": "session",
                "tone": "warn",
                "rank": 2.5,
                "priority": 0.7,
                "title": f"{who} \u201c{name}\u201d is waiting on you",
                "detail": (f"It asks: {asks}" if asks else "It stopped to ask you something.")[:160],
                "href": here,
                "at": s.get("started_at"),
                "actions": [_open_link("answer", here, "Answer"),
                            _open_link("ask", f"/chat?prompt={prompt}", "Ask Edward"),
                            _action("done", "Done", "POST",
                                    f"/api/agents/sessions/{quote(str(ref), safe=':')}/done")],
            })
            continue
        if owners or s.get("state") != "done" or not s.get("asked_by_owner") or s.get("today_done_at"):
            continue
        at = _parse(s.get("finished_at"))
        if at is None or at < now - timedelta(hours=SESSION_DONE_HOURS):
            continue
        seen.add(ref)
        conv = s.get("conversation_id")
        href = f"/chat?c={conv}" if conv else here
        cost = s.get("cost_usd")
        detail = " · ".join(p for p in (
            " ".join(str(s.get("last_line") or "").split())[:110] or None,
            f"${cost:.2f}" if isinstance(cost, (int, float)) else None) if p)
        out.append({
            "id": f"session:{ref}",
            "kind": "session",
            "tone": "edward",
            "rank": 6,
            "priority": 0.5,
            "title": f"Finished: {task}",
            "detail": detail or "It's done — the details are in the session.",
            "href": href,
            "at": _iso(at),
            "actions": [_open_link("open", href, "Open"),
                        _action("done", "Done", "POST", f"/api/agents/sessions/{quote(str(ref), safe=':')}/done")],
        })
    return out[:MAX_SESSIONS]


def _sessions_presence(sessions: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, int]]:
    """How many coding sessions he is watching work right now (the hero's
    "watching 2 coding sessions"). None before the first listing."""
    if sessions is None:
        return None
    return {"working": sum(1 for s in sessions if s.get("state") == "working" and not s.get("stale"))}


# --------------------------------------------------------------------------
# did
# --------------------------------------------------------------------------

# Where a note without a link of its own opens: the thread it came from.
_NOTE_HREF_BY_KIND = {"mind": "/chat?c=edward-mind", "whisper": "/settings/heartbeat"}


def _note_href(n: dict) -> str:
    href = n.get("href")
    if isinstance(href, str) and href and href != "/today":
        return href
    return _NOTE_HREF_BY_KIND.get(str(n.get("kind") or ""), "/today")


def note_flag(href: Any) -> Tuple[Optional[str], Optional[str]]:
    """(flag id, ask) from a note's link: ``…?flag=<id>[&ask=rewrite]``. Pure."""
    if not isinstance(href, str) or "flag=" not in href:
        return None, None
    try:
        q = parse_qs(urlsplit(href).query)
    except ValueError:
        return None, None
    return (q.get("flag") or [None])[0], (q.get("ask") or [None])[0]


def _title_key(title: Any) -> str:
    return " ".join(str(title or "").lower().split())


def _pursuit_wait_needs(pursuits: List[Dict[str, Any]], now: datetime) -> List[dict]:
    """What waits on the owner in a task they handed over: one card per open
    pursuit with a question, titled by the task, with the question to answer
    (``ask``). It stays until they answer — a note would expire. Pure."""
    out: List[dict] = []
    for p in pursuits or []:
        w = p.get("waiting_on_owner")
        if p.get("status") not in ("active", "paused") or not isinstance(w, dict) or not w.get("question"):
            continue
        href = f"/settings/pursuits?p={p.get('id')}"
        at = _parse(w.get("asked_at"))
        out.append({
            "id": f"pursuit_wait:{p.get('id')}",
            "kind": "pursuit_wait",
            "tone": "edward",
            "title": p.get("title") or "Something I'm working on",
            "detail": str(w.get("question"))[:200],
            "href": href,
            "at": _iso(at) if at else None,
            "priority": 0.65,
            "rank": ASK_RANK,
            "pursuit_id": p.get("id"),
            # The question as a card, answered where it is (2026-12-21); its
            # page is one tap away for the rest of the task.
            "ask": {k: v for k, v in w.items() if k != "since"},
            "actions": [{"id": "open", "label": "Open", "method": "GET", "url": href, "primary": False}],
        })
    return out


def _is_the_wait(note: dict, wait: Optional[dict]) -> bool:
    """Is this the note that asked what its task waits on: by its id, or its
    words for a wait from before questions had one. Pure."""
    return bool(wait) and (note.get("id") == wait.get("id") or note.get("body") == wait.get("question"))


def _note_needs(notes: List[dict], now: datetime) -> Tuple[List[dict], int]:
    """A need always carries ``href`` and ``tone``: the page hands ``href`` to
    Next's <Link>, which throws on undefined in a production build — the
    mind's link-less notes turned the PWA's start page into "Application
    error" on 2026-09-21/22.

    Notes sharing a title are one card (the newest carries it, ``count``
    says how many, "Done" clears them all), but one with choices is its own:
    each is a fork of its own. So is each question about a task: they all
    bear its title. ``ask`` is the question to answer, where there is one
    (2026-12-21). At most ``MAX_NOTE_NEEDS`` cards, questions first, then
    newest first. Returns (needs, how many more cards)."""
    live: List[tuple] = []
    for n in notes:
        if not n.get("needs_you") or n.get("kind") == IDEA_KIND or n.get("resolved"):
            continue
        exp = _parse(n.get("expires_at"))
        if exp is not None and exp <= now:
            continue
        if note_flag(n.get("href"))[0]:
            continue  # a contradiction question: its flag left with consolidation
        live.append((_parse(n.get("created_at")) or now, n))
    live.sort(key=lambda t: t[0], reverse=True)

    groups: Dict[str, List[tuple]] = {}
    for item in live:
        n = item[1]
        ask = n.get("ask") or {}
        own = ask.get("choices") or (ask and n.get("pursuit_id"))
        groups.setdefault(str(n["id"]) if own else _title_key(n.get("title")), []).append(item)

    out: List[dict] = []
    for members in groups.values():
        at, n = members[0]
        href = _note_href(n)
        ids = [m[1]["id"] for m in members]
        detail = (n.get("body") or "")[:200]
        need = {
            "id": f"note:{n['id']}",
            "kind": "note",
            "tone": "edward",
            "title": n.get("title") or "A note from Edward",
            "detail": detail,
            "href": href,
            "at": _iso(at),
            "priority": 0.6,
            "rank": ASK_RANK if n.get("ask") else 3.5,
            "count": len(ids),
            "note_ids": ids,
            "actions": [{"id": "open", "label": "Open", "method": "GET", "url": href, "primary": False}],
            **({"ask": n["ask"]} if n.get("ask") else {}),
        }
        need["actions"].append(_done(f"/api/notes/{ids[0]}/dismiss", ids[1:], primary=True))
        out.append(need)
    out.sort(key=lambda n: "ask" not in n)
    return out[:MAX_NOTE_NEEDS], max(0, len(out) - MAX_NOTE_NEEDS)


def _answered(ask: Optional[dict]) -> Optional[str]:
    """What became of a question the owner answered, for its row in "What I did":
    every device says what they picked (2026-12-21). Pure."""
    said = (ask or {}).get("answer")
    if not said:
        return None
    if said.get("choice") is not None:
        return f"You picked {said.get('text')}."
    return f"You said “{str(said['text'])[:120]}”" if said.get("text") else "You answered it in the chat."


def _answer_href(ask: Optional[dict]) -> Optional[str]:
    """The chat his answer went to: where Edward is at work on it. Pure."""
    thread = ((ask or {}).get("answer") or {}).get("thread")
    return f"/chat?c={thread}" if thread else None


# The owner's finished and stopped pursuits stay in "What I did" this long.
PURSUIT_DID_DAYS = 2


def _midnight(now: datetime, tz: ZoneInfo) -> datetime:
    """When the owner's day began."""
    return now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def did_since(now: datetime, tz: ZoneInfo) -> datetime:
    """Where "What I did" starts: local midnight, or ``DID_MIN_HOURS`` back
    when that is earlier — at 8 pm the day so far, at 7 am last evening
    too. One window for every row (it used to mix since-midnight counts
    with rolling 24 h lists). Pure."""
    return min(_midnight(now, tz), now - timedelta(hours=DID_MIN_HOURS))


def _times(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def _wakes_row(wakes: List[Dict[str, Any]], midnight: datetime) -> Optional[dict]:
    """Every wake of the mind in the window as one row: "Woke 6 times ·
    acted on 2". A wake skipped for quota did not happen. ``count_today``
    and ``acted_today`` are the ones since ``midnight``: the window reaches
    back into yesterday until six in the evening, and the app's "I've woken
    28 times today" must not (2026-12-21)."""
    rows = []
    for w in wakes:
        at = _parse(w.get("at"))
        if at is None or w.get("outcome") == "skipped":
            continue
        rows.append((at, w))
    if not rows:
        return None
    rows.sort(key=lambda p: p[0], reverse=True)
    n = len(rows)
    acted = sum(1 for _, w in rows if w.get("outcome") == "acted")
    failed = sum(1 for _, w in rows if w.get("outcome") == "failed")
    parts = [f"Woke {_times(n)}"]
    if acted:
        parts.append("acted" if n == 1 else f"acted on {acted}")
    elif not failed:
        parts.append("left things alone")
    if failed:
        parts.append(f"{failed} failed")
    latest_at, _ = rows[0]
    today = [w for at, w in rows if at >= midnight]
    # What he last *said*: a failed wake's note is an error class, and the
    # title already counts the failures (review 2026-09-26).
    said = next((w for _, w in rows if w.get("outcome") != "failed"), {})
    return {
        "id": "wakes:recent",
        "kind": "wakes",
        "title": " · ".join(parts),
        "detail": " ".join(str(said.get("note") or "").split())[:160],
        "at": _iso(latest_at),
        "href": "/settings/thoughts",
        "count": n,
        "count_today": len(today),
        "acted_today": sum(1 for w in today if w.get("outcome") == "acted"),
        "sort": latest_at,
    }


def _did(inputs: TodayInputs, now: datetime, tz: ZoneInfo) -> List[dict]:
    since = did_since(now, tz)
    out: List[dict] = []
    # Notes sharing a title are one row, like the cards they were: "Done"
    # expires a question now, and seven dismissed "Which is right?" cards
    # must not come back as seven rows. The newest carries the row.
    note_rows: Dict[str, dict] = {}
    for n in sorted(inputs.notes, key=lambda n: _parse(n.get("created_at")) or now, reverse=True):
        if n.get("kind") == IDEA_KIND:
            continue  # ideas have their own list; they are not history
        if n.get("needs_you"):
            exp = _parse(n.get("expires_at"))
            if exp is None or exp > now:
                continue  # still a need, not history
        at = _parse(n.get("created_at"))
        if at is None or at < since:
            continue
        key = _title_key(n.get("title"))
        if key in note_rows:
            note_rows[key]["count"] += 1
            continue
        note_rows[key] = {
            "id": f"note:{n['id']}",
            "kind": "note",
            "title": n.get("title") or "A note from Edward",
            "detail": _answered(n.get("ask")) or (n.get("body") or "")[:160],
            "at": _iso(at),
            "href": _answer_href(n.get("ask")) or _note_href(n),
            "count": 1,
            "sort": at,
        }
    out.extend(note_rows.values())
    c = inputs.triage_counts or {}
    if c.get("total"):
        # Plain words, not the heartbeat's (review 2026-09-26): "Read 47
        # messages · 4 for you", then what became of the rest.
        total = int(c["total"])
        title = f"Read {total} message{'s' if total != 1 else ''}"
        if c.get("escalated"):
            title += f" · {c['escalated']} for you"
        rest = []
        if c.get("noted"):
            rest.append(f"Remembered {c['noted']}")
        if c.get("handled_by_owner"):
            rest.append(f"you answered {c['handled_by_owner']} yourself")
        if c.get("dismissed"):
            rest.append(f"{c['dismissed']} needed nothing")
        if rest:
            rest[0] = rest[0][:1].upper() + rest[0][1:]
        # Stamped with the newest message it counted, not the page load.
        latest = _parse(c.get("latest_at")) or now
        out.append({
            "id": "triage:today",
            "kind": "triage",
            "title": title,
            "detail": " · ".join(rest),
            "at": _iso(latest),
            "href": "/settings/heartbeat",
            "sort": latest,
        })

    wakes = _wakes_row([w for w in inputs.wakes if (_parse(w.get("at")) or since) >= since], _midnight(now, tz))
    if wakes is not None:
        out.append(wakes)

    # Fired events: recurring ones collapse to one row with a count. The
    # scheduler's own plumbing never shows (the wakes are the row above).
    grouped: Dict[str, dict] = {}
    for e in inputs.fired_events:
        if e.get("type") in PLUMBING_EVENT_TYPES:
            continue
        at = _parse(e.get("last_fired_at"))
        if at is None:
            continue
        key = f"rec:{e.get('description')}" if e.get("recurrence_pattern") else f"one:{e.get('id')}:{at.isoformat()}"
        g = grouped.setdefault(key, {"count": 0, "latest": at, "e": e})
        g["count"] += 1
        if at > g["latest"]:
            g["latest"] = at
    for key, g in grouped.items():
        e = g["e"]
        desc = (e.get("description") or "Scheduled event")[:120]
        detail = f"×{g['count']} today" if g["count"] > 1 else ""
        out.append({
            "id": f"fired:{key}",
            "kind": "event_fired",
            "title": desc,
            "detail": detail,
            "at": _iso(g["latest"]),
            "href": "/settings/events",
            "sort": g["latest"],
        })

    # What he chose to do on his own, each linking to the entry that says
    # why (thought journal, 2026-09-25).
    for a in inputs.actions:
        at = _parse(a.get("at"))
        if at is None or not a.get("thought_id") or at < now - timedelta(hours=ACTION_WINDOW_HOURS):
            continue
        out.append({
            "id": f"action:{a.get('ledger_id')}",
            "kind": "action",
            "title": a.get("title") or "Acted on my own",
            "detail": (a.get("first_line") or "")[:160],
            "at": _iso(at),
            "href": f"/chat?c={a['thought_id']}",
            "sort": at,
        })

    # The owner's pursuits that finished or stopped in the last two days:
    # every end shows, the result as detail, the page as the link.
    for g in inputs.pursuits:
        at = _parse(g.get("closed_at"))
        if g.get("mine") or g.get("status") not in ("done", "given_up") or at is None:
            continue
        if at < now - timedelta(days=PURSUIT_DID_DAYS):
            continue
        if g.get("status") == "done":
            word = "Finished for you"
        elif g.get("closed_by") == "owner":
            word = "Stopped as you asked"
        else:
            word = "Stopped"
        out.append({
            "id": f"pursuit:{g.get('id')}",
            "kind": "pursuit",
            "title": f"{word}: {g.get('title') or 'a task'}",
            "detail": " ".join(str(g.get("result") or "").split())[:160],
            "at": _iso(at),
            "href": f"/settings/pursuits?p={g.get('id')}",
            "sort": at,
        })

    # A goal of his own he finished or gave up on: his, so the owner sees
    # him being someone.
    for g in inputs.pursuits:
        at = _parse(g.get("closed_at"))
        if not g.get("mine") or g.get("status") not in ("done", "given_up") or at is None or at < since:
            continue
        word = "Finished" if g.get("status") == "done" else "Put down"
        out.append({
            "id": f"own_goal:{g.get('id')}",
            "kind": "own_goal",
            "title": f"{word} something of my own: {g.get('title') or 'a goal'}",
            "detail": (g.get("result") or "")[:160],
            "at": _iso(at),
            "href": "/settings/room/work",
            "sort": at,
        })

    for c in inputs.calls:
        at = _parse(c.get("ended_at"))
        if at is None or c.get("status") not in ("done", "failed"):
            continue
        result = str(c.get("call_result") or c.get("status") or "").replace("_", " ").replace("-", " ")
        whom = c.get("who") or c.get("to_number")
        out.append({
            "id": f"call:{c.get('id')}",
            "kind": "call",
            "title": (f"{whom or 'Someone'} rang me" if c.get("direction") == "inbound"
                      else f"Called {whom or 'someone'}" + (f" · {result}" if result else "")),
            "detail": " ".join(str(c.get("summary") or c.get("goal") or "").split())[:160],
            "at": _iso(at),
            "href": f"/settings/calls?call={c.get('id')}",
            "sort": at,
        })

    for w in inputs.wishes:
        at = _parse(w.get("created_at")) or now
        out.append({
            "id": f"wish:{w.get('id')}",
            "kind": "wish",
            "title": f"On my list: {w.get('title') or 'untitled'}",
            "detail": (w.get("why") or "")[:160],
            "at": _iso(at),
            "href": f"/settings/wishlist?id={w.get('id')}",
            "sort": at,
        })

    # One window for every row, but an end of the owner's task stays two days
    #: a task that stopped overnight is still news the next evening.
    out = [d for d in out if d["sort"] >= since or d["kind"] == "pursuit"]
    out.sort(key=lambda d: d["sort"], reverse=True)
    for d in out:
        d.pop("sort", None)
    return out[:MAX_DID]


# --------------------------------------------------------------------------
# compose
# --------------------------------------------------------------------------

# "This week, for you" (2026-12-21): on Sundays in the owner's zone, each of
# their tasks with its last line — open ones, and those that ended this week.
# A view of the data, never a push; his own goals are not in it.
WEEK_DAYS = 7
MAX_WEEK_ITEMS = 8
_LOG_STAMP = re.compile(r"^\s*\[\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?Z?\]\s*")


def _this_week(pursuits: List[Dict[str, Any]], now: datetime, tz: ZoneInfo) -> Optional[dict]:
    if now.astimezone(tz).weekday() != 6:
        return None
    open_items: List[dict] = []
    ended: List[Tuple[datetime, dict]] = []
    for g in pursuits or []:
        if g.get("mine"):
            continue
        status = g.get("status")
        item = {"id": g.get("id"), "title": g.get("title") or "a task", "status": status,
                "href": f"/settings/pursuits?p={g.get('id')}"}
        if status in ("active", "paused"):
            last = _LOG_STAMP.sub("", str(g.get("last_note") or "")).strip()
            item["line"] = " ".join(last.split())[:200] or "Started; nothing on its log yet."
            open_items.append(item)
        elif status in ("done", "given_up"):
            at = _parse(g.get("closed_at"))
            if at is None or at < now - timedelta(days=WEEK_DAYS):
                continue
            word = "Finished" if status == "done" else "Stopped"
            result = " ".join(str(g.get("result") or "").split())[:200]
            item["line"] = f"{word}: {result}" if result else word
            ended.append((at, item))
    ended.sort(key=lambda x: x[0], reverse=True)
    items = (open_items + [i for _at, i in ended])[:MAX_WEEK_ITEMS]
    if not items:
        return None
    return {"title": "This week, for you", "items": items}


def _approval_needs(rows: List[Dict[str, Any]], now: datetime) -> List[dict]:
    """A send the taint gate held is the owner's to answer: Approve / Deny / Open.
    The rows are naive UTC, like the table."""
    if not rows:
        return []
    from services.approvals_service import approval_needs
    return approval_needs(rows, now.astimezone(timezone.utc).replace(tzinfo=None))


def _next_wake(events: List[Dict[str, Any]], now: datetime) -> Tuple[Optional[datetime], Optional[str]]:
    """The mind's next wake from the pending scheduled events: a fixed tick
    (its kind: morning / evening / reflect …) or one he asked for (self)."""
    best: Optional[Tuple[datetime, str]] = None
    for e in events:
        if e.get("type") not in WAKE_EVENT_TYPES or (e.get("status") or "pending") != "pending":
            continue
        at = _parse(e.get("next_fire_at"))
        if at is None or at < now - timedelta(minutes=5):
            continue
        reason = "self" if e.get("type") == "mind_wake" else (e.get("kind") or "tick")
        if best is None or at < best[0]:
            best = (at, reason)
    return best if best is not None else (None, None)


def _presence(inputs: TodayInputs, now: datetime) -> Dict[str, Any]:
    """What Edward is doing, from real signals only (the design contract:
    the animation is a claim). ``listening`` is None when the heartbeat's
    state could not be read, [] when it is not running."""
    st = inputs.status or {}
    listening: Optional[List[str]] = None
    if st:
        tracks = st.get("tracks") or {}
        listening = [t for t in LISTEN_TRACKS if (tracks.get(t) or {}).get("enabled")] if st.get("running") else []
    wakes = sorted(((at, w) for w in inputs.wakes if (at := _parse(w.get("at"))) is not None),
                   key=lambda p: p[0], reverse=True)
    last_at, last = wakes[0] if wakes else (None, {})
    next_at, next_reason = _next_wake(inputs.events, now)
    return {
        "listening": listening,
        "last_look_at": _iso(_parse(st.get("last_triage_at"))),
        "mind": {
            "last_wake_at": _iso(last_at),
            "last_reason": last.get("source"),
            "last_outcome": last.get("outcome"),
            "last_line": " ".join(str(last.get("note") or "").split())[:200] or None,
            "next_wake_at": _iso(next_at),
            "next_wake_reason": next_reason,
        },
        "sessions": _sessions_presence(inputs.sessions),
        "spent_today_usd": None if inputs.spent_today is None else round(inputs.spent_today, 2),
    }


def _compact_status(st: Dict[str, Any]) -> Dict[str, Any]:
    """The two heartbeat fields the page read before ``presence`` (the raw
    status was ~80 keys of triage configuration)."""
    if not st:
        return {}
    return {"running": bool(st.get("running")), "last_triage_at": _iso(_parse(st.get("last_triage_at")))}


def compose_today(inputs: TodayInputs, now: Optional[datetime] = None, tz_name: str = "UTC") -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")

    heartbeat_needs, more_threads = _heartbeat_needs(inputs.heartbeat, now)
    wait_needs = _pursuit_wait_needs(inputs.pursuits, now)
    # A waiting question's own note is the same card; what else he
    # asked about that task is a card of its own (2026-12-21).
    waits = {n["pursuit_id"]: n["ask"] for n in wait_needs}
    note_needs, more_notes = _note_needs([n for n in inputs.notes
                                          if not _is_the_wait(n, waits.get(n.get("pursuit_id")))], now)
    needs: List[dict] = []
    needs += _dose_needs(inputs.board or {}, now, tz)
    needs += _calendar_needs(inputs.heartbeat, now, tz)
    needs += heartbeat_needs
    needs += _open_loop_needs(inputs.open_loops, now, tz)
    needs += _event_needs(inputs.events, now)
    needs += _session_needs(inputs.sessions, now)
    needs += wait_needs
    needs += note_needs
    needs += _approval_needs(inputs.approvals, now)
    needs.sort(key=lambda n: (n["rank"], -n["priority"]))
    for n in needs:
        n.pop("rank", None)

    local_today = now.astimezone(tz).date()
    convs: List[dict] = []
    thoughts_today = 0
    for c in inputs.conversations:
        src = c.get("source") or "user"
        at = _parse(c.get("updated_at"))
        if src in OWNER_SOURCES:
            if len(convs) < MAX_CONVERSATIONS:
                convs.append({
                    "id": c["id"],
                    "title": c.get("title") or "Untitled",
                    "source": src,
                    "updated_at": _iso(at) if at else c.get("updated_at"),
                    "href": f"/chat?c={c['id']}",
                })
        elif at is not None and at.astimezone(tz).date() == local_today:
            thoughts_today += 1

    return {
        "generated_at": _iso(now),
        "needs": needs,
        # Cards past the caps, by kind: "and 3 more notes".
        "overflow": {"note": more_notes, "heartbeat": more_threads},
        # "Working on" (2026-11-08): the long jobs, not needs — the owner
        # does not have to do anything about them, which is the point.
        "working_on": [w for w in (inputs.pursuits or []) if w.get("status") in ("active", "paused")],
        "this_week": _this_week(inputs.pursuits, now, tz),
        "did": _did(inputs, now, tz),
        "did_since": _iso(did_since(now, tz)),
        "conversations": convs,
        "thoughts_today": thoughts_today,
        "status": _compact_status(inputs.status or {}),
        "presence": _presence(inputs, now),
    }


# --------------------------------------------------------------------------
# gather (I/O)
# --------------------------------------------------------------------------

async def _safe(label: str, coro, default):
    try:
        return await coro
    except Exception as exc:  # noqa: BLE001 — one source must not kill the feed
        logger.warning("today: %s unavailable: %s", label, exc)
        return default


async def _board():
    from services import hub_service
    return await hub_service.get_board()


async def _heartbeat(now: datetime):
    from sqlalchemy import select, desc, or_
    from services import missed_texts
    from services.database import async_session, HeartbeatEventModel, IMessageChatConversationModel

    cutoff = (now - timedelta(hours=24)).replace(tzinfo=None)
    async with async_session() as session:
        rows = (await session.execute(
            select(HeartbeatEventModel)
            .where(HeartbeatEventModel.created_at >= cutoff)
            .where(HeartbeatEventModel.triage_status.in_(["escalated", "mention", "calendar_urgent"]))
            # A text is there only when the owner missed it (below).
            .where(or_(HeartbeatEventModel.source != "imessage", HeartbeatEventModel.triage_status != "escalated"))
            # Filtered here too so what the mind already saw cannot crowd
            # the unseen out (see _unseen_by_the_mind).
            .where(or_(HeartbeatEventModel.notified_at.is_(None),
                       HeartbeatEventModel.notification_batch_id == GAVE_UP_BATCH_ID))
            .order_by(desc(HeartbeatEventModel.created_at))
            # Read well past the card cap: the rows collapse per thread
            # afterwards, and ten rows let one chatty thread hide the rest.
            .limit(HEARTBEAT_READ_ROWS)
        )).scalars().all()
        missed = {r.id: (r, want) for r, want in await _safe("missed texts", missed_texts.current(now), [])}
        rows = [r for r, _ in missed.values()] + [r for r in rows if r.id not in missed]
        chat_ids = {r.chat_identifier for r in rows if r.chat_identifier}
        conv_by_chat: Dict[str, str] = {}
        if chat_ids:
            maps = (await session.execute(
                select(IMessageChatConversationModel).where(
                    IMessageChatConversationModel.chat_identifier.in_(list(chat_ids))
                )
            )).scalars().all()
            conv_by_chat = {m.chat_identifier: m.conversation_id for m in maps}
    return [{
        "id": r.id,
        "source": r.source,
        "contact_name": r.contact_name,
        "chat_name": r.chat_name,
        "sender": r.sender,
        "summary": r.summary,
        "triage_status": r.triage_status,
        "created_at": r.created_at,
        "chat_identifier": r.chat_identifier,
        "conversation_id": conv_by_chat.get(r.chat_identifier or ""),
        "notified_at": r.notified_at,
        "notification_batch_id": r.notification_batch_id,
        **({"missed": missed[r.id][1]} if r.id in missed else {}),
    } for r in rows]


async def events_waiting(now: datetime) -> List[Dict[str, Any]]:
    """``waiting_events`` over the stored rows, on the owner's clock."""
    from services.timezone_utils import get_user_tz

    return waiting_events(await _heartbeat(now), now, get_user_tz())


def _naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


async def _triage_counts(start: datetime):
    """Counts by triage status since ``start`` (``did_since``), plus the
    newest counted message's time, which stamps the digest row."""
    from sqlalchemy import select, func
    from services.database import async_session, HeartbeatEventModel

    since = _naive_utc(start)
    async with async_session() as session:
        rows = (await session.execute(
            select(HeartbeatEventModel.triage_status, func.count(), func.max(HeartbeatEventModel.created_at))
            .where(HeartbeatEventModel.created_at >= since)
            .where(HeartbeatEventModel.is_from_user == False)  # noqa: E712 — the owner's own texts aren't triaged
            .group_by(HeartbeatEventModel.triage_status)
        )).all()
    counts: Dict[str, Any] = {status or "pending": int(n) for status, n, _ in rows}
    counts["total"] = sum(counts.values())
    latest = max((at for _, _, at in rows if at is not None), default=None)
    counts["latest_at"] = _iso(_parse(latest))
    return counts


async def _notes():
    from services.notes_service import note_dict, recent_notes

    return [note_dict(n) for n in await recent_notes(hours=24, limit=60)]


async def mark_heartbeat_done(event_id: str, also: List[str] = ()) -> Optional[int]:
    """The owner pressed "Done" on a message card: its events are stamped as seen
    (``notified_at``, batch ``owner:done``) — the mark the mind puts on what
    it considered, so neither Today nor the next wake's "Waiting on you"
    lists them again. Only the ids the card carried: a message that arrived
    after Today loaded stays a new card. None when ``event_id`` is unknown;
    else how many were stamped."""
    from sqlalchemy import select
    from services.database import async_session, HeartbeatEventModel

    ids = [event_id] + [str(i) for i in (also or []) if i and str(i) != event_id][:100]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session() as session:
        rows = list((await session.execute(
            select(HeartbeatEventModel).where(HeartbeatEventModel.id.in_(ids))
        )).scalars().all())
        if not any(r.id == event_id for r in rows):
            return None
        done = 0
        for r in rows:
            if r.notification_batch_id != OWNER_DONE_BATCH_ID:    # the noticer has stamped a missed text already
                r.notified_at = now
                r.notification_batch_id = OWNER_DONE_BATCH_ID
                done += 1
        await session.commit()
    forget_needs_count()
    return done


async def _open_loops():
    from services.open_loop_service import get_open_loops
    loops = await get_open_loops(status="open", limit=50)
    return [{
        "id": l.id,
        "description": l.description,
        "priority": l.priority,
        "status": l.status,
        "snooze_until": l.snooze_until,
        "source_conversation_id": l.source_conversation_id,
        "nudge_count": getattr(l, "nudge_count", 0),
    } for l in loops]


def _event_meta(raw: Any) -> Dict[str, Any]:
    """A scheduled event's ``event_metadata`` JSON as a dict ({} when not one)."""
    import json

    if not raw:
        return {}
    try:
        meta = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


async def _events():
    """Pending events with their metadata ``type`` (and a tick's ``kind``):
    Edward's own plumbing is never a need, and the next wake is presence."""
    from services.scheduled_events_service import list_events
    rows = await list_events(status="pending", limit=200)
    out = []
    for e in rows:
        meta = _event_meta(getattr(e, "event_metadata", None))
        out.append({
            "id": e.id,
            "description": e.description,
            "next_fire_at": e.next_fire_at,
            "recurrence_pattern": e.recurrence_pattern,
            "status": e.status,
            "created_by": e.created_by,
            "type": meta.get("type"),
            "kind": meta.get("kind"),
            "today_done_at": meta.get("today_done_at"),
        })
    return out


async def mark_event_done(event_id: str) -> bool:
    """The owner pressed "Done" on a reminder's card: ``today_done_at`` goes into
    the event's metadata, so the card leaves Today (and the badge's count).
    The event stays pending and fires as planned. False when unknown."""
    import json
    from services.database import async_session, ScheduledEventModel

    async with async_session() as session:
        row = await session.get(ScheduledEventModel, event_id)
        if row is None:
            return False
        meta = _event_meta(row.event_metadata)
        meta["today_done_at"] = _iso(datetime.now(timezone.utc))
        row.event_metadata = json.dumps(meta)
        await session.commit()
    forget_needs_count()
    return True


async def _fired_events(start: datetime):
    """Events that fired since ``start`` (``did_since``), with their type."""
    from sqlalchemy import select, desc
    from services.database import async_session, ScheduledEventModel

    async with async_session() as session:
        rows = (await session.execute(
            select(ScheduledEventModel)
            .where(ScheduledEventModel.last_fired_at >= _naive_utc(start))
            .order_by(desc(ScheduledEventModel.last_fired_at))
            .limit(100)
        )).scalars().all()
    out = []
    for e in rows:
        # A recurring event keeps one row; fire_count within today is not
        # stored, so approximate today's fires from the cron cadence by
        # counting the row once per fire we can see (last_fired_at only).
        out.append({
            "id": e.id,
            "description": e.description,
            "recurrence_pattern": e.recurrence_pattern,
            "last_fired_at": e.last_fired_at,
            "type": _event_meta(e.event_metadata).get("type"),
        })
    return out


async def _mind_wakes(start: datetime):
    """The mind's ledger since ``start``; with none there, its last wake
    (presence still says when he last thought)."""
    from services import mind_service

    rows = await mind_service.recent(limit=300, since=start)
    return rows or await mind_service.recent(limit=1)


async def _agent_sessions():
    """The cached coding-session listing (never a wait on a host), each
    marked ``asked_by_owner`` when the thread that asked is the owner's own."""
    from services.agents import sessions_view

    rows = sessions_view.cached()
    if rows is None:
        return None
    out = [dict(r) for r in rows]
    convs = {r["conversation_id"] for r in out if r.get("state") == "done" and r.get("conversation_id")}
    owners: set = set()
    if convs:
        from services.conversation_service import get_conversation

        for cid in convs:
            try:
                conv = await get_conversation(cid)
            except Exception:  # noqa: BLE001
                conv = None
            if conv is not None and (getattr(conv, "source", None) or "user") in OWNER_SOURCES:
                owners.add(cid)
    for r in out:
        r["asked_by_owner"] = r.get("conversation_id") in owners or str(r.get("asked_by") or "").lower().startswith("owner")
    return out


async def _conversations():
    """The owner's recent threads plus every own-source conversation touched in
    the last 36h (so the composer can count today's thoughts)."""
    from sqlalchemy import select, desc, or_
    from services.database import async_session, ConversationModel
    from services.conversation_service import EDWARD_OWN_SOURCES

    since = (datetime.now(timezone.utc) - timedelta(hours=36)).replace(tzinfo=None)
    async with async_session() as session:
        owners = (await session.execute(
            select(ConversationModel)
            .where(or_(ConversationModel.source.in_(list(OWNER_SOURCES)), ConversationModel.source.is_(None)))
            .order_by(desc(ConversationModel.updated_at))
            .limit(MAX_CONVERSATIONS)
        )).scalars().all()
        own = (await session.execute(
            select(ConversationModel)
            .where(ConversationModel.source.in_(list(EDWARD_OWN_SOURCES)))
            .where(ConversationModel.updated_at >= since)
            .order_by(desc(ConversationModel.updated_at))
            .limit(200)
        )).scalars().all()
    rows = list(owners) + list(own)
    return [{
        "id": c.id,
        "title": c.title,
        "source": c.source or "user",
        "updated_at": c.updated_at,
    } for c in rows]


async def _status():
    from services.heartbeat.heartbeat_service import get_heartbeat_status
    st = get_heartbeat_status()
    if hasattr(st, "__await__"):
        st = await st
    return st if isinstance(st, dict) else {}


async def _wishes():
    from services.wishlist_service import wishes_since
    return await wishes_since(hours=24)


async def _pending_approvals():
    from services.approvals_service import list_approvals
    return await list_approvals(status="pending")


async def _mind_actions(now: datetime):
    from services.thought_journal import recent_action_entries
    return await recent_action_entries(hours=ACTION_WINDOW_HOURS, now=now)


async def _pursuits(now: datetime):
    """Open pursuits as Today's cards (``pursuit_logic.today_card``)."""
    from services import pursuit_service

    rows = await pursuit_service.list_pursuits()
    # Closed lately ride along for "What I did": his own goals and
    # The owner's finished and stopped ones.
    # and the week's for Sunday's "This week, for you".
    rows += await pursuit_service.recent_closed(days=max(PURSUIT_DID_DAYS, WEEK_DAYS), now=now)
    # Where the owner asked, for the card's link to the thread.
    rows = await pursuit_service.with_origins(rows)
    return [pursuit_service.public(p, now) for p in rows]


async def _calls(since: datetime):
    """Calls that ended in the "What I did" window (2026-12-20)."""
    from sqlalchemy import select

    from services.database import CallModel, async_session

    since_naive = since.astimezone(timezone.utc).replace(tzinfo=None) if since.tzinfo else since
    async with async_session() as session:
        rows = (await session.execute(select(CallModel).where(CallModel.ended_at >= since_naive)
                                      .order_by(CallModel.ended_at.desc()).limit(20))).scalars().all()
    from services import call_service

    names = await call_service.names_for(r.to_number for r in rows)
    return [{"id": r.id, "status": r.status, "call_result": r.call_result, "to_number": r.to_number,
             "direction": r.direction, "who": names.get(r.to_number), "goal": r.goal, "summary": r.summary,
             "ended_at": r.ended_at.replace(microsecond=0).isoformat() + "Z" if r.ended_at else None}
            for r in rows]


async def _spent_today():
    from services.llm_spend import spent_today
    return await spent_today()


async def get_today() -> Dict[str, Any]:
    """Every source at once, each on its own ``_safe`` (one broken source
    degrades the feed, never breaks it)."""
    import asyncio
    from services.timezone_utils import current_tz_name

    now = datetime.now(timezone.utc)
    tz_name = current_tz_name()
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")
    since = did_since(now, tz)

    (board, heartbeat, triage_counts, open_loops, events, fired,
     wishes, conversations, status, notes,
     approvals, actions, wakes, pursuits, sessions, calls, spent) = await asyncio.gather(
        _safe("board", _board(), {}),
        _safe("heartbeat", _heartbeat(now), []),
        _safe("triage", _triage_counts(since), {}),
        _safe("open_loops", _open_loops(), []),
        _safe("events", _events(), []),
        _safe("fired_events", _fired_events(since), []),
        _safe("wishes", _wishes(), []),
        _safe("conversations", _conversations(), []),
        _safe("status", _status(), {}),
        _safe("notes", _notes(), []),
        _safe("approvals", _pending_approvals(), []),
        _safe("actions", _mind_actions(now), []),
        _safe("wakes", _mind_wakes(since), []),
        _safe("pursuits", _pursuits(now), []),
        _safe("sessions", _agent_sessions(), None),
        _safe("calls", _calls(since), []),
        _safe("spent_today", _spent_today(), None),
    )
    inputs = TodayInputs(
        actions=actions,
        notes=notes,
        approvals=approvals,
        board=board or {},
        heartbeat=heartbeat,
        triage_counts=triage_counts,
        open_loops=open_loops,
        events=events,
        fired_events=fired,
        wishes=wishes,
        conversations=conversations,
        status=status,
        wakes=wakes,
        pursuits=pursuits,
        sessions=sessions,
        calls=calls,
        spent_today=spent,
    )
    feed = compose_today(inputs, now=now, tz_name=tz_name)
    _remember_needs(feed)  # the badge reads the count the owner just saw
    return feed


# --------------------------------------------------------------------------
# What waits on the owner, for GET /api/mind/now
# --------------------------------------------------------------------------
# The tab bar's badge (Today's since 2026-12-21) used to count unread journal
# entries, while nothing waited on the owner. It now
# reads Today's own count: its needs plus the cards past the caps, the same
# number the native app icon shows . mind/now is polled
# every 20 s by every open client, so the feed is composed at most once per
# NEEDS_FRESH_S; a cached count up to NEEDS_STALE_S old answers at once while
# a fresh one is composed in the background.

NEEDS_FRESH_S = 120.0
NEEDS_STALE_S = 900.0
_needs_cache: Optional[Tuple[int, float]] = None
_needs_task: Optional[Any] = None


def needs_count(feed: Optional[Dict[str, Any]]) -> Optional[int]:
    """Today's needs plus its overflow; None when there is no feed. Pure."""
    if not isinstance(feed, dict):
        return None
    overflow = feed.get("overflow") or {}
    extra = sum(int(v) for v in overflow.values() if isinstance(v, int) and v > 0) if isinstance(overflow, dict) else 0
    return max(0, len(feed.get("needs") or []) + extra)


def _reset_needs_cache() -> None:
    """Tests: forget the cached count."""
    global _needs_cache, _needs_task
    _needs_cache = None
    _needs_task = None


def forget_needs_count() -> None:
    """A Done just cleared a card: the next mind/now poll counts afresh, so
    the number on Today's tab goes down with the card, not up to two minutes on."""
    global _needs_cache
    _needs_cache = None


def _remember_needs(feed: Optional[Dict[str, Any]]) -> Optional[int]:
    global _needs_cache
    count = needs_count(feed)
    if count is not None:
        import time

        _needs_cache = (count, time.monotonic())
    return count


async def _compose_needs() -> Optional[int]:
    try:
        return _remember_needs(await get_today())
    except Exception as exc:  # noqa: BLE001 — unknown, never a 500
        print(f"[today] needs count unavailable: {type(exc).__name__}: {exc}")
        return None


async def needs_waiting() -> Optional[int]:
    """How many things on Today wait on the owner; None when Today can't be read."""
    import asyncio
    import time

    global _needs_task
    age = time.monotonic() - _needs_cache[1] if _needs_cache else None
    if age is not None and age < NEEDS_FRESH_S:
        return _needs_cache[0]
    if _needs_task is None or _needs_task.done():
        _needs_task = asyncio.ensure_future(_compose_needs())
    if age is not None and age < NEEDS_STALE_S:
        return _needs_cache[0]
    # Shielded: a caller's timeout leaves the count to land for the next poll.
    return await asyncio.shield(_needs_task)
