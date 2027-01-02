"""What a loop of his watches, and whether an event is one of them — pure.
The I/O is ``watch_service``.

A watch is his own data on a pursuit (``pursue(start|watch, watch=…)``):

* ``who`` — people: a name, a number, an address. Matches whoever sent it
  (contact name, display label, sender, address), and the owner's own lines that
  name them ("Priya I'll send you notes tonight").
* ``chats`` — a chat id or a chat's name.
* ``email_from`` — part of a sender's address or name, mail only.
* ``subject`` — part of a mail's subject.
* ``keywords`` — whole words in the text, subject or snippet.
* ``match`` — ``any`` (default: one field is enough) or ``all`` (every field
  he named must match).

URLs and files are what script jobs are for (``schedule kind=script``): a
watch is about what arrives, not what changes somewhere else.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from services.owner import owner_name

WATCH_KEYS = ("who", "chats", "email_from", "subject", "keywords")
MAX_ENTRIES = 20
MAX_ENTRY_CHARS = 120
ARRIVAL_TEXT_CHARS = 300


def _strings(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: List[str] = []
    for v in value:
        s = " ".join(str(v or "").split()).lower()[:MAX_ENTRY_CHARS]
        if s and s not in out:
            out.append(s)
    return out[:MAX_ENTRIES]


def clean_watch(raw: Any) -> Optional[Dict[str, Any]]:
    """His watch as stored: the known keys, lowercased lists, ``match``;
    None when there is nothing to watch. Pure."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, dict):
        return None
    out: Dict[str, Any] = {}
    for key in WATCH_KEYS:
        vals = _strings(raw.get(key))
        if vals:
            out[key] = vals
    if not out:
        return None
    out["match"] = "all" if str(raw.get("match") or "").strip().lower() == "all" else "any"
    return out


def describe(watch: Optional[Dict[str, Any]]) -> str:
    """One line for a pack: "who priya; subject lumen". Pure."""
    if not watch:
        return ""
    parts = [f"{k.replace('_', ' ')} {', '.join(watch[k])}" for k in WATCH_KEYS if watch.get(k)]
    joined = "; ".join(parts)
    return joined + (" (all of them)" if watch.get("match") == "all" and len(parts) > 1 else "")


def _word(entry: str, hay: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(entry) + r"(?![a-z0-9])", hay) is not None


def _any_word(entries: Iterable[str], hays: Iterable[str]) -> bool:
    hays = [h.lower() for h in hays if h]
    return any(_word(e, h) for e in entries for h in hays)


def field_hits(watch: Dict[str, Any], ev: Dict[str, Any]) -> Dict[str, bool]:
    """Which of his named fields this event matches. Pure.

    ``ev``: ``source``, ``from_me``, ``who`` (names/addresses of the sender,
    and of the recipients for mail the owner sent), ``chat``, ``chat_name``,
    ``subject``, ``text``."""
    who = [str(w) for w in ev.get("who") or [] if w]
    text = str(ev.get("text") or "")
    subject = str(ev.get("subject") or "")
    is_mail = ev.get("source") in ("gmail", "email")
    hits: Dict[str, bool] = {}
    if watch.get("who"):
        people = who + ([text] if ev.get("from_me") else [])
        hits["who"] = _any_word(watch["who"], people)
    if watch.get("chats"):
        chat = str(ev.get("chat") or "").lower()
        name = str(ev.get("chat_name") or "").lower()
        hits["chats"] = any(c and (c == chat or c == name or (chat and chat.endswith(c))) for c in watch["chats"])
    if watch.get("email_from"):
        hay = " ".join(who).lower()
        hits["email_from"] = is_mail and any(e in hay for e in watch["email_from"])
    if watch.get("subject"):
        hits["subject"] = bool(subject) and any(e in subject.lower() for e in watch["subject"])
    if watch.get("keywords"):
        hits["keywords"] = _any_word(watch["keywords"], [text, subject])
    return hits


def matches(watch: Optional[Dict[str, Any]], ev: Dict[str, Any]) -> bool:
    """Whether a stored event is one his loop watches. Pure."""
    if not watch:
        return False
    hits = field_hits(watch, ev)
    if not hits:
        return False
    return all(hits.values()) if watch.get("match") == "all" else any(hits.values())


# On the line of an arrival nobody he named sent, right after "arrived: ":
# before anything the sender wrote, his name included.
BY_WORDS = "(only its words match) "


def by_words(watch: Dict[str, Any], ev: Dict[str, Any]) -> bool:
    """Did only its words (a keyword, the subject) bring this to the loop, not
    who sent it or the chat it is in? Then anyone may have sent it. Pure."""
    hits = field_hits(watch, ev)
    return not ev.get("from_me") and not any(hits.get(k) for k in ("who", "chats", "email_from"))


def arrival_line(ev: Dict[str, Any], clock: str, *, by_words: bool = False) -> str:
    """The log line a match leaves: who, where, when, what, and the event it
    came from (``hb:<id>``, also how a second match is known). Pure."""
    who = f"{owner_name()}" if ev.get("from_me") else (next((str(w) for w in ev.get("who") or [] if w), "") or "someone")
    where = ev.get("chat_name") or ev.get("chat") or ("mail" if ev.get("source") in ("gmail", "email") else "")
    body = " ".join(str(ev.get("text") or "").split())
    if ev.get("subject") and str(ev["subject"]).lower() not in body.lower():
        body = f"{ev['subject']} — {body}" if body else str(ev["subject"])
    body = body[:ARRIVAL_TEXT_CHARS]
    there = f" in {where}" if where else ""
    return f"arrived: {BY_WORDS if by_words else ''}{who}{there} · {clock}: {body} (hb:{ev.get('id')})"


# ------------------------------------------------------------ churn --
# A keyword watch on a busy chat ("dates") can fire a wake for every photo and
# joke in it, and every one does nothing. Cost plumbing, not a judgement: after
# ``CHURN_NOOPS`` wakes in a row from the same chat that did nothing, further
# matches from there still go on the log but come together as one wake every
# ``CHURN_BATCH``, and the pack says so (``churn_lines``). A wake that acted
# resets the count. The state is one dict per chat on the pursuit
# (``pursuits.watch_churn_json``), times as ISO strings:
#   name     the chat as he reads it
#   matched  matches since the last reset; since — the first of them
#   noop     wakes in a row that did nothing (``left_alone``)
#   idle     matches those wakes covered
#   open     matches no settled wake has covered yet
#   pending  when the wake that will cover ``open`` was asked for
#   last_at  when a wake was last asked for from this chat
CHURN_NOOPS = 3
CHURN_BATCH = timedelta(hours=3)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _when(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def churn_settle(entry: Optional[Dict[str, Any]], outcome: Optional[str]) -> Dict[str, Any]:
    """The pending wake's outcome folded in: ``acted`` resets the chat,
    ``left_alone`` counts a wake that did nothing, anything else (a failed
    or skipped wake) clears the pending wake without counting. Pure."""
    e = dict(entry or {})
    if outcome == "acted":
        return {"name": e.get("name"), "matched": 0, "noop": 0, "idle": 0, "open": 0, "last_at": e.get("last_at")}
    if outcome == "left_alone":
        e["noop"] = int(e.get("noop") or 0) + 1
        e["idle"] = int(e.get("idle") or 0) + int(e.get("open") or 0)
        e["open"] = 0
    e["pending"] = None
    return e


def churn_on_match(entry: Optional[Dict[str, Any]], now: datetime,
                   name: Optional[str] = None) -> Tuple[Dict[str, Any], datetime]:
    """One match from a chat: the new state and when its wake should be —
    ``now``, or the batch time once ``CHURN_NOOPS`` wakes in a row did
    nothing (one wake every ``CHURN_BATCH``, counted from the last). Pure."""
    e = dict(entry or {})
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    if name:
        e["name"] = name
    e["matched"] = int(e.get("matched") or 0) + 1
    if e["matched"] == 1 or not e.get("since"):
        e["since"] = _iso(now)
    e["open"] = int(e.get("open") or 0) + 1
    e.setdefault("noop", 0)
    e.setdefault("idle", 0)
    if int(e["noop"]) < CHURN_NOOPS:
        e["pending"] = e["last_at"] = _iso(now)
        e.pop("next_at", None)
        return e, now
    pending = _when(e.get("pending"))
    if pending is not None and pending > now:
        return e, pending                     # the batch already asked for
    last = _when(e.get("last_at"))
    when = max(now, last + CHURN_BATCH) if last else now + CHURN_BATCH
    e["pending"] = e["last_at"] = e["next_at"] = _iso(when)
    return e, when


def churn_queued(entry: Optional[Dict[str, Any]]) -> bool:
    """Whether matches from this chat now come in batches. Pure."""
    return bool(entry) and int(entry.get("noop") or 0) >= CHURN_NOOPS


def keyword_only(watch: Optional[Dict[str, Any]]) -> bool:
    return bool(watch) and [k for k in WATCH_KEYS if watch.get(k)] == ["keywords"]


def _ago(then: Optional[datetime], now: datetime) -> str:
    if then is None:
        return "?"
    secs = max(0.0, (now - then).total_seconds())
    if secs < 3600:
        return f"{int(secs // 60)}m ago"
    if secs < 48 * 3600:
        return f"{int(secs // 3600)}h ago"
    return f"{int(secs // 86400)}d ago"


def churn_lines(watch: Optional[Dict[str, Any]], churn: Optional[Dict[str, Any]], now: datetime) -> List[str]:
    """The facts a loop's pack line carries about its watch's churn. Pure."""
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    out: List[str] = []
    idle = 0
    for chat, e in (churn or {}).items():
        if not isinstance(e, dict):
            continue
        idle += int(e.get("idle") or 0)
        if not churn_queued(e):
            continue
        nxt = _when(e.get("next_at"))
        when = ("now" if nxt is None or nxt <= now else
                f"in {max(1, int((nxt - now).total_seconds() // 60))}m" if (nxt - now) < timedelta(hours=1) else
                f"in {int((nxt - now).total_seconds() // 3600)}h")
        out.append(f"Your watch matched {int(e.get('matched') or 0)} times in {e.get('name') or chat} since "
                   f"{_ago(_when(e.get('since')), now)}; the last {int(e.get('noop') or 0)} wakes in a row it "
                   f"brought did nothing, so matches from there now come together, one wake every "
                   f"{int(CHURN_BATCH.total_seconds() // 3600)} h (next {when}). Narrow it?")
    if keyword_only(watch) and idle:
        out.append(f"This keyword-only watch matched {idle} times with nothing done.")
    return out
