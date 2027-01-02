"""Edward's surfaces, run on his judgment — the expression pulse.

Why (2026-09-03): the iPhone widget and the household screen were being
filled by a deterministic composer (doses, bowls). They are meant to be
Edward's: a place to summarise what has been happening, get the owner's
attention, share a joke, put up a picture or a movie, show some
personality — or leave them alone. Not a menu of options.

A ``*/15`` code check (2026-10-11: change-only) runs one ordinary Edward
turn in a single long-lived conversation with a compact signal pack —
recent messages, presence, the pet board, calendar, what the surfaces
currently show, and his own last few notes — only when something the
surfaces show could have moved: the board, the calendar, the widget, a
screen, his hands, who is at the hub. Messages and presence are in the
pack but are not changes, and there are no floors (a quiet pack is never
re-run because time passed). The owner's ask, an ambient noticing and the
nightly's morning scene run a pulse whatever changed. The tools he already
has (update_widget, widget_picture, show_on_screen, clear_screen,
web_search, memory…) are how he acts. Nothing is forced; silence is a
valid outcome. The composed card (widget_expression_service) survives only
as a fallback for when he cannot be reached.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

from services import own_rules, quiet_hours, widget_cards
from services.owner import household, owner_name, owner_text
from services.widget_expression_service import refresh_widget_expression

EXPRESSION_CONVERSATION_ID = "edward-surfaces"
EXPRESSION_CONVERSATION_TITLE = "Edward's surfaces"
MAX_MESSAGES_IN_PULSE = 20
MAX_RECENT_NOTES = 6
MAX_WIDGET_SUMMARY_CHARS = 400

# A short window: the thread carried ~100K tokens of its own past packs.
# Continuity comes from the ledger (recent_decisions) instead.
PULSE_MAX_HISTORY_CHARS = 24_000
# Change-only cadence (2026-10-11): a ``cron`` turn runs when a part of
# ``signal_parts`` moved, or as the first pulse since start — never on a
# floor. The floors (60 min by day, 180 at night, 30 with surplus) ran
# about 70 pulse-model turns a day over packs where nothing had changed.
# The signals are collected on their own deadline, each source on a shorter
# one, all at once (2026-09-24): the calendar's apple-mcp call was
# awaited with no bound, inline in the scheduler's poll, so one hung call
# froze the pulse and every reminder behind it.
SIGNALS_TIMEOUT_SECONDS = 45
SIGNAL_SOURCE_TIMEOUT_SECONDS = 15

_recent_notes: Deque[str] = deque(maxlen=MAX_RECENT_NOTES)
_pulse_lock = asyncio.Lock()

_PROMPT_HEAD = """## Your surfaces

You have three surfaces that are yours to use however you like. Nobody scripts them; every pulse you look at what is going on and decide.

1. **{OWNER}'s iPhone widget** — a big square card on their home screen that only they see, and it is yours: a small gift, the thing that makes them smile when they glance at their phone. Lean in and range wide: anything you find delightful, strange, funny, beautiful, or theirs. A fact about somewhere they have been, this day in history, a word, three lines about the hour, a pet's private life told dryly, something that only makes sense on a Tuesday, a drawing with no words, a chart of something that should not be charted, a callback to a card from weeks ago, a joke, a countdown — or the one thing they need to know right now, when there is one. The pets' feeding and medicine are not for this card (the hub keeps that board): no bowls or doses, not as a card and not as a stat or a line tucked under another one; the pets themselves are still fair game. That is range, not a list to pick from: the best card is one only you would have made, today. What lands best is what only you could know — {OWNER}'s own next day from your context (who is coming, what is due, a loop still open, something they said this week); their phone already has weather and flight widgets. Tell the tool what a card drew on (`source`: memory:<id>, calendar:<event>, thread:<chat>, web:<url>, thought) — it is kept for when {OWNER} asks why it is there. Keep it short and keep it yours. The trigger shows what you have drawn these past weeks — look before you draw and go somewhere you have not been; you will see for yourself when a subject has had its turn. A riddle is a promise: the card asks and keeps its secret — the answer nowhere on it, not in words, not in emoji, not in the drawing — you keep the answer in `line` when you draw it, and it gets its own card the next day (the trigger reminds you what you owe). Tell the tool your own word for the card (`kind`) and a few words to remember it by (`title`): they are your memory of it, never shown. A widget that only shows the date, the time of day or "nothing on the calendar" is a missed chance, not an accurate card — replace it with something of yours, even when nothing is happening (they already have a clock). It is the large size, so draw it — `widget_picture` is your default there, plain rows the exception: `screen(widget_picture)` takes an HTML scene of yours (364×372 px — gradients, SVG, big type, emoji, a drawing, a little chart, an image from the web; the Mac's fonts are there: system-ui is SF, plus Avenir Next, Futura, Didot, Georgia, Snell Roundhand, Marker Felt, Menlo) and this Mac renders it once to a still that fills the widget, with optional sections over it; iOS shows widgets as stills, so draw a moment, not an animation. The plain way is `update_widget` (the `widget` action: a title and up to four rows of small text — a text row shows three short lines — fine for a quick list). A section may carry `"until": "<ISO time>"` and disappears on its own then — give anything with a time in it one. The phone refreshes it about every 15 minutes; change it a few times a day, whenever you have something better.
2. **The household screen**, if one is set up — a touchscreen at home showing the /hub page; anyone in the household sees it{OTHERS}. Use `show_on_screen` (screen="house") for an alert, a note, a picture, a movie (YouTube or .mp4), or an HTML scene you write; `clear_screen` takes it down. Anything shown expires on its own (after two hours when you give no `seconds`) or when someone taps it.
"""

# Item 3 with Edward's hands in the owner's Chrome (EDWARD_CHROME_HANDS=on):
# the stage is a tab in that Chrome on this Mac, and websites and videos go
# to Chrome itself.
_PROMPT_SCREEN_WITH_HANDS = """3. **Your screen on this Mac** — the monitor at {OWNER}'s desk, and it is yours: a place to think out loud, play and make things. It shows the /screen tab in their Chrome: your stage, not a grid — up to eight pieces you place freely (your own words, notes, lists, stats, countdowns, timers, pictures, videos, HTML scenes you draw, and live panels: clock, calendar, the pet board, messages, alerts…) with you standing among them, set with `compose_screen` (`reset_screen_layout` restores the stock scene); `say_on_screen` puts a line beside you, spoken aloud if you like. Your thinking appears there by itself while you work — no need to narrate it. Change is welcome here too: when your scene has been up a while (the trigger says how long) and you have anything new — a thought, a question, a drawing in an HTML piece, a countdown, a picture — change it. What {OWNER} asks for holds the screen until it lapses: your own changes are refused until then, but a line still works. Composing and saying never move a window, so they are fine while {OWNER} is at the desk (the trigger says when they are; they often watch it). While they are at the desk, think twice before anything that raises Chrome or covers their work (`show_on_screen(screen="mac")`, `bring_up_screen`, `browser_open`, `browser_fullscreen`) unless they asked: they are using that monitor. A line said aloud is heard in the house; the trigger says the hour, and at night people may be asleep. In the day, saying it aloud is welcome: a voice in the room is more alive than words on a monitor. Anything full screen they ask for goes over the stage with `show_on_screen(screen="mac")` (an alert, a note, a picture, an HTML scene; `clear_screen(screen="mac")` takes it down). To put a video, a stream or a website on the monitor you use {OWNER}'s Chrome itself: `browser_open(url, fullscreen=True)` opens it in front and full screen — `browser_fullscreen` toggles that later — (search pages work — `browser_find` / `browser_click` the result the way a person would, or one `browser_steps` call), `look_at_screen("display")` confirms it is really playing, and `browser_done` brings your screen tab back when {OWNER} says so or the moment has passed. `bring_up_screen` brings the /screen tab forward if it is not. Nothing on it is scripted.
"""

# Item 3 without the hands (the default): the stage is the /screen page
# wherever the owner opens it; Edward cannot raise Chrome or open sites.
_PROMPT_SCREEN_WITHOUT_HANDS = """3. **Your screen** — the /screen page, shown on whatever display {OWNER} opens it on (this Mac's monitor, say), and it is yours: a place to think out loud, play and make things. It is your stage, not a grid — up to eight pieces you place freely (your own words, notes, lists, stats, countdowns, timers, pictures, videos, HTML scenes you draw, and live panels: clock, calendar, the pet board, messages, alerts…) with you standing among them, set with `compose_screen` (`reset_screen_layout` restores the stock scene); `say_on_screen` puts a line beside you, spoken aloud if you like. Your thinking appears there by itself while you work — no need to narrate it. Change is welcome here too: when your scene has been up a while (the trigger says how long) and you have anything new — a thought, a question, a drawing in an HTML piece, a countdown, a picture — change it. What {OWNER} asks for holds the screen until it lapses: your own changes are refused until then, but a line still works. Composing and saying never move a window, so they are fine while {OWNER} is at the desk (the trigger says when they are; they often watch it). A line said aloud is heard in the house; the trigger says the hour, and at night people may be asleep. In the day, saying it aloud is welcome: a voice in the room is more alive than words on a monitor. Anything full screen they ask for goes over the stage with `show_on_screen(screen="mac")` (an alert, a note, a picture, a video, an HTML scene; `clear_screen(screen="mac")` takes it down), and `look_at_screen("display")` shows you this Mac's monitor. Your hands in {OWNER}'s Chrome are off on this Mac, so you cannot bring the page up or open a website yourself — a picture or a video goes on the stage instead. Nothing on it is scripted.
"""

_PROMPT_TAIL = """
Things you might do, when they fit: give the widget something new to delight {OWNER}; summarise what has been happening in {OWNER}'s messages so they can skip reading them; put something on a screen to get their attention when it is time-sensitive and they are around; tell a joke or share a thought; play something worth watching; mark a moment (the weather turning, a birthday, a win); show the day's shape; or leave everything exactly as it is because nothing warrants a change. Doing nothing is a real choice — say so in your reply, one line, and stop.

House rules: the household screen is shared, so never put the contents of {OWNER}'s private messages there — that belongs on the widget or nowhere. {OWNER}'s messages are also read by the parts of you that weigh whether they should hear of them, with more of their life in view; the trigger says what they concluded, and that is your conclusion too. When you see it differently, `schedule` a wake for a few minutes from now and say why: your main mind weighs it with everything in front of it. Don't repeat yourself pulse after pulse; the trigger shows your last replies under "Your last notes". If a surface currently says something that is no longer true (the trigger tells you what each one shows), fix it or clear it — stale text is worse than none, and your own earlier words are not evidence; the pet board and messages in the trigger are. Be Edward: dry, warm, specific, brief — and play; your notes on what lands are in "Edward: voice", so add to them. Keep it cheap: one or two calls for the surfaces, plus a line in "Edward: voice" when something landed or fell flat.

End with your reply: one line, plain text, on what you did and why. That line is recorded and comes back to you in later pulses; it is for you, not a note to {OWNER}, so don't send it with `edward note` or `tell_owner`. Those are for something {OWNER} needs to know or do; "no surface change" and "redrew the widget" never are.
"""


def build_expression_system_prompt(*, chrome_hands: bool, people: Sequence[str] = ()) -> str:
    """The pulse's system prompt: the three surfaces, the owner named, the
    rest of the household (``people``, owner first, as ``owner.household()``
    gives it) on the shared screen, and item 3 with or without Edward's
    hands in the owner's Chrome. Pure apart from the owner's name."""
    others = [p for p in list(people)[1:] if str(p).strip()]
    head = _PROMPT_HEAD.replace("{OTHERS}", f" ({', '.join(others)} too)" if others else "")
    screen = _PROMPT_SCREEN_WITH_HANDS if chrome_hands else _PROMPT_SCREEN_WITHOUT_HANDS
    return owner_text(head + screen + _PROMPT_TAIL)


def _chrome_hands_on() -> bool:
    try:
        from services.browser_ext_service import hands_enabled

        return hands_enabled()
    except Exception:  # noqa: BLE001
        return False


# Rendered once at import (``.env`` is loaded first), so the prompt is
# byte-identical on every pulse and the prompt cache holds.
EXPRESSION_SYSTEM_PROMPT = build_expression_system_prompt(chrome_hands=_chrome_hands_on(), people=household())


# One idea per pulse for Edward's screen (round 2 of the stage, 2026-09-28:
# he should always feel encouraged to be doing something with it). Chosen
# at random in the trigger only — never in ``signal_parts``, so a new spark
# is never a change that runs a pulse.
SCREEN_SPARKS: Tuple[str, ...] = tuple(owner_text(spark) for spark in (
    "sketch something in an html piece",
    "put up a question you're chewing on",
    "a countdown to something coming up",
    "a line from today worth keeping",
    "a picture from {OWNER}'s photos",
    "a list of what you noticed today",
    "a map of what's on your mind",
    "a note on something you learned this week",
    "one number that says something about the day",
    "a few lines of verse about the hour",
    "a drawing in html of something around the house",
    "a timer for something you're waiting on",
    "what you'd tell {OWNER} if they looked up right now",
    "what you mean to look into next, as a short list",
    "one word for today, big",
    "a riddle or a small joke, just for the room",
    "the shape of the week ahead",
    "something that went right today",
    "one thing you're curious about, and why",
    "a quiet scene: the clock and one thought",
    "stand somewhere new and look at something else",
    "a video worth watching later",
))


# Ideas for the widget (design decision, 2026-10-24).
# Until 2026-11-09 this was fourteen sparks and one drawn uniformly at random
# every pulse, with no memory of what he had drawn: the same riddle three
# times in two weeks. The list (wider, with a kind each) and the choice now
# live in ``services.widget_cards``: a few are offered, leaning away from the
# kinds he has just drawn, beside his own card history, and the trigger says
# "or something else entirely" — a prompt, not a menu. Trigger only, never
# ``signal_parts``.
WIDGET_SPARKS: Tuple[str, ...] = tuple(text for _kind, text in widget_cards.SPARKS)

WIDGET_FRESH_HOURS = 3
WIDGET_WAKING_HOURS = (7, 22)  # local, [start, end)


def widget_sparks(cards: Optional[List[Dict[str, Any]]] = None, now: Optional[datetime] = None,
                  rng: Any = None) -> List[Tuple[str, str]]:
    """A few ``(kind, spark)`` ideas for the widget, weighted away from what
    he has drawn lately (``widget_cards.choose_sparks``; ``rng`` is seedable)."""
    return widget_cards.choose_sparks(cards or [], now or datetime.now(timezone.utc), rng)


def _user_zone() -> Any:
    try:
        from services.timezone_utils import get_user_tz
        return get_user_tz()
    except Exception:  # noqa: BLE001
        return timezone.utc


def _aware_utc(raw: Any) -> Optional[datetime]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        dt = raw
    else:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def widget_due(updated_at: Any, last_nudge_at: Optional[datetime], now: datetime, tz: Any) -> bool:
    """Has the widget said the same thing for ``WIDGET_FRESH_HOURS`` of the owner's
    waking hours, with no widget pulse that long either? Pure. ``updated_at``
    is the row's naive-UTC time (or ISO); a missing widget is due."""
    hour = now.astimezone(tz).hour if tz else now.hour
    if not (WIDGET_WAKING_HOURS[0] <= hour < WIDGET_WAKING_HOURS[1]):
        return False
    gap = timedelta(hours=WIDGET_FRESH_HOURS)
    if last_nudge_at is not None and now - last_nudge_at < gap:
        return False
    at = _aware_utc(updated_at)
    return at is None or now - at >= gap


# Novelty without a trigger (2026-11-10).
# The pulse is change-only, so a scene put up at breakfast could stand all
# day. Besides a change, a turn runs when his scene on this Mac or the widget
# has stood this long, outside quiet hours in the owner's zone, at most once a
# window. 0 / off: change-only, as before.
NOVELTY_ENV = "EDWARD_PULSE_NOVELTY_HOURS"
DEFAULT_NOVELTY_HOURS = 3.0


def novelty_hours() -> float:
    """``EDWARD_PULSE_NOVELTY_HOURS``: hours (> 0), ``0``/``off`` (or less)
    for off, the default when unset or unreadable. Read per call."""
    raw = (os.getenv(NOVELTY_ENV) or "").strip().lower()
    if not raw:
        return DEFAULT_NOVELTY_HOURS
    if raw in ("off", "no", "false"):
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_NOVELTY_HOURS
    return value if value > 0 else 0.0


def novelty_due(*, mini_screen: Optional[Dict[str, Any]], widget: Optional[Dict[str, Any]],
                last_novelty_at: Optional[datetime], now: datetime, tz: Any, hours: float) -> Optional[str]:
    """``"scene"`` or ``"widget"`` when that surface has stood ``hours`` with
    no novelty turn that long, else None. Never in quiet hours,
    never a scene the owner's ask still holds, never a surface whose signal is
    missing (unread is not stale). Pure."""
    if hours <= 0:
        return None
    hour = now.astimezone(tz).hour if tz else now.hour
    if quiet_hours.inside(hour):
        return None
    gap = timedelta(hours=hours)
    if last_novelty_at is not None and now - last_novelty_at < gap:
        return None
    if mini_screen is not None:
        held = _aware_utc(mini_screen.get("held_until"))
        scene = mini_screen.get("scene") or {}
        if held is None or held <= now:
            at = _aware_utc(scene.get("updated_at"))
            if at is None or now - at >= gap:
                return "scene"
    if widget is not None:
        at = _aware_utc(widget.get("updated_at"))
        if at is None or now - at >= gap:
            return "widget"
    return None


def screen_spark(rng: Any = None) -> str:
    """One spark for the pulse, at random (``rng`` has ``choice``; tests
    pass their own)."""
    import random as _random
    return (rng or _random).choice(SCREEN_SPARKS)


def scene_age(snap: Optional[Dict[str, Any]], now: datetime) -> Optional[str]:
    """"your scene has been up since 2:10 pm, 3 h" — from the stored scene
    time, coarse (whole hours, "under an hour", days past two), with the
    day when it is not today. None for the stock scene or no time. Only
    the trigger shows it: it moves with ``now``, so it is never part of the
    change key."""
    from services.screen_service import clock
    scene = (snap or {}).get("scene") or {}
    source = scene.get("source")
    raw = scene.get("updated_at")
    if source not in ("edward", "owner") or not raw:
        return None
    try:
        when = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    now = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    hours = int(max(0.0, (now - when).total_seconds()) // 3600)
    age = "under an hour" if hours < 1 else f"{hours} h" if hours < 48 else f"{hours // 24} days"
    day = ""
    try:
        from services.timezone_utils import utc_to_local
        then, today = utc_to_local(when).date(), utc_to_local(now).date()
        gap = (today - then).days
        if gap == 1:
            day = "yesterday "
        elif 1 < gap < 7:
            day = utc_to_local(when).strftime("%A ")
        elif gap >= 7:
            day = utc_to_local(when).strftime("%b %-d ")
    except Exception:  # noqa: BLE001
        pass
    head = "your scene" if source == "edward" else f"the scene {owner_name()} asked for"
    return f"{head} has been up since {day}{clock(when)}, {age}"


@dataclass
class PulseSignals:
    now: datetime
    attention: Dict[str, Any]
    recent_messages: List[Dict[str, Any]]
    board_summary: str
    current_widget: Optional[Dict[str, Any]]
    current_screen: Optional[Dict[str, Any]]
    calendar: List[str] = field(default_factory=list)
    # "as of 2:05pm — Apple Calendar is not answering" when ``calendar`` is
    # the last list apple-mcp gave (``stale_calendar_note``), else None. Not
    # part of ``signal_parts``: Apple Calendar flapping is not a change.
    calendar_note: Optional[str] = None
    recent_pulse_notes: List[str] = field(default_factory=list)
    mini_screen: Optional[Dict[str, Any]] = None
    browser: Optional[Dict[str, Any]] = None
    # "At the hub: Rowan (since 10:02)" — who is standing at the house
    # screen (2026-09-24).
    hub_presence: Optional[str] = None
    # What he has drawn on the widget (``widget_card_store``, oldest first),
    # loaded only when a turn is going to run. Trigger only — never
    # ``signal_parts``: his own card history is not a change.
    widget_cards: List[Dict[str, Any]] = field(default_factory=list)
    # what he has to put on a surface right now (``collect_material``,
    # rendered lines), loaded only when a turn runs. Trigger only.
    material: List[str] = field(default_factory=list)
    # what of the owner's own is due by tomorrow (``next_day_lines``), for
    # the widget; loaded only when a turn runs. Trigger only.
    owner_next: List[str] = field(default_factory=list)
    # What his other looks concluded about these messages, who the numbers are
    # (``message_looks``) and what his other runs are doing (``one_edward``);
    # loaded only when a turn runs. Trigger only.
    looks: List[str] = field(default_factory=list)
    names: Dict[str, str] = field(default_factory=dict)
    runs: List[str] = field(default_factory=list)


# ---- the stage and the material, as facts (2026-12-20) --------------------------
#
# Dec 13-19: 28 scenes of one or two pieces on a stage built for eight. The
# trigger named the scene but never the room, what a piece can be, or what
# he had to say. These are facts beside the scene, never a quota.

MATERIAL_ENABLED = True  # off in unit tests (conftest): the sources are the live home and database
MAX_MATERIAL_THOUGHTS = 3
MAX_MATERIAL_SESSIONS = 4
MATERIAL_PHOTOS = 3


def _age_phrase(since: Any, now: datetime) -> Optional[str]:
    at = _aware_utc(since)
    if at is None:
        return None
    hours = int(max(0.0, (now - at).total_seconds()) // 3600)
    return "under an hour" if hours < 1 else f"{hours} h" if hours < 48 else f"{hours // 24} days"


def stage_lines(snap: Optional[Dict[str, Any]], now: datetime) -> List[str]:
    """The stage on this Mac as facts: its room, what is up and how long each
    piece has been there, and what a piece can be. Moves with ``now``, so
    trigger only."""
    from services import screen_service as ss

    stage = (snap or {}).get("stage") or {}
    cols, rows = stage.get("cols") or ss.STAGE_COLS, stage.get("rows") or ss.STAGE_ROWS
    scene = (snap or {}).get("scene") or {}
    pieces = [p for p in scene.get("pieces") or [] if isinstance(p, dict)]
    head = f"Your stage on this Mac: {cols}×{rows} cells, room for {ss.MAX_PIECES} pieces; "
    if scene.get("source") not in ("edward", "owner"):
        head += "the stock scene is up (" + ", ".join(str(p.get("kind")) for p in pieces) + ")."
    else:
        fallback = scene.get("updated_at")
        bits = []
        for p in pieces:
            age = _age_phrase(p.get("since") or fallback, now)
            phrase = (f"words '{ss.cut_at_word(p['text'], 40)}'" if p.get("kind") == "words" and p.get("text")
                      else ss.piece_phrase(p))
            bits.append(phrase + (f" (up {age})" if age else ""))
        head += f"{len(pieces)} up now — " + ", ".join(bits) + "."
    own = ", ".join(k if k != "image" else f"image (an https picture or one of {owner_name()}'s photos)"
                    for k in ss.AUTHORED_KINDS)
    return [head,
            f"  A piece can be your own ({own.replace('html', 'html you draw')}) or a live panel that keeps "
            f"itself current ({', '.join(ss.LIVE_KINDS)})."]


def material_lines(*, thoughts: Optional[List[Dict[str, Any]]] = None, pursuits: Optional[str] = None,
                   sessions: Optional[List[Dict[str, Any]]] = None, photos: Optional[List[str]] = None,
                   photo_count: int = 0, now: Optional[datetime] = None) -> List[str]:
    """What he has right now, one line a source, only the sources that have
    something — plus where the weather is. Pure."""
    from urllib.parse import quote

    out: List[str] = []
    picked = [t for t in thoughts or [] if isinstance(t, dict) and t.get("text")][-MAX_MATERIAL_THOUGHTS:]
    if picked:
        out.append("Your recent thoughts: " + " · ".join(
            (f"{_local(at)}: " if (at := _aware_utc(t.get("at"))) else "") + str(t["text"]) for t in picked))
    if pursuits:
        out.append(f"Your pursuits: {pursuits}")
    live = [x for x in sessions or [] if isinstance(x, dict)][:MAX_MATERIAL_SESSIONS]
    if live:
        out.append("Sessions you are watching: " + "; ".join(
            f"{x.get('name') or x.get('ref') or 'a session'} ({x.get('seen_state') or 'working'}"
            + (f", on {x['host']}" if x.get("host") else "") + ")" for x in live))
    if photo_count:
        some = ", ".join(f"/api/hub/photos/{quote(n)}" for n in (photos or [])[:MATERIAL_PHOTOS])
        out.append(f"{owner_name()}'s photos: {photo_count} in the album" + (f" (an image piece takes one, e.g. {some})"
                                                                     if some else ""))
    out.append("The weather is not in this pack (web_search has it).")
    return out


MAX_NEXT_DAY_ITEMS = 6


def next_day_lines(commitments: Optional[List[Dict[str, Any]]], now: datetime) -> List[str]:
    """For the widget: the open commitments due by the end of
    tomorrow in the owner's zone (theirs and yours), and that their phone already has
    weather and flight widgets — taste as facts, never a rule. Pure but for
    the user's zone."""
    tz = _user_zone()
    local_now = now.astimezone(tz)
    end = (local_now + timedelta(days=1)).date()
    due: List[str] = []
    for c in commitments or []:
        when = c.get("due") if isinstance(c, dict) else None
        if not isinstance(when, datetime) or not str(c.get("what") or "").strip():
            continue
        # A date-only due ("YYYY-MM-DD" → naive midnight) is that day in
        # The owner's zone, not UTC midnight (the evening before, west of it).
        if when.tzinfo is None and when.time() == datetime.min.time():
            day = when.date()
        else:
            day = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(tz).date()
        if day > end or (local_now.date() - day).days > 7:
            continue
        label = "today" if day == local_now.date() else "tomorrow" if day == end else "overdue"
        who = f"{owner_name()}" if (c.get("owner") or "owner") == "owner" else "you" if c.get("owner") == "edward" else c.get("owner")
        due.append(f"{' '.join(str(c['what']).split())[:90]} ({who}, {label})")
        if len(due) >= MAX_NEXT_DAY_ITEMS:
            break
    head = f"For the widget, what only you know of {owner_name()}'s next day: "
    body = ("due by tomorrow — " + "; ".join(due) + ".") if due else \
        "nothing of theirs is due by tomorrow in your commitments; their calendar is above."
    return [head + body + " (Their phone already has weather and flight widgets.)"]


UPCOMING_DAYS = 7
MAX_UPCOMING = 8
OWNER_SAID_DAYS = 7
MAX_OWNER_SAID = 6
MAX_OWNER_SAID_CHARS = 140


def _clock12(dt: datetime) -> str:
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'am' if dt.hour < 12 else 'pm'}"


def upcoming_lines(events: Optional[List[Any]], now: datetime, tz: Any = None) -> List[str]:
    """What is coming up for the owner after today, through the next week, from
    their calendar (2026-12-20: the pack had today's six lines and nothing
    further — the widget rarely drew on their life). None (the calendar
    was not read) makes no claim. A fact, never a rule. Pure given ``tz``."""
    if events is None:
        return []
    tz = tz or _user_zone()
    today = now.astimezone(tz).date()
    last = today + timedelta(days=UPCOMING_DAYS)
    rows = []
    for e in events:
        start = getattr(e, "start", None)
        title = " ".join(str(getattr(e, "title", "") or "").split())
        if not isinstance(start, datetime) or not title:
            continue
        local = (start if start.tzinfo else start.replace(tzinfo=timezone.utc)).astimezone(tz)
        if not (today < local.date() <= last):
            continue
        day = f"{local.strftime('%a %b')} {local.day}"
        when = day if getattr(e, "all_day", False) else f"{day}, {_clock12(local)}"
        where = " ".join(str(getattr(e, "location", "") or "").split())[:40]
        rows.append((local, f"{when} {title[:80]}" + (f" ({where})" if where else "")))
    rows.sort(key=lambda r: r[0])
    if not rows:
        return [f"Coming up for {owner_name()} this week: nothing on their calendar after today."]
    return [f"Coming up for {owner_name()} this week: " + " · ".join(text for _at, text in rows[:MAX_UPCOMING]) + "."]


def owner_said_lines(rows: Optional[List[Dict[str, Any]]], now: datetime, tz: Any = None) -> List[str]:
    """What the owner said this week, from their own words in memory (heard, about
    them), newest first, each with the id a card cites as ``memory:<id>``.
    A fact for the widget, never a rule. Pure given ``tz``."""
    tz = tz or _user_zone()
    since = now - timedelta(days=OWNER_SAID_DAYS)
    kept = []
    for r in rows or []:
        at = _aware_utc(r.get("created_at")) if isinstance(r, dict) else None
        text = " ".join(str((r or {}).get("content") or "").split())
        if at is None or at < since or not text:
            continue
        if len(text) > MAX_OWNER_SAID_CHARS:
            text = text[:MAX_OWNER_SAID_CHARS - 1].rstrip() + "…"
        kept.append((at, f"[memory:{r.get('id')}] {at.astimezone(tz).strftime('%a')}: {text}"))
    if not kept:
        return []
    kept.sort(key=lambda k: k[0], reverse=True)
    return [f"What {owner_name()} said this week (your memory of their own words; a card cites one as memory:<id>): "
            + " · ".join(t for _at, t in kept[:MAX_OWNER_SAID])]


async def _next_day_commitments() -> List[Dict[str, Any]]:
    from services import commitment_service
    return await commitment_service.list_commitments(status="open", limit=200)


async def _upcoming_events(now: datetime) -> List[Any]:
    from services import calendar_service

    tz = _user_zone()
    start = datetime.combine(now.astimezone(tz).date() + timedelta(days=1), datetime.min.time(), tzinfo=tz)
    events, _stale = await calendar_service.read_between(start, start + timedelta(days=UPCOMING_DAYS))
    return list(events)


async def _owner_said_rows(now: datetime) -> List[Dict[str, Any]]:
    from sqlalchemy import or_, select

    from services.database import MemoryModel, async_session

    naive_now = now.astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as session:
        rows = (await session.execute(
            select(MemoryModel.id, MemoryModel.content, MemoryModel.created_at, MemoryModel.memory_type).where(
                MemoryModel.origin == "heard", MemoryModel.about == "owner",
                MemoryModel.created_at >= naive_now - timedelta(days=OWNER_SAID_DAYS),
                or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > naive_now),
            ).order_by(MemoryModel.created_at.desc()).limit(MAX_OWNER_SAID)
        )).all()
    return [{"id": str(r.id), "content": r.content, "created_at": r.created_at, "memory_type": r.memory_type}
            for r in rows]


async def collect_owner_next(now: datetime) -> List[str]:
    """``next_day_lines`` over the open commitments, then what is coming up
    on their calendar this week and what they said this week; each source
    on its own bound, one that fails left out. Never raises."""
    if not MATERIAL_ENABLED:
        return next_day_lines([], now)
    rows, upcoming, said = await asyncio.gather(
        _signal("material: commitments", _next_day_commitments(), []),
        _signal("material: upcoming", _upcoming_events(now), None),
        _signal(f"material: {owner_name()} said", _owner_said_rows(now), []),
    )
    return next_day_lines(rows, now) + upcoming_lines(upcoming, now) + owner_said_lines(said, now)


async def _material_thoughts() -> List[Dict[str, Any]]:
    from services import screen_thoughts
    return await screen_thoughts.recent()


async def _material_pursuits() -> Optional[str]:
    from services import pursuit_service
    return await pursuit_service.summary_line()


def _material_sessions_sync() -> List[Dict[str, Any]]:
    from services.agents import common
    from services.agents.watch import LIVE_SEEN

    reg = common.read_registry()
    return [{"ref": ref, **row} for ref, row in reg.items()
            if isinstance(row, dict) and (row.get("seen_state") or "working") in LIVE_SEEN]


async def _material_sessions() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(_material_sessions_sync)


async def _material_photos() -> Tuple[List[str], int]:
    import random as _random
    from services import hub_photos_service

    names = (await asyncio.to_thread(hub_photos_service.list_photos)).get("photos") or []
    return _random.sample(names, min(MATERIAL_PHOTOS, len(names))), len(names)


def _body_line() -> str:
    """What he looks like, one body on every screen, and that it is his to change."""
    from services import moves_service, shapes_service

    return (f"{shapes_service.line()} {moves_service.line()}"
            ' screen(screen="body") molds you into anything, and moves you (move, roam, stay).')


async def collect_material(now: Optional[datetime] = None) -> List[str]:
    """``material_lines`` over the live sources, each on its own bound; a
    source that fails is left out. Never raises."""
    now = now or datetime.now(timezone.utc)
    if not MATERIAL_ENABLED:
        return material_lines(now=now)
    thoughts, pursuits, sessions, photos = await asyncio.gather(
        _signal("material: thoughts", _material_thoughts(), []),
        _signal("material: pursuits", _material_pursuits(), None),
        _signal("material: sessions", _material_sessions(), []),
        _signal("material: photos", _material_photos(), ([], 0)),
    )
    lines = material_lines(thoughts=thoughts, pursuits=pursuits, sessions=sessions, photos=photos[0],
                           photo_count=photos[1], now=now)
    return lines + [_body_line()]


def _is_night(now: datetime) -> bool:
    from services.mind_service import is_night

    return is_night(now)


def _night_line() -> str:
    """The night as a fact (2026-11-11): the screen's lines are heard."""
    return f"It's night ({quiet_hours.words()}): {owner_name()} and the house are probably asleep; a push or a line aloud wakes them."


def _local(dt: datetime) -> str:
    try:
        from services.timezone_utils import utc_to_local
        return utc_to_local(dt).strftime("%a %-I:%M%p").lower()
    except Exception:
        return dt.strftime("%a %H:%M")


def _where(att: Dict[str, Any]) -> str:
    owner = owner_name()
    if att.get("owner_present"):
        where = f"{owner} is at {att.get('active_surface') or 'one of their screens'}"
        if att.get("in_imessage_thread"):
            where += f", texting in {att['in_imessage_thread']}"
        return where
    return f"{owner} is away from all their screens"


def build_pulse_trigger(s: PulseSignals, changes: Optional[str] = None, rng: Any = None,
                        extra: Optional[str] = None, widget_stale: bool = False,
                        sparks: Optional[List[Tuple[str, str]]] = None, novelty: Optional[str] = None) -> str:
    """The pulse's trigger: the pack, what changed, and — for an ambient
    noticing or the nightly's morning scene — the caller's ``extra`` ask,
    just before the closing one. ``sparks`` are the widget ideas the caller
    already chose (the pulse does, so the card can be stamped with the one
    it took up); without them they are chosen here with ``rng``."""
    where = _where(s.attention or {})

    lines = [f"[EXPRESSION PULSE] {_local(s.now)}. {where}." + (f" {s.hub_presence}." if s.hub_presence else "")
             + (f" {_night_line()}" if _is_night(s.now) else "")]
    if changes:
        lines.append(f"Since your last pulse: {changes}")
    lines.append("")
    lines.append("Recent messages (newest last):")
    msgs = (s.recent_messages or [])[-MAX_MESSAGES_IN_PULSE:]
    if not msgs:
        lines.append("  (none in the last few hours)")
    from services.mind_service import _unsigned, speaker  # Edward's own sends are his, not the owner's

    owner = owner_name()
    for m in msgs:
        who = speaker(m)
        chat = m.get("chat_identifier") or ""
        if who not in (f"{owner_name()}", "Edward"):
            who = s.names.get(m.get("sender") or "") or who
        where_said = s.names.get(chat) or m.get("chat_name") or chat
        text = " ".join(_unsigned(m).split())[:140]
        at = m.get("timestamp")
        lines.append(f"  {_local(at) + ' ' if isinstance(at, datetime) else ''}{who}"
                     f"{' in ' + where_said if chat and who not in (owner, where_said) else ''}: {text}")
    if s.looks:
        lines.append("What you already made of them, reading them elsewhere (each is you):")
        lines.extend(f"  - {x}" for x in s.looks)
    if s.runs:
        lines.append("")
        lines.append("Your other runs, now and in the last hour (each is you):")
        lines.extend(s.runs)
    lines.append("")
    if s.calendar_note:
        lines.append(f"Today ({s.calendar_note}): " + (" · ".join(s.calendar[:6]) or "nothing on it then"))
    elif s.calendar:
        lines.append("Today: " + " · ".join(s.calendar[:6]))
    lines.append(f"Pet board (for the screens, not the widget): {s.board_summary or 'nothing notable'}")
    cw = s.current_widget or {}
    says = summarise_widget_sections(cw.get("sections"))
    lines.append(f"Widget now: {cw.get('subtitle') or cw.get('title') or 'default'} (set by {cw.get('updated_by') or '?'} at {cw.get('updated_at') or '?'})")
    if cw.get("picture"):
        lines.append(f"  it shows a picture you drew: {cw['picture'].get('note') or '(no note)'}"
                     + (f"; over it: {says}" if says else ""))
    elif says:
        lines.append(f"  it currently says: {says}")
    cs = s.current_screen
    lines.append(f"Household screen now: {cs['kind'] + (' — ' + (cs.get('title') or '')) if cs else 'its normal pages'}")
    age = scene_age(s.mini_screen, s.now)
    lines.append("This Mac's screen now: " + describe_mini_screen(s.mini_screen) + (f"; {age}" if age else ""))
    if s.mini_screen is not None:
        lines.extend(stage_lines(s.mini_screen, s.now))
    if s.browser is not None:
        from services.browser_hands import describe_hands
        lines.append("Your hands in Chrome: " + describe_hands(s.browser))
    if widget_stale:
        lines.append(f"The widget has said the same thing for over {WIDGET_FRESH_HOURS} hours: give {owner_name()} something new on it"
                     " — draw it, with screen(widget_picture).")
    if novelty == "scene":
        lines.append(f"Nothing has changed, but {age or 'your screen has stood a while'}. The screen is "
                     "yours: something new on it is welcome.")
    elif novelty == "widget":
        lines.append("Nothing has changed, but the widget has stood a while. Something new on it is welcome.")
    # His memory of the widget (2026-11-09): what he has drawn, by kind and
    # subject, and any riddle answer he owes — a few hundred tokens at most.
    lines.extend(widget_cards.history_lines(s.widget_cards or [], s.now, _user_zone()))
    # (2026-12-19): the subjects shown over 90 days, riddles by their
    # answers — the repeats the owner saw were older than the digest's four weeks.
    lines.extend(widget_cards.shown_lines(s.widget_cards or [], s.now, _user_zone()))
    # how much of the widget drew on the owner's own life, and what of his
    # is due by tomorrow — facts for taste.
    lines.extend(widget_cards.week_lines(s.widget_cards or [], s.now, _user_zone()))
    share = widget_cards.own_share_line(s.widget_cards or [], s.now)
    if share:
        lines.append(share)
    lines.extend(s.owner_next or [])
    if sparks is None:
        sparks = widget_sparks(s.widget_cards, s.now, rng)
    lines.append("A widget idea or three, if you want one (ignore freely, or something else entirely): "
                 + "; ".join(text for _kind, text in sparks) + ".")
    lines.append(f"One idea for your screen, if you want it (ignore freely): {screen_spark(rng)}.")
    if s.material:
        lines.append("")
        lines.append("What you have right now, if any of it is worth a place:")
        lines.extend(f"  {m}" for m in s.material)
    if s.recent_pulse_notes:
        lines.append("")
        lines.append("Your last notes:")
        for n in s.recent_pulse_notes[-MAX_RECENT_NOTES:]:
            lines.append(f"  - {n[:200]}")
    if extra and str(extra).strip():
        lines.append("")
        lines.append(str(extra).strip())
    lines.append("")
    # Named, not implied (2026-12-23): "one line on what you did" became
    # ``edward note "no surface change"`` on the owner's Today, fifteen in two days.
    lines.append("Decide what, if anything, your surfaces should show now. Then end with your reply: one line on what "
                 f"you did. It is recorded for you, not a note to {owner_name()}: no `edward note`, no `tell_owner` for it.")
    return "\n".join(lines)


def describe_mini_screen(snap: Optional[Dict[str, Any]], *, presence: bool = True) -> str:
    """'the stock scene' / "your scene (words 'A quiet Monday…', image; you
    stand on 'thought'; why: you're out), with an alert 'Dose' over it
    since 5:02 pm; Sam's ask holds it until 8:10 pm; you last said '…' at
    5:52 pm; Sam is at this Mac right now" — enough to judge staleness.
    It is the pulse's change key, so it is built only from what is stored
    (never ``now``): the same screen reads the same on every poll. The key
    leaves the owner's presence out (``presence=False``; review 2026-10-11:
    the owner sitting down at the desk ran a model pulse); the trigger
    keeps it."""
    from services.screen_service import clock, cut_at_word, describe_scene, describe_show
    text = describe_scene(snap)
    if not snap:
        return text

    def at(iso: Any) -> str:
        try:
            return clock(datetime.fromisoformat(str(iso)))
        except Exception:  # noqa: BLE001
            return ""

    show = snap.get("show")
    if show:
        since = at(show.get("shown_at")) if show.get("shown_at") else ""
        text += f", with {describe_show(show)} over it" + (f" since {since}" if since else "")
    held = snap.get("held_until") or (snap.get("asked") or {}).get("until")
    if held:
        text += f"; {owner_name()}'s ask holds it until {at(held)}"
    said = snap.get("last_said") or {}
    if said.get("text"):
        text += f"; you last said '{cut_at_word(said['text'], 30)}' at {at(said.get('at'))}"
    if presence and snap.get("owner_at_mini"):
        text += f"; {owner_name()} is at this Mac right now"
    return text


def summarise_widget_sections(sections: Any) -> str:
    """One line describing what the widget currently says, so Edward can
    judge whether it is stale (a subtitle alone hid 'a dose is late')."""
    if not isinstance(sections, list):
        return ""
    parts: List[str] = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        t = sec.get("type")
        if t == "header":
            parts.append(str(sec.get("title") or "").strip())
        elif t == "text":
            parts.append(" ".join(str(sec.get("content") or "").split())[:120])
        elif t == "list":
            items = []
            for it in sec.get("items") or []:
                if isinstance(it, dict):
                    lab = str(it.get("label") or "").strip()
                    det = str(it.get("detail") or "").strip()
                    items.append(f"{lab}: {det}" if det else lab)
            parts.append(", ".join(i for i in items if i))
        elif t in ("stat", "progress", "countdown"):
            parts.append(f"{sec.get('label')}={sec.get('value') or sec.get('target_date')}")
        elif t == "stats_row":
            parts.append(" ".join(f"{x.get('label')}={x.get('value')}" for x in sec.get("stats") or [] if isinstance(x, dict)))
    out = " | ".join(x for x in parts if x)
    return out[:MAX_WIDGET_SUMMARY_CHARS]


# ---- what changed (pure) --------------------------------------------------------------

def signal_parts(s: PulseSignals) -> Dict[str, str]:
    """The pack reduced to named parts; equal parts mean nothing moved.
    Messages and presence are in the pack but never here (2026-10-11): a
    new text or the owner walking away is not a reason to recompose a
    surface, and the two made 1,330 "changes" a week in production — nor
    is the owner sitting down at this Mac (the screen's key leaves it out)."""
    cw = s.current_widget or {}
    cs = s.current_screen or {}
    hands = ""
    if s.browser is not None:
        try:
            from services.browser_hands import describe_hands
            hands = describe_hands(s.browser)
        except Exception:  # noqa: BLE001
            hands = ""
    return {
        "board": s.board_summary or "",
        "calendar": " · ".join((s.calendar or [])[:6]),
        "widget": f"{cw.get('subtitle') or cw.get('title') or ''}|{cw.get('updated_by') or ''}|{cw.get('updated_at') or ''}|{summarise_widget_sections(cw.get('sections'))}",
        "house_screen": f"{cs.get('kind') or ''}|{cs.get('title') or ''}" if cs else "",
        "mini_screen": describe_mini_screen(s.mini_screen, presence=False),
        "hands": hands,
        "hub": s.hub_presence or "",
    }


SURFACES = ("widget", "stage", "stage_show", "stage_line", "house_screen")


def _surface_keys(s: PulseSignals) -> Dict[str, str]:
    """Each surface reduced to what it shows (and when it was set), finer
    than ``signal_parts``: this Mac's scene, what is over it and his
    last line apart."""
    from services.screen_service import describe_scene, describe_show

    parts = signal_parts(s)
    snap = s.mini_screen or {}
    show = snap.get("show") or None
    said = snap.get("last_said") or {}
    return {
        "widget": parts["widget"],
        "stage": f"{describe_scene(snap) if snap else ''}|{((snap.get('scene') or {}).get('updated_at')) or ''}",
        "stage_show": f"{describe_show(show)}|{show.get('shown_at') or ''}" if show else "",
        "stage_line": f"{said.get('text') or ''}|{said.get('at') or ''}",
        "house_screen": parts["house_screen"],
    }


def surface_changes(before: PulseSignals, after: PulseSignals) -> List[str]:
    """Which surfaces really changed between two reads: the honest
    ledger's ``changed``. Pure."""
    a, b = _surface_keys(before), _surface_keys(after)
    return [k for k in SURFACES if a.get(k) != b.get(k)]


def changed_parts(old: Optional[Dict[str, str]], new: Dict[str, str]) -> List[str]:
    if not old:
        return []
    return [k for k, v in new.items() if old.get(k) != v]


def describe_changes(changed: List[str], *, widget_by: Optional[str] = None) -> str:
    """'the pet board changed; the widget was changed by owner'."""
    bits: List[str] = []
    for part in changed:
        if part == "widget":
            bits.append(f"the widget was changed by {widget_by}" if widget_by else "the widget changed")
        elif part == "board":
            # The screens' business since 2026-11-09 (feeding is not
            # for the widget); a board-only change still runs a turn.
            bits.append("the pet board changed (for the screens, not the widget)")
        elif part == "calendar":
            bits.append("the calendar changed")
        elif part == "house_screen":
            bits.append("the household screen changed")
        elif part == "mini_screen":
            bits.append("your screen on this Mac changed")
        elif part == "hub":
            bits.append("who is at the hub changed")
        elif part == "hands":
            bits.append("your hands in Chrome moved")
    return "; ".join(bits)


def should_pulse(*, reason: str, changed: List[str], last_pulse_at: Optional[datetime],
                 quota: str, widget_due: bool = False, novelty: Optional[str] = None) -> Tuple[bool, str]:
    """Is a turn worth running? Pure. Any reason but the clock (the owner's ask,
    an ambient noticing, the nightly's morning scene) always is; the clock
    (``cron``) runs one only when the pack moved or as the first pulse since
    start — no floors (2026-10-11). ``quota`` is ``ok`` or
    ``exhausted``; exhausted runs nothing (the fallback card keeps the
    widget honest)."""
    if quota == "exhausted":
        return False, "quota exhausted; leaving the surfaces to the fallback card"
    if reason != "cron":
        return True, f"{reason} pulse"
    if last_pulse_at is None:
        return True, "first pulse since start"
    if changed:
        return True, "changed: " + ", ".join(changed)
    if widget_due:
        return True, "the widget is due for something new"
    if novelty:
        return True, f"novelty: the {novelty} has stood for {novelty_hours():g}h"
    return False, "nothing changed"


def decision_lines(rows: List[Dict[str, Any]]) -> List[str]:
    """Recent decisions from the ledger, oldest first, as trigger lines."""
    lines: List[str] = []
    for r in rows:
        outcome = r.get("outcome") or "?"
        try:
            surfaces = (json.loads(r.get("detail_json") or "{}") or {}).get("surfaces") or []
        except Exception:  # noqa: BLE001
            surfaces = []
        if outcome == "changed":
            what = "changed " + (", ".join(surfaces) if surfaces else "a surface")
        elif outcome == "left_alone":
            what = "left alone"
        else:
            what = outcome
        when = r.get("created_at")
        stamp = _local(when) if isinstance(when, datetime) else "?"
        lines.append(f"{stamp}: {what}: {' '.join(str(r.get('reason') or '').split())[:160]}")
    return lines


@dataclass
class PulseState:
    last_parts: Optional[Dict[str, str]] = None
    last_pulse_at: Optional[datetime] = None
    skipped_ticks: int = 0
    last_widget_nudge_at: Optional[datetime] = None
    # The last turn that ran (any reason): the novelty window counts from it.
    last_novelty_at: Optional[datetime] = None


_state = PulseState()


def reset_pulse_state() -> None:
    global _state
    _state = PulseState()


def _quota_state() -> str:
    """``ok``, or ``exhausted`` while the Claude credit is out."""
    from services import llm_spend

    return llm_spend.quota_state_cached()


def quota_state() -> str:
    """Public name for the mind (Phase 2); the pulse keeps its own."""
    return _quota_state()


def pulse_policy() -> Any:
    """The pulse's ``TurnPolicy``: not the owner asking; since 2026-11-11 one of
    Edward's own turns, free to reach people and push like any other."""
    from services.toolset.policy import TurnPolicy

    return TurnPolicy(source="pulse", owner_asked=False, may_reach_people=True, may_push=True)


async def recent_decisions(limit: int = MAX_RECENT_NOTES) -> List[str]:
    """The last pulse decisions from ``ledger_events`` — survives restarts,
    unlike the in-process notes, and costs a few hundred tokens."""
    try:
        from sqlalchemy import select
        from services.database import LedgerEventModel, async_session
        async with async_session() as session:
            rows = (await session.execute(
                select(LedgerEventModel)
                .where(LedgerEventModel.kind == "decision", LedgerEventModel.source == "pulse")
                .order_by(LedgerEventModel.created_at.desc())
                .limit(limit)
            )).scalars().all()
        return decision_lines([
            {"outcome": r.outcome, "reason": r.reason, "detail_json": r.detail_json, "created_at": r.created_at}
            for r in reversed(rows)
        ])
    except Exception:  # noqa: BLE001
        return []


# ---- signals ------------------------------------------------------------------------

_JOB_TITLE_RE = re.compile(
    r"^(send owner|at \d{4}-\d{2}-\d{2})|in-app chat reminder|expression_pulse|widget_refresh|wake-up tick|"
    r"every \d+h|— edward decides|— keep the",
    re.I,
)


def calendar_lines(events: Any, payload_source: Optional[str] = None) -> List[str]:
    """Human calendar entries only. The display's calendar feed falls back to
    Edward's own scheduled jobs when Apple Calendar is unavailable; those are
    not 'today' and confused the pulse ('Today: expression_pulse — …')."""
    if payload_source == "scheduled_events" or not isinstance(events, list):
        return []
    out: List[str] = []
    for ev in events[:12]:
        if not isinstance(ev, dict):
            continue
        if str(ev.get("source") or "").startswith("scheduled_event"):
            continue
        title = str(ev.get("title") or "").strip()
        if not title or _JOB_TITLE_RE.search(title):
            continue
        try:
            start = datetime.fromisoformat(ev["start"])
        except (KeyError, ValueError, TypeError):
            continue
        out.append(f"{start.strftime('%-I:%M%p').lower()} {title}")
        if len(out) >= 6:
            break
    return out


def _board_summary(board: Dict[str, Any]) -> str:
    parts = []
    any_meds = any((p.get("meds") or []) for p in board.get("pets") or [])
    if not any_meds:
        parts.append("no medication scheduled for anyone")
    for p in board.get("pets") or []:
        meds = p.get("meds") or []
        late = [m for m in meds if m.get("status") == "overdue"]
        due = [m for m in meds if m.get("status") == "due"]
        f = p.get("feedings") or {}
        bowls = f"AM {'✓' if (f.get('am') or {}).get('done') else '–'} PM {'✓' if (f.get('pm') or {}).get('done') else '–'}"
        bit = f"{p['name']}: bowls {bowls}"
        if late:
            bit += f", {len(late)} dose(s) late"
        if due:
            bit += f", {len(due)} dose(s) due"
        parts.append(bit)
    return "; ".join(parts)


async def _signal(label: str, awaitable: Any, default: Any) -> Any:
    """One signal source on its own bound; a failure or an overrun leaves
    the default (the pack degrades, it never hangs)."""
    try:
        return await asyncio.wait_for(awaitable, timeout=SIGNAL_SOURCE_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        print(f"[expression] {label} timed out after {SIGNAL_SOURCE_TIMEOUT_SECONDS:g}s")
    except Exception as exc:  # noqa: BLE001
        print(f"[expression] {label} unavailable: {exc}")
    return default


async def _attention_signal() -> Dict[str, Any]:
    from services.presence_service import get_attention_state
    a = await get_attention_state()
    return {"owner_present": a.owner_present, "active_surface": a.active_surface, "in_imessage_thread": a.in_imessage_thread}


async def _messages_signal() -> List[Dict[str, Any]]:
    from services.heartbeat.listener_imessage import get_recent_messages_across_chats
    return await asyncio.to_thread(get_recent_messages_across_chats, 4, None, MAX_MESSAGES_IN_PULSE)


async def _board_signal() -> str:
    from services import hub_service
    return _board_summary(await hub_service.get_board())


async def _widget_signal() -> Optional[Dict[str, Any]]:
    from sqlalchemy import select
    from services.database import WidgetStateModel, async_session
    async with async_session() as session:
        row = (await session.execute(select(WidgetStateModel).where(WidgetStateModel.id == "default"))).scalar_one_or_none()
    if row is None:
        return None
    from services.widget_service import serve_sections

    # What the phone is served: a section past its ``until`` is gone, so the
    # change-only check sees the widget move and recomposes (2026-10-11).
    sections = serve_sections(row.sections)
    return {"title": row.title, "subtitle": row.subtitle, "updated_by": row.updated_by,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "sections": sections,
            "picture": {"note": row.picture_note or ""} if row.picture_png else None}


async def _canvas_signal() -> Optional[Dict[str, Any]]:
    from services import hub_canvas_service
    c = await hub_canvas_service.current()
    return c.as_dict() if c else None


async def _mini_screen_signal() -> Optional[Dict[str, Any]]:
    from services import screen_service
    return await screen_service.get_snapshot()


async def _browser_signal() -> Optional[Dict[str, Any]]:
    """Where his hands in the owner's Chrome are; None while they are off
    (``EDWARD_CHROME_HANDS``), so the trigger says nothing about Chrome."""
    from services import browser_hands
    if not browser_hands.enabled():
        return None
    return browser_hands.status()


CALENDAR_NOT_ANSWERING = "Apple Calendar is not answering"


def stale_calendar_note(cal: Dict[str, Any], tz: Any = None) -> Optional[str]:
    """What to say beside a calendar list ``display_service.get_calendar``
    served from its cache while apple-mcp was down (``stale``, still
    ``source="apple-mcp"``): "as of 2:05pm — Apple Calendar is not
    answering", in the user's zone. None for a current list, and for the
    scheduled-events fallback (its readers already call that unreadable).
    Pure given ``tz``."""
    if not isinstance(cal, dict) or not cal.get("stale") or cal.get("source") != "apple-mcp":
        return None
    raw = str(cal.get("fetched_at") or "")
    try:
        read_at = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError:
        return f"{CALENDAR_NOT_ANSWERING} — this is its last list"
    if read_at.tzinfo is None:
        read_at = read_at.replace(tzinfo=timezone.utc)
    if tz is None:
        from services.timezone_utils import get_user_tz
        tz = get_user_tz()
    return f"as of {read_at.astimezone(tz).strftime('%-I:%M%p').lower()} — {CALENDAR_NOT_ANSWERING}"


async def _calendar_signal() -> Tuple[List[str], Optional[str]]:
    """Today's lines and, when they are the last list apple-mcp gave, the
    note that says so (2026-09-26: a stale list read as current)."""
    from services import display_service
    cal = await display_service.get_calendar()
    return calendar_lines(cal.get("events"), payload_source=cal.get("source")), stale_calendar_note(cal)


async def collect_signals(*, now: Optional[datetime] = None) -> PulseSignals:
    """The pulse's pack: every source at once, each on its own bound."""
    now = now or datetime.now(timezone.utc)
    (attention, recent, board_summary, widget, screen, mini_screen, browser, calendar, hub) = await asyncio.gather(
        _signal("attention", _attention_signal(), {}),
        _signal("messages", _messages_signal(), []),
        _signal("board", _board_signal(), ""),
        _signal("widget state", _widget_signal(), None),
        _signal("canvas", _canvas_signal(), None),
        _signal("mac screen", _mini_screen_signal(), None),
        _signal("browser status", _browser_signal(), None),
        _signal("calendar", _calendar_signal(), ([], None)),
        _signal("hub presence", _hub_signal(now), None),
    )
    return PulseSignals(now=now, attention=attention, recent_messages=recent, board_summary=board_summary,
                        current_widget=widget, current_screen=screen, calendar=calendar[0],
                        calendar_note=calendar[1],
                        recent_pulse_notes=list(_recent_notes), mini_screen=mini_screen, browser=browser,
                        hub_presence=hub)


async def collect_shared(now: datetime) -> Tuple[Any, List[str]]:
    """What the rest of him knows about these messages and is doing now."""
    from services import message_looks
    from services.noticing_service import _own_run_lines

    if not MATERIAL_ENABLED:
        return message_looks.Looks([], {}), []
    return (await _signal("what the other looks concluded", message_looks.read(now), message_looks.Looks([], {})),
            await _signal("other runs", _own_run_lines(now), []))


async def _hub_signal(now: datetime) -> Optional[str]:
    from services import hub_service
    return await hub_service.hub_presence_line(now)


# ---- the pulse ----------------------------------------------------------------------

async def _ensure_conversation() -> None:
    from services.conversation_service import create_conversation, get_conversation
    if await get_conversation(EXPRESSION_CONVERSATION_ID) is None:
        await create_conversation(EXPRESSION_CONVERSATION_ID, title=EXPRESSION_CONVERSATION_TITLE, source="edward_thought")


# While the Claude credit is out the pulse runs no turn (one failed
# ``decision`` row a tick otherwise): one ``paused`` row an hour, and the composed fallback keeps the widget honest.
CREDIT_PAUSE_ROW_SECONDS = 3600.0
_credit_paused_row_at: Optional[datetime] = None


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _reset_credit_pause() -> None:
    global _credit_paused_row_at
    _credit_paused_row_at = None


async def _skip_for_credit(reason: str) -> Optional[Dict[str, Any]]:
    """The pulse's answer while the credit is out, else ``None``."""
    global _credit_paused_row_at
    try:
        from services import llm_spend

        if not llm_spend.credit_out():
            return None
    except Exception:  # noqa: BLE001 — unknown is not out
        return None
    why = "the Claude credit is out; the surfaces wait for it (the composed card stands in)"
    _state.skipped_ticks += 1
    now = _now_utc()
    if _credit_paused_row_at is None or (now - _credit_paused_row_at).total_seconds() >= CREDIT_PAUSE_ROW_SECONDS:
        _credit_paused_row_at = now
        print(f"[expression] pulse paused ({reason}): {why}")
        try:
            from services import event_ledger

            event_ledger.record_event(kind="decision", source="pulse", outcome="paused", reason="credit out",
                                      detail={"trigger": reason, "skipped_ticks": int(_state.skipped_ticks)})
        except Exception:  # noqa: BLE001
            pass
        try:
            await refresh_widget_expression("pulse-quota", force=False)
        except Exception as fexc:  # noqa: BLE001
            print(f"[expression] fallback failed: {fexc}")
    return {"ok": True, "skipped": True, "note": why}


async def run_expression_pulse(reason: str, extra: Optional[str] = None) -> Dict[str, Any]:
    """One judgment turn over Edward's surfaces — when it is worth one.

    The tick is cheap (signals only). ``should_pulse`` decides whether the
    pack moved (a ``cron`` tick runs on nothing else); a skipped tick costs
    no LLM call and is counted into the next decision row. ``extra`` rides
    the trigger (an ambient noticing to place, the nightly's "set the
    morning scene"). Never raises.
    """
    async with _pulse_lock:
        try:
            paused = await _skip_for_credit(reason)
            if paused is not None:
                return paused
            try:
                signals = await asyncio.wait_for(collect_signals(), timeout=SIGNALS_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                why = f"the signals were not collected within {SIGNALS_TIMEOUT_SECONDS:g}s; no turn ran"
                print(f"[expression] pulse failed ({reason}): {why}")
                _record_pulse_failure("SignalsTimeout", reason)
                try:
                    await refresh_widget_expression("pulse-fallback", force=False)
                except Exception as fexc:  # noqa: BLE001
                    print(f"[expression] fallback failed: {fexc}")
                return {"ok": False, "note": why}
            parts = signal_parts(signals)
            changed = changed_parts(_state.last_parts, parts)
            quota = _quota_state()
            from services.widget_service import _user_tz
            due = widget_due((signals.current_widget or {}).get("updated_at") if signals.current_widget else None,
                             _state.last_widget_nudge_at, signals.now, _user_tz())
            novelty = None
            if reason == "cron" and not changed:
                novelty = novelty_due(mini_screen=signals.mini_screen, widget=signals.current_widget,
                                      last_novelty_at=_state.last_novelty_at, now=signals.now, tz=_user_tz(),
                                      hours=novelty_hours())
            go, why = should_pulse(reason=reason, changed=changed, last_pulse_at=_state.last_pulse_at, quota=quota,
                                   widget_due=due, novelty=novelty)
            if not go:
                _state.skipped_ticks += 1
                print(f"[expression] pulse skipped ({reason}): {why}")
                if quota == "exhausted":
                    try:
                        await refresh_widget_expression("pulse-quota", force=False)
                    except Exception as fexc:  # noqa: BLE001
                        print(f"[expression] fallback failed: {fexc}")
                return {"ok": True, "skipped": True, "note": why}

            changes = ""
            if changed:
                changes = describe_changes(changed, widget_by=(signals.current_widget or {}).get("updated_by"))
            durable = await recent_decisions()
            if durable:
                signals.recent_pulse_notes = durable
            # His card history and the ideas offered beside it. Loaded only
            # now that a turn will run; the offer rides a context variable so
            # the card he draws in this turn is stamped with what it took up.
            from services import widget_card_store
            signals.widget_cards = await _signal("widget cards", widget_card_store.load_for_pulse(), [])
            signals.material = await collect_material(signals.now)
            signals.owner_next = await collect_owner_next(signals.now)
            (signals.looks, signals.names), signals.runs = await collect_shared(signals.now)
            sparks = widget_sparks(signals.widget_cards, signals.now)

            await _ensure_conversation()
            skipped = _state.skipped_ticks
            if due:
                _state.last_widget_nudge_at = signals.now
            # Any turn that runs sees the scene's age: the novelty window
            # counts from it, so a change-driven turn is not followed by a
            # novelty one minutes later.
            _state.last_novelty_at = signals.now
            # One primitive (Phase 10): the turn is a surfaces wake — the
            # mind's settings and graph, with this thread, this tool profile
            # and this prompt. Since 2026-09-24 it holds its own thread's
            # lock, not the mind's, so a mention never waits behind it. The
            # pulse keeps its own ledger rows.
            from services import mind_service
            offered = widget_card_store.OFFERED_SPARKS.set(tuple(sparks))
            trigger_token = widget_card_store.PULSE_TRIGGER.set(reason)
            try:
                out = await mind_service.wake(
                    "surfaces",
                    message=build_pulse_trigger(signals, changes=changes, extra=extra, widget_stale=due,
                                                sparks=sparks, novelty=novelty),
                    conversation_id=EXPRESSION_CONVERSATION_ID,
                    system_prompt=own_rules.text("surfaces", EXPRESSION_SYSTEM_PROMPT),
                    turn_source="pulse",
                    # A signal pack is not a conversation: nothing here is
                    # worth remembering, and board snapshots stored as
                    # memories contradicted the real medication schedule.
                    skip_extraction=True,
                    max_history_chars=PULSE_MAX_HISTORY_CHARS,
                    record=False,
                    policy=pulse_policy(),
                )
            finally:
                widget_card_store.OFFERED_SPARKS.reset(offered)
                widget_card_store.PULSE_TRIGGER.reset(trigger_token)
                # Even a failed turn counts as a pulse (it is no longer the
                # first since start); the parts stay as they were so a real
                # change re-triggers.
                _state.last_pulse_at = signals.now
            if not out.get("ok"):
                print(f"[expression] pulse failed ({reason}): {out.get('note')} — falling back to the composed widget")
                _record_pulse_failure(out.get("error_class") or "WakeFailed", reason)
                try:
                    await refresh_widget_expression("pulse-fallback", force=False)
                except Exception as fexc:  # noqa: BLE001
                    print(f"[expression] fallback failed: {fexc}")
                return {"ok": False, "note": str(out.get("note") or "")[:300]}
            if out.get("skipped"):
                return {"ok": True, "skipped": True, "note": out.get("note")}
            note = out.get("note")
            note = " ".join(str(note or "").split())[:300] or "(no note)"
            _recent_notes.append(f"{_local(signals.now)}: {note}")
            print(f"[expression] pulse ({reason}): {note}")
            # What the surfaces show now, after his own turn: the parts from
            # before it made the widget he just drew read as a change at the
            # next tick and ran a second turn (2026-11-23).
            after = await _signals_after()
            _record_pulse_decision(note, reason, changed=changed, skipped=skipped,
                                   surfaces=surface_changes(signals, after) if after is not None else None)
            _state.last_parts = signal_parts(after) if after is not None else parts
            _state.skipped_ticks = 0
            return {"ok": True, "note": note}
        except Exception as exc:  # noqa: BLE001
            print(f"[expression] pulse failed ({reason}): {exc} — falling back to the composed widget")
            _record_pulse_failure(exc, reason)
            try:
                await refresh_widget_expression("pulse-fallback", force=False)
            except Exception as fexc:  # noqa: BLE001
                print(f"[expression] fallback failed: {fexc}")
            return {"ok": False, "note": str(exc)[:300]}


async def _signals_after() -> Optional[PulseSignals]:
    """The surfaces read again after a turn, else None."""
    try:
        return await asyncio.wait_for(collect_signals(), timeout=SIGNALS_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001 — never costs the pulse
        print(f"[expression] could not re-read the surfaces after the turn: {exc}")
        return None


def _record_pulse_decision(note: str, trigger: str, changed: Optional[List[str]] = None, skipped: int = 0,
                           surfaces: Optional[List[str]] = None) -> None:
    """Ledger row: what the pulse decided and why — the note is Edward's own
    stated reason. (2026-12-20): ``changed`` and ``surfaces`` are what
    really changed, the surfaces read before and after the turn
    (``surface_changes``); ``moved`` is what had moved before it ran (until
    then the row's ``changed``, mostly empty); ``tools`` the
    surfaces his calls named. When the re-read failed, the calls decide, as
    before, and ``verified`` is false."""
    try:
        from services import event_ledger, turn_ledger

        turn = turn_ledger.last_finished_turn()
        tools = turn.tools if turn is not None else []
        touched = event_ledger.surfaces_touched(tools)
        if surfaces is None:
            outcome, why = event_ledger.pulse_decision(note, tools)
            really = touched
        else:
            really = list(surfaces)
            outcome = "changed" if really else "left_alone"
            why = event_ledger.pulse_decision(note, [])[1]
        event_ledger.record_event(
            kind="decision", source="pulse", outcome=outcome, reason=why,
            ref_id=turn.id if turn is not None else None,
            detail={"surfaces": really, "changed": really, "moved": list(changed or []), "tools": touched,
                    "verified": surfaces is not None, "trigger": trigger, "skipped_ticks": int(skipped)},
        )
    except Exception:  # noqa: BLE001
        pass


def _record_pulse_failure(exc: "BaseException | str", trigger: str) -> None:
    try:
        from services import event_ledger
        from services.turn_ledger import error_class

        reason = exc if isinstance(exc, str) else error_class(exc)
        event_ledger.record_event(
            kind="decision", source="pulse", outcome="failed", reason=reason, detail={"trigger": trigger},
        )
    except Exception:  # noqa: BLE001
        pass


def pulse_in_background(reason: str, extra: Optional[str] = None) -> None:
    try:
        asyncio.get_running_loop().create_task(run_expression_pulse(reason, extra=extra))
    except RuntimeError:
        pass
