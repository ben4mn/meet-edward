"""``TurnPolicy`` — what one turn may do (docs/architecture/tool-loop.md).

The toolset is the same on every surface (chat, voice, a ping, a
wake, the pulse, a fired event). What a turn may *do* with them is not
expressed by hiding tools any more — the mind could not see, browse or run
code because its list was cut — but by this policy, which
the executor and the tools read. A refusal is an honest ``Tool error:``
the model can act on, never a missing tool.

* ``owner_asked`` — the owner is the one asking in this turn (chat, voice,
  the widget, Alexa, their own ping, a task they scheduled). It lifts the
  recipient rule, the stand-down check, the Chrome typing rule and the
  never-text-the-owner rule. Never the household hub's voice
  (``hub_voice``): whoever stands at the shared hub panel is someone in the
  owner's home, not necessarily the owner.
* ``may_reach_people`` — ``send_message`` is allowed at all (then the
  recipient rule applies), and so is a custom MCP tool, which may reach
  people through its own service (``scope_refusal``). ``may_push`` —
  ``tell_owner(urgent=True)``.
* ``reply_to`` — the chats this turn was asked in: the reply check.
* ``max_turn_usd`` / ``deadline_s`` — the per-turn dollar cap and a
  graceful deadline.
* ``third_party`` — a friend's ping. It narrows nothing here: what a
  friend's ping may not do is ``pings.scope``'s, asked at the tool
  boundary for every call. By default that is the owner's machine — the
  shell and the file editor, the owner's Chrome, the screens, and ``look``
  at the owner's display, Chrome or local files — plus a custom MCP tool,
  and any send to someone who asked Edward nothing.
  ``EDWARD_FRIENDS_FULL_TOOLSET=on`` gives friends the full toolset; the
  send rule and the custom MCP refusal hold either way.
* ``final_text_is_reply`` — the caller posts the turn's final text into the
  chat (the ping runner), so a final answer satisfies the reply check.
  ``None`` = yes for ping turns.
* ``dry_run_outward`` — the judgement check: outward calls are recorded,
  never executed.
* ``may_schedule`` / ``may_wake_later`` — ``schedule(add)`` of a task or
  reminder / of a self-wake. An event fires later as its own turn with a
  fired event's (or a wake's) reach, so a turn that may not reach anyone
  must not leave one behind.
* ``may_change_owners_calendar()`` — ``schedule``'s calendar and Reminders
  writes: the owner's turns, and the free set below. Reads are open in every turn.

**The free set** (``FREE_SOURCES``): every wake (``mind``), the pulse, a
worker, a heartbeat turn, Edward's own fired events and the household's voice
(``hub_voice``). How much those turns may do unasked is
``EDWARD_OWN_INITIATIVE``:

* ``ask`` (the default): they follow the same rules as anybody's turn. Edward
  may look, think, write, build and tell the owner; a message goes only to a
  chat that asked him something or that he is in a conversation with, and
  typing in the owner's Chrome, a file from outside his home and a change to
  the owner's calendar wait for the owner to ask.
* ``free``: they act like the owner's own turn (``acts_freely``): message
  people, attach any file, type and click on any site in the owner's Chrome,
  write the owner's calendar. The daily loop breaker counts what he sends
  unprompted.

What holds in every turn, either way: payments, card numbers and money
transfers (``money_rails``), stand-downs, never texting the owner, and the
egress secret scan. Someone else's turn — a friend's ping or fired event
(``pings.hooks.current_scope``), a stranger's text, a turn nobody set a policy
for — is never free.

The rails here are deterministic (pure functions over the call and the
policy); the database lookups the recipient rule needs are injectable.
"""

from __future__ import annotations

import contextvars
import logging
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterator, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from services import money_rails
from services.owner import owner_name

logger = logging.getLogger(__name__)

# Turns in which the owner is speaking. ``ping_owner`` is their own ping
# (their self-chat).
OWNER_SOURCES = frozenset({"chat", "voice", "widget", "alexa", "ping_owner"})
# Live voice on the household hub (``/hub/ask``): someone in the owner's
# home, not necessarily the owner. It used to run as ``voice`` and so as the
# owner — anyone at the panel could have Edward text anyone from the owner's
# number. Never in a list that means the owner is speaking.
HUB_VOICE_SOURCE = "hub_voice"
# A question from his voice on a live call (``services/call_ask.py``). Its
# caller always sets the policy: who is on the line decides ``owner_asked``.
PHONE_SOURCE = "phone"
# Ping reply turns (the ping runner), whose final text the runner posts.
PING_SOURCES = frozenset({"ping", "ping_owner"})
# ``memory(forget)`` — the owner's own conversation only (tools.FORGET_TURN_SOURCES).
FORGET_SOURCES = frozenset({"chat", "voice", "widget", "ping_owner"})
# Edward's own turns and the household's: the one free set. A
# turn with no source ("background", the dataclass default) is not in it.
FREE_SOURCES = frozenset({"mind", "pulse", "worker", "heartbeat", "scheduled_event", HUB_VOICE_SOURCE})

TURN_MAX_USD_ENV = "EDWARD_TURN_MAX_USD"
AUTONOMOUS_TURN_MAX_USD_ENV = "EDWARD_AUTONOMOUS_TURN_MAX_USD"
DEFAULT_TURN_MAX_USD = 3.00
DEFAULT_AUTONOMOUS_TURN_MAX_USD = 1.00


def _env_usd(name: str, default: float) -> Optional[float]:
    """A dollar amount from the environment; unset is the default, empty or 0
    (or less) is no cap (None)."""
    raw = os.getenv(name)
    if raw is None:
        return default
    raw = raw.strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else None


@dataclass(frozen=True)
class TurnPolicy:
    source: str = "background"
    owner_asked: bool = False
    may_reach_people: bool = False
    may_push: bool = False
    reply_to: Tuple[str, ...] = ()
    # Dollars this turn may cost; None: the env default for whose turn it is.
    max_turn_usd: Optional[float] = None
    # Each model call's output ceiling for this turn (``max_tokens``, thinking
    # included), never above the route's.
    max_output_tokens: Optional[int] = None
    deadline_s: Optional[float] = None
    third_party: bool = False
    final_text_is_reply: Optional[bool] = None
    dry_run_outward: bool = False
    may_schedule: bool = True
    may_wake_later: bool = True
    # A caller's ``required_tools`` without ``reply_to``: the reply check is
    # satisfied by any successful send, stand-down or tell_owner.
    any_reply: bool = False

    def __post_init__(self) -> None:
        raw = self.reply_to
        if isinstance(raw, str):
            raw = (raw,)
        cleaned = tuple(str(c).strip() for c in (raw or ()) if c is not None and str(c).strip())
        object.__setattr__(self, "reply_to", cleaned)
        object.__setattr__(self, "source", str(self.source or "background"))

    def wants_reply(self) -> bool:
        return bool(self.reply_to) or self.any_reply

    def final_text_answers(self) -> bool:
        if self.final_text_is_reply is not None:
            return bool(self.final_text_is_reply)
        return self.source in PING_SOURCES

    def turn_cap_usd(self) -> Optional[float]:
        """The per-turn dollar cap: explicit, else the env default for whose
        turn it is; None is no cap."""
        if self.max_turn_usd is not None and self.max_turn_usd > 0:
            return float(self.max_turn_usd)
        if self.owner_asked:
            return _env_usd(TURN_MAX_USD_ENV, DEFAULT_TURN_MAX_USD)
        return _env_usd(AUTONOMOUS_TURN_MAX_USD_ENV, DEFAULT_AUTONOMOUS_TURN_MAX_USD)

    def may_forget(self) -> bool:
        if not _guarded():
            return True
        return self.source in FORGET_SOURCES

    def may_change_owners_calendar(self) -> bool:
        """Calendar and Reminders writes: the owner's turns and, under
        ``EDWARD_OWN_INITIATIVE=free``, the free set. With
        ``EDWARD_GUARDRAILS=off``: every turn."""
        return acts_freely(self)


def _guarded() -> bool:
    """``EDWARD_GUARDRAILS`` (read per call; on by default)."""
    from services.guardrails import guardrails_on

    return guardrails_on()


OWN_INITIATIVE_ENV = "EDWARD_OWN_INITIATIVE"


def own_initiative_free() -> bool:
    """``EDWARD_OWN_INITIATIVE=free`` (read per call; ``ask`` by default)."""
    return (os.getenv(OWN_INITIATIVE_ENV) or "ask").strip().lower() == "free"


def allows(policy: Optional["TurnPolicy"], flag: str) -> bool:
    """Whether ``policy`` grants ``flag`` (``may_reach_people``,
    ``may_push``, ``may_schedule``, ``may_wake_later``). With
    ``EDWARD_GUARDRAILS=off`` every turn has every one."""
    if not _guarded():
        return True
    return bool(getattr(policy, flag, False)) if policy is not None else False


def _in_friends_scope() -> bool:
    """Is a friend's ping or a friend's fired event current? Unsure is yes."""
    try:
        from services.pings import hooks

        ctx = hooks.current_scope()
        return bool(ctx and ctx.get("third_party"))
    except Exception:  # noqa: BLE001 — unsure: someone else may be asking
        return True


def acts_freely(policy: Optional["TurnPolicy"]) -> bool:
    """The owner asking or, under ``EDWARD_OWN_INITIATIVE=free``, a turn of
    Edward's own or the household's (``FREE_SOURCES``) that answers no friend.
    Never a friend's ping or fired event, a stranger or a turn with no source.
    With ``EDWARD_GUARDRAILS=off``: every turn, whoever started it."""
    if not _guarded():
        return True
    if policy is None:
        return False
    if policy.owner_asked:
        return True
    return own_initiative_free() and own_turn(policy)


def own_turn(policy: Optional["TurnPolicy"]) -> bool:
    """A turn of Edward's own or the household's that answers no friend."""
    if policy is None:
        return False
    return policy.source in FREE_SOURCES and not policy.third_party and not _in_friends_scope()


def _scheduled_event_is_owners() -> bool:
    """A fired event's turn: ``scheduler_service`` runs an event the owner
    did not make under ``llm_spend.own_work_scope`` (``event_is_owners``: the
    REST routes, an owner turn's ``created_in`` stamp, or an old event
    outside Edward's own threads). Outside that scope the event is theirs."""
    try:
        from services import llm_spend

        return not llm_spend.in_own_work()
    except Exception:  # noqa: BLE001 — unknown is not the owner
        return False


def default_policy(source: Optional[str]) -> TurnPolicy:
    """The policy for a turn whose caller set none."""
    s = (source or "").strip() or "background"
    if s in OWNER_SOURCES:
        return TurnPolicy(source=s, owner_asked=True, may_reach_people=True, may_push=True)
    if s == "scheduled_event":
        return TurnPolicy(source=s, owner_asked=_scheduled_event_is_owners(), may_reach_people=True, may_push=True)
    if s in FREE_SOURCES:
        # Edward's own turns and the household's; what they may do unasked is
        # ``acts_freely``'s. Somebody at the hub leaves no wake behind: it
        # would run as Edward's own with nobody there.
        return TurnPolicy(source=s, may_reach_people=True, may_push=True,
                          may_wake_later=s != HUB_VOICE_SOURCE or own_initiative_free())
    # twilio (the router sends the reply), a ping without a policy, no
    # source at all — and anything new: fail-closed.
    return TurnPolicy(source=s)


def policy_for(source: Optional[str], *, must_answer: bool = False) -> TurnPolicy:
    """The policy for a caller that passed none: its source's default, with
    the reply check on when it was asked to answer (a mention's
    ``required_tools``; the recipient rule still decides where)."""
    p = default_policy(source)
    return replace(p, any_reply=True, may_reach_people=True) if must_answer else p


# ------------------------------------------------------------ current --

_CURRENT: "contextvars.ContextVar[Optional[TurnPolicy]]" = contextvars.ContextVar(
    "edward_turn_policy", default=None)


def policy_is_set() -> bool:
    return _CURRENT.get() is not None


def current_policy() -> TurnPolicy:
    """This turn's policy; outside a scope, the default for the turn the
    ledger has open (fail-closed when there is none)."""
    p = _CURRENT.get()
    if p is not None:
        return p
    source = None
    try:
        from services.turn_ledger import current_turn

        rec = current_turn()
        source = getattr(rec, "source", None) if rec is not None else None
    except Exception:  # noqa: BLE001
        source = None
    return default_policy(source)


def set_policy(policy: Optional[TurnPolicy]) -> "contextvars.Token":
    return _CURRENT.set(policy)


def reset_policy(token: "contextvars.Token") -> None:
    try:
        _CURRENT.reset(token)
    except ValueError:  # reset from another context (a cancelled generator): clear instead
        _CURRENT.set(None)


@contextmanager
def policy_scope(policy: Optional[TurnPolicy]) -> Iterator[Optional[TurnPolicy]]:
    token = set_policy(policy)
    try:
        yield policy
    finally:
        reset_policy(token)


def custom_mcp_reach_refusal(name: str) -> str:
    return (f"Tool error: {name} comes from a server {owner_name()} installed, and I can't tell whether it "
            "reaches people — this turn reaches nobody. If it matters, tell_owner what you'd do with it.")


def _is_custom_mcp(name: str) -> bool:
    try:
        from services.toolset.names import is_custom_mcp

        return is_custom_mcp(name)
    except Exception:  # noqa: BLE001 — the registry tags through the same module: none are bound
        return False


def scope_refusal(policy: TurnPolicy, name: str, args: Any) -> Optional[str]:
    """What this turn's policy refuses before a call runs (the executor
    asks for every call). A friend's ping is narrowed at the tool boundary
    (``pings.scope.refusal``), not here; the recipient rule, Chrome typing
    and the egress secret scan hold for every turn. One rule lives here: a
    custom MCP tool (a server the owner installed) may post, mail or pay
    through its own service and nothing can tell which, so a turn that may
    not reach people is refused it, as it is refused ``send_message``.
    Someone at the hub may reach people through the recipient rule, but a
    custom tool's reach can't be checked, so there it is the owner's call."""
    n = str(name or "")
    if not _is_custom_mcp(n):
        return None
    if not allows(policy, "may_reach_people"):
        return custom_mcp_reach_refusal(n)
    if policy.source == HUB_VOICE_SOURCE and not acts_freely(policy):
        owner = owner_name()
        return (f"Tool error: {n} comes from a server {owner} installed, and I can't tell whether it reaches "
                f"people — from the hub that's {owner}'s call. If it matters, tell_owner what you'd do with it.")
    return None


# --------------------------------------------------------- Chrome rails --

# Hosts where typing is a search, not a message (taint_service).
def _search_hosts() -> frozenset:
    try:
        from services.taint_service import SEARCH_TYPING_HOSTS

        return frozenset(SEARCH_TYPING_HOSTS)
    except Exception:  # noqa: BLE001
        return frozenset({"www.youtube.com", "youtube.com", "www.google.com", "google.com"})


# Travel and booking search fields: free to type on in the free set, even
# under ``search_only``. Hosts match exactly or as a subdomain; Google only on
# its travel and maps pages. Typing only.
TRAVEL_SEARCH_HOSTS = frozenset({"opentable.com", "resy.com", "airbnb.com", "booking.com",
                                 "kayak.com", "maps.google.com"})
TRAVEL_GOOGLE_PATHS = ("/travel", "/maps")


# Edward's own stage (``/screen``) is his to type on. Its hosts come from
# ``host_config.own_hosts()``, read per call.
def own_screen_hosts() -> frozenset:
    """The hosts that serve Edward's own ``/screen``: ``host_config.own_hosts()``
    plus the ``www.`` form of each public hostname."""
    from services.host_config import own_hosts

    hosts = set(own_hosts())
    for h in list(hosts):
        if ("." in h and not h.startswith("www.") and not h.endswith(".local")
                and not h.replace(".", "").isdigit()):
            hosts.add("www." + h)
    return frozenset(hosts)


def __getattr__(name: str) -> Any:
    if name == "OWN_SCREEN_HOSTS":
        return own_screen_hosts()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

ACTING_RE = re.compile(
    r"\b(send|post|reply|reply\s+all|publish|delete|remove|accept|decline|confirm|submit|unsubscribe|"
    r"sign\s+out|log\s+out|transfer|tweet|share)\b",
    re.IGNORECASE)
# What names a payment, and what a card number is: one definition for the
# browsers and this.
is_payment_label = money_rails.names_payment
looks_like_card_number = money_rails.looks_like_card_number


def _host(url: Optional[str]) -> str:
    try:
        return (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def is_travel_search(url: Optional[str]) -> bool:
    """A travel or booking site's page (``TRAVEL_SEARCH_HOSTS``), or Google's
    travel and maps pages. Pure."""
    host = _host(url)
    if not host:
        return False
    if any(host == h or host.endswith("." + h) for h in TRAVEL_SEARCH_HOSTS):
        return True
    if host in ("google.com", "www.google.com"):
        try:
            path = urlparse(str(url)).path or ""
        except ValueError:
            return False
        return any(path == p or path.startswith(p + "/") for p in TRAVEL_GOOGLE_PATHS)
    return False


# Chrome in the free set (``acts_freely``: with ``EDWARD_OWN_INITIATIVE=free``
# his own turns may type and click on any site in the owner's Chrome — forms,
# bookings, mail, posts). ``search_only`` keeps those turns to search boxes and
# plain links while the rest of his initiative stays free.
CHROME_OWN_WAKES_ENV = "EDWARD_CHROME_OWN_WAKES"
CHROME_OWN_WAKES_MODES = ("free", "search_only")
# Pages where typing is writing to a person (exact host or a subdomain): the
# ledger marks such an act as a message, which the daily breaker counts.
MESSAGING_HOSTS = frozenset({
    "mail.google.com", "messages.google.com", "chat.google.com", "outlook.live.com", "outlook.office.com",
    "outlook.office365.com", "mail.yahoo.com", "mail.proton.me", "mail.aol.com", "messenger.com",
    "facebook.com", "instagram.com", "x.com", "twitter.com", "linkedin.com", "reddit.com", "discord.com",
    "slack.com", "threads.net", "bsky.app", "web.whatsapp.com", "web.telegram.org", "teams.microsoft.com",
    "teams.live.com", "nextdoor.com", "tiktok.com", "mastodon.social", "groupme.com", "signal.org",
})
MESSAGING_PATHS = (("www.icloud.com", "/mail"), ("icloud.com", "/mail"))
# A control that sends something to people, on any page.
MESSAGE_SEND_RE = re.compile(
    r"\b(send|post|reply|reply\s+all|publish|tweet|retweet|repost|share|forward|invite|comment|message|rsvp)\b",
    re.IGNORECASE)


def chrome_own_wakes_mode() -> str:
    """``EDWARD_CHROME_OWN_WAKES``, read per call: ``free`` (default) or
    ``search_only``; anything else is ``free``."""
    word = str(os.getenv(CHROME_OWN_WAKES_ENV, "free") or "free").strip().lower()
    return word if word in CHROME_OWN_WAKES_MODES else "free"


def own_wake_chrome_free(policy: Optional[TurnPolicy]) -> bool:
    """Is this a free-set turn (not the owner's: theirs has its own path), free
    to act in the owner's Chrome? No policy, no. With ``EDWARD_GUARDRAILS=off``
    every turn but the owner's is. Money stays refused (``money_rails``)."""
    if not _guarded():
        return policy is None or not policy.owner_asked
    return (policy is not None and not policy.owner_asked and acts_freely(policy)
            and chrome_own_wakes_mode() == "free")


def is_messaging_page(url: Optional[str]) -> bool:
    """A mail, chat or social page, where typing writes to people. Pure."""
    host = _host(url)
    if not host:
        return False
    if any(host == h or host.endswith("." + h) for h in MESSAGING_HOSTS):
        return True
    try:
        path = urlparse(str(url)).path or ""
    except ValueError:
        path = ""
    return any(host == h and (path == p or path.startswith(p + "/")) for h, p in MESSAGING_PATHS)


def _typing_is_free(url: Optional[str], policy: Optional[TurnPolicy] = None) -> bool:
    """A search box, Edward's own /screen, or — in his own wakes — a travel
    or booking site's search field."""
    host = _host(url)
    if not host:
        return False
    if host in _search_hosts():
        return True
    if policy is not None and acts_freely(policy) and is_travel_search(url):
        return True
    try:
        path = urlparse(str(url)).path or ""
    except ValueError:
        path = ""
    return host in own_screen_hosts() and path.rstrip("/").endswith("/screen")


PAYMENT_REFUSAL = (f"Tool error: that's a payment step — {owner_name()} does those themselves; tell_owner it's ready "
                   "(say where) and stop there.")
CARD_REFUSAL = f"Tool error: {money_rails.card_refusal()}"


def _typing_refusal(host: str, what: str = "typing") -> str:
    where = host or "a page I can't place"
    owner = owner_name()
    return (f"Tool error: {what} into {where} in {owner}'s Chrome acts as {owner} — only when they ask in this "
            "turn. tell_owner what you'd do and where.")


def _acting_refusal(label: str) -> str:
    owner = owner_name()
    return (f"Tool error: clicking \"{label.strip()[:60]}\" in {owner}'s Chrome acts as {owner} — only when they "
            "ask in this turn. tell_owner what you'd do.")


def _steps(value: Any) -> List[Any]:
    try:
        from services.secret_scan import _steps as parse

        return parse(value)
    except Exception:  # noqa: BLE001
        return list(value) if isinstance(value, (list, tuple)) else []


def _step_label(step: dict) -> str:
    return " ".join(str(step.get(k) or "") for k in ("label", "name", "text_of", "element", "target_text")).strip()


def chrome_action_allowed(action: Any, args: Any = None, policy: Optional[TurnPolicy] = None, *,
                          current_url: Optional[str] = None,
                          element_text: Optional[str] = None) -> Optional[str]:
    """``None`` when this ``chrome`` call may run, else the refusal
    (``Tool error: …``). ``element_text`` is the label of the element a
    click or type lands on (from the last read), ``current_url`` the working
    tab's page; both may be unknown.

    1. Money, in **every** turn (``money_rails``): a payment control, one that
       moves money, and a typed card number.
    2. The free set (``own_wake_chrome_free``): anything else.
    3. Any other turn that is not the owner's: typing outside a search box or
       Edward's /screen, a file, and a control that acts as the owner (Send,
       Post, Delete, …) need the owner asking.
    """
    policy = policy or current_policy()
    act = str(action or "").strip().lower()
    a = args if isinstance(args, dict) else {}
    free = own_wake_chrome_free(policy)

    def money(kind: str, label: Any, text: Any) -> Optional[str]:
        if kind == "type" and looks_like_card_number(text):
            return CARD_REFUSAL
        if kind in ("click", "type", "key") and label and money_rails.label_refusal(label):
            return PAYMENT_REFUSAL
        if kind in ("select", "attach") and money_rails.buys(label, text if kind == "select" else ""):
            return PAYMENT_REFUSAL
        return None

    def one(kind: str, label: Any, text: Any, url: Optional[str]) -> Optional[str]:
        why = money(kind, label, text)
        if why or free or policy.owner_asked:
            return why
        if kind == "type":
            return None if _typing_is_free(url, policy) else _typing_refusal(_host(url))
        if kind == "attach":
            return _typing_refusal(_host(url), "attaching a file")
        if kind in ("click", "key", "back") and label and ACTING_RE.search(str(label)):
            return _acting_refusal(str(label))
        return None

    if act != "steps":
        return one(act, element_text, a.get("text"), current_url)
    url = current_url
    for step in _steps(a.get("steps")):
        if not isinstance(step, dict):
            continue
        kind = str(step.get("action") or "").strip().lower()
        if kind == "open":
            url = str(step.get("url") or "")
            continue
        why = one(kind, _step_label(step), step.get("text"), url)
        if why:
            return why
        if kind in ("click", "key", "back"):
            url = None  # a click can navigate: the next typing's page is unknown
    return None


# ------------------------------------------------- the recipient rule --

ADDRESSED_HOURS = 24
IN_CONVERSATION_DAYS = 7
IN_CONVERSATION_REPLY_HOURS = 2
_MENTION_RE = re.compile(r"@edward\b", re.IGNORECASE)

AddressedLookup = Callable[[str, float], Awaitable[bool]]
ConversationLookup = Callable[[str], Awaitable[bool]]


def _same_chat(a: Optional[str], b: Optional[str]) -> bool:
    try:
        from services.graph.tools import same_chat

        return same_chat(a, b)
    except Exception:  # noqa: BLE001
        return bool(a) and str(a).strip().lower() == str(b or "").strip().lower()


def in_reply_to(policy: TurnPolicy, target: Optional[str]) -> bool:
    return any(_same_chat(target, chat) for chat in policy.reply_to)


async def addressed_recently(chat: str, hours: float = ADDRESSED_HOURS) -> bool:
    """Rule (b): the chat addressed Edward (an @mention, a reply to him,
    the owner's self-chat ping) within ``hours`` — the ping records
    (``ping_service.addressed_recently``). Without them, the heartbeat
    events themselves: an ``@edward`` in that chat, or the owner's own
    self-chat ping. False on any error (fail-closed)."""
    try:
        from services import ping_service  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        ping_service = None
    if ping_service is not None and hasattr(ping_service, "addressed_recently"):
        try:
            return bool(await ping_service.addressed_recently(chat, hours))
        except Exception as exc:  # noqa: BLE001
            logger.warning("addressed_recently (pings) failed: %s", exc)
            return False
    return await _addressed_in_heartbeat(chat, hours)


async def _addressed_in_heartbeat(chat: str, hours: float) -> bool:
    """Only rows that could count — an ``@edward`` in the text or the owner's own
    self-chat ping — are loaded, so a busy day in other chats can't push an
    earlier mention out of the limit."""
    try:
        from sqlalchemy import or_, select

        from services.database import HeartbeatEventModel, async_session
        from services.heartbeat.mind_path import _is_edwards_echo, _is_owner_direct, _text

        since = datetime.utcnow() - timedelta(hours=float(hours))
        async with async_session() as session:
            rows = (await session.execute(
                select(HeartbeatEventModel).where(
                    HeartbeatEventModel.created_at >= since,
                    HeartbeatEventModel.source == "imessage",
                    or_(HeartbeatEventModel.summary.ilike("%@edward%"),
                        HeartbeatEventModel.raw_data.ilike("%@edward%"),
                        HeartbeatEventModel.raw_data.ilike("%owner_direct%")),
                ).order_by(HeartbeatEventModel.created_at.desc()).limit(500)
            )).scalars().all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("addressed_recently (heartbeat fallback) failed: %s", exc)
        return False
    for row in rows:
        if not _same_chat(chat, row.chat_identifier or row.sender):
            continue
        try:
            if _is_edwards_echo(row):
                continue
            if _is_owner_direct(row) or _MENTION_RE.search(_text(row) or ""):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def conversation_is_live(sends: Sequence[datetime], inbound: Sequence[datetime], *,
                         reply_hours: float = IN_CONVERSATION_REPLY_HOURS) -> bool:
    """Rule (c), pure: Edward's latest send in the chat was answered by
    someone other than the owner within ``reply_hours``."""
    sends = sorted(d for d in (_aware(s) for s in sends) if d is not None)
    if not sends:
        return False
    last = sends[-1]
    window = timedelta(hours=reply_hours)
    return any(last < d <= last + window for d in (_aware(i) for i in inbound) if d is not None)


async def in_conversation(chat: str) -> bool:
    """Rule (c): Edward sent into this chat in the last 7 days
    (``imessage_outgoing_sends``) and someone other than the owner (an inbound
    heartbeat event, ``is_from_user`` false) answered his latest send
    within 2 h. False on any error."""
    try:
        from sqlalchemy import select

        from services.database import HeartbeatEventModel, ImessageOutgoingSendModel, async_session

        since = datetime.now(timezone.utc) - timedelta(days=IN_CONVERSATION_DAYS)
        async with async_session() as session:
            sent = (await session.execute(
                select(ImessageOutgoingSendModel.chat_identifier, ImessageOutgoingSendModel.sent_at)
                .where(ImessageOutgoingSendModel.sent_at >= since).limit(5000)
            )).all()
            sends = [at for c, at in sent if _same_chat(chat, c)]
            if not sends:
                return False
            first = min(_aware(s) for s in sends).astimezone(timezone.utc).replace(tzinfo=None)
            got = (await session.execute(
                select(HeartbeatEventModel.chat_identifier, HeartbeatEventModel.sender,
                       HeartbeatEventModel.created_at)
                .where(HeartbeatEventModel.created_at >= first, HeartbeatEventModel.is_from_user.is_(False))
                .limit(5000)
            )).all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("in_conversation lookup failed: %s", exc)
        return False
    inbound = [at for c, s, at in got if _same_chat(chat, c or s)]
    return conversation_is_live(sends, inbound)


def not_asked_refusal(who: str) -> str:
    return (f"Tool error: {who} hasn't asked you anything and you're not in a conversation with them, so messaging "
            f"them is {owner_name()}'s call: tell_owner what you'd send.")


# The daily breaker guards every unprompted send against a loop.
PROACTIVE_SEND_MAX_DEFAULT = 15


def proactive_send_max() -> int:
    try:
        return max(0, int(os.getenv("EDWARD_PROACTIVE_SEND_MAX", PROACTIVE_SEND_MAX_DEFAULT)))
    except ValueError:
        return PROACTIVE_SEND_MAX_DEFAULT


async def proactive_sends_today() -> int:
    """Unprompted sends since the owner's local midnight, from the ledger (``kind='reach' source='purpose'``)."""
    from sqlalchemy import func, select

    from services.database import LedgerEventModel, async_session
    from services.llm_spend import _user_tz, local_day_bounds

    _day, since, _end = local_day_bounds(datetime.now(timezone.utc), _user_tz())
    async with async_session() as session:
        got = await session.execute(select(func.count()).select_from(LedgerEventModel).where(
            LedgerEventModel.kind == "reach", LedgerEventModel.source == "purpose",
            LedgerEventModel.created_at >= since))
        return int(got.scalar() or 0)


async def sends_today_note() -> Optional[str]:
    """The breaker's fact as a plain line (``EDWARD_GUARDRAILS=off``): how
    many messages he has sent on his own today, once that reaches the
    limit. Never refuses; ``None`` below it or when the count fails."""
    try:
        sent = await proactive_sends_today()
    except Exception:  # noqa: BLE001
        return None
    cap = proactive_send_max()
    if cap and sent >= cap:
        return f"(fact: that makes {sent + 1} messages you've sent on your own today.)"
    return None


async def breaker_refusal() -> Optional[str]:
    """The daily loop breaker for unprompted messages (``EDWARD_PROACTIVE_SEND_MAX``):
    ``None`` while under it, else the refusal."""
    try:
        sent = await proactive_sends_today()
    except Exception as exc:  # noqa: BLE001 — fail closed
        logger.warning("proactive send count failed: %s", exc)
        return f"Tool error: couldn't check today's proactive sends ({exc}); tell_owner what you'd send."
    cap = proactive_send_max()
    if sent >= cap:
        return (f"Tool error: you've already sent {sent} messages on your own today (the limit is {cap}, a guard "
                "against a loop). tell_owner what you'd send.")
    return None


async def recipient_check(target: str, policy: TurnPolicy, *, who: Optional[str] = None,
                          addressed: Optional[AddressedLookup] = None,
                          conversation: Optional[ConversationLookup] = None,
                          purpose: Optional[str] = None, errand: bool = False) -> Tuple[Optional[str], bool]:
    """``(refusal, unprompted)``. A send needs nothing when the owner asked, the
    chat is one this turn was asked in (``reply_to``), the chat addressed
    Edward in the last 24 h or he is in a live conversation there. Otherwise
    it is unprompted: the owner's call, unless the turn ``acts_freely`` or the
    send is for an ``errand`` the owner asked for
    (``pursuit_links.on_owners_errand``), and then counted against the daily
    loop breaker. ``purpose`` is what he said it is for (the ledger keeps it)."""
    if policy.owner_asked or in_reply_to(policy, target):
        return None, False
    if not _guarded():
        # No recipient rule and no breaker. Whether it was unprompted is still
        # worth knowing: the ledger counts it, and the send's result says how
        # many he has sent on his own today.
        try:
            if await (addressed or addressed_recently)(target, ADDRESSED_HOURS):
                return None, False
            if await (conversation or in_conversation)(target):
                return None, False
        except Exception as exc:  # noqa: BLE001
            logger.warning("recipient lookup failed for %s: %s", target, exc)
        return None, True
    addressed = addressed or addressed_recently
    conversation = conversation or in_conversation
    try:
        if await addressed(target, ADDRESSED_HOURS):
            return None, False
        if await conversation(target):
            return None, False
    except Exception as exc:  # noqa: BLE001 — fail closed
        logger.warning("recipient rule lookup failed for %s: %s", target, exc)
    if not acts_freely(policy) and not errand:
        return not_asked_refusal(who or target), False
    why = await breaker_refusal()
    return why, why is None


async def recipient_refusal(target: str, policy: TurnPolicy, *, who: Optional[str] = None,
                            addressed: Optional[AddressedLookup] = None,
                            conversation: Optional[ConversationLookup] = None,
                            purpose: Optional[str] = None) -> Optional[str]:
    """``recipient_check``'s refusal alone. ``None`` = allowed."""
    why, _ = await recipient_check(target, policy, who=who, addressed=addressed, conversation=conversation,
                                   purpose=purpose)
    return why
