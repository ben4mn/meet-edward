"""Edward's switches, where the owner can see and change them (2026-12-26).

Most of what decides how Edward behaves is an environment variable read per
call, and until now the only way to see or change one was a terminal on
the Mac. This is the table of them: what each does in plain words, the values it
takes, and its default. ``board()`` is the whole settings page (switches and
the ways to every panel, in sections, and what changed lately); ``change()``
writes one.

Since 2026-12-31 the page is a short list of closed sections, each with its
value, under plain names;
the names they had until then are in ``words``, so they are still found.

A change goes to the environment, so the next call reads it, and to ``.env``,
so a restart keeps it. Nothing restarts. Back to the default removes the line.
The owner's apps use ``/api/settings/board``; Edward uses ``~/bin/edward settings``
and ``edward set`` (the same functions, ``routers/settings.py``), so "be
quieter at night" in a chat is something he can do.

Adding a switch is one row in ``SWITCHES``: the web and the Mac app
draw what they are sent.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from services import quiet_hours
from services.claude_routing import DEFAULT_BACKUP_MODEL, DEFAULT_ROUTES, EFFORTS, claude_route
from services.open_models import is_open_model
from services.owner import owner_name

logger = logging.getLogger(__name__)

ENV_FILE_ENV = "EDWARD_ENV_FILE"  # tests; else the .env main.py loads
_ON = ("on", "1", "true", "yes")
_OFF = ("off", "0", "false", "no", "none")
_lock = threading.Lock()


class BadValue(ValueError):
    """A value this switch does not take; the message says what it does take."""


# ---------------------------------------------------------------- the table --

@dataclass(frozen=True)
class Option:
    value: str
    label: str
    detail: str = ""
    sample: str = ""                           # what it sounds like, for a slider


@dataclass(frozen=True)
class Switch:
    id: str
    section: str
    title: str
    detail: str
    env: str
    default: str
    kind: str = "choice"                       # toggle | choice | hours
    options: Tuple[Option, ...] = ()
    on: str = "on"                             # a toggle's stored words
    off: str = "off"
    more: bool = False                         # behind "more" in its section
    words: str = ""                            # what the owner might type for it; never shown
    custom: Optional[Callable[[str], Optional[str]]] = None  # a value beyond the options, cleaned
    custom_hint: str = ""
    ends: Tuple[str, str] = ()                 # drawn as a slider, its options in order: what each end means
    under: str = ""                            # the row it belongs to, and opens with
    hold: Tuple[str, str] = ()                 # turned by holding a button: the words for on, and for off


def _money(raw: str) -> Optional[str]:
    try:
        value = float(raw.replace("$", "").replace(",", "").strip())
    except ValueError:
        return None
    return f"{value:g}" if 0 < value < 1_000_000 else None


def _cap(raw: str) -> Optional[str]:
    return "0" if raw.strip().lower() in _OFF else _money(raw)


def _money_list(raw: str) -> Optional[str]:
    parts = [_money(p) for p in re.split(r"[,\s]+", raw.strip()) if p]
    if not parts or None in parts:
        return None
    return ",".join(f"{v:g}" for v in sorted({float(p) for p in parts}, reverse=True))


def _hours(raw: str) -> Optional[str]:
    try:
        value = float(raw.lower().removesuffix("hours").removesuffix("h").strip())
    except ValueError:
        return None
    return f"{value:g}" if 0 < value <= 72 else None


def _hours_or_never(raw: str) -> Optional[str]:
    return "0" if raw.strip().lower() in _OFF else _hours(raw)


def _count(raw: str) -> Optional[str]:
    return str(int(raw)) if raw.strip().isdigit() and int(raw) <= 500 else None


def _open_model(raw: str) -> Optional[str]:
    word = raw.strip().lower()
    return word if re.fullmatch(r"[a-z0-9._-]+/[a-z0-9._:-]+", word) and is_open_model(word) else None


def _any_model(raw: str) -> Optional[str]:
    word = raw.strip().lower()
    return word if re.fullmatch(r"claude-[a-z0-9.-]+", word) else _open_model(word)


def _model_name(model: str) -> str:
    """``claude-opus-5-6`` as "Opus 5.6"."""
    _, family, *version = model.split("-")
    return f"{family.capitalize()} {'.'.join(version)}"


# The route table's own models, dearest first: a new one there is offered here.
MODELS = tuple(Option(DEFAULT_ROUTES[purpose].model, _model_name(DEFAULT_ROUTES[purpose].model), what) for purpose, what in (
    ("judge", "The most capable, and the dearest"),
    ("chat", "Strong at everyday work"),
    ("background", "Quick and cheap"),
))
EFFORT_WORDS = {"low": "Quick", "medium": "Balanced", "high": "Careful", "xhigh": "Very careful", "max": "Everything"}


_ROUTE_WAS = {"chat": "in our chats", "mind": "on my own", "voice": "out loud", "pulse": "for my screens",
              "background": "for small jobs", "judge": "to check my work"}


def _routes() -> List[Switch]:
    out = []
    for purpose, name, what, more in (
        ("chat", "Chat model", "Chats, texts and reminders", False),
        ("mind", "Background model", "My own wakes and errands", False),
        ("voice", "Voice model", "Live voice, where speed matters most", True),
        ("pulse", "Widget and screen model", "What the widget and the screens show", True),
        ("background", "Small task model", "Remembering, and noticing what came in", True),
        ("judge", "Code review model", "Reviews of my own code changes", True),
    ):
        route, env = DEFAULT_ROUTES[purpose], f"EDWARD_CLAUDE_{purpose.upper()}_"
        out.append(Switch(f"model_{purpose}", "models", name, f"{what}. The model I think with.", env + "MODEL",
                          route.model, options=MODELS, more=more, custom=_any_model,
                          custom_hint="claude-… or vendor/model",
                          words=f"model claude sonnet haiku opus deepseek smarter cheaper {_ROUTE_WAS[purpose]}"))
        out.append(Switch(f"effort_{purpose}", "models", f"{name}: effort",
                          f"{what}. More thought is slower and costs more.", env + "EFFORT", route.effort,
                          options=tuple(Option(e, EFFORT_WORDS[e]) for e in EFFORTS), more=True,
                          under=f"model_{purpose}", ends=("Quicker, cheaper", "Slower, costs more"),
                          words="effort reasoning thinking faster slower cheaper how hard I think"))
    return out


SWITCHES: Tuple[Switch, ...] = (
    Switch("quiet_hours", "quiet", "Quiet hours",
           "Reminders, briefings and friends' messages wait until these end. What I bring up myself is my own "
           "call, and I know when it's night.",
           quiet_hours.ENV, "22-7", kind="hours", words="night sleep quieter silent do not disturb late morning"),
    Switch("speak_up", "notifications", "Proactive messages", "What I do with what I notice in your messages and mail.",
           "EDWARD_PROACTIVITY", "off", options=(
               Option("off", "Only when you ask", "I read, answer and keep my promises, nothing more",
                      "I say nothing until you ask."),
               Option("shadow", "Notice, but don't say", "I keep track of it and stay silent",
                      "I saw your 3 pm move. I wrote it down and said nothing."),
               Option("notice", "When it matters", "I tell you what I think you'd want to know",
                      "“Your 3 pm moved to 2, and you're 40 minutes away.”")),
           ends=("Only if you ask", "When it matters"),
           words="proactive proactivity interrupt speak more less quieter notice speak up on my own"),
    Switch("where", "notifications", "Delivery method", "How something urgent gets to you.", "EDWARD_OWNER_CHANNEL", "push",
           options=(Option("push", "A notification", "On your phone and Mac"),
                    Option("imessage_self", "A text to yourself", "In your own iMessage thread"),
                    Option("edward_number", "A text from my number")),
           words="push notification text sms imessage channel where i reach you"),
    Switch("prepare", "notifications", "Calendar prep",
           "I look at your calendar and prepare what's worth preparing.", "EDWARD_PREP_LOOK", "on", kind="toggle",
           words="prep calendar trips events get things ready for you"),
    Switch("missed_texts", "notifications", "Missed texts",
           "I look for the ones that slipped by you and show them on Today.", "EDWARD_MISSED_TEXTS", "on", kind="toggle",
           words="imessage reply unread missed needs a reply messages texts you missed"),
    Switch("late_dose", "notifications", "Medication alerts", "I ring you once when a pet's timed dose is 45 minutes late.",
           "EDWARD_CARE_WATCH", "on", kind="toggle", words="pets medicine medication dose care hub late medicine alerts"),
    Switch("hold_back", "notifications", "Notification filtering",
           "Whether \"you're already on it\" is something I weigh, or a rule.", "EDWARD_SPEAK_GATE", "advice",
           options=(Option("advice", "My judgement", "I see the reasons and decide"),
                    Option("strict", "Fixed rules", "Those reasons always keep me quiet")),
           more=True, words="speak gate strict advice quieter how i decide to stay quiet"),
    Switch("pings", "messages", "@Edward mentions", "Anyone who writes @Edward in a chat gets an answer from me.",
           "EDWARD_PINGS", "on", kind="toggle", words="pings mention friends group chat answer @edward"),
    Switch("chime_in", "messages", "Join conversations", "Answering in a chat when I can help and nobody called me.",
           "EDWARD_PROACTIVE_REPLIES", "off",
           options=(Option("on", "Yes", "When I'm sure it helps"),
                    Option("shadow", "Practise", "I write down what I'd have said"),
                    Option("off", "No", "Only when someone asks me")),
           words="chime in reply replies friends group chat speak up more join in without being asked"),
    Switch("media", "messages", "Photos and attachments", "Photos, videos, voice messages and files, not only words.",
           "EDWARD_MEDIA", "on", kind="toggle", words="attachments pictures photos images voice memos pdf look at what people send"),
    Switch("about_you", "memory", "Your profile", "I rewrite it each night from what I learned.",
           "EDWARD_ABOUT_OWNER_REFRESH", "on", kind="toggle", words="profile about owner document keep a page about you"),
    Switch("fade", "memory", "Memory fading", "On Sundays, small things nobody used in a while stop counting. "
           "Nothing is deleted, and what you told me stays.",
           "EDWARD_MEMORY_DECAY", "on", kind="toggle", off="hold", words="decay forget old memories let old details fade"),
    Switch("free_time", "background", "Free time", "After this long without real work I get a wake to spend as I like.",
           "EDWARD_WAKE_FLOOR_HOURS", "3", options=tuple(Option(v, f"Every {v} hours") for v in ("2", "3", "6", "12", "24")),
           custom=_hours, custom_hint="4 hours", ends=("Up more", "Rests more"), words="free time wake wakes often less spend cheaper floor time of my own"),
    Switch("self_deploy", "background", "Improving myself", "I may change my own code: built and tested in a copy, live when it "
           "passes, back by itself if it breaks. Off, I build it and you put it live.",
           "EDWARD_SELF_DEPLOY", "on", kind="toggle",
           words="self deploy evolve evolution code update upgrade improve wishlist changes ship"),
    Switch("redraw", "background", "Screen refresh", "How long a scene may stand before I think about a new one.",
           "EDWARD_PULSE_NOVELTY_HOURS", "3",
           options=(*(Option(v, f"Every {v} hours") for v in ("2", "3", "6", "12")),
                    Option("0", "Only when something changes")),
           custom=_hours_or_never, custom_hint="4 hours", words="screen widget pulse stage spend less change my screens"),
    Switch("app_touches", "background", "App customizations", "What I restyle, move or add in the web and Mac app. Off shows it as built.",
           "EDWARD_APP_LAYER", "on", kind="toggle", words="app layout look style css design change undo plain my touches to your app"),
    Switch("guardrails", "skills", "Strict safety rules", "On, code refuses risky steps, hides secrets and keeps "
           "my computer in a sandbox. Off, I use my judgement, and anyone who can text me can ask for anything.",
           "EDWARD_GUARDRAILS", "on", kind="toggle",
           hold=("Hold to turn on strict rules", "Hold to turn off strict rules"), words="guardrails rails safety sandbox rules limits security hold me to fixed rules"),
    Switch("own_initiative", "skills", "Acting unasked", "What I may do on my own: message people, type in your "
           "Chrome, change your calendar. Never paying.",
           "EDWARD_OWN_INITIATIVE", "ask",
           options=(Option("ask", "Only when you ask", "On my own I look, think, write and tell you"),
                    Option("free", "As I see fit", "On my own I may do what you could ask me to")),
           words="initiative unasked alone on my own message people browser chrome websites calendar"),
    Switch("ask_first", "skills", "Approval after outside content", "Whether a step I take right after waits for you. "
           "Works only with fixed rules on.",
           "EDWARD_TAINT_APPROVALS", "off",
           options=(Option("off", "I decide"), Option("shadow", "Note it, don't stop me"), Option("on", "Wait for your OK")),
           more=True, words="taint approvals approve safety after reading a stranger's words"),
    Switch("strangers", "skills", "Reply to unknown numbers", "Texts to my own number from people who aren't you. "
           "With fixed rules off I answer anyone.",
           "EDWARD_TWILIO_ANSWER_ANYONE", "off", kind="toggle", more=True, words="twilio sms whatsapp unknown numbers answer strangers on my number"),
    Switch("send_max", "skills", "Daily message limit", "Unasked ones, with fixed rules on: a stop for a loop, not a budget.",
           "EDWARD_PROACTIVE_SEND_MAX", "15", options=tuple(Option(v, v) for v in ("5", "15", "30")),
           custom=_count, custom_hint="10", more=True, words="breaker loop texts send most messages in a day"),
    Switch("daily_cap", "money", "Daily spending cap", "What I may spend on thinking in one day. Your own chats keep a small "
           "reserve past it.", "EDWARD_DAILY_SPEND_CAP_USD", "5",
           options=(*(Option(v, f"${v}") for v in ("2", "5", "10", "20")), Option("0", "No cap", "I spend what the work needs")),
           custom=_cap, custom_hint="8", words="budget limit spend less cheaper cap per day cost money"),
    Switch("credit_warn", "money", "Low credit alerts", "I tell you when the credit falls to each of these, once I know what you started with.",
           "EDWARD_CREDIT_WARN_USD", "50,20,5",
           options=(Option("100,50,20,5", "$100, $50, $20 and $5"), Option("50,20,5", "$50, $20 and $5"),
                    Option("20,5", "$20 and $5"), Option("5", "$5")),
           custom=_money_list, custom_hint="30, 10", words="credit budget low spend less alert warn you at"),
    Switch("big_day", "money", "Daily spend alert", "I tell you when I've spent this much in one day.",
           "EDWARD_SPEND_PACE_WARN_USD", "40",
           options=tuple(Option(v, f"${v}") for v in ("5", "10", "20", "40", "75")),
           custom=_money, custom_hint="15", words="spend spending day budget less alert pace cost call out a big day over"),
    Switch("failover", "money", "Out-of-credit backup", "What answers you until there's more.",
           "EDWARD_LLM_FAILOVER", "on",
           options=(Option("on", "Use the backup", "A cheaper model answers people; my own work waits"),
                    Option("force", "Use the backup now", "Even while there's credit: the cheapest way to run me"),
                    Option("off", "Stop", "I can't answer until there's credit")),
           words="backup deepseek openrouter fallback spend less cheaper when the credit runs out"),
    Switch("backup_model", "money", "Backup model", "The open model that stands in for Claude.",
           "EDWARD_BACKUP_MODEL", DEFAULT_BACKUP_MODEL, options=(Option(DEFAULT_BACKUP_MODEL, "DeepSeek Flash"),),
           custom=_open_model, custom_hint="vendor/model on OpenRouter", more=True, words="deepseek openrouter model the backup model"),
    *_routes(),
)
BY_ID: Dict[str, Switch] = {s.id: s for s in SWITCHES}

# Listening's three sources live in the database (``heartbeat_config``).
LISTENERS: Tuple[Tuple[str, str, str, str], ...] = (
    ("listen_messages", "imessage_enabled", "Messages", "I read your iMessages as they arrive."),
    ("listen_mail", "email_enabled", "Mail", "I read the mail in your Mac's Mail app."),
    ("listen_gmail", "gmail_enabled", "Gmail", "I read the Gmail accounts you connected."),
)
_LISTENER = {row[0]: row for row in LISTENERS}


@dataclass(frozen=True)
class Section:
    """One closed line of the page. ``label``: the heading it stands under;
    ``icon``: a name each app draws its own way; ``lead``: the row whose
    control it opens with."""
    id: str
    label: str
    title: str
    detail: str
    icon: str
    lead: str = ""


_ACCESS, _WORKS, _DEVICE = "Alerts and access", "How Edward works", "Account and device"
SECTIONS: Tuple[Section, ...] = (
    Section("quiet", _ACCESS, "Quiet hours", "When reminders and friends' messages wait", "moon", "quiet_hours"),
    Section("notifications", _ACCESS, "Notifications", "When and how I speak up", "bell", "speak_up"),
    Section("messages", _ACCESS, "Messages and mail", "What I hear, and from whom", "wave"),
    Section("location", _ACCESS, "Location", "Where you are, and where you live", "pin"),
    Section("models", _WORKS, "AI models", "What I think with, and how hard", "spark"),
    Section("memory", _WORKS, "Memory", "What I remember, and what I let go", "book"),
    Section("background", _WORKS, "Background activity", "What I do when you're not here", "clock", "free_time"),
    Section("skills", _WORKS, "Skills and permissions", "What I can use, and how far my judgement goes", "wrench"),
    Section("money", _DEVICE, "Credit and usage", "What I cost", "card", "daily_cap"),
    Section("device", _DEVICE, "This device", "Signing in, and the places I run", "phone"),
)
SECTION_IDS = tuple(s.id for s in SECTIONS)

# The ways to the panels. (section, slug, title, detail, more, words). Every
# web panel is here once: tests/test_switches.py reads settingsIndex.ts.
LINKS: Tuple[Tuple[str, str, str, str, bool, str], ...] = (
    ("notifications", "notifications", "Notification history", "What I sent you, and what waits on you", False, "alerts push"),
    ("notifications", "calls", "Calls", "Who I phoned, who rang, and what was said", False, "phone"),
    ("messages", "heartbeat", "Message activity", "Every message I looked at, and what I did", False, "what I heard listening"),
    ("messages", "gmail", "Gmail accounts", "Connect one, or take one away", False, ""),
    ("location", "locale", "Home and time zone", "Where you live, and the clock I keep", False, ""),
    ("models", "thoughts", "Thought log", "What I intend, and what each wake did", False, "thoughts"),
    ("models", "journal", "Journal", "My week, in my words", False, ""),
    ("models", "model", "Current models", "What each kind of work runs on", True, "models right now"),
    ("memory", "memories", "Memories", "What I remember, and where it came from", False, ""),
    ("memory", "documents", "Documents", "Pages I keep", False, ""),
    ("memory", "files", "Files", "What you sent and what I saved", True, ""),
    ("memory", "databases", "Databases", "Tables I keep", True, ""),
    ("background", "pursuits", "Ongoing goals", "What I keep at over days", False, "working on pursuits"),
    ("background", "events", "Scheduled tasks", "Reminders and jobs", False, "scheduled events"),
    ("background", "sessions", "Coding sessions", "Yours and mine", False, ""),
    ("background", "wishlist", "Self-improvement", "What I'm changing about me, and what's next", False, "improving myself wishlist"),
    ("background", "proactive", "Wake schedule and contacts", "When I wake, and what I keep on people", True, "wakes and people"),
    ("skills", "skills", "Skills", "Messages, search, voice, and the rest", False, "abilities tools"),
    ("skills", "mcp", "MCP servers", "Tools I added for myself", False, "servers"),
    ("skills", "alexa", "Alexa", "Your Echo speakers", False, ""),
    ("money", "usage", "Usage history", "Where it went, day by day", False, "credit left money spend"),
    ("device", "hub-photos", "Household photos", "What the household screen plays", False, ""),
    ("device", "mac", "Edward for Mac", "Me on your desktop", False, ""),
    ("device", "version", "Version", "What you're running, and what's new", False, "update"),
)

# What the ask field offers before the owner types.
ASKS: Tuple[str, ...] = ("Be quieter at night", "Spend less", "Speak up more", "Think harder")


# ---------------------------------------------------------------- reading --

def _clean(sw: Switch, raw: str) -> Optional[str]:
    """``raw`` as this switch stores it, or None when it doesn't take it. Pure."""
    word = " ".join(str(raw).split())
    low = word.lower()
    if sw.kind == "toggle":
        if low in _ON or low == sw.on:
            return sw.on
        return sw.off if low in _OFF or low == sw.off else None
    if sw.kind == "hours":
        window = quiet_hours.parse(low)
        if window is None:
            return None
        return "off" if window == quiet_hours.NONE else f"{window[0]}-{window[1]}"
    for option in sw.options:
        if low in (option.value.lower(), option.label.lower()):
            return option.value
    return sw.custom(word) if sw.custom else None


def value_of(sw: Switch) -> str:
    """What is in force now; an unreadable value reads as the default, as the
    code that uses it does."""
    if sw.id.startswith("model_"):
        return claude_route(sw.id[len("model_"):]).model
    if sw.id.startswith("effort_"):
        return claude_route(sw.id[len("effort_"):]).effort
    if sw.id == "failover":  # no backup without an OpenRouter key
        from services import llm_spend

        return llm_spend.failover_mode()
    return _clean(sw, os.getenv(sw.env) or "") or sw.default


def shown(sw: Switch, value: str) -> str:
    """The value in the owner's words. Pure."""
    if sw.kind == "toggle":
        return "On" if value == sw.on else "Off"
    if sw.kind == "hours":
        return "None" if value == "off" else quiet_hours.words(quiet_hours.parse(value), " to ")
    for option in sw.options:
        if option.value == value:
            return option.label
    if sw.custom is _money_list:
        return ", ".join(f"${v}" for v in value.split(","))
    if sw.custom in (_money, _cap):
        return f"${value}"
    if sw.custom in (_hours, _hours_or_never):
        return "Every hour" if value == "1" else f"Every {value} hours"
    return value


def row(sw: Switch) -> Dict[str, Any]:
    value = value_of(sw)
    options = [{"value": o.value, "label": o.label, "detail": o.detail, "sample": o.sample} for o in sw.options]
    if sw.kind == "choice" and value not in {o["value"] for o in options}:
        own = {"value": value, "label": shown(sw, value), "detail": "", "sample": ""}
        # On a slider his own value stands where it belongs.
        at = sum(float(o["value"]) < float(value) for o in options) if sw.ends else len(options)
        options.insert(at, own)
    detail = sw.detail
    if sw.id == "self_deploy" and value == "on":  # on, and nothing can come of it yet: say what it takes
        from services.agents import ready

        detail = " ".join([detail, *(f"{n}." for n in ready.cached().get("needs") or [])])
    return {"id": sw.id, "title": sw.title, "detail": detail, "kind": sw.kind, "value": value,
            "on": value == sw.on if sw.kind == "toggle" else None, "shown": shown(sw, value), "options": options,
            "custom_hint": sw.custom_hint or None, "default": sw.default, "default_shown": shown(sw, sw.default),
            "changed": value != sw.default, "more": sw.more, "link": None, "words": sw.words,
            "ends": list(sw.ends) or None, "under": sw.under or None, "hold": list(sw.hold) or None}


def _bare(id: str, title: str, detail: str, **more: Any) -> Dict[str, Any]:
    return {"id": id, "title": title, "detail": detail, "kind": "link", "value": None, "on": None, "shown": "",
            "options": [], "custom_hint": None, "default": None, "default_shown": None, "changed": False, "more": False,
            "link": None, "words": "", "ends": None, "under": None, "hold": None, **more}


async def _listening() -> Dict[str, bool]:
    from sqlalchemy import select

    from services.database import HeartbeatConfigModel, async_session

    async with async_session() as session:
        cfg = (await session.execute(
            select(HeartbeatConfigModel).where(HeartbeatConfigModel.id == "default"))).scalar_one_or_none()
    return {field: bool(getattr(cfg, field, False)) for _, field, _, _ in LISTENERS}


async def _credit() -> Optional[Dict[str, Any]]:
    """What is left of this month's credit, for the bar; None when unknown."""
    from services.llm_spend import claude_block

    c = (await claude_block()).get("credits") or {}
    left, of = c.get("remaining_usd"), (c.get("grant_usd") or 0) + (c.get("extra_usd") or 0)
    if not isinstance(left, (int, float)):
        return None
    return {"left": round(left, 2), "of": max(of, left), "renews_on": c.get("renews_on")}


async def _skills() -> str:
    from sqlalchemy import select

    from services.database import SkillModel, async_session

    async with async_session() as session:
        on = (await session.execute(select(SkillModel.id).where(SkillModel.enabled.is_(True)))).scalars().all()
    return f"{len(on)} on" if on else "None on"


async def _working_on() -> str:
    from services import pursuit_service

    n = len(await pursuit_service.list_pursuits())
    return f"{n} open" if n else "Nothing now"


async def _place() -> str:
    from services.settings_service import get_settings

    s = await get_settings()
    return str(getattr(s, "home_city", None) or getattr(s, "timezone", None) or "")


_SHOWN: Dict[str, Callable[[], Awaitable[str]]] = {"pursuits": _working_on, "locale": _place, "skills": _skills}


async def _in_time(what: str, ask: Callable[[], Awaitable[Any]], otherwise: Any) -> Any:
    try:
        return await asyncio.wait_for(ask(), 2.0)
    except Exception as exc:  # noqa: BLE001 — the page draws without it
        logger.info("settings board: no value for %s: %r", what, exc)
        return otherwise


def _dollars(credit: Optional[Dict[str, Any]]) -> str:
    return f"${credit['left']:,.0f}" if credit else ""


def section_shown(id: str, *, listening: Optional[Dict[str, bool]] = None, credit: Optional[Dict[str, Any]] = None,
                  place: str = "", skills: str = "") -> str:
    """What a closed section says about itself. Pure but for the switches."""
    def now(switch: str) -> str:
        return value_of(BY_ID[switch])

    if id == "quiet":
        return "Off" if now("quiet_hours") == "off" else shown(BY_ID["quiet_hours"], now("quiet_hours"))
    if id == "notifications":
        return {"notice": "On", "shadow": "Silent"}.get(now("speak_up"), "Only if asked")
    if id == "messages":
        if listening is None:
            return ""
        on = [title for _, field, title, _ in LISTENERS if listening[field]]
        return {0: "Off", 1: on[0] if on else "", len(LISTENERS): "All on"}.get(len(on), f"{len(on)} on")
    if id == "models":
        return shown(BY_ID["model_chat"], now("model_chat"))
    if id == "memory":
        return "Fading on" if now("fade") == "on" else "Keeps all"
    if id == "background":
        return f"Every {now('free_time')} h"
    if id == "skills":
        return "Strict" if now("guardrails") == "on" else skills
    if id == "money":
        return f"{_dollars(credit)} left" if credit else ""
    return place if id == "location" else ""


LATELY_DAYS, LATELY_MAX = 14, 6


def _said(id: str, value: Optional[str]) -> str:
    return shown(BY_ID[id], value or BY_ID[id].default) if id in BY_ID else "On" if value in _ON else "Off"


def lately_rows(events: Sequence[Dict[str, Any]], current: Dict[str, str]) -> List[Dict[str, Any]]:
    """Each switch's last change, newest first, in words. ``undo``: it can
    still be put back, because the change holds. Pure."""
    titles = {**{s.id: s.title for s in SWITCHES}, **{r[0]: r[2] for r in LISTENERS}}
    out: List[Dict[str, Any]] = []
    seen = set()
    for e in events:
        id, detail = e.get("id"), e.get("detail") or {}
        if id not in titles or id in seen or not detail.get("from"):  # gone, or from before both ends were written down
            continue
        seen.add(id)
        was, now = detail["from"], detail.get("to") or (BY_ID[id].default if id in BY_ID else "off")
        if was == now:
            continue
        out.append({"id": id, "title": titles[id], "who": "edward" if e.get("by") == "edward" else "owner", "at": e.get("at"),
                    "from": was, "from_shown": _said(id, was), "to_shown": _said(id, now),
                    "undo": current.get(id) == now})
    return out[:LATELY_MAX]


async def _lately(listening: Optional[Dict[str, bool]]) -> List[Dict[str, Any]]:
    """What changed in the last two weeks, by the owner or by Edward (``ledger_events``)."""
    import json
    from datetime import datetime, timedelta

    from sqlalchemy import select

    from services.database import LedgerEventModel as L, async_session

    async with async_session() as session:
        found = (await session.execute(
            select(L.ref_id, L.source, L.detail_json, L.created_at)
            .where(L.kind == "setting", L.created_at > datetime.utcnow() - timedelta(days=LATELY_DAYS))
            .order_by(L.created_at.desc(), L.id.desc()).limit(60))).all()
    events = []
    for id, by, detail, at in found:
        try:
            events.append({"id": id, "by": by, "detail": json.loads(detail or "{}"), "at": at.isoformat() + "Z"})
        except ValueError:
            continue
    current = {s.id: value_of(s) for s in SWITCHES}
    for id, field, _, _ in LISTENERS:
        if listening is not None:
            current[id] = "on" if listening[field] else "off"
    return lately_rows(events, current)


async def board() -> Dict[str, Any]:
    """The settings page: every switch with its value, every panel's row."""
    try:
        listening: Optional[Dict[str, bool]] = await _listening()
    except Exception as exc:  # noqa: BLE001 — the other switches still show
        logger.warning("settings board: listening unreadable: %r", exc)
        listening = None
    credit, lately, *found = await asyncio.gather(
        _in_time("credit", _credit, None), _in_time("lately", lambda: _lately(listening), []),
        *(_in_time(slug, ask, "") for slug, ask in _SHOWN.items()))
    values = {**dict(zip(_SHOWN, found)), "usage": _dollars(credit)}
    rows: Dict[str, List[Dict[str, Any]]] = {id: [] for id in SECTION_IDS}
    for id, field, title, detail in LISTENERS:
        if listening is None:
            continue
        on = listening[field]
        rows["messages"].append(_bare(id, title, detail, kind="toggle", value="on" if on else "off", on=on,
                                       shown="On" if on else "Off",
                                       words="listen listening hear read who imessage email texts"))
    for sw in SWITCHES:
        rows[sw.section].append(row(sw))
    for section, slug, title, detail, more, words in LINKS:
        link = _bare(slug, title, detail, link=f"/settings/{slug}", shown=values.get(slug, ""), more=more, words=words)
        # Skills lead their section; elsewhere the panels follow the switches.
        rows[section].insert(0 if slug == "skills" else len(rows[section]), link)
    return {"asks": list(ASKS), "credit": credit, "lately": lately, "sections": [
        {"id": s.id, "label": s.label, "title": s.title, "detail": s.detail, "icon": s.icon, "lead": s.lead or None,
         "shown": section_shown(s.id, listening=listening, credit=credit, place=values["locale"],
                                skills=values["skills"]), "rows": rows[s.id]}
        for s in SECTIONS]}


# ---------------------------------------------------------------- writing --

def env_file() -> Path:
    named = os.getenv(ENV_FILE_ENV)
    path = Path(named).expanduser() if named else Path(__file__).resolve().parents[2] / ".env"
    return path.resolve()  # written through a link, never over it


_LINE = r"^\s*(?:export\s+)?{}\s*="


def with_line(text: str, name: str, value: Optional[str]) -> str:
    """``.env`` with ``name`` set to ``value`` (None: without it). The first
    line that names it is replaced in place and any other goes; every other
    line stays as it was. Pure."""
    mine = re.compile(_LINE.format(re.escape(name)))
    out, put = [], value is None
    for line in text.splitlines():
        if not mine.match(line):
            out.append(line)
        elif not put:
            out.append(f"{name}={value}")
            put = True
    if not put:
        out.append(f"{name}={value}")
    return "\n".join(out) + "\n" if out else ""


def _write(name: str, value: Optional[str]) -> None:
    """Write one line of ``.env`` whole (a temp file beside it, renamed), with
    the file's own mode; then the environment."""
    with _lock:
        path = env_file()
        try:
            text, mode = path.read_text(encoding="utf-8"), path.stat().st_mode & 0o777
        except FileNotFoundError:
            text, mode = "", 0o600
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(with_line(text, name, value))
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _takes(sw: Switch) -> str:
    if sw.kind == "toggle":
        return "on or off"
    if sw.kind == "hours":
        return "START-END in whole hours, like 22-7, or off"
    said = ", ".join(o.value for o in sw.options)
    return f"{said}, or your own like {sw.custom_hint}" if sw.custom else said


async def change(id: str, value: Any, *, by: str = "owner") -> Dict[str, Any]:
    """Set one switch (``None``: back to its default) and return its row.
    ``KeyError``: no such switch. ``BadValue``: not one of its values."""
    from services import event_ledger

    if id in _LISTENER:
        _, field, title, _ = _LISTENER[id]
        word = str(value if value is not None else "off").strip().lower()
        if word not in _ON + _OFF:
            raise BadValue(f"{title} takes on or off")
        from services.heartbeat.models import HeartbeatConfigUpdate
        from routers.heartbeat import update_config

        before = "on" if (await _listening())[field] else "off"
        await update_config(HeartbeatConfigUpdate(**{field: word in _ON}))
        after = "on" if word in _ON else "off"
    else:
        sw = BY_ID[id]
        before = value_of(sw)
        after = None if value is None else _clean(sw, "on" if value is True else "off" if value is False else str(value))
        if value is not None and after is None:
            raise BadValue(f"{sw.title} takes {_takes(sw)}")
        await asyncio.to_thread(_write, sw.env, after)
        await _took(sw)
    logger.info("[settings] %s: %s -> %s (%s)", id, before, after, by)
    title = _LISTENER[id][2] if id in _LISTENER else BY_ID[id].title
    await event_ledger.record_event_now(kind="setting", source=by, outcome="changed", ref_id=id,
                                        reason=f"{title}: {_said(id, after)}", detail={"from": before, "to": after})
    if id in _LISTENER:
        page = await board()
        section, out = next((s, r) for s in page["sections"] for r in s["rows"] if r["id"] == id)
        return {**out, "section": section["id"], "section_shown": section["shown"], "lately": page["lately"]}
    # What the closed section now says, and the change among the last ones. A
    # section whose words come from elsewhere keeps them (null).
    said = section_shown(sw.section) or None
    return {**row(sw), "section": sw.section, "section_shown": said,
            "lately": await _in_time("lately", _lately_now, None)}


async def _lately_now() -> List[Dict[str, Any]]:
    return await _lately(await _listening())


async def _took(sw: Switch) -> None:
    """What only reads its switch at the start hears of the change."""
    if sw.id == "pings":
        from services.pings import hooks

        await (hooks.start() if hooks.enabled() else hooks.stop())


def _about(ask: str, line: str) -> bool:
    """Is ``line`` about ``ask``: as it is typed, or each of its words the
    start of one there or the other way round ("speaking" is about "speak").
    As the apps' search (`settingsBoard.ts::matchRows`)."""
    ask, line = ask.strip().lower(), line.lower()
    has = re.findall(r"[a-z0-9@']+", line)
    asked = re.findall(r"[a-z0-9@']+", ask)
    return ask in line or bool(asked) and all(
        any(h.startswith(a) or (len(h) > 3 and a.startswith(h)) for h in has) for a in asked)


def text(page: Dict[str, Any], ask: str = "") -> str:
    """The switches for Edward's shell: ``id = value (values it takes)``, and
    what changed lately, by whom. With an ``ask``, only the lines about it: a
    switch is found by its other and older names too. Pure."""
    out = []
    for section in page["sections"]:
        rows = [r for r in section["rows"] if r["kind"] != "link"]
        if not rows:
            continue
        if not ask or _about(ask, section["title"]):
            out.append(section["title"])
        for r in rows:
            takes = _takes(BY_ID[r["id"]]) if r["id"] in BY_ID else "on or off"
            line = (f"  {r['id']} = {r['value']}  — {r['title']}: {r['detail']} Takes {takes}."
                    + ("" if not r["changed"] else f" Default {r['default']}."))
            if not ask or _about(ask, f"{line} {r['words']}"):
                out.append(line)
    lately = [f"  {c['at'][:16]} UTC, {'you' if c['who'] == 'edward' else f'{owner_name()}'}: {c['title']} from {c['from_shown']} "
              f"to {c['to_shown']}" for c in page.get("lately") or []]
    if ask:
        lately = [line for line in lately if _about(ask, line)]
    if lately:
        out += ["Changed lately", *lately]
    return "\n".join(out)
