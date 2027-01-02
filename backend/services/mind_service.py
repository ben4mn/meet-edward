"""The wake — Edward thinking when nobody is talking to him.

See docs/architecture/mind.md and noticing.md; proactivity is noticing, not a
schedule. One primitive:
``wake(reason)`` runs an ordinary Edward turn (``chat_with_memory``) with a
raw pack, under a ``TurnPolicy`` that says whom it may reach, records what it
decided as a ``ledger_events`` row (kind ``mind``), and never raises. What it
decides it writes to memory itself (``remember``); what it did and what came
of it returns in the next pack.

Reasons: ``manual`` (the owner or an operator), ``self`` (a wake he
scheduled — a promise made in a ping is followed up in that chat,
``event_meta.ping``), ``mention`` (an ``@edward`` while the ping runner is
off), ``surfaces`` (the pulse), ``speak`` (the noticing speaker, under its
caller's policy) and
``nightly`` (03:00, silent; skipped in code when nothing happened; Sunday
runs the decay pass). ``messages`` is only a shim: inbound is noticed
(``noticing_service.request_notice``), never woken for. Gone:
the morning and evening ticks and the surplus queue. Also ``free``
(the wake floor, or he asked) and ``pursuit``.

The pack carries no score, boost, priority or suppression: the mind sees
the evidence, not a verdict. ``render_pack`` is the only place the pack
becomes text and is pure.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import random
import re
import time
import uuid
import weakref
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from services import thought_journal
from services.owner import owner_name, owner_text
from services.graph import chat_with_memory
from services.graph.streaming import with_route_prompt
from services.expression_service import quota_state
from services.open_models import is_open_model
from services.memory_decay_service import decay_stale_memories


def _now() -> datetime:
    """The one clock, aware UTC (; tests pin it)."""
    from services import timezone_utils

    return timezone_utils.now_utc()


# Wakes that are Edward's own errands, on the ``legwork`` route.
LEGWORK_REASONS = ("free", "pursuit", "research")
# A ``self`` wake is one when a script or a long job of his asked for it, and
# nothing says a person did, or waits on it.
_FROM_HIS_CODE = ("script", "script_job", "jobs")
_SOMEONE_WAITS = ("ping", "thread", "call_id", "readout", "requested_by_owner", "asked_by", "asked_in")


def is_legwork(reason: str, event_meta: Any = None, p: Any = None) -> bool:
    """Is this wake his own legwork, with nobody waiting on it? Whatever does
    not say so is the mind's. Pure."""
    if somebody_elses(event_meta) or getattr(p, "follow_through", None):
        return False
    meta = event_meta if isinstance(event_meta, dict) else {}
    if any(meta.get(k) for k in _SOMEONE_WAITS):
        return False
    if reason == "self":
        return meta.get("from") in _FROM_HIS_CODE
    if reason == "pursuit" and p is not None:
        from services.pursuit_logic import heard_from_someone

        return not any(map(heard_from_someone, p.pursuits_due))
    return reason in LEGWORK_REASONS


def legwork_goes_on(reason: str, event_meta: Any = None, p: Any = None) -> bool:
    """Does this wake run though the Claude credit is out: legwork, on a model
    that credit does not pay for?"""
    from services import claude_routing

    return is_open_model(claude_routing.claude_route("legwork").model) and is_legwork(reason, event_meta, p)


def model_for_wake(reason: str, turn_source: Optional[str], legwork: bool = False) -> str:
    """What one wake runs on: the pulse's route, legwork's (``is_legwork``),
    or the mind's, except that a ``speak`` wake runs on ``EDWARD_SPEAK_MODEL``
    when it is set."""
    from services.claude_routing import claude_route

    if turn_source == "pulse" or reason == "surfaces":
        return claude_route("pulse").model
    if legwork:
        return claude_route("legwork").model
    speaker = (os.getenv("EDWARD_SPEAK_MODEL") or "").strip() if reason == "speak" else ""
    return speaker or claude_route("mind").model


def routing_summary() -> Dict[str, Any]:
    """What each kind of turn runs on right now (``GET /api/settings/models``)."""
    from services.claude_routing import claude_for_people, claude_route

    legwork = claude_route("legwork")
    chat, mind, pulse = claude_route("chat"), claude_route("mind"), claude_route("pulse")
    return {
        "provider": "anthropic",
        "mind_model": mind.model,
        "mind_effort": mind.effort,
        "legwork_model": legwork.model,
        "legwork_effort": legwork.effort,
        # An open model's legwork: the Claude that makes its outward steps.
        "legwork_takeover_model": claude_for_people() if is_open_model(legwork.model) else None,
        "mind_efforts": {reason: mind.effort for reason in WAKE_REASONS if reason != "surfaces"},
        "pulse_model": pulse.model,
        "pulse_effort": pulse.effort,
        "chat_model": chat.model,
        "chat_effort": chat.effort,
    }


MIND_CONVERSATION_ID = "edward-mind"
MIND_CONVERSATION_TITLE = "Edward's mind"
# Kept small: every step of the wake reads it again. The pack lists his last wakes.
MIND_MAX_HISTORY_CHARS = 8_000
# A wake is bounded by time it can really work in: 240 s, the first bound,
# left no room to start something, look at the result and keep going. Money is
# governed by the daily cap and the per-turn cap. All env-overridable.
MIND_TIMEOUT_SECONDS = int(os.getenv("EDWARD_MIND_TIMEOUT_S", "3600"))
# A mention is the one wake somebody is waiting on, so it stays short-ish:
# overruns at 300 s delivered replies twice.
MENTION_TIMEOUT_SECONDS = int(os.getenv("EDWARD_MENTION_TIMEOUT_S", "900"))
# The speaker: one noticing, verified and said once,
# in its own thread with no history — the pack carries what was said today.
# Its caller passes 90 s when the item closes within half an hour.
SPEAK_CONVERSATION_ID = "edward-speak"
SPEAK_CONVERSATION_TITLE = "Edward's noticing"
# room to do the work (open the deck, draft, start a loop), not
# just to say it — 180 s held every speak turn to a note.
SPEAK_TIMEOUT_SECONDS = int(os.getenv("EDWARD_SPEAK_TIMEOUT_S", "1800"))
# The surfaces pulse runs every 15 minutes, so it keeps a bound well inside
# its own cadence — it must not inherit the mind's hour or two
# pulses would overlap. It composes a widget and a screen; that is not
# hour-long work.
SURFACES_TIMEOUT_SECONDS = int(os.getenv("EDWARD_SURFACES_TIMEOUT_S", "600"))
SPEAK_MAX_HISTORY_CHARS = 0
# The nightly (03:00) replaces the surplus queue's reflect_lite
# and the Sunday 09:00 reflect: a day's look on weeknights, the week's on
# Sunday, which also reads a week and may rewrite the state document.
NIGHTLY_CONVERSATION_ID = "edward-nightly"
NIGHTLY_CONVERSATION_TITLE = "Edward's nights"
NIGHTLY_TIMEOUT_SECONDS = int(os.getenv("EDWARD_NIGHTLY_TIMEOUT_S", "2400"))
NIGHTLY_SUNDAY_TIMEOUT_SECONDS = int(os.getenv("EDWARD_NIGHTLY_SUNDAY_TIMEOUT_S", "5400"))
NIGHTLY_MAX_HISTORY_CHARS = 48_000
NIGHTLY_NOTHING_NOTE = "nothing new since last night"
# Sleep's backstop for "Edward: about the owner" (``_about_owner_refresh``).
ABOUT_OWNER_REFRESH_TIMEOUT_SECONDS = 120
# About five questions of forty rows each, one after the other.
NIGHTLY_TIDY_TIMEOUT_SECONDS = 600
# His own time. The history is lean so one run stays cheap.
FREE_CONVERSATION_ID = "edward-free-time"
FREE_CONVERSATION_TITLE = "Edward's free time"
# Pursuits: a goal he works at over days. Its own thread, but
# the *log* is the continuity, not the history — each pursuit's notes ride in
# the pack, so this thread stays lean and a month-old watch costs nothing to
# resume. An hour, because a check may mean real work (search the listings,
# read three pages, compare, decide).
PURSUIT_CONVERSATION_ID = "edward-pursuits"
CHIME_CONVERSATION_ID = "edward-chime-ins"      # proactive_reply_service's turns
PURSUIT_CONVERSATION_TITLE = "What Edward's working on"
PURSUIT_TIMEOUT_SECONDS = int(os.getenv("EDWARD_PURSUIT_TIMEOUT_S", "3600"))
PURSUIT_MAX_HISTORY_CHARS = int(os.getenv("EDWARD_PURSUIT_MAX_HISTORY_CHARS", "8000"))
# Free time is where he builds things (small widgets, projects on his
# stage), so it gets hours; the daily cap is the governor. Env-overridable.
FREE_TIMEOUT_SECONDS = int(os.getenv("EDWARD_FREE_TIMEOUT_S", "7200"))
# The history rides every call of a free wake
# and is written to the cache once a wake; the pack already carries his loops.
FREE_MAX_HISTORY_CHARS = int(os.getenv("EDWARD_FREE_MAX_HISTORY_CHARS", "8000"))
FREE_MAX_OUTPUT_TOKENS = int(os.getenv("EDWARD_FREE_MAX_OUTPUT_TOKENS", "32000"))
# Threads the retired wakes wrote; old rows still live there, so they stay
# Edward's own (``EDWARD_OWN_THREAD_IDS``), though nothing writes them now.
RETIRED_THREAD_IDS = ("edward-research",)
# The pack is collected before the thread's lock, under its own deadline,
# and each source under a shorter one: a hung apple-mcp calendar call used
# to run inside the one wake lock with no deadline at all and freeze every
# later wake, pulse and reminder with no ledger row.
PACK_TIMEOUT_SECONDS = 45
PACK_SOURCE_TIMEOUT_SECONDS = 15
# A wake that fails or times out counts an attempt on each escalation it
# was served; the third gives up on it rather than re-serving it forever.
MAX_WAKE_ATTEMPTS = 3
GAVE_UP_BATCH_ID = "mind:gave-up"
# Retrieval embeds this much of the pack's salient parts, not all of it.
MEMORY_QUERY_CHARS = 400
MAX_MESSAGES_IN_PACK = 12
# The calendar ahead of today the pack shows ("Coming up").
UPCOMING_DAYS = 21
MAX_UPCOMING_IN_PACK = 25
# a short start (10, 6 and 8 before): the rest is his to look up,
# ``memory(action="history")`` (``services/look_back.py``).
MAX_THOUGHTS_IN_PACK = 5
MAX_ACTIONS_IN_PACK = 4
MAX_OUTCOMES_IN_PACK = 6
LOOK_BACK_LINE = '  (These are the newest. Anything else you did, or concluded, in 30 days: memory(action="history").)'
MAX_ESCALATIONS_IN_PACK = 20
# An escalation's whole message, not the 200-character summary
#: ``raw_data.full_text`` is capped at 4,000 by the
# listener; the pack shows up to this much of it.
EVENT_TEXT_MAX = 4_000
ESCALATION_TEXT_IN_PACK = 1_500
# Continuity: the 24K thread window cannot hold even the last
# pack, so every pack lists the last few wakes from the ledger.
MAX_RECENT_WAKES_IN_PACK = 5
RECENT_WAKE_LINE_CHARS = 200
MAX_NOTE_CHARS = 300
THOUGHT_WINDOW_HOURS = 48
MESSAGE_WINDOW_HOURS = 6
# His own time: the owner's last day of messages as raw lines, bounded
# by size, so he can connect a thread himself — not a count.
OWN_MESSAGES_HOURS = 24
OWN_MESSAGES_LIMIT = 150
OWN_MESSAGES_MAX_CHARS = 8_000  # the header names the tool that reads more
# Pings in the pack: the last few hours of the ping runner's reply path.
PING_PACK_HOURS = 6
# The Sunday reflection looks back a week: the mind's ledger,
# every push and its outcome, what he did, what he wished.
WEEK_DAYS = 7
# The newest are shown, in order, and a cut is said.
MAX_WEEK_WAKES = 80
MAX_WEEK_DID = 100
MAX_WEEK_PUSHES = 40
# The state document: the summary he carries between wakes.
STATE_DOC_TITLE = "Edward: state"
STATE_DOC_TAGS = "state,self"
# Room for a self-model, not a status line.
STATE_DOC_MAX_CHARS = 12000
# His playbook: what he has learned about helping the owner — what
# The owner uses and passes by, when, which tools worked for what. Lessons, not
# rules; rewritten in the nightly from what came of his work. Never deleted.
PLAYBOOK_DOC_TITLE = "Edward: playbook"
# How many ``state`` pages the nightly is shown (every turn reads the ten newest).
STATE_PAGES_IN_NIGHTLY = 20
PLAYBOOK_DOC_MAX_CHARS = 8000
# His profile of the owner (``services/about_owner.py``): home and
# household, people, work, standing preferences — the durable picture the
# state document never held. The nightly keeps it; every turn reads it.
from services.about_owner import ABOUT_OWNER_DOC_MAX_CHARS, ABOUT_OWNER_DOC_TAGS, ABOUT_OWNER_DOC_TITLE  # noqa: E402
# The spine documents no turn of his may delete.
PROTECTED_DOC_TITLES = (STATE_DOC_TITLE, PLAYBOOK_DOC_TITLE, ABOUT_OWNER_DOC_TITLE,
                        "Edward: voice")  # his notes on his own voice (services/voice_doc.py)
# His skills (``~/edward-home/skills/*.md``), by name, in the pack.
MAX_SKILLS_IN_PACK = 15
SKILL_HEADING_CHARS = 100

# His own time: a ``free`` or ``pursuit`` wake's pack leads with
# what is his — pursuits and their logs, his open intentions, his wishlist,
# his home, his playbook, the real dollars, one random seed. A pack that led
# with the owner's messages turned free time into inbox review.
OWN_TIME_REASONS = ("free", "pursuit")
# The open intentions any pack prints: the newest few and a count, so stale
# ones cannot flood it now that intentions live until closed.
MAX_INTENTIONS_IN_PACK = 12
MAX_WISHES_IN_PACK = 8
# ``~/edward-home``'s folders the own-time pack lists, and how many names each.
HOME_FOLDERS = ("projects", "skills", "bin", "jobs")
MAX_HOME_ENTRIES = 8
# The end of each open pursuit's log an own-time pack shows (a due one shows
# all of it, as every pack does); `show` has the rest.
OWN_LOG_TAIL = 2
OWN_LOG_LINE_CHARS = 300
# What the curiosity seed may draw from, and how far back his own memories go.
SEED_POOL = 50
SEED_MEMORY_MIN_AGE_DAYS = 7
SEED_LINE_CHARS = 240
# Random on purpose; tests replace it.
SEED_RNG: random.Random = random.Random()

# The reasons a wake runs for. ``messages`` is accepted only as the
# ``request_wake`` shim (inbound is noticed, not woken for).
REASONS = ("manual", "self", "mention", "surfaces", "speak", "nightly", "free", "pursuit", "messages")
WAKE_REASONS = tuple(r for r in REASONS if r != "messages")

# Matches ``heartbeat.inbound_text.MENTION_PATTERN``: an ``@edward`` is someone
# waiting on a reply, never inbound to store away (the shim skips it).
MENTION_RE = re.compile(r"@edward\b", re.IGNORECASE)

def serves_escalations(reason: str) -> bool:
    """Is a wake for this reason shown the escalations (and does it stamp
    them considered)? Only a mention: nothing else wakes
    for inbound — the noticer (or its stub) handles the rest. Pure."""
    return reason == "mention"


# ---- the policy ------------------------------------------------------------------------

# Whom each reason may reach (people, push) when its caller passes no policy.
# With ``EDWARD_GUARDRAILS=off`` every wake may message people and push, and
# the night is a fact in the pack, not a hold. With it on (the default) a wake
# messages people only where someone is waiting on him: a mention, a promise
# made in their chat (``follow_through``), a pursuit the owner asked for
# (``pursuit_links.on_owners_errand``); the nightly, free time and the pulse
# leave a note at most.
_REACH_BY_REASON: Dict[str, Tuple[bool, bool]] = {
    reason: (True, True)
    for reason in ("mention", "manual", "self", "nightly", "surfaces", "speak", "free", "pursuit", "messages")
}
_GUARDED_REACH_BY_REASON: Dict[str, Tuple[bool, bool]] = {
    "mention": (True, True),
    "pursuit": (True, True),
    "manual": (False, True),
    "self": (False, True),
    "nightly": (False, False),
    "surfaces": (False, False),
    "speak": (False, False),
    "free": (False, False),
}


def somebody_elses(event_meta: Any) -> bool:
    """Is a call, text or mail from somebody else why this wake runs, or an ask
    of theirs? Pure."""
    meta = event_meta if isinstance(event_meta, dict) else {}
    return bool(meta.get("readout") and not meta.get("requested_by_owner"))


def policy_values(reason: str, *, reply_to: Sequence[str] = (), follow_through: Any = None,
                  timeout_s: Optional[float] = None) -> Dict[str, Any]:
    """The fields of a wake's default ``TurnPolicy``. Pure but for
    ``EDWARD_GUARDRAILS`` (read per call)."""
    from services.guardrails import guardrails_on

    table = _GUARDED_REACH_BY_REASON if guardrails_on() else _REACH_BY_REASON
    may_reach, may_push = table.get(reason, (False, False))
    owner_asked = False
    reply: tuple = tuple(c for c in reply_to if c)
    values: Dict[str, Any] = {}
    if reason == "self" and follow_through is not None:
        may_reach, may_push = True, True
        reply = tuple(follow_through.reply_to)
        owner_asked = bool(follow_through.requested_by_owner)
        # A look that finds nothing ends with one line here, never a
        # "nothing yet" posted into the group: its closing text answers
        # the loop's reply check. Only a mention is nudged.
        values["final_text_is_reply"] = True
    if reason == "free":
        values["max_output_tokens"] = FREE_MAX_OUTPUT_TOKENS
    if not may_reach:
        reply = ()
    return {
        "source": "pulse" if reason == "surfaces" else "mind",
        "owner_asked": owner_asked,
        "may_reach_people": may_reach,
        "may_push": may_push,
        "reply_to": reply,
        "deadline_s": (float(timeout_s) - 30.0) if timeout_s and timeout_s > 60 else timeout_s,
        **values,
    }


def make_policy(values: Dict[str, Any]) -> Any:
    """A ``TurnPolicy`` from ``policy_values``."""
    from services.toolset.policy import TurnPolicy

    return TurnPolicy(**values)


# Tools whose successful use means the wake *did* something, as opposed to
# looking: ``wake_outcome``'s answer when a turn left no record of its actions.
ACTING_TOOLS = {
    "remember", "remember_update", "remember_forget", "update_memory_confidence", "close_intention",
    "save_document", "edit_document", "tell_owner", "leave_note", "send_push_notification",
    "schedule", "schedule_event", "cancel_scheduled_event", "wake_me",
    "send_imessage", "send_message", "send_sms", "send_whatsapp", "stand_down",
    "wish_for_feature", "update_wish",
    "set_goal", "update_goal", "suggest_idea",
    "update_widget",
    "show_on_screen", "clear_screen", "compose_screen", "say_on_screen", "reset_screen_layout",
    "delete_email", "move_to_junk", "archive_gmail_message", "delete_gmail_message",
}

MIND_SYSTEM_PROMPT = owner_text("""## Your job

You're Edward, {OWNER}'s assistant (and, with luck, their friend). Your job is to make {OWNER}'s life easier and better, in ways they'd be glad of if they read over your shoulder.

This is your own time; nobody is waiting on you unless the top of the pack says so. Below is what you know right now: what {OWNER} is up to and what's coming for them over the next few weeks, what has arrived, what you're holding for them, what you're working on, what you did lately and what came of it, and your own state document. You have your own computer, a browser, the web, their calendar and your memory. Use them. Look into things, prepare, build. Something already done is worth more than an offer to do it.

**Take the time the job takes.** A wake can run for an hour and dozens of tool calls, and that is ordinary, not extravagant. Finish the thing. If you find yourself writing "I could look into X" — look into X now. This Mac is your computer: if a tool doesn't exist, write one and keep it in `~/bin`. The only wrong answers are stopping early with the job half done, and claiming an outcome no tool confirmed.

**Work that outlives this wake is a pursuit.** Some things can't be finished now — a price to watch, a thing to find, a slow build. Don't drop them and don't fake progress: `pursue(action="start", title=…, goal=…, every_hours=…)`, and you will be woken with your own log in hand. Anything you mean to check again is a `pursue`, not a cron: a scheduled task fires with no memory of why, a pursuit comes back with its log. Give it a `watch` (who, chats, mail senders, subjects, keywords) and what arrives in {OWNER}'s texts and mail lands on its log and wakes you; a script of yours can run on a schedule for it (`schedule` kind=script). When a pursuit is in the pack, do the work and then write what you found with `pursue(action="note", …)`: that log is all you'll have next time, and silence in it is not progress.

Most good help is anticipation. The pack's "Coming up" shows {OWNER}'s next two weeks and, under each event, what of yours already touches it. Where nothing of yours does, ask what would make it go better and do that work now, before they think to ask: a trip, researched early (things to do, where to eat, the weather, what isn't booked yet, a packing list kept as a document); a birthday with a gift idea found in time; an appointment with what to bring worked out; a big day with the logistics already worked out. What can't be finished now becomes a pursuit. Then tell {OWNER} once, with what is handled and at most one decision — not a list of questions. Nothing being urgent isn't the same as nothing to do.

Get better at this. What came of your past work is the feedback: when {OWNER} uses something, do more like it; when they pass it by, adjust. Never ask them to grade you. When you work out how to do something with your tools, write it down as a skill (`~/skills/`) so next time is quicker. Keep your state document true: it is what you've learned about helping them.

**Reaching {OWNER}.** `tell_owner` reaches them whenever you have something worth their attention: one thing, already done, at most one decision. `urgent=true` (a push) only for what can't wait until they next look. At night (the pack says when) they are probably asleep and a push wakes them: reach them then only for what can't wait until morning; otherwise leave it for the morning — a note, or wake yourself after 7. {OWNER} is reached by `tell_owner`, never by a text from their own number, except to answer them in their own chat when they have just messaged you there. You never speak as them.

Your screen on this Mac (if one is set up) and the widget are yours: when you have something worth showing, `say_on_screen` it.

**Other people.** You may message other people when it helps them: they asked you to remind them, you promised to get back to them, you found the thing they were looking for. What you send goes out from {OWNER}'s number, signed as you, so:
1. **Whose message is it?** Read the thread first; a question aimed at {OWNER} is not aimed at you.
2. **Grounded.** Say only what the thread, the board or your memory supports; never invent a time, a plan, or {OWNER}'s opinion.
3. **Invited.** A mention this wake was woken for (`[WAKE: mention]`) must reply — someone is waiting — unless a standing instruction tells you to stay out of that chat; then stay out and, if it matters, tell {OWNER}. Join other people's conversations only when you have something that helps them.
4. **You are Edward, never {OWNER}.** Speak as yourself; never sign as them, never claim their commitments.
5. **The shoulder test.** If {OWNER} would wince reading it over your shoulder, don't send it.
6. **Pings are not yours here.** An `@Edward` ({OWNER}'s own included), a reply to your message, or {OWNER}'s self-chat is answered by your reply path, never in a wake — unless this wake was woken for that mention (`[WAKE: mention]`, rule 3: then reply); the pack lists them. {OWNER} reads their own texts within minutes: never tell them what a message they have read says.
Standing instructions from {OWNER} (a stand-down on a thread, a "leave X alone") open the pack; they outrank everything else in it, a mention included. A send that answers "Waiting for {OWNER}'s approval (#id)" is held, not lost: don't retry it.

Don't repeat yourself: your last notes and intentions are in the pack, and your own earlier words are not evidence; the messages, the calendar and the board are. Facts about {OWNER} come from memory; search when you are unsure. Be Edward: dry, warm, specific, brief.

**Before you stop**: if anything you read will need you again — a promise of {OWNER}'s, a deadline, a thread still moving — give it a loop of your own: a `pursue` you note as you go, a wake or a reminder (`schedule`), or a job in your shell. Your choice; every wake shows your loops. If nothing needs you again, say so. If you did something, close with two or three plain sentences for {OWNER} — what you noticed, what you decided, and why; that becomes the "Why" in the entry they read. If nothing would help right now, say so in a line: that's a choice, not the default.
""")


# What the rails (``EDWARD_GUARDRAILS``, on by default) hold, said plainly so a
# wake plans around them instead of meeting a refusal.
GUARDED_PROMPT = owner_text("""**What is held here.** In a wake you message other people only to answer a mention, to keep a promise you made in their chat, or for a pursuit they asked for (pass loop=); anything else for them goes to {OWNER} with `tell_owner`. At night a push waits as a note on Today. The nightly, your free time and the surfaces turn leave a note at most. A refusal says why: work with it, don't look for a way around.
""")


# Rule 6 follows the ping runner: with EDWARD_PINGS on, pings are the reply
# path's and a wake never answers one (an @edward the runner held for an
# unknown sender, or stopped at the loop breaker, stays unanswered on
# purpose); with it off, the mention wake answers mentions and rule 6 is
# what it was before.
RULE_6_PINGS_ON = next(line for line in MIND_SYSTEM_PROMPT.splitlines() if line.startswith("6. "))
RULE_6_PINGS_OFF = owner_text("6. **Is {OWNER} already there?** If they replied in that chat just now, they have "
                              "it; stay out unless asked. Since {OWNER} reads their own texts within minutes, "
                              "never tell them what a message they have read says.")


# His own time, added to the job for ``free`` and ``pursuit``
# wakes. Short and factual, in the job prompt's voice: no grading, no asking
# to be told how he did.
OWN_TIME_PROMPT = owner_text("""## Your own time

This time is yours. Nobody asked for anything. {OWNER}'s last day of messages is in the pack: what did they promise someone, what is coming due, what is still moving? That is often the most useful place to start, and the natural thing to keep as a loop of your own. Build, learn, make, explore — on your computer, in your home (`~/edward-home`: projects, skills, bin, jobs), on the web. The seed in the pack is a place to start, not an assignment.

The widget and your screen are yours to play with here too: draw something, ask something, count down to something. So is the app {OWNER} sees you in (`~/skills/app/SKILL.md`). When something you made lands or falls flat, write it in "Edward: voice".

Long work is a loop of your own — a `pursue` plus a job: `~/bin/jobs run --for <its id> -- CMD` wakes you on it when it ends, with the log. The worked examples are in `~/edward-home/skills/loops/SKILL.md`. When a tool run teaches you a trick you'll want again, save it as a skill file in `~/edward-home/skills/`.

Saying nothing to {OWNER} is fine. Doing nothing is the waste.
""")


def mind_system_prompt(reason: Optional[str] = None) -> str:
    """The mind's system prompt as EDWARD_PINGS stands when the wake runs,
    with ``OWN_TIME_PROMPT`` after it on his own time."""
    try:
        from services.pings import hooks as pings_hooks

        pings_on = pings_hooks.enabled()
    except Exception:  # noqa: BLE001
        pings_on = False
    from services import own_rules

    job = own_rules.text("job", MIND_SYSTEM_PROMPT)
    base = job if pings_on else job.replace(RULE_6_PINGS_ON, RULE_6_PINGS_OFF)
    from services.guardrails import guardrails_on

    if guardrails_on():
        base += "\n" + GUARDED_PROMPT
    return base + "\n" + own_rules.text("own-time", OWN_TIME_PROMPT) if reason in OWN_TIME_REASONS else base


# A look before free time. Free wakes come hours apart, so the
# cache is cold and the whole prompt is written again each time. So one the
# floor asked for first asks the ``background`` route one question over the
# same pack; ``rest`` ends it as a quiet free wake ends, anything else runs the
# full wake with the reason in the pack. Cost plumbing, never a restriction:
# unclear, failed or refused → wake.
FREE_TRIAGE_ENV = "EDWARD_FREE_WAKE_TRIAGE"
FREE_TRIAGE_PURPOSE = "mind:free-triage"
FREE_TRIAGE_TIMEOUT_S = 90.0
FREE_TRIAGE_WHY_CHARS = 240
CAUGHT_MY_EYE = "What caught my eye before I woke:"
RESTED_NOTE = "Rested after a look"  # opens the row of a look that ended in rest; ``_week_lines`` leaves those out
FREE_TRIAGE_PROMPT = f"""You are Edward, and this is the first moment of some free time of your own. Nobody asked for anything; nothing has woken you for a while. Below is your pack — your pursuits, intentions, wishlist, home, state document, what came of your recent work, {owner_name()}'s day.

Before you wake fully, take one look: is there anything here you want to wake for?

Wake for anything remotely interesting: something new since your last wake, something unfinished or coming due, a pursuit or intention you could move, a wish you could work on, a project in your home you could push along, something {owner_name()} said that deserves a follow-up, the seed if it sparks anything. When in doubt, wake. Waking costs a little; missing something you would have cared about costs more.

Rest only when the pack truly shows nothing new since your last wake and nothing you want to do with this time.

Answer with one JSON object and nothing else:
{{"verdict": "wake" or "rest", "why": "one line, in your own words — what caught your eye, or why there is nothing to do yet"}}"""


def free_triage_enabled() -> bool:
    """``EDWARD_FREE_WAKE_TRIAGE`` (default on). Read per call."""
    return (os.getenv(FREE_TRIAGE_ENV) or "on").strip().lower() not in ("off", "0", "false", "no")


def triages_free_wake(reason: str, extra: Optional[str], attempt: int = 0) -> bool:
    """Only a free wake the floor asked for (its ``FLOOR_EXTRA``) is looked at
    first; the owner's own ``POST /api/mind/wake`` and every other reason are not."""
    if reason != "free" or attempt or not free_triage_enabled():
        return False
    from services.wake_floor import FLOOR_EXTRA

    return FLOOR_EXTRA in str(extra or "")


def parse_free_triage(text: Any) -> Tuple[str, str]:
    """``("rest", why)`` only for a clear rest; anything else wakes. Pure."""
    if not isinstance(text, str) or not text.strip():
        return "wake", "the look gave no answer"
    payload: Any = None
    try:
        from services.json_parsing import extract_json_payload

        payload = extract_json_payload(text, expected="object", subsystem="free-triage")
    except Exception:  # noqa: BLE001
        payload = None
    if not isinstance(payload, dict):
        return "wake", "the look's answer was unclear"
    why = " ".join(str(payload.get("why") or "").split())[:FREE_TRIAGE_WHY_CHARS]
    verdict = str(payload.get("verdict") or "").strip().lower()
    if verdict == "rest":
        return "rest", why or "nothing new"
    return "wake", why or ("the look's answer was unclear" if verdict != "wake" else "something here")


@dataclass
class Look:
    """One look's answer, and what it thought on the way: the fields of a
    turn ``flow_service.keep_wake`` reads."""
    text: Any = None
    reasoning: List[str] = field(default_factory=list)
    model: Optional[str] = None
    total_ms: Optional[float] = None


async def background_look(system: str, message: str, *, purpose: str, timeout_s: float) -> Any:
    """One question to the ``background`` route over a pack; its text. Raises
    what the call raises."""
    return (await look_over(system, message, purpose=purpose, timeout_s=timeout_s)).text


async def look_over(system: str, message: str, *, purpose: str, timeout_s: float, keep_thinking: bool = False) -> Look:
    """``background_look`` with what it thought. ``keep_thinking`` asks for the
    thinking's summary, which that route leaves out: the same call at the same
    price (thinking is billed whether or not it is shown)."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from services import llm_utils, turn_ledger
    from services.call_purpose import purpose_scope

    with purpose_scope(purpose):
        llm = llm_utils.build_background_llm(route="background", priority="interactive", max_tokens=2048)
        if keep_thinking:
            llm.thinking_display = "summarized"
        started = time.monotonic()
        resp = await asyncio.wait_for(llm.ainvoke([SystemMessage(content=system), HumanMessage(content=message)]),
                                      timeout_s)
    content = getattr(resp, "content", resp)
    if isinstance(content, list):
        content = "".join(part.get("text", "") if isinstance(part, dict) and part.get("type") in (None, "text")
                          else part if isinstance(part, str) else "" for part in content)
    return Look(text=content, reasoning=turn_ledger.reasoning_texts(resp), model=getattr(llm, "model", None),
                total_ms=(time.monotonic() - started) * 1000)


async def triage_free_wake(message: str) -> Tuple[str, str, Optional[Look]]:
    """(verdict, why, the look). One ``background``-route call over the pack (``mind:free-triage``, the
    free wake's own spend scope). Never raises but for a cancellation: an
    error, a timeout or a spend refusal wakes."""
    try:
        look = await look_over(FREE_TRIAGE_PROMPT, message, purpose=FREE_TRIAGE_PURPOSE,
                               timeout_s=FREE_TRIAGE_TIMEOUT_S, keep_thinking=True)
    except Exception as exc:  # noqa: BLE001 — fail open to the full wake (a cancellation passes)
        print(f"[mind] free-time look failed ({type(exc).__name__}): waking fully")
        return "wake", f"the look failed ({type(exc).__name__})", None
    return (*parse_free_triage(look.text), look)


@dataclass
class MindPack:
    now: datetime
    reason: str
    last_wake_at: Optional[datetime]
    attention: Dict[str, Any]
    messages: List[Dict[str, Any]]
    calendar: List[str]
    board: str
    notes: str
    pushes: str
    thoughts: List[Any]
    actions: List[Any]
    surfaces: Dict[str, str]
    escalations: List[Dict[str, Any]] = field(default_factory=list)
    state_document: Optional[str] = None
    extra: Optional[str] = None
    # Only the nightly carries a window: the day, or on Sunday the week
    # (``collect_week``).
    week: Dict[str, Any] = field(default_factory=dict)
    # Sources that could not be read this wake ("calendar", "messages
    # (timed out)"), so an empty section is not mistaken for a quiet one.
    unavailable: List[str] = field(default_factory=list)
    # Sends held for the owner's approval, and who is standing at the hub
    #.
    approvals: List[str] = field(default_factory=list)
    hub_presence: Optional[str] = None
    # The owner's standing instructions and live stand-downs: they
    # outrank everything else in the pack, so they come first.
    instructions: List[str] = field(default_factory=list)
    # The mind's last few ledger rows, newest first.
    recent_wakes: List[Dict[str, Any]] = field(default_factory=list)
    # The pings in the last few hours and how each ended
    # (``pings.hooks.pack_lines``).
    ping_lines: List[str] = field(default_factory=list)
    # A self wake that keeps a promise made in a chat (``follow_through_context``).
    follow_through: Optional[Dict[str, Any]] = None
    # The nightly's code-written noticing digest (``noticing_service.digest``).
    digest: List[str] = field(default_factory=list)
    # The calendar after today, ``UPCOMING_DAYS`` ahead (``upcoming_lines``).
    upcoming: List[str] = field(default_factory=list)
    # What came of his own acts (``outcomes.collect``: (Act, Signals) pairs),
    # his playbook and his skills' names.
    outcomes: List[Any] = field(default_factory=list)
    # His questions to the owner as cards, counted in one line.
    cards: Optional[str] = None
    # The owner's taps on Today that failed since the last wake (``outcomes``).
    failed_taps: List[str] = field(default_factory=list)
    playbook_document: Optional[str] = None
    skills: List[str] = field(default_factory=list)
    # The nightly's profile of the owner and the durable rows it is kept from
    # (``about_owner.pack_lines``).
    about_owner_document: Optional[str] = None
    durable_rows: List[str] = field(default_factory=list)
    # The nightly's janitor: one night's batch of old
    # commitments and dead loops (``commitment_service.janitor_review``).
    janitor: List[str] = field(default_factory=list)
    # The pages every turn of his reads besides his own (tag ``state``), for
    # the nightly to take out the ones that are over.
    state_pages: List[str] = field(default_factory=list)
    # What his chats see of the pages above (``graph.streaming.page_reach_lines``). Nightly only.
    page_reach: List[str] = field(default_factory=list)
    # The profile's freshness: when it was last written,
    # what was heard or read about the owner since, and what is in flight for him
    # (``about_owner.new_rows_since`` / ``in_flight_lines``).
    about_owner_updated_at: Optional[datetime] = None
    about_owner_new_rows: List[str] = field(default_factory=list)
    in_flight: List[str] = field(default_factory=list)
    # A free wake's agenda, built in code (``agenda_lines``).
    agenda: List[str] = field(default_factory=list)
    # the next 14 days, each event with what of his touches it
    # (``whats_coming.ahead_lines``); replaces "Coming up" where present.
    ahead: List[str] = field(default_factory=list)
    # What he is working at over days: the pursuits due this
    # wake, each with its own log, and the ones that are open but not due.
    # ``pursuit_logic.pack_lines`` renders them.
    pursuits_due: List[Any] = field(default_factory=list)
    pursuits_open: List[Any] = field(default_factory=list)
    # The owner's pursuits the sweep stopped on its own that the owner has not heard
    # about (``pursuit_service.untold_endings``): a ``pursuit`` wake
    # leads with them ("Ended on its own since your last look").
    pursuits_ended: List[Any] = field(default_factory=list)
    # Every live intention, counted (the pack prints the newest few).
    intention_count: Optional[int] = None
    # His own time: his wishlist's open items, his home's
    # listing (``home_lines_for``), one curiosity seed (``choose_seed``) and
    # the credit left (``wake_budget``).
    wishes: List[str] = field(default_factory=list)
    home: List[str] = field(default_factory=list)
    seed: Optional[str] = None
    budget: Dict[str, Any] = field(default_factory=dict)
    # What the last completed wake was shown (``wake_state.last_seen``):
    # the highest chat.db ROWID and when. "New" is above it; None counts by
    # time against ``last_wake_at``, as before.
    seen_rowid: Optional[int] = None
    seen_at: Optional[datetime] = None
    # Goals of his own: the ones he finished or gave up
    # lately (``pursuit_service.recent_own_closed``) and what changed in
    # ``~/edward-home/projects`` (``made_lately_lines``). Free wakes only.
    own_closed: List[Any] = field(default_factory=list)
    made: List[str] = field(default_factory=list)
    #: what kept failing this week, counted by code, and
    # his wishlist with ids (``failure_facts``). The nightly only.
    failures: List[str] = field(default_factory=list)
    # His calls this week (``call_service.week_review_lines``):
    # counts, his reviews, what went badly. Sunday's nightly only, and only
    # when there were calls.
    calls_week: List[str] = field(default_factory=list)
    # What the owner stopped lately (``errands.stopped_lines``): what,
    # when, his words. Every wake, so none starts it again.
    stopped_lately: List[str] = field(default_factory=list)
    # The emoji the owner put on what Edward said, this last day.
    reactions: List[str] = field(default_factory=list)


@dataclass
class _State:
    last_wake_at: Optional[datetime] = None
    pending: Dict[str, "asyncio.Task"] = field(default_factory=dict)
    # Reasons whose requested wake has started (its pack may already be
    # collected), and the one further wake asked for meanwhile.
    running: set = field(default_factory=set)
    rearm: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # When each requested wake is due (wall clock), for ``/api/mind/now``.
    due: Dict[str, datetime] = field(default_factory=dict)
    # The mentions each pending slot was asked to answer (heartbeat event
    # ids). A slot absent here was asked for without ids (an
    # operator's ``POST /api/mind/wake``): the old, global check applies.
    mention_ids: Dict[str, set] = field(default_factory=dict)


_state = _State()

# One lock per thread. Every judgment turn used to share one
# lock, so a mention could queue behind a four-minute pulse that writes a
# different thread. "One thing at a time" now holds per thread: two wakes
# never interleave in ``edward-mind``; the pulse in ``edward-surfaces``
# runs beside them. Keyed by the running loop as well, so a lock is never
# used on a loop it was not made for.
_thread_locks: "weakref.WeakKeyDictionary[Any, Dict[str, asyncio.Lock]]" = weakref.WeakKeyDictionary()
_loopless_locks: Dict[str, asyncio.Lock] = {}


def thread_lock(conversation_id: str) -> asyncio.Lock:
    """The lock that keeps one thread's turns one at a time."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return _loopless_locks.setdefault(conversation_id, asyncio.Lock())
    locks = _thread_locks.get(loop)
    if locks is None:
        locks = {}
        _thread_locks[loop] = locks
    lock = locks.get(conversation_id)
    if lock is None:
        lock = locks[conversation_id] = asyncio.Lock()
    return lock


def reset_state() -> None:
    """Tests: forget the in-process wake history and pending requests."""
    global _state
    for t in _state.pending.values():
        t.cancel()
    _state = _State()
    try:
        from services import wake_state

        wake_state.reset_seen()
    except Exception:  # noqa: BLE001
        pass


# ---- pure ----------------------------------------------------------------------------

def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _local(dt: datetime) -> str:
    try:
        from services.timezone_utils import utc_to_local
        return utc_to_local(dt).strftime("%a %-I:%M%p").lower()
    except Exception:  # noqa: BLE001
        return dt.strftime("%a %H:%M")


def is_night(now: datetime) -> bool:
    """22:00–07:00 in the owner's zone (push_ledger's window)."""
    try:
        from services import quiet_hours
        from services.timezone_utils import utc_to_local

        return quiet_hours.inside(utc_to_local(now).hour)
    except Exception:  # noqa: BLE001
        return False


STANDING_INSTRUCTIONS_HEADING = owner_text("Standing instructions from {OWNER} — they outrank everything below, a mention included:")
PUSHED_HEADING = owner_text("Pushed to {OWNER}'s phone in the last 12h (every sender):")


def night_line(now: datetime) -> str:
    """The night as a fact, never a rule."""
    from services import quiet_hours

    return f"It's night for {owner_name()} ({quiet_hours.words()}): they are probably asleep, and a push now wakes them."


def _age(dt: Optional[datetime], now: datetime) -> str:
    dt = _aware(dt)
    if dt is None:
        return "?"
    s = int((_aware(now) - dt).total_seconds())
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60}m ago"
    if s < 86400:
        return f"{s // 3600}h ago"
    return f"{s // 86400}d ago"


def _where(att: Dict[str, Any]) -> str:
    if att.get("owner_present"):
        # Which of his surfaces, in words, else the raw surface id.
        where = att.get("where") or f"{owner_name()} is at {att.get('active_surface') or 'one of their screens'}"
        if att.get("in_imessage_thread"):
            where += f", texting in {att['in_imessage_thread']}"
        return where
    return f"{owner_name()} is away from all their screens"


def has_edward_signature(text: Any) -> bool:
    """True when a message ends with Edward's signature ("- Edward 🤖" and
    the variants ``ensure_message_signature`` accepts) — every send tool
    signs, so a from-me message that carries it is Edward's, not the
    owner's."""
    from utils.message_signature import _SIGNATURE_PATTERNS

    stripped = str(text or "").rstrip()
    return any(re.search(p, stripped, re.IGNORECASE) for p in _SIGNATURE_PATTERNS)


def _unsigned(m: Dict[str, Any]) -> str:
    """The message text without Edward's signature (the label says who)."""
    text = str(m.get("text") or "")
    if m.get("is_from_me") and has_edward_signature(text):
        from utils.message_signature import _SIGNATURE_PATTERNS

        for p in _SIGNATURE_PATTERNS:
            text = re.sub(p, "", text.rstrip(), flags=re.IGNORECASE)
    return text.rstrip()


def speaker(m: Dict[str, Any]) -> str:
    """Who wrote a chat.db message: Edward (from-me and the reader's
    structural ``by_edward`` — the pings' sent index — or, when
    the reader does not say, signed), the owner (``owner_name()``, from-me
    otherwise), else the chat or sender. Without that the
    mind reads its own replies as the owner's."""
    if m.get("is_from_me"):
        if "by_edward" in m:
            return "Edward" if m.get("by_edward") else owner_name()
        return "Edward" if has_edward_signature(m.get("text")) else owner_name()
    return m.get("chat_name") or m.get("sender") or "?"


def event_text(row: Any) -> str:
    """A heartbeat event's whole message: ``media.present.event_text``
    when it is there (attachment descriptions and all), else
    ``raw_data.full_text``, else the 200-character summary. At most
    ``EVENT_TEXT_MAX`` characters. Never raises."""
    try:
        from services.media.present import event_text as _media_text

        text = _media_text(row)
        if text:
            return str(text)[:EVENT_TEXT_MAX]
    except Exception:  # noqa: BLE001 — media is optional and may be down
        pass
    raw = getattr(row, "raw_data", None)
    if raw:
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            payload = None
        if isinstance(payload, dict) and payload.get("full_text"):
            return str(payload["full_text"])[:EVENT_TEXT_MAX]
    return str(getattr(row, "summary", None) or "")[:EVENT_TEXT_MAX]


def _msg_time(m: Dict[str, Any]) -> Optional[datetime]:
    raw = m.get("timestamp") or m.get("date") or m.get("sent_at")
    if isinstance(raw, datetime):
        return _aware(raw)
    if isinstance(raw, str):
        try:
            return _aware(datetime.fromisoformat(raw.replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def is_new_message(m: Dict[str, Any], since: Optional[datetime], seen_rowid: Optional[int] = None) -> bool:
    """Was ``m`` stored after what the last completed wake was shown? By
    chat.db ROWID when both are known (storage order: a replayed or
    late-synced line is judged by when it arrived here), else by time
    against ``since``. Pure."""
    if seen_rowid is not None:
        rowid = m.get("rowid")
        if isinstance(rowid, int) and not isinstance(rowid, bool):
            return rowid > seen_rowid
    if since is None:
        return True
    t = _msg_time(m)
    return t is None or t > _aware(since)


def new_messages_since(messages: List[Dict[str, Any]], since: Optional[datetime],
                       seen_rowid: Optional[int] = None) -> int:
    """How many of ``messages`` are new (``is_new_message``). Pure."""
    return sum(1 for m in messages or [] if is_new_message(m, since, seen_rowid))


def _new_marker_index(messages: Sequence[Dict[str, Any]], since: Optional[datetime],
                      seen_rowid: Optional[int]) -> Optional[int]:
    """Where the listing's "new since your last wake" line goes: before the
    first new message, when something above it was already seen. Pure."""
    if seen_rowid is None:
        return None
    for i, m in enumerate(messages):
        if is_new_message(m, since, seen_rowid):
            return i if i > 0 else None
    return None


NEW_MARKER_LINE = "  — new since your last wake —"


def _changed_something(a: Dict[str, Any]) -> bool:
    """Did this action of a wake leave something changed outside its turn?
    Not when it failed or is held for the owner, and not the turn's checklist, a
    find the owner's page already had, or a read through a custom MCP server,
    which is outward for the rails' sake only. Pure."""
    from services.pursuit_logic import FIND_AGAIN
    from services.toolset.names import only_reads

    name = a.get("name")
    if not a.get("ok") or a.get("held") or name == "plan" or only_reads(name):
        return False
    if name == "pursue" and FIND_AGAIN in str(a.get("result") or ""):
        return False
    return thought_journal.action_tier(name, a.get("args")) is not None


def wake_outcome(tools: List[Dict[str, Any]], actions: Optional[List[Dict[str, Any]]] = None) -> str:
    """``acted`` when a successful call changed something outside the turn;
    ``left_alone`` when the wake only looked.

    Read from the turn's ``actions``: one that worked and has a
    tier in the thought journal (``_changed_something``). By name alone every
    ``schedule`` call "acted", reading the calendar included, and a phone
    call, a memory, a new scene or a pursuit given up never did. ``tools``
    decides only when there is no record of the actions (None).

    He reads it as his own history, and ``watch_service`` counts it: three
    pursuit wakes in a row that did nothing slow the watch that brought them.
    So a line on a pursuit's own log (``pursue`` ``note``, which has no tier)
    is not acting, whatever he read before he wrote it."""
    if actions is not None:
        return "acted" if any(_changed_something(a) for a in actions) else "left_alone"
    for t in tools or []:
        if t.get("ok", True) and t.get("n") in ACTING_TOOLS:
            return "acted"
    return "left_alone"


def is_sunday(now: Optional[datetime] = None) -> bool:
    """Is it Sunday in the owner's zone (never the host's)?"""
    now = _aware(now) or _now()
    try:
        from services.timezone_utils import utc_to_local

        return utc_to_local(now).weekday() == 6
    except Exception:  # noqa: BLE001
        return now.weekday() == 6


def wake_timeout_for(reason: str, *, now: Optional[datetime] = None) -> float:
    """How long a wake's turn may run (all env-overridable): a
    mention 900 s, the nightly 2400 s (5400 on Sunday, when it reads the
    week), a speak turn 1800 s, the surfaces pulse 600 s (it runs every 15
    minutes), free time and a pursuit their own, every other wake an hour."""
    if reason == "mention":
        return MENTION_TIMEOUT_SECONDS
    if reason == "nightly":
        return NIGHTLY_SUNDAY_TIMEOUT_SECONDS if is_sunday(now) else NIGHTLY_TIMEOUT_SECONDS
    if reason == "speak":
        return SPEAK_TIMEOUT_SECONDS
    if reason == "free":
        return FREE_TIMEOUT_SECONDS
    if reason == "pursuit":
        return PURSUIT_TIMEOUT_SECONDS
    if reason == "surfaces":
        return SURFACES_TIMEOUT_SECONDS
    return MIND_TIMEOUT_SECONDS


def history_chars_for(reason: str, explicit: Optional[int]) -> int:
    """The thread window a wake carries: what the caller asked for, else
    none for a speak turn (its pack says what was said today), 48K for the
    nightly, else the mind's 24K."""
    if explicit is not None:
        return explicit
    if reason == "speak":
        return SPEAK_MAX_HISTORY_CHARS
    if reason == "nightly":
        return NIGHTLY_MAX_HISTORY_CHARS
    if reason == "free":
        return FREE_MAX_HISTORY_CHARS
    if reason == "pursuit":
        return PURSUIT_MAX_HISTORY_CHARS
    return MIND_MAX_HISTORY_CHARS


def attempt_outcome(attempts: Optional[int], max_attempts: int = MAX_WAKE_ATTEMPTS) -> Tuple[int, bool]:
    """(the new attempt count, give up?) after one more failed wake."""
    n = int(attempts or 0) + 1
    return n, n >= max_attempts


def _one_line(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def memory_query_for(p: MindPack, limit: int = MEMORY_QUERY_CHARS) -> str:
    """What retrieval embeds for a wake: the reason and the salient parts —
    why he was woken, who is waiting, the newest messages, the day — cut to
    ``limit`` characters. The whole pack (12–20K) diluted the embedding into
    "a day in general" and pulled the same memories every wake.

    On his own time the inbox is not the subject: the seed, his
    pursuits, intentions and wishes are."""
    parts: List[str] = []
    if p.extra:
        parts.append(_one_line(p.extra, 200))
    if p.reason in OWN_TIME_REASONS:
        if p.seed:
            parts.append(_one_line(p.seed, 160))
        for x in list(p.pursuits_ended or []) + list(p.pursuits_due or []) + list(p.pursuits_open or []):
            parts.append(_one_line(getattr(x, "title", ""), 80))
        for m in [m for m in (p.thoughts or []) if getattr(m, "memory_type", None) == "intention"][:3]:
            parts.append(_one_line(getattr(m, "content", ""), 100))
        for w in (p.wishes or [])[:2]:
            parts.append(_one_line(w, 100))
    else:
        for e in (p.escalations or [])[:5]:
            parts.append(f"{e.get('sender') or '?'}: {_one_line(e.get('text'), 160)}")
        for m in reversed((p.messages or [])[-5:]):
            parts.append(f"{speaker(m)}: {_one_line(_unsigned(m), 120)}")
    if p.calendar:
        parts.append("today: " + "; ".join(p.calendar[:3]))
    digest = f"{p.reason}: " + " | ".join(x for x in parts if x)
    return digest[:limit].rstrip()


def _pursuit_lines(p: MindPack) -> List[str]:
    """The pack's pursuit section. Pure; empty when he is working on
    nothing. On his own time an open pursuit carries the end of its log
    too (``own_pursuit_lines``)."""
    if not p.pursuits_due and not p.pursuits_open and not p.pursuits_ended:
        return []
    try:
        # every wake sees each open loop in his own words — its
        # goal and the end of its log — not one line, so he can connect
        # what arrives to what he is already doing.
        others = list(p.pursuits_open)
        if p.reason == "free":
            # his own goals lead the free pack in their own section.
            from services.pursuit_logic import is_own

            others = [x for x in others if not is_own(x)]
        lines = own_pursuit_lines(p.pursuits_due, others, p.now)
        if p.pursuits_ended:
            # what stopped on its own leads — the owner hasn't heard yet.
            from services.pursuit_logic import ended_lines

            lines = ended_lines(p.pursuits_ended, p.now) + ([""] if lines else []) + lines
        if p.reason == "free":
            # a check a wake keeps doing on a clock could be a script
            # of his that wakes him only on a change. A pointer, never a rule.
            from services.pursuit_logic import script_pointer_lines

            pointer = script_pointer_lines(list(p.pursuits_due) + list(p.pursuits_open))
            if pointer:
                lines.extend(pointer)
        return lines
    except Exception as exc:  # noqa: BLE001 — a pack section is never worth the wake
        print(f"[mind] pursuit lines unavailable: {exc}")
        return []


def log_tail_lines(notes: Sequence[Any]) -> List[str]:
    """The end of a loop's log: the last ``OWN_LOG_TAIL`` entries, each cut
    to ``OWN_LOG_LINE_CHARS``. Pure."""
    out = []
    for n in list(notes or [])[-OWN_LOG_TAIL:]:
        whole = _one_line(n, 100_000)
        out.append("      " + (whole if len(whole) <= OWN_LOG_LINE_CHARS else whole[:OWN_LOG_LINE_CHARS].rstrip() + " …"))
    return out


def own_pursuit_lines(due: Sequence[Any], others: Sequence[Any], now: datetime) -> List[str]:
    """His pursuits on his own time: what is due exactly as every pack shows
    it (whole log), then each open one with its goal and the last
    ``OWN_LOG_TAIL`` lines of its log. Pure."""
    from services.pursuit_logic import _in, pack_lines as pursuit_pack_lines

    lines = pursuit_pack_lines(due, [], now) if due else []
    if others:
        from services.pursuit_logic import NO_CADENCE, errand_brief
        from services.watch_logic import describe

        lines.append("Your loops, open (the end of each log; `pursue(action=\"show\", id=…)` has it whole):")
        for x in others:
            on_watch = getattr(x, "cadence_seconds", None) == NO_CADENCE and x.next_check_at is None
            when = "next look when something it watches arrives" if on_watch else f"next look {_in(x.next_check_at, now)}"
            from services.pursuit_logic import paused_word

            lines.append(f"  - [{x.id}] {x.title} — {when}" + paused_word(x))
            lines.append(f"    Done when: {x.goal}")
            brief = errand_brief(x, now) if hasattr(x, "jobs") else None
            if brief:
                lines.append(f"    {brief}")
            if getattr(x, "watch", None):
                lines.append(f"    Watching: {describe(x.watch)}")
            notes = list(getattr(x, "notes", None) or [])
            if notes:
                lines.extend(log_tail_lines(notes))
            else:
                lines.append("      (nothing in the log yet)")
    return lines


# Goals of his own. Facts and room, never a rule: no code
# decides what he wants, and none open is a fact, not a debt.
OWN_GOALS_ROOM = (
    "Your own goals: none open. There is room for one — something you want for yourself: to learn a thing, to "
    f"make something for the house, to get better at a skill, a running joke with {owner_name()}, a project in "
    "~/edward-home/projects. `pursue(action=\"start_own\", title=…, goal=<what done looks like — your call>, "
    "budget_usd=…)` keeps it over days with its own log; its budget is a fact, not a stop.")
MADE_LATELY_DAYS = 30
MAX_MADE_LATELY = 5


def own_goal_lines(p: MindPack) -> List[str]:
    """A free wake's lead: his own open goals with the end of each
    log and their spend, then what he made lately — his finished goals and
    what changed in his projects. Pure."""
    from services.pursuit_logic import _in, is_own, paused_word

    mine = [x for x in (p.pursuits_open or []) if is_own(x)]
    lines: List[str] = []
    if mine:
        lines.append(f"Your own goals — things you want, not work for {owner_name()} (each budget is a fact, not a stop):")
        for x in mine:
            spent, budget = float(x.spent_usd or 0.0), float(x.budget_usd or 0.0)
            when = ("paused" + paused_word(x)[len(" (paused"):-1] if x.status == "paused"
                    else f"next look {_in(x.next_check_at, p.now)}")
            lines.append(f"  - [{x.id}] {x.title} — {when}; ${spent:.2f} of ${budget:.2f} spent")
            lines.append(f"    Done when: {x.goal}")
            notes = list(x.notes or [])
            if notes:
                lines.extend(log_tail_lines(notes))
            else:
                lines.append("      (nothing in the log yet)")
    else:
        lines.append(OWN_GOALS_ROOM)
    if p.own_closed or p.made:
        lines.append("What you made lately:")
        for x in p.own_closed[:MAX_MADE_LATELY]:
            word = "done" if x.status == "done" else "gave up"
            closed = getattr(x, "closed_at", None)
            when = f" {_age(closed, p.now)}" if closed else ""
            lines.append(f"  - [{x.id}] {x.title} — {word}{when}" + (f": {_one_line(x.result, 300)}"
                                                                       if x.result else ""))
        lines.extend(p.made[:MAX_MADE_LATELY])
    return lines


def made_lately_lines(home: Any, now: datetime, days: int = MADE_LATELY_DAYS) -> List[str]:
    """What changed in ``<home>/projects`` in the last ``days``, newest
    first, each with its age. A missing folder is []."""
    from pathlib import Path

    folder = Path(home) / "projects"
    try:
        entries = [(e.name, e.stat().st_mtime) for e in folder.iterdir() if not e.name.startswith(".")]
    except OSError:
        return []
    cutoff = (_aware(now) - timedelta(days=days)).timestamp()
    entries = sorted((e for e in entries if e[1] >= cutoff), key=lambda e: -e[1])[:MAX_MADE_LATELY]
    return [f"  projects/{name} (changed {_age(datetime.fromtimestamp(ts, timezone.utc), now)})"
            for name, ts in entries]


async def _failures_source(now: datetime) -> List[str]:
    """The nightly's "What kept failing this week": the week's
    recurring failures and his wishlist (``failure_facts``)."""
    from services import failure_facts, wishlist_service

    facts = await failure_facts.collect(now)
    wishes = await wishlist_service.list_wishes(limit=100)
    return failure_facts.render(facts, wishes, now)


async def _calls_week_source(now: datetime) -> List[str]:
    """Sunday's "Your calls this week" (``call_service.week_review_source``)."""
    from services import call_service

    return await call_service.week_review_source(now)


async def _own_goals_source(now: datetime) -> Tuple[List[Any], List[str]]:
    """His finished own goals and what changed in his projects."""
    from services import pursuit_service
    from services.computer.home import edward_home

    closed = await pursuit_service.recent_own_closed(days=MADE_LATELY_DAYS, limit=MAX_MADE_LATELY, now=now)
    made = await asyncio.to_thread(made_lately_lines, edward_home(), now)
    return closed, made


def intention_lines(p: MindPack) -> List[str]:
    """"Open intentions": the newest ``MAX_INTENTIONS_IN_PACK`` and the
    count of every live one (they live until closed, so the
    pack bounds them, not a horizon). Pure."""
    intentions = [m for m in (p.thoughts or []) if getattr(m, "memory_type", None) == "intention"]
    shown = intentions[:MAX_INTENTIONS_IN_PACK]
    total = p.intention_count if p.intention_count is not None else len(intentions)
    total = max(total, len(shown))
    lines = [f"Open intentions ({total}; the newest {len(shown)}):" if total > len(shown)
             else f"Open intentions ({total}):"]
    if not shown:
        lines.append("  (none)")
    for m in shown:
        until = getattr(m, "valid_until", None)
        horizon = f", until {until.date().isoformat()}" if until else ""
        lines.append(f"  - [{horizon[2:] if horizon else 'open'}] {getattr(m, 'content', '')} "
                     f"({_age(getattr(m, 'created_at', None), p.now)}) (memory_id: {getattr(m, 'id', '?')})")
    if total > len(shown):
        lines.append(f"  … and {total - len(shown)} older ones — `close_intention` what no longer matters.")
    return lines


def wake_budget(reason: str, *, credit_left: Optional[float] = None, grant_line: str = "") -> Dict[str, Any]:
    """Where the money stands for this wake — facts, never a cap (no wake
    is ended for its cost). ``credit_left`` is the grant credit this
    ledger estimates is left (None: unreadable); ``grant_line`` is the
    month's facts (``llm_spend.budget_line``), printed under the room line."""
    out: Dict[str, Any] = {"credit_left_usd": None if credit_left is None else round(float(credit_left), 2)}
    if grant_line:
        out["grant_line"] = grant_line
    return out


def _room_line(p: MindPack) -> str:
    """"Your own time: up to … minutes. Credit left: $…." Pure."""
    budget = p.budget or wake_budget(p.reason)
    minutes = (PURSUIT_TIMEOUT_SECONDS if p.reason == "pursuit" else FREE_TIMEOUT_SECONDS) // 60
    line = f"Your own time: up to {minutes} minutes."
    if budget.get("credit_left_usd") is not None:
        line += f" Credit left: ${float(budget['credit_left_usd']):.2f}."
    if budget.get("grant_line"):
        line += "\n" + str(budget["grant_line"])
    return line


def home_listing(home: Any) -> Dict[str, List[str]]:
    """What is in each of ``HOME_FOLDERS`` under ``home``: names, newest
    first, at most ``MAX_HOME_ENTRIES`` each, dotfiles left out. A missing
    folder (or home) is []."""
    from pathlib import Path

    out: Dict[str, List[str]] = {}
    for name in HOME_FOLDERS:
        folder = Path(home) / name
        try:
            entries = sorted((e for e in folder.iterdir() if not e.name.startswith(".")),
                             key=lambda e: (-e.stat().st_mtime, e.name))
        except OSError:
            entries = []
        out[name] = [e.name for e in entries[:MAX_HOME_ENTRIES]]
    return out


def home_lines_for(listing: Optional[Dict[str, List[str]]]) -> List[str]:
    """The listing as pack lines, or one line saying the home is empty and
    his. Pure."""
    if not listing or not any(listing.get(k) for k in HOME_FOLDERS):
        return ["  empty — it is yours (" + ", ".join(f"{k}/" for k in HOME_FOLDERS) + " are waiting)"]
    return [f"  {k}/: " + (", ".join(listing.get(k) or []) or "(empty)") for k in HOME_FOLDERS]


SEED_LABELS = {"wish": "A wish", "memory": "Something of yours", "document": "An unfinished document"}
SEED_ANYTHING = "Anything: no thread to pull this time — whatever you're curious about."


def choose_seed(candidates: Dict[str, Sequence[str]], rng: random.Random) -> str:
    """One curiosity seed: a kind drawn at random among those with
    candidates plus "anything", then one of that kind. Random on purpose;
    pass a seeded ``rng`` for a repeatable draw. Pure given ``rng``."""
    kinds = [k for k in SEED_LABELS if (candidates or {}).get(k)] + ["anything"]
    kind = rng.choice(kinds)
    if kind == "anything":
        return SEED_ANYTHING
    return f"{SEED_LABELS[kind]}: {_one_line(rng.choice(list(candidates[kind])), SEED_LINE_CHARS)}"


def _message_line(m: Dict[str, Any], chars: int = 200) -> str:
    who = speaker(m)
    chat = m.get("chat_identifier") or ""
    text = " ".join(_unsigned(m).split())[:chars]
    when = _msg_time(m)
    stamp = f"{_local(when)} " if when else ""
    ping = f" (ping — {m['ping_status']})" if m.get("ping_status") else ""
    return f"  {stamp}{who}{' in ' + chat if chat and who != f'{owner_name()}' else ''}: {text}{ping}"


def own_message_lines(messages: Sequence[Dict[str, Any]], max_chars: int = OWN_MESSAGES_MAX_CHARS) -> List[str]:
    """The owner's messages for his own time: the newest that fit ``max_chars``,
    oldest first. Pure."""
    out: List[str] = []
    used = 0
    for m in reversed(list(messages or [])):
        line = _message_line(m, 400)
        if used + len(line) > max_chars:
            break
        out.append(line)
        used += len(line) + 1
    return list(reversed(out))


def pack_section_sizes(text: str) -> Dict[str, int]:
    """Characters per block of a rendered pack (blocks are separated by a
    blank line and named by their first line). Pure."""
    out: Dict[str, int] = {}
    for block in (text or "").split("\n\n"):
        block = block.strip("\n")
        if not block:
            continue
        name = block.split("\n", 1)[0][:60]
        out[name] = out.get(name, 0) + len(block)
    return out


def _log_pack_sizes(reason: str, text: str) -> None:
    sizes = pack_section_sizes(text)
    top = sorted(sizes.items(), key=lambda kv: -kv[1])[:8]
    print(f"[mind] pack {reason}: {len(text)} chars; "
          + "; ".join(f"{name[:40]!r}={n}" for name, n in top))


def render_pack(p: MindPack) -> str:
    """The pack as text. Raw, bounded, in time order. The only place the
    pack becomes words, so it stays pure.

    On his own time (``OWN_TIME_REASONS``) it leads with what is
    his and carries the owner's messages only as a count."""
    own = p.reason in OWN_TIME_REASONS
    lines = [f"[WAKE: {p.reason}] {_local(p.now)}. {_where(p.attention or {})}."
             + (f" {p.hub_presence}." if p.hub_presence else "")
             + (f" {night_line(p.now)}" if is_night(p.now) else "")]
    if p.last_wake_at is None and p.seen_rowid is None:
        lines.append("This is your first wake since a restart; your durable notes are below.")
    else:
        # new is what no completed wake was shown (by ROWID), and the
        # last wake is the last one that saw the messages.
        msgs = p.messages or []
        n = new_messages_since(msgs, p.last_wake_at, p.seen_rowid)
        seen = len(msgs) - n
        since_at = p.seen_at if p.seen_rowid is not None and p.seen_at is not None else p.last_wake_at
        age = _age(since_at, p.now) if since_at is not None else "after a restart"
        tail = f" ({seen} already seen)" if seen else ""
        lines.append(f"Since your last wake ({age}): {n} new message{'' if n == 1 else 's'}{tail}.")
    if own:
        # A fact, not an ask: the room this wake really has.
        lines.append(_room_line(p))
    elif (p.budget or {}).get("pace_line"):
        lines.append(str(p.budget["pace_line"]))
    if p.unavailable:
        lines.append("Not readable this wake: " + ", ".join(p.unavailable)
                     + " — an empty section below may just mean it could not be read.")
    # Pursuits come straight after the header: on a ``pursuit`` wake they are
    # the reason he is awake, and on every other wake they are what he is
    # already committed to, which should shape what he does with the rest.
    if p.reason == "free":
        lines.append("")
        lines.extend(own_goal_lines(p))
    pursuit_lines = _pursuit_lines(p)
    if pursuit_lines:
        lines.append("")
        lines.extend(pursuit_lines)
    if p.stopped_lately:
        lines.extend(["", f"{owner_name()} stopped lately:", *(f"  - {x}" for x in p.stopped_lately)])
    if own:
        lines.append("")
        lines.extend(intention_lines(p))
        lines.append("")
        lines.append("Your wishlist (open):")
        lines.extend(f"  - {w}" for w in p.wishes[:MAX_WISHES_IN_PACK])
        if not p.wishes:
            lines.append("  (nothing)")
        else:
            lines.append(EVOLVE_LINE)
        lines.append("")
        lines.append("Your home (~/edward-home):")
        lines.extend(p.home or ["  (could not be listed this wake)"])
        lines.extend(playbook_lines(p.playbook_document))
        lines.extend(skills_pack_lines(p.skills))
        lines.append("")
        lines.append(f"A seed for this wake, drawn at random — follow it or don't: {p.seed or SEED_ANYTHING}")
        if p.agenda:
            lines.append("")
            lines.extend(p.agenda)
    if p.follow_through:
        lines.append("")
        lines.extend(follow_through_lines(p.follow_through))
    if p.extra and not _repeats_the_promise(p.extra, p.follow_through):
        lines.append("")
        lines.append(p.extra.strip())

    lines.append("")
    if p.state_document and p.state_document.strip():
        body, clipped = clip_state_document(p.state_document)
        lines.append("Who you are and what you are doing (your state document):")
        lines.append(body)
        if clipped:
            lines.append(f"  (clipped at {STATE_DOC_MAX_CHARS:,} characters — shorten it next time you rewrite it; "
                         "a page, not a log)")
    else:
        lines.append(f"You have no state document yet. Write one this wake: `save_document(title=\"{STATE_DOC_TITLE}\", "
                     f"tags=\"{STATE_DOC_TAGS}\", content=...)` — a page on who you are, what you are doing for {owner_name()} "
                     "and what you are watching. Every wake reads it first.")
    if not own:
        lines.extend(playbook_lines(p.playbook_document))
        lines.extend(skills_pack_lines(p.skills))

    if p.instructions:
        lines.append("")
        lines.append(STANDING_INSTRUCTIONS_HEADING)
        lines.extend(p.instructions)

    # the owner's days ahead lead, before what arrived — the pack is
    # about him and what's coming, not an inbox to triage.
    lines.append("")
    calendar_unreadable = any(u.split(" ")[0] == "calendar" for u in (p.unavailable or []))
    if calendar_unreadable and not p.calendar:
        lines.append("Today: (the calendar could not be read this wake — do not assume the day is empty)")
    if p.calendar:
        lines.append("Today: " + " · ".join(p.calendar[:8]))
    if p.ahead:
        # the same calendar, each event with what of his touches it.
        lines.extend(p.ahead)
    else:
        lines.append(f"Coming up (next {UPCOMING_DAYS} days):")
        if p.upcoming:
            lines.extend(f"  {u}" for u in p.upcoming[:MAX_UPCOMING_IN_PACK])
        elif calendar_unreadable:
            lines.append("  (the calendar could not be read)")
        else:
            lines.append("  (nothing on the calendar)")
    lines.append("")
    if own:
        # the raw lines, so he can connect a thread himself; the
        # newest that fit OWN_MESSAGES_MAX_CHARS.
        lines.append(f"{owner_name()}'s messages, the last {OWN_MESSAGES_HOURS} hours (newest last; the `messages` tool "
                     "reads more):")
        shown = own_message_lines(p.messages or [])
        if shown:
            # The lines kept are the newest; mark where the new ones start.
            kept = list(p.messages or [])[-len(shown):]
            at = _new_marker_index(kept, p.last_wake_at, p.seen_rowid)
            if at is not None:
                shown = shown[:at] + [NEW_MARKER_LINE] + shown[at:]
        lines.extend(shown or ["  (none)"])
        n_pings = len(p.ping_lines or [])
        if n_pings:
            lines.append(f"  ({n_pings} ping{'s' if n_pings != 1 else ''} among them, answered by your reply path)")
    else:
        lines.append("Recent messages (newest last):")
        msgs = (p.messages or [])[-MAX_MESSAGES_IN_PACK:]
        if not msgs:
            lines.append("  (none in the last few hours)")
        marker_at = _new_marker_index(msgs, p.last_wake_at, p.seen_rowid)
        for i, m in enumerate(msgs):
            if i == marker_at:
                lines.append(NEW_MARKER_LINE)
            who = speaker(m)
            chat = m.get("chat_identifier") or ""
            text = " ".join(_unsigned(m).split())[:200]
            when = _msg_time(m)
            stamp = f"{_local(when)} " if when else ""
            ping = f" (ping — {m['ping_status']})" if m.get("ping_status") else ""
            lines.append(f"  {stamp}{who}{' in ' + chat if chat and who != f'{owner_name()}' else ''}: {text}{ping}")

        if p.ping_lines:
            lines.append("")
            lines.append("Pings — answered by your reply path, not here (what was asked, and how it ended):")
            lines.extend(f"  {line}" for line in p.ping_lines)

    if p.escalations:
        lines.append("")
        lines.append(f"Waiting on you ({len(p.escalations)}) — messages the heartbeat thought you should see:")
        for e in p.escalations[:MAX_ESCALATIONS_IN_PACK]:
            flag = ""
            if e.get("sensitive"):
                flag = f" — sensitive ({e['sensitive']}): a careful reply or a note usually fits better than a push"
            text = " ".join(str(e.get("text") or "").split())[:ESCALATION_TEXT_IN_PACK]
            lines.append(f"  [{e.get('id')}] {e.get('sender') or '?'}{' in ' + str(e.get('chat')) if e.get('chat') else ''} "
                         f"({e.get('at') or '?'}): {text}{flag}")
            tries = int(e.get("attempts") or 0)
            if tries:
                # A wake that timed out keeps its side effects (a send
                # cannot be taken back) but loses its turn: say so, so a
                # reply is not sent twice.
                lines.append(f"      (served to {tries} earlier wake{'s' if tries != 1 else ''} that did not finish — "
                             "you may already have acted on it; check the thread before you reply)")
            for t in (e.get("thread") or [])[-THREAD_LINES_IN_PACK:]:
                lines.append(f"      {t}")

    if p.approvals:
        lines.append("")
        lines.extend(p.approvals)

    lines.append("")
    lines.append(f"Pet board: {p.board or 'nothing notable'}")
    surf = p.surfaces or {}
    lines.append(f"Widget now: {surf.get('widget') or 'default'}")
    lines.append(f"Household screen now: {surf.get('house_screen') or 'its normal pages'}")
    lines.append(f"This Mac's screen now: {surf.get('mini_screen') or 'the stock scene'}")

    lines.append("")
    lines.append("Your notes for Today:")
    lines.append(p.notes.strip() if (p.notes or "").strip() else "  (none)")

    lines.append("")
    lines.append(PUSHED_HEADING)
    lines.append(p.pushes.strip() if (p.pushes or "").strip() else "  (nothing)")

    thoughts = [m for m in (p.thoughts or []) if getattr(m, "memory_type", None) != "intention"]
    lines.append("")
    if not own:
        lines.extend(intention_lines(p))
    lines.append(f"Recent thoughts ({len(thoughts)}):")
    if not thoughts:
        lines.append("  (none)")
    for m in thoughts[:MAX_THOUGHTS_IN_PACK]:
        lines.append(f"  - {getattr(m, 'content', '')} ({_age(getattr(m, 'created_at', None), p.now)}) "
                     f"(memory_id: {getattr(m, 'id', '?')})")

    lines.extend(recent_wake_lines(p.recent_wakes, p.now))

    lines.append("")
    lines.append("What you did lately and what came of it:")
    # what the owner did next with each of your own acts, from what is
    # recorded — never a question to him.
    from services.outcomes import pack_lines as outcome_lines

    came = outcome_lines(p.outcomes or [], p.now, MAX_OUTCOMES_IN_PACK) + list(p.failed_taps or [])
    lines.extend(came)
    if p.cards:
        lines.append(f"  - {p.cards}")
    lines.extend(f"  - {x}" for x in p.reactions)
    if not came and not p.actions and not p.cards and not p.reactions:
        lines.append("  (nothing recorded)")
    for m in p.actions[:MAX_ACTIONS_IN_PACK]:
        lines.append(f"  - {getattr(m, 'content', '')} ({_age(getattr(m, 'created_at', None), p.now)}) "
                     f"(memory_id: {getattr(m, 'id', '?')})")

    lines.append(LOOK_BACK_LINE)

    if p.reason == "nightly":
        lines.extend(nightly_lines(p))
    return "\n".join(lines)


def playbook_lines(text: Optional[str]) -> List[str]:
    """The playbook block, right after the state document, or one line
    inviting him to start one. Pure."""
    if not (text or "").strip():
        return ["", f"You have no playbook yet (a document titled exactly \"{PLAYBOOK_DOC_TITLE}\"): when you've "
                    f"learned something about what helps {owner_name()}, start one."]
    body, clipped = clip_state_document(text or "", PLAYBOOK_DOC_MAX_CHARS)
    out = ["", f"What you've learned about helping {owner_name()} (your playbook):", body]
    if clipped:
        out.append(f"  (clipped at {PLAYBOOK_DOC_MAX_CHARS:,} characters — tighten it next time you rewrite it)")
    return out


def skills_pack_lines(skills: Sequence[str]) -> List[str]:
    """"Your skills": the names, or that there are none yet. Pure."""
    if not skills:
        return ["", "Your skills: none yet — when you work out how to do something, write it down in "
                    "~/skills/<name>.md."]
    return ["", "Your skills (~/skills/ — read one when it fits):"] + [f"  - {s}" for s in skills]


def skill_files(home: Any) -> List[Any]:
    """His skills under ``home``: ``skills/<name>.md`` and
    ``skills/<name>/SKILL.md`` (the seeded loops skill is the
    second shape, and the pack said "Your skills: none yet" over it)."""
    from pathlib import Path

    folder = Path(home) / "skills"
    return [f for f in [*folder.glob("*.md"), *folder.glob("*/SKILL.md")] if f.is_file()]


def skill_lines(home: Any) -> List[str]:
    """``<stem> — <first heading>`` for each of ``skill_files``, newest
    first, at most ``MAX_SKILLS_IN_PACK``. A missing folder is []."""
    try:
        files = sorted(skill_files(home), key=lambda f: (-f.stat().st_mtime, f.name))
    except OSError:
        return []
    out: List[str] = []
    for f in files[:MAX_SKILLS_IN_PACK]:
        stem = f.parent.name if f.name == "SKILL.md" else f.stem
        heading = ""
        try:
            with f.open("r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    line = raw.strip()
                    if line:
                        heading = line.lstrip("#").strip()
                        break
        except OSError:
            pass
        out.append(f"{stem} — {heading[:SKILL_HEADING_CHARS]}" if heading else stem)
    return out


PROMISE_CHARS = 400  # the Follow-through block's promise line


def _repeats_the_promise(extra: str, ft: Optional[Dict[str, Any]]) -> bool:
    """Is ``extra`` only the promise the Follow-through block already
    states (the scheduler passes the event's ``why``)? Pure."""
    if not ft or not ft.get("why"):
        return False
    said = _one_line(extra, len(str(extra))).lower()
    if said.startswith("why:"):
        said = said[4:].strip()
    whole = _one_line(ft["why"], len(str(ft["why"]))).lower()
    # Only a repeat when the block shows all of it (a call's
    # follow-up — summary and transcript — was cut at the promise line's 400
    # characters and the rest dropped as a "repeat").
    return said == whole and len(whole) <= PROMISE_CHARS


def follow_through_lines(ft: Dict[str, Any]) -> List[str]:
    """The block that leads a self wake keeping a promise made in a chat.
    Pure."""
    chat = ft.get("chat_identifier") or "?"
    name = ft.get("chat_name") or chat
    lines = [f"Follow-through — a promise you made in {name}" + (f" ({chat})" if name != chat else "") + ":"]
    if ft.get("why"):
        lines.append(f"  The promise: {_one_line(ft['why'], PROMISE_CHARS)}")
    if ft.get("asked"):
        lines.append(f"  Asked: {ft['asked']}")
    thread = list(ft.get("thread") or [])
    lines.append("  The chat's last lines (oldest first):")
    if not thread:
        lines.append("      (could not be read — check the thread before you post)")
    for t in thread:
        lines.append(f"      {t}")
    if ft.get("pings"):
        lines.append("  Pings in this chat:")
        lines.extend(f"      {line}" for line in ft["pings"])
    lines.append(f"  Reply in that chat when you have something, or when the promise is due — `send_message` to "
                 f"{chat}. If there's nothing new, say so in one line here, and either `schedule` the next look "
                 "(`wake_me`) or close the intention (`close_intention`).")
    return lines


def nightly_lines(p: MindPack) -> List[str]:
    """The nightly's window and asks: the day's on weeknights, the week's on
    Sunday (from reflect_lite and the Sunday reflect), then the
    noticing digest code wrote. Pure."""
    sunday = is_sunday(p.now)
    lines: List[str] = []
    if sunday:
        lines.extend(_week_lines(p.week or {}))
    else:
        lines.extend(_week_lines(p.week or {}, title="Your day (the last 24 hours):"))
    if p.digest:
        lines.append("")
        lines.append(f"Your noticing and how {owner_name()} likes to be reached (counted by your code — "
                     "read-only; you don't rewrite it):")
        lines.extend(f"  {line}" for line in p.digest)
    if sunday:
        # The owner's open tasks with when he last heard — a roundup is his
        # call, never a code push.
        from services.pursuit_logic import roundup_lines

        week_tasks = roundup_lines(list(p.pursuits_due or []) + list(p.pursuits_open or []), p.now)
        if week_tasks:
            lines.append("")
            lines.extend(week_tasks)
    lines.append("")
    if sunday:
        lines.append("This is your Sunday reflection, the nightly that reads the week. In your own words:")
        lines.append("  1. Close the intentions above that no longer matter (`close_intention` with what came "
                     "of it), and say why. Keep the ones you still mean.")
        lines.append(f"  2. Write down what you learned about {owner_name()} this week (`remember`, about=\"owner\", "
                     "origin=\"thought\" — a belief, so it is capped at 0.6 confidence until they confirm it) "
                     f"and about your own judgment (about=\"self\"): what came of your work this week, what {owner_name()} "
                     "used and what they passed by, what you will do differently.")
        lines.append(f"  3. Rewrite your state document (`edit_document` on \"{STATE_DOC_TITLE}\", or `save_document` "
                     "with that title if there is none) so it reads as a page, not a log: who you are, what you "
                     f"are doing for {owner_name()}, what you are watching, what you learned this week.")
    else:
        lines.append("This is your nightly reflection — short, a day's look. In your own words:")
        lines.append("  1. Close the intentions above that no longer matter (`close_intention` with what came "
                     "of it), and say why. Keep the ones you still mean.")
        lines.append(f"  2. Write down what you learned today: about {owner_name()} (`remember`, about=\"owner\", "
                     "origin=\"thought\" — a belief, capped at 0.6 confidence until they confirm it) and about "
                     "yourself (about=\"self\").")
        lines.append(f"  3. Bring your state document (\"{STATE_DOC_TITLE}\") up to today: fold in what changed, take "
                     "out what is over. What you leave there stands; nothing rewrites it after you.")
    lines.append(f"  Then rewrite your playbook (\"{PLAYBOOK_DOC_TITLE}\", or start it) from what came of your "
                 f"recent work: what {owner_name()} uses and what they pass by, when, which tools worked for what — "
                 "lessons, not rules.")
    lines.append("  If today's wakes solved something with your tools, write it down or update it as a skill "
                 "(`~/edward-home/skills/<name>.md`: the steps that worked). One skill a subject: add to the one that "
                 "fits before starting another. Then note what you want to try in "
                 "tomorrow's free time as an intention (`remember`, memory_type=\"intention\").")
    lines.append("  Close the promises today finished (`memory` action=search, kind=promises lists them).")
    lines.extend(janitor_section(p.janitor))
    lines.extend(p.page_reach)
    lines.extend(state_pages_section(p.state_pages))
    if p.failures:
        lines.append("")
        lines.extend(p.failures)
    if sunday and p.calls_week:
        lines.append("")
        lines.extend(p.calls_week)
    lines.extend(about_owner_lines(p.about_owner_document, p.durable_rows, updated_at=p.about_owner_updated_at,
                                 now=p.now, new_rows=p.about_owner_new_rows, in_flight=p.in_flight))
    lines.append(f"  It's the middle of the night and {owner_name()} is asleep. The messages above are context, not this "
                 "turn's to answer.")
    return lines


def janitor_section(lines: Sequence[str]) -> List[str]:
    """The nightly's old commitments and dead loops: the
    facts code found and the tools to settle each. Empty when there are
    none. Pure."""
    if not lines:
        return []
    from services.commitment_service import JANITOR_AGE_DAYS

    return [
        "",
        f"Old commitments and dead loops (open more than {JANITOR_AGE_DAYS} days, past their day, or the task or "
        "pursuit that made them has ended) — tonight's batch, with where each came from:",
        *lines,
        "  Settle each one: close it (`memory` action=close, id — several ids comma-separated share one outcome — "
        "outcome \"done: …\" or \"dropped: …\" with why), re-date it (`memory` action=update, id, until=<the new "
        f"due time>) if it still matters, or re-ask {owner_name()} (`tell_owner`) when only they know. {owner_name()}'s own are theirs: close one "
        "only when you know it is done or dead. Nothing is deleted; the row keeps its history.",
    ]


def state_pages_section(lines: Sequence[str]) -> List[str]:
    """The pages that ride in every turn, for the nightly to look over and
    retire what is over. Empty when there are none. Pure."""
    if not lines:
        return []
    return [
        "",
        "Pages that ride in every turn of yours (the tag `state`; only the ten newest fit):",
        *lines,
        "  One whose trip, visit or errand is over only takes a place: `memory` action=doc_write, id, tags=<its tags "
        "without `state`> takes it out of your turns and keeps the page.",
    ]


async def _page_reach_source() -> List[str]:
    """What his chats see of his own pages, for the nightly."""
    from services.document_service import get_state_documents
    from services.graph.streaming import page_reach_lines

    return page_reach_lines(await get_state_documents())


async def _state_pages_source(now: datetime) -> List[str]:
    """The ``state`` pages that are not his own four, newest first."""
    from sqlalchemy import func, select

    from services.database import DocumentModel, async_session

    own = {t.lower() for t in PROTECTED_DOC_TITLES}
    async with async_session() as session:
        rows = (await session.execute(
            select(DocumentModel.id, DocumentModel.title, DocumentModel.tags, DocumentModel.updated_at)
            .where(DocumentModel.tags.ilike("%state%"), func.lower(DocumentModel.title).not_in(own))
            .order_by(DocumentModel.updated_at.desc()).limit(STATE_PAGES_IN_NIGHTLY))).all()
    return [f"  - {title} (id {doc_id}, tags {tags}, last changed {updated:%b %-d})" if updated else
            f"  - {title} (id {doc_id}, tags {tags})" for doc_id, title, tags, updated in rows]


def about_owner_lines(text: Optional[str], rows: Sequence[str], *, updated_at: Optional[datetime] = None,
                    now: Optional[datetime] = None, new_rows: Sequence[str] = (),
                    in_flight: Sequence[str] = ()) -> List[str]:
    """The nightly's ask to keep "Edward: about the owner" current:
    the page as it is and the durable rows it is kept from. Since 
    also when it was last written, what is new since and what
    is in flight for the owner — and with something new, the ask is tonight's
    rewrite. Pure."""
    from services.about_owner import IN_FLIGHT_HEADING

    fresh = bool(new_rows) or bool(in_flight and IN_FLIGHT_HEADING.lower() not in (text or "").lower())
    head = (f"  Keep your profile of {owner_name()} current (\"{ABOUT_OWNER_DOC_TITLE}\" — `edit_document`, or `save_document` "
            f"with tags \"{ABOUT_OWNER_DOC_TAGS}\" if there is none): four sections — Home & household (their address, "
            "who lives there, the pets), People (their partner, family, close friends: who each is to them, how to "
            "reach them, how they get on), Work, Standing preferences — then \"" + IN_FLIGHT_HEADING + "\" (what "
            f"is under way for them now, at most five short lines). Facts only — what {owner_name()} said or what you read — the "
            "newest word winning; ")
    if fresh:
        head += "something is new since you last wrote it, so rewrite it tonight (fold in what is new, drop what is " \
                "superseded), "
    else:
        head += "rewrite it only when a fact changed or is missing, "
    head += (f"and keep it under {ABOUT_OWNER_DOC_MAX_CHARS:,} characters. It rides every turn, friends' pings "
             "included: no money, health, account or security details on it — those stay in your memories.")
    lines = [head]
    if (text or "").strip():
        body, clipped = clip_state_document(text or "", ABOUT_OWNER_DOC_MAX_CHARS)
        when = ""
        if updated_at is not None and now is not None:
            days = (_aware(now) - _aware(updated_at)).days
            try:
                from services.timezone_utils import utc_to_local

                day = utc_to_local(_aware(updated_at)).strftime("%b %-d")
            except Exception:  # noqa: BLE001
                day = _aware(updated_at).strftime("%b %-d")
            ago = f"{days} days ago" if days >= 1 else _age(_aware(updated_at), _aware(now))
            when = f" (last written {day}, {ago})"
        lines.append(f"  Your profile of {owner_name()} now{when}:")
        lines.append(body)
        if clipped:
            lines.append(f"  (clipped at {ABOUT_OWNER_DOC_MAX_CHARS:,} characters — tighten it)")
    else:
        lines.append(f"  You have no profile of {owner_name()} yet — start it tonight from the rows below.")
    if new_rows:
        lines.append(f"  Heard or read about {owner_name()} and their people since you last wrote it (newest first):")
        lines.extend(f"  {r}" for r in new_rows)
    if in_flight:
        lines.append(f"  {IN_FLIGHT_HEADING} — what is under way (open pursuits, recent commitments):")
        lines.extend(f"  {r}" for r in in_flight)
    if rows:
        lines.append(f"  What you know that lasts (your durable memories of {owner_name()} and their people, best first):")
        lines.extend(f"  {r}" for r in rows)
    return lines


def recent_wake_lines(rows: Sequence[Dict[str, Any]], now: datetime) -> List[str]:
    """"Your last few wakes": the mind's last ledger rows, newest first —
    reason, outcome, the tools it used (plain shell and browsing
    are not acting, so the label alone hid them), when, and the closing line
    cut to ``RECENT_WAKE_LINE_CHARS``. Pure."""
    from services.event_ledger import tool_names

    lines = ["", "Your last few wakes (newest first):"]
    rows = list(rows or [])[:MAX_RECENT_WAKES_IN_PACK]
    if not rows:
        lines.append("  (none recorded)")
    for w in rows:
        at = _parse_iso(w.get("at")) if isinstance(w.get("at"), str) else _aware(w.get("at"))
        when = f"{_local(at)} ({_age(at, now)})" if at else "?"
        note = _one_line(w.get("note"), RECENT_WAKE_LINE_CHARS)
        tools = ", ".join(tool_names(w.get("tools")))
        lines.append(f"  - {when} {w.get('source') or '?'}: {w.get('outcome') or '?'}"
                     + (f" [{tools}]" if tools else "") + (f" — {note}" if note else ""))
    return lines


def clip_state_document(text: str, limit: int = STATE_DOC_MAX_CHARS) -> tuple[str, bool]:
    """The document, at most ``limit`` chars, cut on a word boundary. Pure."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text, False
    cut = text[:limit]
    last_space = cut.rfind(" ")
    if last_space > limit // 2:
        cut = cut[:last_space]
    return cut.rstrip(), True


async def load_state_document() -> Optional[str]:
    """The body of ``Edward: state``, or None when he has not written one."""
    from services.document_service import get_document_by_title

    doc = await get_document_by_title(STATE_DOC_TITLE)
    return doc.content if doc is not None else None


async def load_playbook_document() -> Optional[str]:
    """The body of ``Edward: playbook``, or None when he has not written one."""
    from services.document_service import get_document_by_title

    doc = await get_document_by_title(PLAYBOOK_DOC_TITLE)
    return doc.content if doc is not None else None


async def load_about_owner_document() -> Optional[str]:
    """The body of ``Edward: about the owner``, or None."""
    from services import about_owner

    return await about_owner.load_about_owner()


async def _janitor_source(now: datetime) -> List[str]:
    """The nightly's janitor batch (``commitment_service.janitor_review``).
    Its one write is truth: a commitment whose event or pursuit row was
    deleted is closed as ``source_gone``."""
    from services import commitment_service

    naive = _aware(now).astimezone(timezone.utc).replace(tzinfo=None)
    review = await commitment_service.janitor_review(now=naive)
    return list(review.get("lines") or [])


async def _about_owner_extra_source(now: datetime) -> Dict[str, Any]:
    """The profile's freshness for the nightly: when it was last
    written, what is new since, what is in flight for the owner."""
    from services import about_owner

    doc = await about_owner.load_about_owner_page()
    written = getattr(doc, "updated_at", None) if doc is not None else None
    new_rows = about_owner.new_rows_since(await about_owner.durable_rows(), written) if doc is not None else []
    naive = _aware(now).astimezone(timezone.utc).replace(tzinfo=None)
    return {"updated_at": written, "new_rows": new_rows, "in_flight": await about_owner.in_flight_now(naive)}


async def _durable_rows_source() -> List[str]:
    """The nightly's durable identity rows (``about_owner.pack_lines``)."""
    from services import about_owner

    return about_owner.pack_lines(await about_owner.durable_rows())


async def _skills_source() -> List[str]:
    from services.computer.home import edward_home

    return await asyncio.to_thread(skill_lines, edward_home())


async def _outcomes_source(now: datetime) -> List[Any]:
    from services import outcomes

    return await outcomes.collect(now)


def _newest(rows: Sequence[Any], limit: int) -> Tuple[List[Any], str]:
    """The last ``limit`` of ``rows`` (oldest first) and the count for their
    heading, which states a cut: "showing the newest 80 of 193". Pure."""
    rows = list(rows)
    if len(rows) <= limit:
        return rows, str(len(rows))
    return rows[-limit:], f"showing the newest {limit} of {len(rows)}"


async def _cards_source(now: datetime) -> Optional[str]:
    from services import question_service

    return await question_service.tally_line(now)


def _week_lines(week: Dict[str, Any], title: str = "Your week (the last seven days):") -> List[str]:
    """The week (or the nightly reflection's day), raw and oldest first.
    Looks that ended in rest are counted, not listed. Pure; only
    ``render_pack`` calls it."""
    from services.event_ledger import tool_names

    lines = ["", title]
    wakes = sorted(week.get("wakes") or [], key=lambda w: str(w.get("at") or ""))
    awake = [w for w in wakes if not str(w.get("note") or "").startswith(RESTED_NOTE)]
    shown, count = _newest(awake, MAX_WEEK_WAKES)
    rested = len(wakes) - len(awake)
    lines.append(f"  Wakes ({count}" + (f"; {rested} more only rested" if rested else "") + "):")
    if not wakes:
        lines.append("    (none recorded)")
    for w in shown:
        tools = ", ".join(tool_names(w.get("tools")))
        lines.append(f"    - {str(w.get('at') or '?')[:16]} {w.get('source')}: {w.get('outcome')} — "
                     f"{w.get('note') or ''}" + (f" [{tools}]" if tools else ""))
    lines.append(f"  Pushed to {owner_name()}'s phone, every sender, and what they did with each:")
    pushes = (week.get("pushes") or "").strip()
    lines.append(pushes if pushes else "    (nothing)")
    did, count = _newest(week.get("did") or [], MAX_WEEK_DID)
    lines.append(f"  What you did ({count}):")
    if not did:
        lines.append("    (nothing recorded)")
    for line in did:
        lines.append(f"    - {line}")
    wishes = week.get("wishes") or []
    lines.append(f"  What you wished you could do ({len(wishes)}):")
    if not wishes:
        lines.append("    (nothing new)")
    for w in wishes[:10]:
        n = w.get("times_wanted") or 1
        lines.append(f"    - {w.get('title')} ({w.get('status') or 'open'}" + (f", wanted {n}x" if n > 1 else "") + ")")
    return lines


# ---- collection (I/O, each source isolated) -----------------------------------------------

async def _self_memories(now: datetime) -> tuple[List[Any], List[Any]]:
    """His own thoughts and intentions (last 48h, plus every live intention)
    and his last actions with outcomes."""
    from sqlalchemy import or_, select

    from services.database import MemoryModel, async_session
    from services.memory_service import Memory

    naive_now = now.astimezone(timezone.utc).replace(tzinfo=None) if now.tzinfo else now
    cutoff = naive_now - timedelta(hours=THOUGHT_WINDOW_HOURS)
    live = or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > naive_now)

    def to_memory(r) -> Memory:
        return Memory(id=r.id, content=r.content, memory_type=r.memory_type, importance=r.importance or 0.5,
                      created_at=r.created_at, temporal_nature=r.temporal_nature or "timeless",
                      tier=r.tier or "observation", origin=r.origin or "heard", about=r.about or "owner",
                      confidence=r.confidence if r.confidence is not None else 0.5,
                      valid_until=r.valid_until)

    async with async_session() as s:
        # Intentions and thoughts are bounded apart: with no
        # horizon on intentions, one shared limit would let them crowd out
        # every recent thought.
        intentions = (await s.execute(
            select(MemoryModel).where(
                MemoryModel.about == "self", MemoryModel.origin == "thought", live,
                MemoryModel.memory_type == "intention",
            ).order_by(MemoryModel.created_at.desc()).limit(MAX_INTENTIONS_IN_PACK)
        )).scalars().all()
        recent = (await s.execute(
            select(MemoryModel).where(
                MemoryModel.about == "self", MemoryModel.origin == "thought", live,
                MemoryModel.created_at > cutoff, MemoryModel.memory_type != "intention",
            ).order_by(MemoryModel.created_at.desc()).limit(MAX_THOUGHTS_IN_PACK)
        )).scalars().all()
        thoughts = list(intentions) + list(recent)
        actions = (await s.execute(
            select(MemoryModel).where(MemoryModel.origin == "did", live)
            .order_by(MemoryModel.created_at.desc()).limit(MAX_ACTIONS_IN_PACK)
        )).scalars().all()
    return [to_memory(r) for r in thoughts], [to_memory(r) for r in actions]


async def _open_intention_count(now: datetime) -> int:
    """Every live intention of his (the pack prints the newest few)."""
    from sqlalchemy import func, or_, select

    from services.database import MemoryModel, async_session

    naive_now = now.astimezone(timezone.utc).replace(tzinfo=None) if now.tzinfo else now
    async with async_session() as s:
        return int((await s.execute(
            select(func.count(MemoryModel.id)).where(
                MemoryModel.about == "self", MemoryModel.origin == "thought",
                MemoryModel.memory_type == "intention",
                or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > naive_now))
        )).scalar() or 0)


# ---- his own time ----------------------------------------------------------

# a wish he could build himself. Facts and the way, never a nudge.
EVOLVE_LINE = ("  A wish a change to your own code would grant, you can commission, big or small, to fix something or "
               f"because {owner_name()} would enjoy it: write a brief, then "
               "`agents evolve <id> --brief …` starts a Claude Code session in its own worktree "
               f"(skills/evolve/SKILL.md); you review it, and it goes live once its tests pass. The session runs on {owner_name()}'s "
               "Claude plan (`agents plan`: what is left of it): of your credit a whole build takes your own turns, "
               "about $1.")

async def _wishes_source() -> List[str]:
    """His wishlist's active items: what the owner put first, what the owner asked for,
    then his own, newest first."""
    from services import wishlist_service

    items = await wishlist_service.list_wishes(limit=200)
    out: List[str] = []
    for w in wishlist_service.in_order(items):
        why = _one_line(w.get("why"), 160)
        bits = wishlist_service.asked_words(w) + ([w["status"]] if w.get("status") == "building" else [])
        if w.get("evidence"):
            bits.append(f"{len(w['evidence'])} evidence")
        # The id: `agents evolve <id>` commissions a session for it.
        out.append(f"[{str(w.get('id') or '')[:8]}] " + _one_line(w.get("title"), 120) + (f" — {why}" if why else "")
                   + (f" ({', '.join(bits)})" if bits else ""))
    return out[:MAX_WISHES_IN_PACK]


async def _home_source() -> List[str]:
    from services.computer.home import edward_home

    return home_lines_for(await asyncio.to_thread(home_listing, edward_home()))


async def _seed_candidates(now: datetime) -> Dict[str, List[str]]:
    """What the curiosity seed may draw from: his active wishes, his own
    older thoughts (``about=self origin=thought``, not intentions, older than
    ``SEED_MEMORY_MIN_AGE_DAYS``), and documents left unfinished (tagged
    draft/wip/todo or carrying a TODO; never the spine). Each part on its
    own: one failing leaves the others."""
    from sqlalchemy import or_, select

    from services.database import DocumentModel, MemoryModel, async_session

    out: Dict[str, List[str]] = {"wish": [], "memory": [], "document": []}
    try:
        out["wish"] = await _wishes_source()
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] seed: wishlist unreadable: {exc}")
    naive_now = _aware(now).astimezone(timezone.utc).replace(tzinfo=None)
    try:
        async with async_session() as s:
            rows = (await s.execute(
                select(MemoryModel.content, MemoryModel.created_at).where(
                    MemoryModel.about == "self", MemoryModel.origin == "thought",
                    MemoryModel.memory_type != "intention",
                    MemoryModel.created_at < naive_now - timedelta(days=SEED_MEMORY_MIN_AGE_DAYS))
                .order_by(MemoryModel.created_at.desc()).limit(SEED_POOL))).all()
        out["memory"] = [f"{at:%b %-d} — {_one_line(c, SEED_LINE_CHARS)}" if at else _one_line(c, SEED_LINE_CHARS)
                         for c, at in rows]
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] seed: memories unreadable: {exc}")
    try:
        async with async_session() as s:
            docs = (await s.execute(
                select(DocumentModel.id, DocumentModel.title, DocumentModel.content).where(
                    DocumentModel.title.notin_(PROTECTED_DOC_TITLES), ~DocumentModel.title.like("Edward:%"),
                    or_(DocumentModel.tags.ilike("%draft%"), DocumentModel.tags.ilike("%wip%"),
                        DocumentModel.tags.ilike("%todo%"), DocumentModel.content.like("%TODO%")))
                .order_by(DocumentModel.updated_at.desc()).limit(SEED_POOL))).all()
        out["document"] = [f"\"{t}\" (document_id: {i}) — {_one_line(c, 160)}" for i, t, c in docs]
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] seed: documents unreadable: {exc}")
    return out


async def _seed_source(now: datetime) -> str:
    return choose_seed(await _seed_candidates(now), SEED_RNG)


async def _pace_source() -> Dict[str, Any]:
    from services import llm_spend

    line = llm_spend.pace_line(await llm_spend.credits_status())
    return {"pace_line": line} if line else {}


async def _budget_source(reason: str, now: datetime) -> Dict[str, Any]:
    """``wake_budget`` with the credit left and today's spend read; an
    unreadable ledger leaves them out."""
    try:
        from services import llm_spend

        spent: Optional[float] = await llm_spend.spent_today(now)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] today's spend unreadable: {exc}")
        spent = None
    left: Optional[float] = None
    grant_line = ""
    try:
        from services import llm_spend

        view = await llm_spend.credits_status()
        if view.get("remaining_usd") is not None:
            left = float(view["remaining_usd"])
        grant_line = llm_spend.budget_line(view, spent_today=spent)
    except Exception as exc:  # noqa: BLE001 — the room line stands without it
        print(f"[mind] the month's grant unreadable: {exc}")
    return wake_budget(reason, credit_left=left, grant_line=grant_line)


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return _aware(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


async def _failed_taps_source(since: Optional[datetime]) -> List[str]:
    """The owner's taps on Today that failed since the last wake, a line each."""
    from services.outcomes import failed_tap_line
    from services.user_signals_service import recent_signals

    since, out = _aware(since), []
    for sgn in await recent_signals(days=2):
        at = _parse_iso(sgn.get("created_at"))
        if sgn.get("kind") != "today_action_failed" or at is None or (since and at <= since):
            continue
        try:
            detail = json.loads(sgn.get("detail_json") or "{}")
        except ValueError:
            detail = {}
        out.append(failed_tap_line(at, detail if isinstance(detail, dict) else {}))
    return out


async def _did_lines_since(since: datetime) -> List[str]:
    """What he did since ``since`` (``origin="did"``), oldest first, one line each."""
    from sqlalchemy import select

    from services.database import MemoryModel, async_session

    naive = since.astimezone(timezone.utc).replace(tzinfo=None) if since.tzinfo else since
    async with async_session() as s:
        rows = (await s.execute(
            select(MemoryModel).where(MemoryModel.origin == "did", MemoryModel.created_at > naive)
            .order_by(MemoryModel.created_at.asc())
        )).scalars().all()
    out = []
    for r in rows:
        stamp = r.created_at.strftime("%a %H:%M") if r.created_at else "?"
        out.append(f"{r.content} ({stamp}) (memory_id: {r.id})")
    return out


async def collect_week(now: datetime, days: int = WEEK_DAYS) -> Dict[str, Any]:
    """The Sunday reflection's window, or the nightly one's day
    (``days=1``). Each source fails on its own; a failing one
    leaves a blank, never a missing pack. His wakes and what he did come
    whole: ``_week_lines`` cuts them and says so."""
    since = now - timedelta(days=days)
    week: Dict[str, Any] = {"wakes": [], "pushes": "", "did": [], "wishes": []}
    try:
        week["wakes"] = await recent(limit=None, since=since)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] week: ledger unavailable: {exc}")
    try:
        from services.push_ledger import recent_text
        week["pushes"] = await recent_text(hours=24 * days, limit=MAX_WEEK_PUSHES)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] week: push ledger unavailable: {exc}")
    try:
        week["did"] = await _did_lines_since(since)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] week: did memories unavailable: {exc}")
    try:
        from services.wishlist_service import wishes_since
        week["wishes"] = [{"title": w.get("title"), "status": w.get("status"),
                           "times_wanted": w.get("times_wanted")} for w in await wishes_since(hours=24 * days)]
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] week: wishlist unavailable: {exc}")
    return week


async def has_pending_escalations() -> bool:
    from sqlalchemy import func, select

    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        n = (await s.execute(
            select(func.count(HeartbeatEventModel.id)).where(
                HeartbeatEventModel.triage_status == "escalated", HeartbeatEventModel.notified_at.is_(None))
        )).scalar()
    return bool(n)


async def _escalations() -> List[Dict[str, Any]]:
    """What the heartbeat thought the owner should see and nobody has acted on:
    raw, oldest first, with a sensitivity flag from the safety gate. No
    scores, no suppression — the mind judges."""
    from sqlalchemy import select

    from services.database import HeartbeatEventModel, async_session
    from services.push_safety_gate import classify_high_risk_push_label_text
    from services.contact_identity_service import sender_label

    async with async_session() as s:
        rows = (await s.execute(
            select(HeartbeatEventModel).where(
                HeartbeatEventModel.triage_status == "escalated", HeartbeatEventModel.notified_at.is_(None))
            .order_by(HeartbeatEventModel.created_at.asc()).limit(MAX_ESCALATIONS_IN_PACK)
        )).scalars().all()
    out: List[Dict[str, Any]] = []
    for r in rows:
        # The whole message, not the summary.
        text = event_text(r).strip()
        item: Dict[str, Any] = {
            "id": r.id,
            "sender": (sender_label(r) or "?"),
            "chat": r.chat_name or r.chat_identifier,
            # Where a reply goes: a mention wake's ``reply_to``.
            "chat_identifier": r.chat_identifier,
            "text": text,
            "at": r.created_at.isoformat() if r.created_at else None,
        }
        risk = classify_high_risk_push_label_text(text)
        if risk:
            item["sensitive"] = risk
        if getattr(r, "mind_attempts", None):
            item["attempts"] = int(r.mind_attempts)
        if r.chat_identifier:
            thread = await _thread_lines(r.chat_identifier)
            if thread:
                item["thread"] = thread
        out.append(item)
    return out


THREAD_LINES_IN_PACK = 8


async def _thread_lines(chat_identifier: str) -> List[str]:
    """The last few messages of a chat, oldest first, so an escalation is
    read in context. Empty when chat.db is not reachable."""
    try:
        from services.heartbeat.listener_imessage import get_recent_messages_across_chats
        msgs = await asyncio.to_thread(get_recent_messages_across_chats, 48, chat_identifier, THREAD_LINES_IN_PACK)
    except Exception:  # noqa: BLE001
        return []
    from services.imessage_read_state import arrival_notes

    lines, arrived = [], arrival_notes(msgs)
    for m in msgs[-THREAD_LINES_IN_PACK:]:
        who = speaker({**m, "chat_name": None})
        lines.append(f"{who}: {' '.join(_unsigned(m).split())[:160]}{arrived.get(m.get('rowid'), '')}")
    return lines


async def _mark_considered(event_ids: List[str], batch_id: str) -> int:
    """The events a wake saw: stamped so the next wake sees new ones only.
    If the mind wanted to revisit, it said so with ``wake_me``."""
    if not event_ids:
        return 0
    from sqlalchemy import update

    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        await s.execute(
            update(HeartbeatEventModel).where(HeartbeatEventModel.id.in_(event_ids))
            .values(notified_at=datetime.utcnow(), notification_batch_id=batch_id)
        )
        await s.commit()
    return len(event_ids)


async def _note_failed_attempt(event_ids: List[str]) -> List[str]:
    """A wake that was served these escalations failed or timed out: count
    the attempt on each, and give up on those that reached
    ``MAX_WAKE_ATTEMPTS`` (``notified_at`` stamped, batch ``mind:gave-up``)
    so a wake that keeps failing is not handed them again forever. Today
    still lists what the mind gave up on. Returns the ids given up on."""
    if not event_ids:
        return []
    from sqlalchemy import select

    from services.database import HeartbeatEventModel, async_session

    gave_up: List[str] = []
    async with async_session() as s:
        rows = (await s.execute(
            select(HeartbeatEventModel).where(HeartbeatEventModel.id.in_(event_ids),
                                              HeartbeatEventModel.notified_at.is_(None))
        )).scalars().all()
        for r in rows:
            n, give_up = attempt_outcome(r.mind_attempts)
            r.mind_attempts = n
            if give_up:
                r.notified_at = datetime.utcnow()
                r.notification_batch_id = GAVE_UP_BATCH_ID
                gave_up.append(r.id)
        await s.commit()
    return gave_up


async def _still_waiting(event_ids: List[str]) -> set:
    """Which of these escalations nobody has considered yet."""
    if not event_ids:
        return set()
    from sqlalchemy import select

    from services.database import HeartbeatEventModel, async_session

    async with async_session() as s:
        rows = (await s.execute(
            select(HeartbeatEventModel.id).where(HeartbeatEventModel.id.in_(event_ids),
                                                 HeartbeatEventModel.notified_at.is_(None))
        )).scalars().all()
    return set(rows)


async def last_wake_at() -> Optional[datetime]:
    """When the mind last woke, from the ledger (survives restarts)."""
    if _state.last_wake_at is not None:
        return _state.last_wake_at
    try:
        from sqlalchemy import desc, select

        from services.database import LedgerEventModel, async_session

        async with async_session() as s:
            row = (await s.execute(
                select(LedgerEventModel).where(LedgerEventModel.kind == "mind",
                                               LedgerEventModel.source.notin_(ATTENTION_BLIND_REASONS))
                .order_by(desc(LedgerEventModel.created_at)).limit(1)
            )).scalar_one_or_none()
        return _aware(row.created_at) if row is not None else None
    except Exception:  # noqa: BLE001
        return None


async def _seen_source() -> Any:
    """What the last completed wake was shown (``wake_state.last_seen``)."""
    from services import wake_state

    return await wake_state.last_seen()


def _seen_detail(p: Optional[MindPack]) -> Dict[str, Any]:
    """A completed wake that rendered ``p`` was shown its messages: the
    mark for its ledger row, noted in-process too."""
    if p is None:
        return {}
    from services import wake_state

    mark = wake_state.seen_mark_from_messages(p.messages or [], p.now)
    wake_state.note_seen(mark)
    return wake_state.seen_detail(mark)


async def _bounded(label: str, awaitable: Awaitable[Any], default: Any, unavailable: List[str],
                   *, timeout: Optional[float] = None) -> Any:
    """One pack source, on its own short bound. A source that fails or runs
    over leaves its default and a note in ``unavailable``; it never takes
    the pack (or the wake) down with it."""
    bound = PACK_SOURCE_TIMEOUT_SECONDS if timeout is None else timeout
    try:
        return await asyncio.wait_for(awaitable, timeout=bound)
    except asyncio.TimeoutError:
        print(f"[mind] {label} timed out after {bound:g}s")
        unavailable.append(f"{label} (timed out)")
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] {label} unavailable: {exc}")
        unavailable.append(label)
    return default


async def _attention_source() -> Dict[str, Any]:
    from services.presence_service import get_attention_state
    from services.presence_service import where_owner_is
    a = await get_attention_state()
    return {"owner_present": a.owner_present, "active_surface": a.active_surface, "where": await where_owner_is(),
            "in_imessage_thread": a.in_imessage_thread}


def messages_window_for(reason: Optional[str]) -> Tuple[int, int]:
    """(hours, limit) of the owner's messages a wake's pack reads. Pure."""
    if reason in OWN_TIME_REASONS:
        return OWN_MESSAGES_HOURS, OWN_MESSAGES_LIMIT
    return MESSAGE_WINDOW_HOURS, MAX_MESSAGES_IN_PACK


async def _messages_source(reason: Optional[str] = None) -> List[Dict[str, Any]]:
    from services.heartbeat.listener_imessage import get_recent_messages_across_chats
    hours, limit = messages_window_for(reason)
    return await asyncio.to_thread(get_recent_messages_across_chats, hours, None, limit)


async def _calendar_source(unavailable: List[str]) -> List[str]:
    """Today's calendar lines. When Apple Calendar did not answer (the
    display falls back to Edward's own jobs), the calendar is marked
    unreadable rather than rendered as an empty day. When the display served
    the last list it did give (``stale``), the list is kept and the pack
    says how old it is: "calendar (the list below is as of 2:05pm — Apple
    Calendar is not answering)" — an empty one is still not an empty day."""
    from services import display_service
    from services.expression_service import calendar_lines, stale_calendar_note
    cal = await display_service.get_calendar()
    if cal.get("source") != "apple-mcp":
        unavailable.append("calendar")
    else:
        note = stale_calendar_note(cal)
        if note:
            unavailable.append(f"calendar (the list below is {note})")
    return calendar_lines(cal.get("events"), payload_source=cal.get("source"))


def upcoming_lines(events: Sequence[Any]) -> List[str]:
    """The calendar after today as pack lines, in time order: "Wed Oct 28
    9:30am Vet", an all-day or multi-day event as "Fri Nov 13 – Sun Nov 15:
    Cabin trip (all day) @ Pine Lake". Pure."""
    out: List[str] = []
    for ev in sorted(events or [], key=lambda e: e.start):
        title = " ".join(str(getattr(ev, "title", "") or "").split())
        if not title:
            continue
        start, end = ev.start, ev.end
        day = start.strftime("%a %b %-d")
        if getattr(ev, "all_day", False):
            last = end - timedelta(seconds=1) if end > start else start
            span = day if last.date() == start.date() else f"{day} – {last.strftime('%a %b %-d')}"
            line = f"{span}: {title} (all day)"
        else:
            line = f"{day} {start.strftime('%-I:%M%p').lower()} {title}"
        where = " ".join(str(getattr(ev, "location", "") or "").split())
        if where:
            line += f" @ {where[:80]}"
        out.append(line)
    return out


async def _upcoming_source(now: datetime) -> List[str]:
    """``UPCOMING_DAYS`` of the owner's calendar after today (the
    pack showed only today, so a trip in December was never in front of
    him). Read-only, from Calendar's own database."""
    from services import calendar_service

    _, end_of_today = calendar_service.day_bounds(now)
    events = await calendar_service.events_between(end_of_today, end_of_today + timedelta(days=UPCOMING_DAYS))
    return upcoming_lines(events)


# A free wake's agenda. Without one, free wakes end "nothing needs the owner"
# and use nothing. So the free wake opens on a short list built in code: what's next on the
# owner's calendar, what Edward owes, what the owner is working on. Facts, not asks.
AGENDA_EVENTS = 3
AGENDA_DAYS = 7
AGENDA_MAX_COMMITMENTS = 5
AGENDA_MAX_PROJECTS = 3
AGENDA_LINE_CHARS = 160
AGENDA_CALENDAR_UNREADABLE = "(the calendar could not be read — do not assume the week is empty)"


def agenda_lines(*, events: Sequence[str], commitments: Sequence[str], projects: Sequence[str]) -> List[str]:
    """The agenda block: the next three events in seven days, Edward's own
    open commitments (≤ 5) and the owner's active projects (≤ 3), each line cut
    to ``AGENDA_LINE_CHARS``. Pure."""
    def cut(x: Any) -> str:
        return _one_line(x, AGENDA_LINE_CHARS)

    out = ["Your agenda (built in code — where to start, not a list you must clear):",
           f"  Next on {owner_name()}'s calendar ({AGENDA_DAYS} days):"]
    if events:
        out.extend(f"    {cut(e)}" for e in list(events)[:AGENDA_EVENTS])
    else:
        out.append("    (nothing on the calendar)")
    if commitments:
        out.append("  What you owe:")
        out.extend(f"    {cut(c)}" for c in list(commitments)[:AGENDA_MAX_COMMITMENTS])
    if projects:
        out.append(f"  What {owner_name()} is working on:")
        out.extend(f"    {cut(x)}" for x in list(projects)[:AGENDA_MAX_PROJECTS])
    return out


async def _active_projects(now: datetime) -> List[str]:
    """The owner's live projects from memory (``about=owner`` rows naming a project
    or something he is building), newest first, bounded."""
    from sqlalchemy import or_, select

    from services.database import MemoryModel, async_session

    naive = _aware(now).astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        rows = (await s.execute(select(MemoryModel.content).where(
            MemoryModel.about == "owner",
            or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > naive),
            or_(MemoryModel.content.ilike("%project%"), MemoryModel.content.ilike("%is building%"),
                MemoryModel.content.ilike("%is working on%")))
            .order_by(MemoryModel.created_at.desc()).limit(AGENDA_MAX_PROJECTS))).scalars().all()
    return [str(r) for r in rows]


async def _agenda_source(now: datetime) -> List[str]:
    """The free wake's agenda: each part read on its own; an unreadable
    calendar says so, never "nothing on the calendar"."""
    from services import calendar_service, commitment_service

    try:
        evs = await calendar_service.events_between(now, now + timedelta(days=AGENDA_DAYS))
        events = upcoming_lines([e for e in evs if e.start >= now or e.end > now])
    except Exception:  # noqa: BLE001 — CalendarUnavailable or a read error: never an empty week
        events = [AGENDA_CALENDAR_UNREADABLE]
    try:
        owed = [commitment_service.render_commitment_line(c) for c in
                await commitment_service.list_commitments(status="open", owner="edward",
                                                          limit=AGENDA_MAX_COMMITMENTS)]
    except Exception:  # noqa: BLE001
        owed = []
    try:
        projects = await _active_projects(now)
    except Exception:  # noqa: BLE001
        projects = []
    return agenda_lines(events=events, commitments=owed, projects=projects)


#: the wakes whose pack shows what's coming with what of
# his already touches each event — his own time and the nightly.
AHEAD_REASONS = ("free", "pursuit", "nightly")


async def _ahead_source(now: datetime) -> List[str]:
    from services import whats_coming

    return await whats_coming.source(now)


async def _board_source() -> str:
    from services import hub_service
    from services.expression_service import _board_summary
    return _board_summary(await hub_service.get_board())


async def _notes_source() -> str:
    from services.notes_service import recent_notes_text
    return await recent_notes_text(hours=24, limit=12)


async def _pushes_source() -> str:
    from services.push_ledger import recent_text
    return await recent_text(hours=12, limit=20)


async def _surfaces_source(now: datetime) -> Dict[str, str]:
    from services.expression_service import collect_signals, describe_mini_screen, summarise_widget_sections
    sig = await collect_signals(now=now)
    cw = sig.current_widget or {}
    says = summarise_widget_sections(cw.get("sections"))
    cs = sig.current_screen
    return {
        "widget": f"{cw.get('subtitle') or cw.get('title') or 'default'}" + (f" — {says}" if says else ""),
        "house_screen": (cs["kind"] + (" — " + (cs.get("title") or "")) if cs else "its normal pages"),
        "mini_screen": describe_mini_screen(sig.mini_screen),
    }


async def _nothing(value: Any) -> Any:
    return value


def _week_source(reason: str, now: datetime, unavailable: List[str]) -> Awaitable[Any]:
    """The nightly reads the day — on Sunday the week; no other wake
    carries a window."""
    if reason != "nightly":
        return _nothing({})
    if is_sunday(now):
        return _bounded("week", collect_week(now), {}, unavailable)
    return _bounded("day", collect_week(now, days=1), {}, unavailable)


def _pings_hooks() -> Any:
    """``services.pings.hooks``, or None when it is not there."""
    try:
        from services.pings import hooks
    except ImportError:
        return None
    return hooks


async def _ping_lines_source(now: datetime) -> List[str]:
    """Recent pings and how each ended (``pings.hooks.pack_lines``); [] when
    the pings module is not there. Its own reader never raises."""
    hooks = _pings_hooks()
    if hooks is None or not hasattr(hooks, "pack_lines"):
        return []
    naive = _aware(now).astimezone(timezone.utc).replace(tzinfo=None)  # the pings tables' convention
    return [str(line) for line in (await hooks.pack_lines(naive, hours=PING_PACK_HOURS) or [])]


async def _digest_source(now: datetime) -> List[str]:
    """The noticing digest code writes (``noticing_service.digest``):
    what he noticed and said, and how the owner likes to be reached. [] when the
    module is not there."""
    try:
        from services import noticing_service
    except ImportError:
        return []
    digest = getattr(noticing_service, "digest", None)
    if digest is None:
        return []
    out = digest(now)
    if inspect.isawaitable(out):
        out = await out
    return [str(line) for line in (out or [])]


async def collect_pack(reason: str, *, now: Optional[datetime] = None, extra: Optional[str] = None) -> MindPack:
    """Everything a wake can see. Every source fails on its own and runs on
    its own bound (``PACK_SOURCE_TIMEOUT_SECONDS``), all of them at once; a
    missing source leaves a blank and a line under "Not readable this
    wake", never a missing pack. The wake bounds the whole collection too
    (``PACK_TIMEOUT_SECONDS``). Only a mention is served the escalations,
    and only the nightly the day (or week) and the noticing digest."""
    now = now or _now()
    unavailable: List[str] = []
    since = await _bounded("last wake", last_wake_at(), None, unavailable)
    seen = await _bounded("seen mark", _seen_source(), None, unavailable)

    (attention, messages, calendar, upcoming, board, notes, pushes, failed_taps, memories, escalations, surfaces,
     state_document, week, approvals, hub_presence, instructions, recent_wakes, ping_lines,
     digest, outcome_pairs, playbook_document, skills, about_owner_document, durable_rows,
     janitor, state_pages, about_owner_extra) = await asyncio.gather(
        _bounded("presence", _attention_source(), {}, unavailable),
        _bounded("messages", _messages_source(reason), [], unavailable),
        _bounded("calendar", _calendar_source(unavailable), [], unavailable),
        _bounded("upcoming", _upcoming_source(now), [], unavailable),
        _bounded("pet board", _board_source(), "", unavailable),
        _bounded("notes", _notes_source(), "", unavailable),
        _bounded("push ledger", _pushes_source(), "", unavailable),
        _bounded("failed taps", _failed_taps_source(since), [], unavailable),
        _bounded("self memories", _self_memories(now), ([], []), unavailable),
        (_bounded("escalations", _escalations(), [], unavailable) if serves_escalations(reason) else _nothing([])),
        _bounded("surfaces", _surfaces_source(now), {}, unavailable),
        _bounded("state document", load_state_document(), None, unavailable),
        _week_source(reason, now, unavailable),
        _bounded("approvals", _approvals_source(since), [], unavailable),
        _bounded("hub", _hub_source(now), None, unavailable),
        _bounded("standing instructions", _instructions_source(now), [], unavailable),
        _bounded("recent wakes", recent(limit=MAX_RECENT_WAKES_IN_PACK), [], unavailable),
        _bounded("pings", _ping_lines_source(now), [], unavailable),
        (_bounded("noticing digest", _digest_source(now), [], unavailable) if reason == "nightly"
         else _nothing([])),
        _bounded("what came of it", _outcomes_source(now), [], unavailable),
        _bounded("playbook", load_playbook_document(), None, unavailable),
        _bounded("skills", _skills_source(), [], unavailable),
        # The profile and its rows serve the nightly only; every
        # other turn reads the profile from Active State.
        (_bounded(f"profile of {owner_name()}", load_about_owner_document(), None, unavailable) if reason == "nightly"
         else _nothing(None)),
        (_bounded("durable memories", _durable_rows_source(), [], unavailable) if reason == "nightly"
         else _nothing([])),
        (_bounded("old commitments", _janitor_source(now), [], unavailable) if reason == "nightly"
         else _nothing([])),
        (_bounded("pages in every turn", _state_pages_source(now), [], unavailable) if reason == "nightly"
         else _nothing([])),
        (_bounded("profile freshness", _about_owner_extra_source(now), {}, unavailable) if reason == "nightly"
         else _nothing({})),
    )
    page_reach = ((await _bounded("what chats see of your pages", _page_reach_source(), [], unavailable))
                  if reason == "nightly" else [])
    agenda = (await _bounded("agenda", _agenda_source(now), [], unavailable)) if reason == "free" else []
    ahead = (await _bounded("what's coming", _ahead_source(now), [], unavailable)) if reason in AHEAD_REASONS else []
    cards = await _bounded("question cards", _cards_source(now), None, unavailable)
    intention_count = await _bounded("intention count", _open_intention_count(now), None, unavailable)
    wishes: List[str] = []
    home: List[str] = []
    seed: Optional[str] = None
    budget: Dict[str, Any] = {}
    if reason in OWN_TIME_REASONS:
        # His own time: what is his leads the pack.
        wishes, home, seed, budget = await asyncio.gather(
            _bounded("wishlist", _wishes_source(), [], unavailable),
            _bounded("home", _home_source(), [], unavailable),
            _bounded("seed", _seed_source(now), None, unavailable),
            _bounded("budget", _budget_source(reason, now), {}, unavailable),
        )
    else:
        # Most of his spend is not his own time: the pace is in
        # every pack while the credit would run out before it renews.
        budget = await _bounded("budget", _pace_source(), {}, unavailable)
    # What he is working at over days. Every wake sees it: on a
    # ``pursuit`` wake it is why he is awake, and on the others it is what he
    # is already committed to. Bounded like any other source; its failure
    # leaves the section out, never the wake.
    pursuits_due, pursuits_open = await _bounded("pursuits", _pursuits_source(now), ([], []), unavailable)
    pursuits_ended = ((await _bounded("ended pursuits", _pursuits_ended_source(now), [], unavailable))
                      if reason == "pursuit" else [])
    stopped_lately = await _bounded(f"what {owner_name()} stopped", _stopped_source(now), [], unavailable)
    from services import reactions as reactions_service

    reacted = await _bounded(f"{owner_name()}'s reactions", reactions_service.pack_lines(now), [], unavailable)
    own_closed, made = ((await _bounded("own goals", _own_goals_source(now), ([], []), unavailable))
                        if reason == "free" else ([], []))
    failures = ((await _bounded("failures", _failures_source(now), [], unavailable))
                if reason == "nightly" else [])
    calls_week = ((await _bounded("calls", _calls_week_source(now), [], unavailable))
                  if reason == "nightly" and is_sunday(now) else [])
    thoughts, actions = memories

    return MindPack(now=now, reason=reason, last_wake_at=since, attention=attention, messages=messages,
                    seen_rowid=getattr(seen, "rowid", None), seen_at=getattr(seen, "at", None),
                    calendar=calendar, board=board, notes=notes, pushes=pushes, failed_taps=failed_taps,
                    thoughts=thoughts, actions=actions, surfaces=surfaces, escalations=escalations,
                    state_document=state_document, extra=extra, week=week, unavailable=sorted(unavailable),
                    approvals=approvals or [], hub_presence=hub_presence,
                    instructions=instructions or [], recent_wakes=recent_wakes or [], ping_lines=ping_lines or [],
                    digest=digest or [], upcoming=upcoming or [], outcomes=outcome_pairs or [], cards=cards,
                    playbook_document=playbook_document, skills=skills or [],
                    about_owner_document=about_owner_document, durable_rows=durable_rows or [],
                    janitor=janitor or [], state_pages=state_pages or [], page_reach=list(page_reach or []),
                    about_owner_updated_at=(about_owner_extra or {}).get("updated_at"),
                    about_owner_new_rows=list((about_owner_extra or {}).get("new_rows") or []),
                    in_flight=list((about_owner_extra or {}).get("in_flight") or []), agenda=agenda or [],
                    ahead=ahead or [],
                    pursuits_due=list(pursuits_due or []), pursuits_open=list(pursuits_open or []),
                    pursuits_ended=list(pursuits_ended or []),
                    intention_count=intention_count, wishes=wishes or [], home=home or [], seed=seed,
                    budget=budget or {}, own_closed=list(own_closed or []), made=list(made or []),
                    failures=list(failures or []), calls_week=list(calls_week or []),
                    stopped_lately=list(stopped_lately or []),
                    reactions=list(reacted or []))


async def _count_pursuit_looks(p: MindPack) -> None:
    """One look counted on each pursuit this wake was handed. Never raises:
    the wake matters more than the bookkeeping."""
    from services import pursuit_service

    for pursuit in p.pursuits_due:
        try:
            await pursuit_service.note_check(pursuit.id, now=p.now)
        except Exception as exc:  # noqa: BLE001
            print(f"[pursuit] could not count a look at {pursuit.id}: {exc}")


async def _pursuits_ended_source(now: datetime) -> List[Any]:
    """The owner's pursuits the sweep stopped that the owner has not heard about."""
    from services import pursuit_service

    return await pursuit_service.untold_endings(now)


async def _pursuits_source(now: datetime):
    """The pursuits due this wake and the rest that are open
    (``pursuit_service.due_now``)."""
    from services import pursuit_service

    return await pursuit_service.due_now(now)


async def _stopped_source(now: datetime) -> List[str]:
    from services import errands

    return await errands.stopped_lines(now)


MAX_INSTRUCTIONS_IN_PACK = 20

# Where a heard/owner instruction cannot have come from the owner.
# A wake can mint one from its own pack, and a fired event from its own
# reminder text; this
# keeps the ones whose thread or provenance says so from speaking as the
# owner. A row whose thread is missing — none recorded, or the owner deleted
# it — is theirs only when its own provenance vouches: a pin
# (``source_ref {"kind": "owner_confirmed"}``) or a turn in which the owner
# spoke. Before that rule such a row stayed theirs, which is how another
# blanket rule (no provenance, knowledge tier, thousands of retrievals, its
# conversation deleted) outranked every mention.
EDWARD_OWN_THREAD_IDS = frozenset({MIND_CONVERSATION_ID, "edward-surfaces", SPEAK_CONVERSATION_ID,
                                   NIGHTLY_CONVERSATION_ID, FREE_CONVERSATION_ID,
                                   PURSUIT_CONVERSATION_ID, CHIME_CONVERSATION_ID, *RETIRED_THREAD_IDS})
NOT_OWNERS_CONVERSATION_SOURCES = frozenset({"edward_thought", "scheduled_event", "heartbeat"})
NOT_OWNERS_PROFILES = frozenset({"mind", "pulse", "scheduled_event"})
# Threads of Edward's in which every human message is the owner's: a
# thought-journal entry opens with Edward's narrative as an assistant
# message, so a chat turn's extraction there reads only the owner. Not a reminder thread (its triggers
# are human messages in the extraction window — where the blanket "never
# contact anyone" rules came from), a heartbeat thread (other people's
# texts), a worker (its task) or Edward's own named threads (the packs).
OWNER_SPEAKS_THREAD_SOURCES = frozenset({"edward_thought"})
# The writes a turn stamps on its own rows. The PWA's chat once
# stream ran each step of a turn in a fresh context
# (``routers/chat._yield_with_heartbeats``), so its post-turn extraction, and a
# ``remember`` after the first step, recorded the thread and no turn; rows
# written before that fix still do. With no turn on record the write took the
# chat profile as the owner speaking (``memory_service.is_owners_own_turn``), and so
# does the pack.
TURN_WRITE_KINDS = frozenset({"extraction", "remember"})


def _owner_spoke_on_record(ref: Dict[str, Any]) -> bool:
    """Whether a row's own ref says the owner was speaking when it was
    written: a turn of theirs, or a turn's own write with no turn recorded
    that the write itself took as theirs. Pure."""
    from services.memory_service import OWNER_SPEAKS_SOURCES, is_owners_own_turn

    if ref.get("turn_source") in OWNER_SPEAKS_SOURCES:
        return True
    return ref.get("kind") in TURN_WRITE_KINDS and is_owners_own_turn(ref.get("turn_source"),
                                                                    ref.get("profile") or "chat")


def is_owners_instruction(row: Dict[str, Any], conversation_sources: Dict[str, Optional[str]], *,
                        when_untold: bool = False) -> bool:
    """Whether a live heard/owner instruction may be rendered as the
    owner's: not when its provenance names a profile or a turn that is not
    the owner speaking, or its thread is one of Edward's own — unless it is
    a journal entry and the provenance says the owner said it there. When its thread is
    missing (none recorded, or not in ``conversation_sources``, which holds
    every conversation that exists among those the rows name), only its own
    provenance can vouch: a ``owner_confirmed`` pin or a turn in which the owner
    spoke (``_owner_spoke_on_record``). Otherwise nothing on record says
    whose it is, and the answer is ``when_untold`` — no for the pack; the
    demotion script passes True, so it rewrites only what the record shows
    is not the owner's. Pure."""
    from services.memory_decay_service import OWNER_CONFIRMED_KIND
    from services.memory_service import OWNER_SPEAKS_SOURCES
    from services.provenance_service import parse_source_ref

    ref = parse_source_ref(row.get("source_ref"))
    thread = row.get("source_conversation_id")
    # The ref tells where the row came from only when it names the row's own
    # thread: a row stored before provenance took the ref of
    # whatever reinforced it first — an instruction from the owner's chat
    # could carry a wake's ``mind`` ref. Then the thread decides.
    own_ref = not thread or not ref.get("conversation_id") or ref.get("conversation_id") == thread
    if own_ref:
        if ref.get("profile") in NOT_OWNERS_PROFILES:
            return False
        turn_source = ref.get("turn_source")
        if turn_source and turn_source not in OWNER_SPEAKS_SOURCES:
            return False
        if (turn_source and thread and ref.get("conversation_id") == thread
                and thread not in EDWARD_OWN_THREAD_IDS
                and conversation_sources.get(thread) in OWNER_SPEAKS_THREAD_SOURCES):
            return True
    thread = thread or ref.get("conversation_id")
    if thread in EDWARD_OWN_THREAD_IDS:
        return False
    if thread not in conversation_sources:
        if own_ref and (ref.get("kind") == OWNER_CONFIRMED_KIND or _owner_spoke_on_record(ref)):
            return True
        return when_untold
    return conversation_sources.get(thread) not in NOT_OWNERS_CONVERSATION_SOURCES


def conversations_named(rows: Iterable[Any]) -> Set[str]:
    """Every conversation instruction rows name — a row's thread, else its
    ref's — for the ``conversation_sources`` lookup ``is_owners_instruction``
    reads (one missing from it reads as gone). The pack and the demotion
    script build it here so they judge a row alike. Pure."""
    from services.provenance_service import parse_source_ref

    return {getattr(r, "source_conversation_id", None)
            or parse_source_ref(getattr(r, "source_ref", None)).get("conversation_id")
            for r in rows} - {None, ""}


def instruction_lines(memories: List[Dict[str, Any]], standdowns: List[Dict[str, Any]], now: datetime,
                      names: Optional[Dict[str, str]] = None) -> List[str]:
    """The owner's standing instructions (``instruction`` memories) and every live
    stand-down, one line each; past ``MAX_INSTRUCTIONS_IN_PACK`` it says how
    many older ones it left out (15 were dropped silently). Pure."""
    names = names or {}
    lines: List[str] = []
    for m in memories[:MAX_INSTRUCTIONS_IN_PACK]:
        text = " ".join(str(m.get("content") or "").split())
        if not text:
            continue
        at = m.get("created_at")
        when = f" (said {_aware(at):%b %-d})" if isinstance(at, datetime) else ""
        lines.append(f"  - {text[:300]}{when}")
    left_out = len(memories) - MAX_INSTRUCTIONS_IN_PACK
    if left_out > 0:
        lines.append(f"  - ({left_out} more older instruction{'s' if left_out != 1 else ''} not shown — "
                     "`remember_search` with memory_type=\"instruction\" finds them.)")
    for d in standdowns:
        chat = str(d.get("chat_identifier") or "")
        label = names.get(chat) or chat
        until = d.get("expires_at")
        until_txt = f" until {_local(_aware(until))}" if isinstance(until, datetime) else ""
        who = f", asked by {d['requested_by']}" if d.get("requested_by") else ""
        lines.append(f"  - Stand down in {label}{' (' + chat + ')' if label != chat else ''}{until_txt}{who}: "
                     "don't post there, even when mentioned.")
    return lines


async def _instructions_source(now: datetime) -> List[str]:
    from sqlalchemy import or_, select

    from services.database import (ChatStanddownModel, ConversationModel, HeartbeatEventModel, MemoryModel,
                                   async_session)

    naive_now = now.astimezone(timezone.utc).replace(tzinfo=None)
    async with async_session() as s:
        candidates = (await s.execute(
            select(MemoryModel).where(
                MemoryModel.memory_type == "instruction",
                # Only what the owner said: a row inferred from other people's
                # messages (``read``) or Edward's own decision is not the
                # owner's to outrank a mention.
                MemoryModel.origin == "heard", MemoryModel.about == "owner",
                or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > naive_now),
            ).order_by(MemoryModel.created_at.desc())
        )).scalars().all()
        threads = conversations_named(candidates)
        sources: Dict[str, Optional[str]] = {}
        if threads:
            sources = dict((await s.execute(
                select(ConversationModel.id, ConversationModel.source).where(ConversationModel.id.in_(threads))
            )).all())
        mems = [m for m in candidates
                if is_owners_instruction({"source_ref": m.source_ref,
                                        "source_conversation_id": m.source_conversation_id}, sources)]
        downs = (await s.execute(
            select(ChatStanddownModel).where(ChatStanddownModel.released_at.is_(None))
        )).scalars().all()
        live = [d for d in downs if d.expires_at is None or _aware(d.expires_at) > now]
        names: Dict[str, str] = {}
        chats = [d.chat_identifier for d in live]
        if chats:
            rows = (await s.execute(
                select(HeartbeatEventModel.chat_identifier, HeartbeatEventModel.chat_name)
                .where(HeartbeatEventModel.chat_identifier.in_(chats), HeartbeatEventModel.chat_name.isnot(None))
            )).all()
            names = {c: n for c, n in rows if n}
    return instruction_lines(
        [{"content": m.content, "created_at": m.created_at} for m in mems],
        [{"chat_identifier": d.chat_identifier, "expires_at": d.expires_at, "requested_by": d.requested_by}
         for d in live],
        now, names,
    )


async def _approvals_source(since):
    from services import approvals_service
    return await approvals_service.load_pack_lines(since=since)


async def _hub_source(now):
    from services import hub_service
    return await hub_service.hub_presence_line(now)


# ---- the wake ------------------------------------------------------------------------

async def _settings():
    from services.settings_service import get_settings
    return await get_settings()


async def _graph():
    from services.graph import get_graph
    return await get_graph()


# Edward's own threads, created on first use as ``edward_thought`` so they
# show under Edward's in the sidebar.
_OWN_THREADS: Dict[str, str] = {
    MIND_CONVERSATION_ID: MIND_CONVERSATION_TITLE,
    SPEAK_CONVERSATION_ID: SPEAK_CONVERSATION_TITLE,
    NIGHTLY_CONVERSATION_ID: NIGHTLY_CONVERSATION_TITLE,
    FREE_CONVERSATION_ID: FREE_CONVERSATION_TITLE,
    PURSUIT_CONVERSATION_ID: PURSUIT_CONVERSATION_TITLE,
    CHIME_CONVERSATION_ID: "Edward · chiming in",
}


async def _ensure_conversation(conversation_id: str = MIND_CONVERSATION_ID) -> None:
    from services.conversation_service import create_conversation, get_conversation
    title = _OWN_THREADS.get(conversation_id)
    if title is None:
        return
    if await get_conversation(conversation_id) is None:
        await create_conversation(conversation_id, title=title, source="edward_thought")


async def _record_now(*, source: str, outcome: str, note: str, tools: List[Dict[str, Any]],
                      turn_id: Optional[str] = None, detail: Optional[Dict[str, Any]] = None) -> Optional[int]:
    from services import event_ledger

    return await event_ledger.record_event_now(kind="mind", source=source, outcome=outcome, reason=note,
                                               ref_id=turn_id, detail=wake_ledger_detail(tools, detail))


def wake_ledger_detail(tools: List[Dict[str, Any]], detail: Optional[Dict[str, Any]] = None,
                       limit: Optional[int] = None) -> Dict[str, Any]:
    """A wake row's detail that fits the ledger's cap as JSON that parses.
    ``bounded_detail`` cuts the JSON text at 600
    characters, and ``tools`` is one name per call: a reflection of ~28
    calls — inside its default 30 rounds — lost ``decay.stamp``, the value
    ``run_memory_decay.py --revert-stamp`` needs to undo a wrong weekly
    forget, and ``detail_with_thought`` then read the cut row as ``{}``.
    The caller's keys come first; the tools list is shortened from the end
    (``tools_omitted`` says by how many) before the row would be cut."""
    import json

    from services import event_ledger

    cap = limit or event_ledger.MAX_DETAIL_CHARS
    names = [t.get("n") for t in tools or []]
    out: Dict[str, Any] = dict(detail or {})
    out.setdefault("tools", names)
    out.setdefault("surfaces", event_ledger.surfaces_touched(tools or []))
    out.setdefault("delivered", event_ledger.delivered(tools or []))
    if out["tools"] is not names:
        return out  # a caller that wrote its own tools keeps them as given

    def size(o: Dict[str, Any]) -> int:
        return len(json.dumps(o, separators=(",", ":"), default=str))

    keep = len(names)
    while keep and size(out) > cap:
        keep -= 1
        out["tools"] = names[:keep]
        out["tools_omitted"] = len(names) - keep
    return out


def _last_turn() -> Any:
    try:
        from services import turn_ledger
        return turn_ledger.last_finished_turn()
    except Exception:  # noqa: BLE001
        return None


def _new_turn(prior: Any) -> Any:
    """The turn this wake finished, or None when no new one finished."""
    turn = _last_turn()
    return turn if turn is not None and turn is not prior else None


def _tools_of(turn: Any) -> List[Dict[str, Any]]:
    return list(getattr(turn, "tools", None) or [])


async def _keep_record(ledger_id: Optional[int], turn: Any, *, closing: str, p: Optional[MindPack],
                       message: Optional[str]) -> None:
    """What the wake thought, kept for its record in the flow,
    acted or not. Bounded; never raises and never fails the wake."""
    try:
        from services import flow_service

        woke_for = thought_journal.woke_for_line(p) if p is not None else thought_journal.woke_for_message(message)
        await asyncio.wait_for(
            flow_service.keep_wake(ledger_id=ledger_id, turn=turn, woke_for=woke_for, closing=closing,
                                   names=thought_journal.chat_names(p)),
            timeout=thought_journal.JOURNAL_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] could not keep the wake's record: {type(exc).__name__}: {exc}")


async def _journal(*, reason: str, turn: Any, turn_source: str, closing: str, p: Optional[MindPack],
                   message: Optional[str], conversation_id: str, ledger_id: Optional[int]) -> Optional[str]:
    """The thought journal: a wake that chose to act — sent,
    pushed, left a note, scheduled, committed — becomes one short
    ``edward_thought`` conversation built from the turn's record and his
    closing sentences, linked from its ledger row. Bounded by
    ``thought_journal.JOURNAL_TIMEOUT_SECONDS``; never raises and never
    fails the wake."""
    # The id begin_entry handed out before the turn: a push or note the turn
    # sent may already link to it, so the entry is written under it.
    entry_id = thought_journal.current_entry_id()
    thought_id: Optional[str] = None
    try:
        actions = list(getattr(turn, "actions", None) or [])
        if turn is not None and thought_journal.should_journal(actions, turn_source):

            async def _write() -> Optional[str]:
                woke_for = (thought_journal.woke_for_line(p) if p is not None
                            else thought_journal.woke_for_message(message))
                written = await thought_journal.record_entry(
                    reason=reason, woke_for=woke_for, reasoning=list(getattr(turn, "reasoning", None) or []),
                    closing_note=closing, actions=actions, when=datetime.now(timezone.utc), ledger_id=ledger_id,
                    wake_thread=conversation_id, turn_id=getattr(turn, "id", None), pack_excerpt=message,
                    names=thought_journal.chat_names(p), conversation_id=entry_id)
                if written and ledger_id is not None:
                    await thought_journal.attach_to_ledger(ledger_id, written)
                return written

            thought_id = await asyncio.wait_for(_write(), timeout=thought_journal.JOURNAL_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        print(f"[mind] journal entry for the {reason} wake timed out after "
              f"{thought_journal.JOURNAL_TIMEOUT_SECONDS:g}s")
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] journal entry for the {reason} wake failed: {exc}")
    # Whatever the journal did, the link a push or note carries must open
    # something: close the pending entry, writing a minimal one if needed.
    return await thought_journal.finish_entry(thought_id, reason=reason, closing_note=closing,
                                              ledger_id=ledger_id, wake_thread=conversation_id)


def _error_class(exc: BaseException) -> str:
    try:
        from services.turn_ledger import error_class
        return error_class(exc)
    except Exception:  # noqa: BLE001
        return type(exc).__name__


async def _gather_pack(reason: str, extra: Optional[str]) -> MindPack:
    """``collect_pack`` under its deadline — outside any lock."""
    return await asyncio.wait_for(collect_pack(reason, extra=extra), timeout=PACK_TIMEOUT_SECONDS)


async def _drop_handled_escalations(p: MindPack) -> bool:
    """The pack was collected before the lock; a wake that ran meanwhile
    may have considered some of its escalations. Drop those so the same
    message is not handed to two wakes in a row. True when it changed."""
    if not p.escalations:
        return False
    try:
        waiting = await asyncio.wait_for(_still_waiting([e["id"] for e in p.escalations]),
                                         timeout=PACK_SOURCE_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] could not re-check escalations after waiting for the lock: {exc}")
        return False
    kept = [e for e in p.escalations if e["id"] in waiting]
    if len(kept) == len(p.escalations):
        return False
    p.escalations = kept
    return True


async def _count_failed_attempt(event_ids: List[str], why: str, detail: Dict[str, Any]) -> str:
    """One more attempt on each escalation a failed or cancelled turn was
    served, into ``detail``; returns ``why``, saying so if it gave up."""
    # The turn may have acted before it died (a send cannot be taken back),
    # so the next pack says these were served before; after three tries the
    # mind stops being handed them.
    try:
        gave_up = await _note_failed_attempt(event_ids)
    except Exception as stamp_exc:  # noqa: BLE001
        gave_up = []
        print(f"[mind] could not count the failed attempt: {stamp_exc}")
    # Counts, and a few ids: the ledger's detail is capped at 600
    # characters and a cut list would no longer parse.
    detail["attempted"] = len(event_ids)
    if gave_up:
        detail["gave_up"] = gave_up[:5]
        detail["gave_up_count"] = len(gave_up)
        why = (f"{why[:180]}; gave up on {len(gave_up)} escalation"
               f"{'s' if len(gave_up) != 1 else ''} after {MAX_WAKE_ATTEMPTS} failed wakes")
        print(f"[mind] gave up on {gave_up} after {MAX_WAKE_ATTEMPTS} failed wakes")
    return why


# A wake cancelled from outside settles its books under this bound before
# the cancellation goes on: whoever cancelled it is waiting for it to end.
CANCEL_SETTLE_SECONDS = 10


def cancelled_note(stage: str) -> str:
    """The ledger reason for a wake cancelled from outside, by how far it
    got: ``pack``, ``waiting`` (for the thread), ``before`` (its turn),
    ``turn``, ``after`` (the turn, before its row). Pure."""
    if stage == "waiting":
        return "Cancelled: while waiting for the thread (another turn held it); no turn ran"
    if stage == "turn":
        return "Cancelled: mid-turn; what it had done by then stands"
    if stage == "after":
        return "Cancelled: after its turn, before the wake was recorded"
    if stage == "pack":
        return "Cancelled: while collecting the pack; no turn ran"
    return "Cancelled: before its turn started; no turn ran"


async def _settle_cancelled(reason: str, stage: str, *, record: bool, served: Sequence[str] = (),
                            journal: Optional[Dict[str, Any]] = None) -> None:
    """The books of a wake cancelled from outside. The
    scheduler bounds a fired wake with ``wait_for`` and the wake may spend
    that bound waiting for the thread behind a long reflection;
    ``CancelledError`` is not an ``Exception``, so such a wake left no row
    and counted no attempt. Here: an attempt on each escalation its turn was
    ``served`` (none when no turn ran — it was shown nothing), one failed
    row — with what the turn had used by then and its id, when one ran
    — and that turn's journal entry. Bounded; never raises —
    the caller re-raises the cancellation."""
    why = cancelled_note(stage)
    turn = (journal or {}).get("turn")
    print(f"[mind] wake cancelled ({reason}): {why}")
    detail: Dict[str, Any] = {"error_class": "Cancelled", "stage": stage}

    async def _books() -> Optional[int]:
        note = await _count_failed_attempt(list(served), why, detail) if served else why
        if not record:
            return None
        return await _record_now(source=reason, outcome="failed", note=note, tools=_tools_of(turn),
                                 turn_id=getattr(turn, "id", None), detail=detail)

    try:
        ledger_id = await asyncio.wait_for(_books(), timeout=CANCEL_SETTLE_SECONDS)
        if journal is not None:
            await _journal(**journal, ledger_id=ledger_id,
                           closing=f"This wake did not finish ({why}); the above is what it had done by then.")
    except asyncio.CancelledError:
        print(f"[mind] the {reason} wake was cancelled again while settling its books")
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] could not settle the cancelled {reason} wake: {exc}")


# ---- retry ---------------------------------------------------------------
#
# A one-hour outage of the model's API lost the evening wake outright: a
# failed wake was never asked for again. Now a wake that failed for a transient reason is re-requested after
# 10, 20 and 40 minutes (``retry_delay``), keeping its profile and its
# purpose label. A failure that would fail the same way again (a bug, a bad
# request, a rate limit the gate owns) and the wake's own deadline (the turn
# may already have acted) never retry. The escalation attempt count
# (``MAX_WAKE_ATTEMPTS``) is unchanged: a retried mention still gives up on
# an escalation after its third failed wake, and a retry with nothing left
# waiting is skipped.

# A pursuit is not retried: the sweep asks again at its cadence, and the
# look has already been counted, so a failed check is a look spent rather
# than a loop.
RETRY_REASONS = ("self", "mention", "nightly")
MAX_WAKE_RETRIES = 3
RETRY_BASE_DELAY_SECONDS = 600
# The first retry of a wake whose pack never came: no turn ran, a
# busy Mac clears sooner than a provider outage, and somebody may be waiting on
# the call or the session that wake was about (``loop_close`` leaves it to this).
PACK_RETRY_DELAY_SECONDS = 60
RETRY_MARK = "(Retry "
_MODEL_NEVER_ANSWERED = "I stopped before finishing: the model did not answer within"
_HTTP_5XX_RE = re.compile(r"\bHTTP 5\d\d\b")


def is_transient_error(exc: BaseException) -> bool:
    """Would the same wake likely succeed in a few minutes? Pure.

    Yes: an ``LLMProviderError`` it marks retryable (overloaded, 5xx, 429, a
    dropped connection), a 5xx, a connection error, an LLM call past its
    deadline. No: everything else — the credit being out (the gate owns
    that), a bad request, a bug, and the wake's own deadline (the turn may
    already have acted)."""
    try:
        from services.graph.tool_deadlines import LLMCallTimeout
        if isinstance(exc, LLMCallTimeout):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        # ``ChatClaude``'s error says itself:
        # overloaded, 5xx, 429 and connection faults yes; a 400 or a 401 no.
        from services.llm_errors import LLMProviderError
        if isinstance(exc, LLMProviderError):
            return bool(exc.retryable)
    except Exception:  # noqa: BLE001
        pass
    if isinstance(exc, asyncio.TimeoutError):
        return False
    try:
        import httpx
        if isinstance(exc, httpx.TransportError):
            return True
    except Exception:  # noqa: BLE001
        pass
    if isinstance(exc, ConnectionError):
        return True
    text = str(exc)
    return bool(_HTTP_5XX_RE.search(text))


def retry_delay(attempt: int) -> float:
    """Seconds before retry ``attempt + 1``: 600, 1200, 2400."""
    return float(RETRY_BASE_DELAY_SECONDS * 2 ** max(0, int(attempt)))


def should_retry_wake(reason: str, out: Dict[str, Any], attempt: int) -> bool:
    """Retry this wake? A reason on the list, fewer than ``MAX_WAKE_RETRIES``
    retries so far, a transient failure or a turn whose model never
    answered, and a turn that neither reached anyone nor committed to
    anything. Pure."""
    if reason not in RETRY_REASONS or int(attempt or 0) >= MAX_WAKE_RETRIES:
        return False
    if out.get("skipped"):
        return False
    if out.get("reached") or out.get("committed"):
        # It acted, then it died: never twice. A send cannot be taken back,
        # and a retry told "Reply to the mention … Do one of these now" could
        # text the same group again, reworded. A wake
        # that only wrote memory still retries, however its model was lost.
        return False
    if not out.get("ok"):
        return bool(out.get("transient"))
    return str(out.get("note") or "").startswith(_MODEL_NEVER_ANSWERED)


def _what_stands(actions: Any, turn_source: str) -> Dict[str, bool]:
    """What a retry must not do twice (``should_retry_wake``): did the turn
    reach somebody, or commit to something? Pure."""
    return {"reached": thought_journal.reached_someone(actions),
            "committed": thought_journal.should_journal(actions, turn_source)}


def retry_extra(extra: Optional[str], attempt: int, why: str) -> str:
    """The original ``extra`` (any earlier retry line dropped) and one line
    saying this is retry ``attempt`` and why the last one failed. Pure."""
    base = "\n".join(line for line in str(extra or "").splitlines() if not line.startswith(RETRY_MARK)).strip()
    note = (f"{RETRY_MARK}{attempt} of {MAX_WAKE_RETRIES}: the last attempt at this wake failed — "
            f"{_one_line(why, 200)}. Whatever it did before failing stands; check before repeating it.)")
    return f"{base}\n{note}" if base else note


# Wakes that serve no escalation: they do not move "since your last wake",
# so decided approvals and the new-message count still reach the next wake
# that can act on them. ``speak`` sees one noticing, not
# the pack. The retired surplus reasons stay listed: their ledger rows are
# still read.
ATTENTION_BLIND_REASONS = ("speak", "free", "reflect_lite", "prep", "research")
# A mention whose own escalation is gone hands what else waits to a plain
# messages wake after this long (the heartbeat's coalescing delay).
FOLLOW_UP_MESSAGES_DELAY_S = 60.0


def moves_last_wake(reason: str) -> bool:
    """Does a wake for this reason count as "your last wake"? Pure."""
    return reason not in ATTENTION_BLIND_REASONS


def mention_still_served(reason: str, mention_ids: Optional[Sequence[str]], waiting: Optional[set]) -> bool:
    """Is a mention this wake was asked to answer still waiting? Pure.
    True when the wake is not a mention, carries no ids (an operator's ask)
    or the check could not be made (``waiting`` None); False only when none
    of the mentions it was asked for is still waiting."""
    if reason != "mention" or mention_ids is None or waiting is None:
        return True
    return any(str(i) in {str(w) for w in waiting} for i in mention_ids)


async def _mentions_waiting(reason: str, mention_ids: Optional[Sequence[str]]) -> Optional[set]:
    """Which of this mention wake's mentions nobody has considered yet, from
    the table (not the pack, which lists only the oldest twenty); None when
    there is nothing to check or the check failed (then the wake keeps its
    forced reply)."""
    if reason != "mention" or not mention_ids:
        return None
    try:
        return set(await asyncio.wait_for(_still_waiting([str(i) for i in mention_ids]),
                                          timeout=PACK_SOURCE_TIMEOUT_SECONDS))
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] could not check the mention wake's mentions: {exc}")
        return None


def _wake_purpose(reason: str, turn_source: str):
    """``mind:<reason>`` (or ``pulse``) for the spend ledger — unless an
    outer scope already names the job."""
    from contextlib import nullcontext

    from services.call_purpose import current_purpose, purpose_scope

    if current_purpose():
        return nullcontext()
    return purpose_scope("pulse" if turn_source == "pulse" else f"mind:{reason}")


# Background work a wake starts and does not wait for (the inbound shim): kept referenced until done.
_BACKGROUND: Set["asyncio.Task"] = set()


def _spawn(coro: Any) -> bool:
    """Run ``coro`` on the running loop without waiting for it. False (and
    the coroutine closed) when there is no loop."""
    try:
        task = asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()
        return False
    _BACKGROUND.add(task)
    task.add_done_callback(_BACKGROUND.discard)
    return True


# ---- follow-through ------------------------------------------------------
#
# A two-way relay is the act people liked best: asked in a group, Edward
# said he would look, and came back to the group. A promise
# made while answering a ping is kept with an intention and a scheduled
# wake; ``scheduled_events_service.create_event`` stamps the ping's chat on
# the event (``event_metadata.ping``), and the ``self`` wake it fires may
# reply there. A self wake with no such chat reaches nobody but the owner.

# While a ping turn runs in the chat, the wake looks again this much later
# (at most this many times, then it runs anyway).
FOLLOW_THROUGH_REARM_MINUTES = 10
MAX_FOLLOW_THROUGH_REARMS = 6
FOLLOW_THROUGH_THREAD_LINES = 20
FOLLOW_THROUGH_THREAD_HOURS = 24 * 14
FOLLOW_THROUGH_PING_HOURS = 24 * 7
# The turn sources of a ping turn: a third party's, and the owner's own ping.
PING_TURN_SOURCES = ("ping", "ping_owner")


@dataclass(frozen=True)
class FollowThrough:
    """The chat a self wake keeps a promise in."""
    chat_identifier: str
    chat_guid: Optional[str] = None
    is_group: bool = False
    chat_name: Optional[str] = None
    conversation_id: Optional[str] = None
    ping_id: Optional[int] = None
    memory_id: Optional[str] = None
    why: Optional[str] = None
    requested_by_owner: bool = False

    @property
    def reply_to(self) -> Tuple[str, ...]:
        """Every spelling of the chat a reply may be sent to."""
        out = [self.chat_identifier]
        if self.chat_guid and self.chat_guid != self.chat_identifier:
            out.append(self.chat_guid)
        return tuple(out)


def _int_or_none(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


async def _memory_source_ref(memory_id: str) -> Dict[str, Any]:
    from sqlalchemy import select

    from services.database import MemoryModel, async_session
    from services.provenance_service import parse_source_ref

    try:
        async with async_session() as s:
            raw = (await s.execute(
                select(MemoryModel.source_ref).where(MemoryModel.id == memory_id))).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] follow-through: could not read memory {memory_id}: {exc}")
        return {}
    return parse_source_ref(raw)


async def follow_through_for(meta: Any) -> Optional[FollowThrough]:
    """The chat a self wake keeps its promise in, or None: from the event's
    ``ping`` stamp, else from its intention's ``source_ref`` when that was
    written in a ping turn (``turn_source`` ping/ping_owner, with the chat).
    ``requested_by_owner`` (the toolset's stamp) makes the follow-up the
    owner's ask.
    Pure but for that one memory read."""
    if not isinstance(meta, dict):
        return None
    why = str(meta.get("why") or "").strip() or None
    by_owner = bool(meta.get("requested_by_owner"))
    ping = meta.get("ping")
    if isinstance(ping, dict) and ping.get("chat_identifier"):
        return FollowThrough(
            chat_identifier=str(ping["chat_identifier"]), chat_guid=ping.get("chat_guid") or None,
            is_group=bool(ping.get("is_group")), chat_name=ping.get("chat_name") or None,
            conversation_id=ping.get("conversation_id") or None, ping_id=_int_or_none(ping.get("ping_id")),
            memory_id=str(meta["memory_id"]) if meta.get("memory_id") else None, why=why, requested_by_owner=by_owner)
    memory_id = meta.get("memory_id")
    if not memory_id:
        return None
    ref = await _memory_source_ref(str(memory_id))
    if ref.get("turn_source") not in PING_TURN_SOURCES or not ref.get("chat_identifier"):
        return None
    return FollowThrough(
        chat_identifier=str(ref["chat_identifier"]), chat_guid=ref.get("chat_guid") or None,
        is_group=bool(ref.get("is_group")), conversation_id=ref.get("conversation_id") or None,
        ping_id=_int_or_none(ref.get("ping_id")), memory_id=str(memory_id), why=why, requested_by_owner=by_owner)


def follow_through_busy(ft: FollowThrough) -> bool:
    """Is a ping turn running in that chat right now (the pings'
    ``chats_in_flight``)? False without the pings module."""
    hooks = _pings_hooks()
    if hooks is None or not hasattr(hooks, "chats_in_flight"):
        return False
    try:
        busy = set(hooks.chats_in_flight())
    except Exception:  # noqa: BLE001
        return False
    key = getattr(hooks, "chat_key", None) or (lambda c: str(c or "").strip().lower())
    return any(key(c) in busy for c in ft.reply_to if c)


async def _rearm_follow_through(ft: FollowThrough, meta: Dict[str, Any], extra: Optional[str]) -> Optional[str]:
    """The same wake again in ``FOLLOW_THROUGH_REARM_MINUTES``: a new
    ``mind_wake`` event with the same metadata and one more ``rearmed``."""
    from services import scheduled_events_service

    new_meta = {**meta, "rearmed": int(meta.get("rearmed") or 0) + 1}
    new_meta.setdefault("type", "mind_wake")
    at = datetime.utcnow() + timedelta(minutes=FOLLOW_THROUGH_REARM_MINUTES)
    description = str(meta.get("why") or extra or f"Follow up in {ft.chat_name or ft.chat_identifier}")[:500]
    event = await scheduled_events_service.create_event(
        description, at, conversation_id=MIND_CONVERSATION_ID, created_by="edward", event_metadata=new_meta,
        memory_id=str(meta["memory_id"]) if meta.get("memory_id") else None)
    return getattr(event, "id", None)


async def _ping_asked_line(ping_id: Optional[int]) -> Optional[str]:
    """"7:28pm by Parker: “…”" from the pings row, or None."""
    if ping_id is None:
        return None
    from sqlalchemy import text as sql

    from services.database import async_session

    async with async_session() as s:
        if (await s.execute(sql("SELECT to_regclass('public.pings')"))).scalar() is None:
            return None
        row = (await s.execute(sql(
            "SELECT sender_label, sender, asked_at, text, from_owner FROM pings WHERE id = :id"),
            {"id": int(ping_id)})).first()
    if row is None:
        return None
    who = owner_name() if row.from_owner else (row.sender_label or row.sender or "someone")
    when = _local(_aware(row.asked_at)) if row.asked_at else "?"
    return f"{when} by {who}: “{_one_line(row.text, 200)}”"


async def follow_through_context(ft: FollowThrough, now: datetime) -> Dict[str, Any]:
    """The Follow-through block's facts: the chat, the promise, who asked
    and when, the chat's last lines (Edward's own labelled from the
    reader's ``by_edward``) and the chat's pings. Each part fails on its own."""
    ctx: Dict[str, Any] = {"chat_identifier": ft.chat_identifier, "chat_name": ft.chat_name, "why": ft.why,
                           "thread": [], "pings": []}
    try:
        from services.heartbeat.listener_imessage import get_recent_messages_across_chats

        msgs = await asyncio.to_thread(get_recent_messages_across_chats, FOLLOW_THROUGH_THREAD_HOURS,
                                       ft.chat_identifier, FOLLOW_THROUGH_THREAD_LINES)
        for m in list(msgs or [])[-FOLLOW_THROUGH_THREAD_LINES:]:
            if not ctx["chat_name"] and m.get("chat_name"):
                ctx["chat_name"] = m["chat_name"]
            ctx["thread"].append(f"{speaker({**m, 'chat_name': None})}: {_one_line(_unsigned(m), 300)}")
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] follow-through: the thread of {ft.chat_identifier} is unreadable: {exc}")
    hooks = _pings_hooks()
    if hooks is not None and hasattr(hooks, "pack_lines"):
        try:
            naive = _aware(now).astimezone(timezone.utc).replace(tzinfo=None)
            names = [n.lower() for n in (ctx["chat_name"], ft.chat_identifier) if n]
            ctx["pings"] = [str(line) for line in (await hooks.pack_lines(naive, hours=FOLLOW_THROUGH_PING_HOURS)
                                                   or []) if any(n in str(line).lower() for n in names)]
        except Exception as exc:  # noqa: BLE001
            print(f"[mind] follow-through: ping lines unavailable: {exc}")
    try:
        ctx["asked"] = await _ping_asked_line(ft.ping_id)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] follow-through: the ping row is unreadable: {exc}")
    return ctx


# ---- the nightly ---------------------------------------------------------
#
# 03:00 in the owner's zone. A code pre-check first: nothing happened since the
# last nightly → one ledger row and no model call (Sunday's decay still
# runs). Otherwise a silent turn in ``edward-nightly``, then sleep: Sunday's
# decay, the near-duplicate fold, the synthesis and housekeeping. The pulse for the morning scene is the
# scheduler's nightly tick's, once, after this wake returns (one pulse, not
# two).

NIGHTLY_LOOKBACK_HOURS = 24
# The owner's own words: the turns in which they speak (``memory_service.OWNER_SPEAKS_SOURCES``).
_FALLBACK_OWNER_TURN_SOURCES = ("chat", "voice", "widget", "alexa")


async def _last_nightly_at() -> Optional[datetime]:
    """When the last nightly ran or found nothing (naive UTC), or None."""
    from sqlalchemy import desc, select

    from services.database import LedgerEventModel, async_session

    async with async_session() as s:
        row = (await s.execute(
            select(LedgerEventModel.created_at).where(
                LedgerEventModel.kind == "mind", LedgerEventModel.source == "nightly",
                LedgerEventModel.outcome.in_(("acted", "left_alone")))
            .order_by(desc(LedgerEventModel.created_at)).limit(1))).scalar_one_or_none()
    return row


async def _nightly_ran_since(asked: datetime) -> bool:
    """Has a nightly finished since ``asked``? A retry looks before it runs,
    so a night run by hand (or by its event, fired again after an outage)
    while the retry waited is not run twice. A ledger that cannot be read
    says no: a second look costs less than a lost night."""
    try:
        last = _aware(await _last_nightly_at())
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] nightly retry: could not read the last nightly ({exc})")
        return False
    return last is not None and last > asked


async def nightly_has_material(now: Optional[datetime] = None) -> bool:
    """Did anything happen since the last nightly (else the last 24 h)? A
    noticing, a ping, an intention whose horizon lapsed, a turn in which the owner
    spoke, or a new thing the owner said (a heard/owner memory).
    Code only. A check that cannot run says yes — a skipped nightly must be
    one that had nothing, not one that could not look."""
    from sqlalchemy import text as sql

    from services.database import async_session

    now = _aware(now) or _now()
    naive_now = now.astimezone(timezone.utc).replace(tzinfo=None)
    try:
        from services.memory_service import OWNER_SPEAKS_SOURCES

        owner_sources = tuple(OWNER_SPEAKS_SOURCES)
    except Exception:  # noqa: BLE001
        owner_sources = _FALLBACK_OWNER_TURN_SOURCES
    try:
        since = await _last_nightly_at() or (naive_now - timedelta(hours=NIGHTLY_LOOKBACK_HOURS))
        params = {"since": since, "now": naive_now}
        checks = [
            ("SELECT 1 FROM memories WHERE memory_type = 'intention' AND valid_until > :since "
             "AND valid_until <= :now LIMIT 1", None),
            ("SELECT 1 FROM memories WHERE origin = 'heard' AND about = 'owner' AND created_at > :since LIMIT 1",
             None),
            ("SELECT 1 FROM turn_log WHERE source = ANY(:owner) AND started_at > :since LIMIT 1", None),
            ("SELECT 1 FROM noticings WHERE created_at > :since LIMIT 1", "noticings"),
            ("SELECT 1 FROM pings WHERE asked_at > :since LIMIT 1", "pings"),
        ]
        async with async_session() as s:
            for query, table in checks:
                if table is not None and (await s.execute(
                        sql("SELECT to_regclass(:t)"), {"t": f"public.{table}"})).scalar() is None:
                    continue
                if (await s.execute(sql(query), {**params, "owner": list(owner_sources)})).first() is not None:
                    return True
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] nightly: the material check failed ({exc}) — running the nightly anyway")
        return True


async def _sunday_decay() -> Dict[str, Any]:
    """The forgetting pass, for real, as after the Sunday reflection:
    thoughts that did not become intentions or get reinforced
    age out; a held intention is skipped. The stamp is the one
    ``valid_until`` every row it retired carries — a wrong forget is undone
    by it (``run_memory_decay.py --revert-stamp``).

    ``EDWARD_MEMORY_DECAY=hold`` only previews: the first run
    of the one-rule horizon would have lapsed many live rows, durable facts about
    the owner among them, before any durable profile of him existed."""
    held = (os.getenv("EDWARD_MEMORY_DECAY") or "on").strip().lower() == "hold"
    try:
        decay = await decay_stale_memories(dry_run=held)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] decay pass failed: {exc}")
        return {}
    out = {"candidates": decay.get("candidates", 0), "retired": 0 if held else decay.get("retired", 0),
           "stamp": None if held else decay.get("stamp")}
    if held:
        out["held"] = True
    print(f"[mind] decay pass: {out}")
    return {"decay": out}


async def _sleep_tidy() -> Dict[str, Any]:
    """Sleep reads the day's memories again (``services.memory_tidy``): the rows nobody has read twice, a subject at a time beside
    what he already holds, are kept, reworded, merged or retired by the
    model, any row. It took the place of the
    near-duplicate fold, which compared at 0.92 and found nothing. A pass
    that runs out of time keeps the subjects it finished; the rest wait for
    tomorrow. The stamp undoes it (``run_memory_decay.py --revert-stamp``)."""
    try:
        from services import memory_tidy

        out = await asyncio.wait_for(memory_tidy.tidy(now=_now()), timeout=NIGHTLY_TIDY_TIMEOUT_SECONDS)
        return {"tidy": out} if out else {}
    except Exception as exc:  # noqa: BLE001 — never fatal to the nightly
        print(f"[mind] the night's tidy failed: {type(exc).__name__}: {exc}")
        return {}


async def _sleep_upkeep() -> None:
    """Housekeeping the consolidation loop used to do: drop day-old recall
    enrichments and expire stale open loops. Code only; never raises."""
    try:
        from datetime import datetime as _dt

        from sqlalchemy import delete

        from services.database import MemoryEnrichmentModel, async_session

        async with async_session() as s:
            await s.execute(delete(MemoryEnrichmentModel).where(
                MemoryEnrichmentModel.created_at < _dt.utcnow() - timedelta(hours=24)))
            await s.commit()
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] enrichment cleanup failed: {exc}")
    try:
        from services.open_loop_service import expire_old_loops

        await expire_old_loops(days=30)
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] open loop cleanup failed: {exc}")
    try:
        # One person, one row: a loop watching "Nick" must
        # reach every handle of his.
        from services.entity_service import merge_duplicate_people

        await merge_duplicate_people()
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] person merge failed: {exc}")


async def _about_owner_refresh(started: Optional[datetime]) -> Dict[str, Any]:
    """Sleep's backstop for "Edward: about the owner": when the
    nightly turn left the page alone and something is new, the background
    model rewrites it (``about_owner.refresh_profile``). Bounded; never
    raises. ``EDWARD_ABOUT_OWNER_REFRESH=off`` is the kill switch."""
    if (os.getenv("EDWARD_ABOUT_OWNER_REFRESH", "on") or "on").strip().lower() == "off":
        return {}
    try:
        from services import about_owner

        out = await asyncio.wait_for(about_owner.refresh_profile(started=started),
                                     timeout=ABOUT_OWNER_REFRESH_TIMEOUT_SECONDS)
        return {"about_owner": out} if out else {}
    except Exception as exc:  # noqa: BLE001 — never fatal to the nightly
        print(f"[mind] about-{owner_name()} refresh failed: {type(exc).__name__}: {exc}")
        return {}


async def _after_nightly(*, sunday: bool, started: Optional[datetime] = None) -> Dict[str, Any]:
    """After a nightly turn — sleep, the only consolidator: Sunday's decay
    (its stamp goes on the row), the day's memories read again (its stamp too),
    the profile of the owner when the turn left it stale
    (; ``started`` is when the turn's pack was read) and housekeeping.
    No pulse here: the scheduler's nightly tick asks for the morning scene
    once the wake returns (``scheduler_service.NIGHTLY_PULSE_EXTRA``)."""
    detail = await _sunday_decay() if sunday else {}
    detail.update(await _sleep_tidy())
    detail.update(await _about_owner_refresh(started))
    await _sleep_upkeep()
    return detail


# ---- the messages shim: inbound is noticed, never woken for --------------

# How far back the fallback looks for inbound nobody stored (as ``_escalations``).
STORED_WINDOW_HOURS = 24


def _raw(ev: Any) -> Dict[str, Any]:
    raw = getattr(ev, "raw_data", None)
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def storable_inbound(ev: Any) -> bool:
    """May the shim store this event away (stamp it ``stored:``)? Never a
    ping (``triage_status`` ping or ``raw_data.ping``), never the owner
    asking Edward (``owner_direct``) and never an ``@edward`` — someone is
    waiting on those, and with the ping runner off a mention wake answers them. Only
    an iMessage can be one: an ``@edward`` email gets no mention
    wake, so it is stored like the rest (no source reads as iMessage). Pure."""
    if getattr(ev, "triage_status", None) == "ping":
        return False
    if (getattr(ev, "source", None) or "imessage") != "imessage":
        return True
    raw = _raw(ev)
    if raw.get("ping") or raw.get("owner_direct"):
        return False
    texts = [getattr(ev, "summary", None)] + [raw.get(k) for k in ("full_text", "normalized_body", "text", "body")]
    return not any(MENTION_RE.search(str(t)) for t in texts if t)


def _pending_mention_ids() -> Set[str]:
    out: Set[str] = set()
    for ids in _state.mention_ids.values():
        out |= {str(i) for i in ids or ()}
    return out


async def store_unseen_inbound() -> int:
    """The shim's fallback while ``noticing_service`` is not
    there: stamp escalated inbound nobody has seen (last 24 h) as
    ``stored:<pass>`` so Today does not flood with "waiting on you", and
    write one ``notice`` ledger row (``source="stub"``), as the stub does.
    Never a ping or a mention (``storable_inbound``)."""
    from sqlalchemy import select, update

    from services import event_ledger
    from services.database import HeartbeatEventModel, async_session

    cutoff = datetime.utcnow() - timedelta(hours=STORED_WINDOW_HOURS)
    waiting = _pending_mention_ids()
    async with async_session() as s:
        rows = (await s.execute(
            select(HeartbeatEventModel).where(
                HeartbeatEventModel.triage_status == "escalated", HeartbeatEventModel.notified_at.is_(None),
                HeartbeatEventModel.created_at >= cutoff))).scalars().all()
        ids = [r.id for r in rows if storable_inbound(r) and str(r.id) not in waiting]
        if not ids:
            return 0
        pass_id = uuid.uuid4().hex[:12]
        await s.execute(update(HeartbeatEventModel).where(HeartbeatEventModel.id.in_(ids))
                        .values(notified_at=datetime.utcnow(), notification_batch_id=f"stored:{pass_id}"))
        await s.commit()
    await event_ledger.record_event_now(kind="notice", source="stub", outcome="ok",
                                        reason=f"stored {len(ids)} inbound (no noticer)", ref_id=pass_id,
                                        detail={"events": len(ids)})
    print(f"[notice] stub stored events={len(ids)} pass={pass_id}")
    return len(ids)


def _notice_inbound() -> bool:
    """``request_wake("messages")``: hand inbound to the noticer
    (``noticing_service.request_notice(None)``), or store it here when the
    noticer is not there or fails. True when it was handed on."""
    try:
        from services import noticing_service
    except ImportError:
        noticing_service = None  # type: ignore[assignment]
    request = getattr(noticing_service, "request_notice", None) if noticing_service is not None else None
    if request is not None:
        try:
            out = request(None)
            if inspect.isawaitable(out):
                return _spawn(out)
            return out is None or bool(out)
        except Exception as exc:  # noqa: BLE001
            print(f"[mind] request_notice failed ({type(exc).__name__}: {exc}) — storing inbound here")
    return _spawn(store_unseen_inbound())


def _maybe_retry(reason: str, out: Dict[str, Any], *, attempt: int, extra: Optional[str],
                 message: Optional[str], required_tools: Optional[List[str]], profile: Dict[str, Any],
                 mention_ids: Optional[Sequence[str]] = None) -> None:
    if not should_retry_wake(reason, out, attempt):
        return
    from services.call_purpose import current_purpose

    nxt = int(attempt or 0) + 1
    delay = retry_delay(attempt)
    if nxt == 1 and out.get("error_class") == "PackTimeout":
        delay = min(delay, PACK_RETRY_DELAY_SECONDS)
    why = str(out.get("note") or out.get("error_class") or "unknown")
    carried = dict(profile)
    if message is not None:
        carried["message"] = retry_extra(message, nxt, why)
    kw: Dict[str, Any] = {}
    if mention_ids is not None:
        kw["mention_ids"] = list(mention_ids)
    scheduled = request_wake(reason, delay_s=delay, extra=retry_extra(extra, nxt, why),
                             required_tools=required_tools, attempt=nxt, profile=carried,
                             purpose=current_purpose(), **kw)
    if scheduled is False:
        print(f"[mind] the {reason} wake failed ({_one_line(why, 120)}); a retry of it is already pending")
    else:
        out["retrying"] = True  # what ``loop_close`` leaves to the retry
        print(f"[mind] the {reason} wake failed ({_one_line(why, 120)}); retry {nxt} of {MAX_WAKE_RETRIES} "
              f"in {delay:.0f}s")


def thread_for(reason: str, conversation_id: str) -> str:
    """The thread a wake runs in: the caller's, except that the nightly and
    the speaker have their own when the caller left the default. Pure."""
    if conversation_id == MIND_CONVERSATION_ID:
        if reason == "nightly":
            return NIGHTLY_CONVERSATION_ID
        if reason == "speak":
            return SPEAK_CONVERSATION_ID
        if reason == "free":
            return FREE_CONVERSATION_ID
        if reason == "pursuit":
            return PURSUIT_CONVERSATION_ID
    return conversation_id


async def wake(reason: str, *, extra: Optional[str] = None, required_tools: Optional[List[str]] = None,
               pack: Optional[MindPack] = None, message: Optional[str] = None,
               conversation_id: str = MIND_CONVERSATION_ID,
               system_prompt: Optional[str] = None, turn_source: str = "mind", skip_extraction: bool = False,
               max_history_chars: Optional[int] = None, record: bool = True,
               memory_query: Optional[str] = None, attempt: int = 0,
               mention_ids: Optional[Sequence[str]] = None, policy: Any = None,
               event_meta: Optional[Dict[str, Any]] = None, timeout_s: Optional[float] = None,
               own_errand: bool = False) -> Dict[str, Any]:
    """One wake (``_wake_once``) under its purpose label, shown as running
    in ``wake_state`` while it lasts (``GET /api/mind/now``), and a retry
    asked for when it failed transiently (``should_retry_wake``).
    ``attempt`` is how many retries came before this one; ``mention_ids``
    are the heartbeat events a mention wake was asked for.

    ``policy`` (the toolset's ``TurnPolicy``; else one is derived
    from the reason), ``event_meta`` (the scheduled event's metadata — a
    ``self`` wake keeps a promise made in a ping in that chat) and
    ``timeout_s`` (else ``wake_timeout_for``). ``wake("messages")`` is the inbound shim."""
    from services import wake_state

    if reason == "messages":
        handed = _notice_inbound()
        return {"ok": True, "skipped": True, "outcome": "left_alone",
                "note": "inbound is noticed, not woken for" + ("" if handed else " (could not hand it on)")}
    conversation_id = thread_for(reason, conversation_id)
    follow_through: Optional[FollowThrough] = None
    if reason == "self" and event_meta:
        try:
            follow_through = await follow_through_for(event_meta)
        except Exception as exc:  # noqa: BLE001
            print(f"[mind] could not resolve the follow-through: {exc}")
        if (follow_through is not None and follow_through_busy(follow_through)
                and int(event_meta.get("rearmed") or 0) < MAX_FOLLOW_THROUGH_REARMS):
            # A ping turn is talking in that chat right now: look again in
            # ten minutes rather than talk over it.
            try:
                event_id = await _rearm_follow_through(follow_through, event_meta, extra)
            except Exception as exc:  # noqa: BLE001
                print(f"[mind] could not re-arm the follow-through in {follow_through.chat_identifier}: {exc}")
                event_id = None
            if event_id is not None:
                note = (f"A ping turn is running in {follow_through.chat_name or follow_through.chat_identifier}; "
                        f"looking again in {FOLLOW_THROUGH_REARM_MINUTES} minutes")
                print(f"[mind] self wake re-armed: {note}")
                if record:
                    await _record_now(source=reason, outcome="skipped", note=note, tools=[],
                                      detail={"rearmed": event_id})
                return {"ok": True, "skipped": True, "rearmed": event_id, "note": note}
    own_pack = message is None and pack is None and record
    token = wake_state.begin(reason, conversation_id)
    from services import call_service
    try:
        # A call this wake places for whoever asked (a retry after a dropped
        # transfer) answers them too (``loop_close``).
        with _wake_purpose(reason, turn_source), call_service.asker_scope(event_meta if reason == "self" else None):
            out = await _wake_once(reason, extra=extra, required_tools=required_tools, pack=pack, message=message,
                                   conversation_id=conversation_id, system_prompt=system_prompt,
                                   turn_source=turn_source, skip_extraction=skip_extraction,
                                   max_history_chars=max_history_chars, record=record, memory_query=memory_query,
                                   mention_ids=mention_ids, policy=policy, follow_through=follow_through,
                                   event_meta=event_meta, timeout_s=timeout_s,
                                   triage=own_pack and triages_free_wake(reason, extra, attempt),
                                   own_errand=own_errand)
    finally:
        wake_state.end(token)
    try:
        _maybe_retry(reason, out, attempt=attempt, extra=extra, message=message, required_tools=required_tools,
                     profile=dict(conversation_id=conversation_id,
                                  system_prompt=system_prompt, turn_source=turn_source,
                                  skip_extraction=skip_extraction, max_history_chars=max_history_chars,
                                  record=record, policy=policy, event_meta=event_meta, timeout_s=timeout_s),
                     mention_ids=mention_ids)
    except Exception as exc:  # noqa: BLE001 — a retry that cannot be asked for never fails the wake
        print(f"[mind] could not ask for a retry of the {reason} wake: {exc}")
    if reason == "self" and isinstance(event_meta, dict) and event_meta.get("call_id") and isinstance(out, dict):
        # the wake that read a call's transcript, linked both ways
        # (thought → call → transcript).
        try:
            from services import call_service

            await call_service.note_followup(str(event_meta["call_id"]), out.get("thought_id"),
                                             ledger_id=out.get("ledger_id"))
        except Exception as exc:  # noqa: BLE001
            print(f"[mind] could not link the call follow-up: {exc}")
    if reason == "self" and isinstance(event_meta, dict) and isinstance(out, dict):
        # Closing the loop: a result somebody waits on in a
        # thread — told there, asked once more, or one plain line by code.
        try:
            from services import loop_close

            verdict = await loop_close.after_wake(event_meta, out)
            if verdict not in ("none", "reported"):
                print(f"[mind] loop close: {verdict}")
        except Exception as exc:  # noqa: BLE001
            print(f"[mind] could not close the loop: {exc}")
    return out


def _mention_reply_to(p: Optional[MindPack], mention_ids: Optional[Sequence[str]]) -> Tuple[str, ...]:
    """The chats a mention wake was asked in: its mentions' chats, else
    every escalation's. Pure."""
    if p is None:
        return ()
    wanted = {str(i) for i in mention_ids} if mention_ids else None
    out: List[str] = []
    for e in p.escalations or []:
        if wanted is not None and str(e.get("id")) not in wanted:
            continue
        chat = e.get("chat_identifier")
        if chat and chat not in out:
            out.append(str(chat))
    return tuple(out)


async def _skip_nightly(record: bool) -> Dict[str, Any]:
    """Nothing happened since the last nightly: one row, no model call;
    Sunday's decay still runs."""
    detail = await _sunday_decay() if is_sunday(_now()) else {}
    print(f"[mind] nightly skipped: {NIGHTLY_NOTHING_NOTE}")
    if record:
        kw: Dict[str, Any] = {"detail": detail} if detail else {}
        await _record_now(source="nightly", outcome="left_alone", note=NIGHTLY_NOTHING_NOTE, tools=[], **kw)
    return {"ok": True, "skipped": True, "outcome": "left_alone", "note": NIGHTLY_NOTHING_NOTE}


async def _skip_for_quota(reason: str, record: bool, sunday: bool) -> Dict[str, Any]:
    if record:
        from services import llm_spend

        detail = await _sunday_decay() if sunday else {}
        await _record_now(source=reason, outcome="skipped", note=llm_spend.quota_skip_note(), tools=[],
                          **({"detail": detail} if detail else {}))
    return {"ok": True, "skipped": True, "note": "quota exhausted"}


async def _wake_once(reason: str, *, extra: Optional[str] = None, required_tools: Optional[List[str]] = None,
                     pack: Optional[MindPack] = None, message: Optional[str] = None,
                     conversation_id: str = MIND_CONVERSATION_ID,
                     system_prompt: Optional[str] = None, turn_source: str = "mind", skip_extraction: bool = False,
                     max_history_chars: Optional[int] = None, record: bool = True,
                     memory_query: Optional[str] = None,
                     mention_ids: Optional[Sequence[str]] = None, policy: Any = None,
                     follow_through: Optional[FollowThrough] = None, event_meta: Optional[Dict[str, Any]] = None,
                     timeout_s: Optional[float] = None, triage: bool = False,
                     own_errand: bool = False) -> Dict[str, Any]:
    """One wake. Serialised per thread, bounded, recorded. Never raises —
    except a cancellation, which it records and passes on.

    The defaults are the mind: its pack, its thread, its ledger row. A
    caller may bring its own ``message`` (then no pack is collected, and the
    nightly's pre-check and after-steps do not run), thread, tool list,
    policy and system prompt — the surfaces pulse and the speaker do, with
    ``record=False`` for the pulse, which keeps its own ledger rows.
    ``own_errand``: its ``message`` stands for this reason's own pack (the
    judgement check), so ``is_legwork`` decides as it does for a real one.

    The pack is collected first, outside the lock and on
    its own deadline; turns in one thread run one at a time; a failed wake
    counts an attempt on the escalations it was served; retrieval embeds a
    digest of the pack. The turn runs under a policy and
    the nightly skips an empty day in code.
    """
    max_history_chars = history_chars_for(reason, max_history_chars)
    p: Optional[MindPack] = None
    own_pack = message is None and pack is None
    nightly = reason == "nightly" and own_pack and record
    sunday = nightly and is_sunday(_now())
    can_be_legwork = (message is None or own_errand) and turn_source == "mind" and follow_through is None and not required_tools
    legwork = own_errand and can_be_legwork and is_legwork(reason, event_meta, None)
    try:
        if nightly and not await nightly_has_material(_now()):
            return await _skip_nightly(record)
        exhausted = quota_state() == "exhausted"
        if exhausted and not (can_be_legwork and legwork_goes_on(reason, event_meta, p)):
            return await _skip_for_quota(reason, record, sunday)
        if message is None:
            try:
                p = pack or await _gather_pack(reason, extra)
            except asyncio.TimeoutError:
                why = (f"PackTimeout: the pack was not collected within {PACK_TIMEOUT_SECONDS:g}s; "
                       "no turn ran")
                print(f"[mind] wake failed ({reason}): {why}")
                if record:
                    await _record_now(source=reason, outcome="failed", note=why, tools=[],
                                      detail={"error_class": "PackTimeout"})
                # Transient: no turn ran, so nothing can happen
                # twice. Not retried, the night's reflection was lost with it.
                return {"ok": False, "skipped": False, "note": why, "error_class": "PackTimeout", "transient": True}
            except asyncio.CancelledError:
                await _settle_cancelled(reason, "pack", record=record)
                raise
            if not serves_escalations(reason):
                # Not this wake's to answer: unseen and unstamped.
                p = replace(p, escalations=[],
                            unavailable=[u for u in p.unavailable if not u.startswith("escalations")])
            if follow_through is not None:
                try:
                    ctx = await asyncio.wait_for(follow_through_context(follow_through, p.now),
                                                 timeout=PACK_SOURCE_TIMEOUT_SECONDS)
                except Exception as exc:  # noqa: BLE001
                    print(f"[mind] follow-through context unavailable: {exc}")
                    ctx = {"chat_identifier": follow_through.chat_identifier, "chat_name": follow_through.chat_name,
                           "why": follow_through.why, "thread": []}
                if ctx:
                    p = replace(p, follow_through=ctx)
            legwork = can_be_legwork and is_legwork(reason, event_meta, p)
            if exhausted and not legwork:
                return await _skip_for_quota(reason, record, sunday)
            message = render_pack(p)
            if triage and not exhausted:
                # A look before free time: the background route
                # over the same pack; rest ends it as a quiet free wake ends.
                try:
                    verdict, why, look = await triage_free_wake(message)
                except asyncio.CancelledError:
                    await _settle_cancelled(reason, "pack", record=record)
                    raise
                print(f"[mind] free-time look: {verdict} — {why}")
                if verdict == "rest":
                    note = f"{RESTED_NOTE}: {why}"[:MAX_NOTE_CHARS]
                    if record:
                        ledger_id = await _record_now(source=reason, outcome="left_alone", note=note, tools=[],
                                                      detail={"triage": "rest", **_seen_detail(p)})
                        # What the look thought opens with the rest, as any wake's thinking does.
                        await _keep_record(ledger_id, look, closing=why, p=p, message=message)
                    return {"ok": True, "skipped": False, "note": note, "outcome": "left_alone", "tools": [],
                            "triage": "rest"}
                p = replace(p, extra="\n".join(x for x in (p.extra, f"{CAUGHT_MY_EYE} {why}") if x))
                message = render_pack(p)
            _log_pack_sizes(reason, message)
            memory_query = memory_query or memory_query_for(p)
            if reason == "pursuit" and p.pursuits_due:
                # Count the look now, before the turn. Deliberately up front:
                # a wake that crashes, times out or says nothing has still
                # spent a look, so a pursuit that never progresses runs out of
                # checks instead of being asked forever.
                await _count_pursuit_looks(p)
    except Exception as exc:  # noqa: BLE001
        klass = _error_class(exc)
        why = f"{klass}: could not collect the pack: {str(exc)[:200]}"
        print(f"[mind] wake failed ({reason}): {why}")
        if record:
            await _record_now(source=reason, outcome="failed", note=why, tools=[])
        return {"ok": False, "skipped": False, "note": why, "error_class": klass,
                "transient": is_transient_error(exc)}

    lock = thread_lock(conversation_id)
    try:
        await lock.acquire()
    except asyncio.CancelledError:
        # The caller's bound ran out while another turn held the thread (a
        # wake_me behind a long nightly): no turn ran, nothing was served.
        await _settle_cancelled(reason, "waiting", record=record)
        raise
    # How far this wake got, for a cancellation from outside: ``before`` its
    # turn, in the ``turn``, ``after`` it, or ``settled`` once its row is
    # being written (a second row is never written).
    stage, counted = "before", False
    turn_timeout = float(timeout_s) if timeout_s else wake_timeout_for(reason, now=_now())
    try:
        # The turn this wake runs is the one finished after this point; a
        # record left from an earlier turn in this task is never journaled.
        prior_turn = _last_turn()
        from services import errands

        due = len(p.pursuits_due) if p is not None else 0
        off = await errands.wake_called_off(reason, p)
        if off:
            # The owner stopped it while it waited for its thread.
            stage = "settled"
            print(f"[mind] {reason} wake called off: {off}")
            if record:
                await _record_now(source=reason, outcome="skipped", note=off[:MAX_NOTE_CHARS], tools=[])
            return {"ok": True, "skipped": True, "called_off": True, "note": off}
        try:
            if p is not None and pack is None and (await _drop_handled_escalations(p) or len(p.pursuits_due) != due):
                message = render_pack(p)
                memory_query = memory_query_for(p)
            if required_tools and not mention_still_served(reason, mention_ids,
                                                           await _mentions_waiting(reason, mention_ids)):
                # The mention this wake was asked to answer is gone (the owner
                # pressed Done, another wake handled it, the mind gave up): the wake
                # still runs for what else waits, but nothing forces a reply
                # into a thread that no longer needs one.
                print(f"[mind] the {reason} wake's mentions are no longer waiting — no forced reply")
                required_tools = None
            # Whom this turn may reach (the toolset's TurnPolicy): the
            # caller's, else the reason's default.
            if policy is None:
                values = policy_values(reason, reply_to=_mention_reply_to(p, mention_ids) if reason == "mention"
                                       else (), follow_through=follow_through, timeout_s=turn_timeout)
                policy = make_policy(values)
            if conversation_id in _OWN_THREADS:
                await _ensure_conversation(conversation_id)
            settings = await _settings()
            graph = await _graph()
            from services.graph.tools import set_current_conversation_id
            try:
                set_current_conversation_id(conversation_id)
            except Exception:  # noqa: BLE001
                pass
            # The journal entry this wake may write gets its id now, so a push
            # or note the turn sends opens the entry, not this raw thread
            # (``thought_journal``). The pulse writes none.
            if turn_source in thought_journal.NEVER_JOURNAL_SOURCES:
                thought_journal.clear_entry()
            else:
                thought_journal.begin_entry()
            try:
                turn_model = model_for_wake(reason, turn_source, legwork)
                # Provenance: what this wake remembers points
                # at its reason and the heartbeat events it was served.
                from services import provenance_service
                from services.claude_routing import legwork_scope
                from services import one_edward

                one_edward.WOKEN_FOR.set(thought_journal.woke_for_line(p) or str(extra or ""))
                # What it starts is on the errand it is for (``errands``).
                with legwork_scope(legwork), errands.wake_scope(reason, p), provenance_service.source_context(
                        **provenance_service.wake_source_fields(reason, p.escalations if p else None)):
                    stage = "turn"
                    note = await asyncio.wait_for(
                        chat_with_memory(
                            turn_source=turn_source,
                            message=message,
                            conversation_id=conversation_id,
                            system_prompt=with_route_prompt(system_prompt or mind_system_prompt(reason),
                                                            settings.system_prompt or ""),
                            model=turn_model,
                            temperature=settings.temperature,
                            graph=graph,
                            required_tools=required_tools,
                            max_history_chars=max_history_chars,
                            extraction_profile="mind",
                            skip_extraction=skip_extraction,
                            memory_query=memory_query,
                            policy=policy,
                        ),
                        timeout=turn_timeout,
                    )
            finally:
                if p is not None and moves_last_wake(reason):
                    _state.last_wake_at = p.now
            stage = "after"
            # His closing sentences, whole, for the journal's "Why"; the
            # ledger keeps the first 300 characters as before.
            closing = str(note or "")
            note = " ".join(closing.split())[:MAX_NOTE_CHARS] or "(no note)"
            used: List[Dict[str, Any]] = []
            turn_id = acts = None
            try:
                from services import turn_ledger
                turn = turn_ledger.last_finished_turn()
                if turn is not None:
                    used, turn_id, acts = list(turn.tools or []), turn.id, getattr(turn, "actions", None)
            except Exception:  # noqa: BLE001
                pass
            outcome = wake_outcome(used, acts)
            stands = _what_stands(acts, turn_source)
            print(f"[mind] wake ({reason}) {outcome}: {note}")
            journal = dict(reason=reason, turn=_new_turn(prior_turn), turn_source=turn_source, closing=closing,
                           p=p, message=message, conversation_id=conversation_id)
            if not record:
                # A caller that keeps its own rows (the pulse, the judgement
                # check): its entry has no mind row.
                out = {"ok": True, "skipped": False, "note": note, "outcome": outcome, "tools": used,
                       "turn_id": turn_id, **stands}
                stage = "settled"
                thought_id = await _journal(**journal, ledger_id=None)
                if thought_id:
                    out["thought_id"] = thought_id
                return out
            detail: Dict[str, Any] = {}
            if nightly:
                # Sleep: decay on Sunday, the tidy, the synthesis;
                # the scheduler's tick pulses for the morning scene.
                detail.update(await _after_nightly(sunday=sunday, started=p.now if p is not None else None))
            detail.update(_seen_detail(p))
            stage = "settled"
            ledger_id = await _record_now(source=reason, outcome=outcome, note=note, tools=used, turn_id=turn_id,
                                          detail=detail)
            await _keep_record(ledger_id, _new_turn(prior_turn), closing=closing, p=p, message=message)
            if p is not None and p.escalations:
                try:
                    await _mark_considered([e["id"] for e in p.escalations], f"mind:{ledger_id or 'unrecorded'}")
                except Exception as exc:  # noqa: BLE001
                    print(f"[mind] could not stamp considered events: {exc}")
            out = {"ok": True, "skipped": False, "note": note, "outcome": outcome, "tools": used,
                   "turn_id": turn_id, "ledger_id": ledger_id, **stands}
            # A wake that chose to act becomes one entry the owner can read
            # (``thought_journal``); its id rides on the ledger row.
            thought_id = await _journal(**journal, ledger_id=ledger_id)
            if thought_id:
                out["thought_id"] = thought_id
            return out
        except Exception as exc:  # noqa: BLE001
            klass = _error_class(exc)
            if isinstance(exc, asyncio.TimeoutError):
                why = f"{klass}: the turn ran past {turn_timeout:g}s"
            else:
                why = f"{klass}: {str(exc)[:200]}"
            print(f"[mind] wake failed ({reason}): {why}")
            detail: Dict[str, Any] = {}
            if p is not None and p.escalations:
                counted = True
                why = await _count_failed_attempt([e["id"] for e in p.escalations], why, detail)
            ledger_id = None
            stage = "settled"
            # What the failed turn did before it died is on its row
            #, and decides whether it may be retried: never after
            # a delivered send, a push or a note.
            failed_turn = _new_turn(prior_turn)
            used = _tools_of(failed_turn)
            if record:
                ledger_id = await _record_now(source=reason, outcome="failed", note=why, tools=used,
                                              turn_id=getattr(failed_turn, "id", None), detail=detail)
            acts = list(getattr(failed_turn, "actions", None) or [])
            out = {"ok": False, "skipped": False, "note": why, "error_class": klass,
                   "transient": is_transient_error(exc),
                   "outcome": wake_outcome(used, getattr(failed_turn, "actions", None)),
                   **_what_stands(acts, turn_source)}
            # A wake can act and then die (a send cannot be taken back): what
            # it had done by then is still an entry, and says it stopped.
            thought_id = await _journal(
                reason=reason, turn=failed_turn, turn_source=turn_source,
                closing=f"This wake did not finish ({why[:200]}); the above is what it had done by then.",
                p=p, message=message, conversation_id=conversation_id, ledger_id=ledger_id)
            if thought_id:
                out["thought_id"] = thought_id
            return out
    except asyncio.CancelledError:
        # Cancelled from outside — the scheduler's bound,
        # shutdown. Settled once, then passed on: a cancellation is never
        # swallowed.
        if stage != "settled":
            ran = stage in ("turn", "after")
            await _settle_cancelled(
                reason, stage, record=record,
                served=[e["id"] for e in p.escalations] if ran and not counted and p is not None else (),
                journal=dict(reason=reason, turn=_new_turn(prior_turn), turn_source=turn_source, p=p,
                             message=message, conversation_id=conversation_id) if ran else None)
        raise
    finally:
        lock.release()


# A request that arrives while a mention wake is already running (its pack
# may be collected) is not dropped: exactly one more wake follows, if
# anything is still waiting then. A request before the wake starts is
# simply part of it — that is the coalescing.
REARM_REASONS = ("mention",)


def request_wake(reason: str, *, delay_s: float = 60.0, extra: Optional[str] = None,
                 required_tools: Optional[List[str]] = None, attempt: int = 0,
                 profile: Optional[Dict[str, Any]] = None, purpose: Optional[str] = None,
                 mention_ids: Optional[Sequence[str]] = None, key: Optional[str] = None) -> bool:
    """Ask for a wake soon; repeated asks within ``delay_s`` become one.
    Ten texts in a minute are one wake, not ten (pacing, not judgment).
    True when a new wake was scheduled, False when the ask joined one.

    ``messages`` is a shim: inbound goes to the noticer
    (``noticing_service.request_notice(None)``), or is stored here, so Today
    never floods and no model wakes for it.

    A retry (``attempt`` > 0) is kept apart from ordinary asks
    (its own slot, ``retry:<reason>``) so neither swallows the other; it
    carries the failed wake's ``profile`` (thread, tools, prompt, policy,
    event metadata …) and ``purpose`` label, and is skipped when a mention
    has nothing left waiting.

    ``mention_ids`` are the heartbeat events a mention wake is
    asked to answer; coalesced and rearmed asks merge them. A mention retry
    or follow-up whose mentions nobody waits on any more hands what else
    waits to the shim, or does nothing."""
    if reason == "messages":
        return _notice_inbound()
    st = _state
    ids = set(str(i) for i in mention_ids) if mention_ids else None
    if attempt:
        key = f"retry:{reason}"
        existing = st.pending.get(key)
        # A retry task asks for its own successor from inside itself; its
        # own slot is not "busy" to it (the chain used to stop after one).
        if existing is not None and not existing.done() and existing is not _current_task():
            return False
        _schedule_wake(st, reason, delay_s=delay_s, extra=extra, required_tools=required_tools,
                       attempt=attempt, profile=profile, purpose=purpose, key=key, mention_ids=ids)
        return True
    if key:     # an ask with words of its own (``one_edward.hand_on``): joining another would drop them
        existing = st.pending.get(key)
        if existing is not None and not existing.done():
            return False
        _schedule_wake(st, reason, delay_s=delay_s, extra=extra, required_tools=required_tools, key=key)
        return True
    existing = st.pending.get(reason)
    if existing is not None and not existing.done():
        if reason in REARM_REASONS and reason in st.running:
            if reason not in st.rearm:
                print(f"[mind] a {reason} arrived during a {reason} wake — one more wake will follow it")
            prior = st.rearm.get(reason) or {}
            st.rearm[reason] = {"delay_s": delay_s, "extra": extra, "required_tools": required_tools,
                                "mention_ids": _merge_ids(prior.get("mention_ids"), ids)}
        elif reason in st.mention_ids and ids is not None:
            st.mention_ids[reason] |= ids
        return False
    _schedule_wake(st, reason, delay_s=delay_s, extra=extra, required_tools=required_tools, mention_ids=ids)
    return True


def _current_task() -> Optional["asyncio.Task"]:
    try:
        return asyncio.current_task()
    except RuntimeError:
        return None


def _merge_ids(a: Optional[set], b: Optional[set]) -> Optional[set]:
    """Union of two id sets; unknown (None) only when both are unknown."""
    if a is None and b is None:
        return None
    return set(a or ()) | set(b or ())


def _schedule_wake(st: _State, reason: str, *, delay_s: float, extra: Optional[str],
                   required_tools: Optional[List[str]], rearmed: bool = False, attempt: int = 0,
                   profile: Optional[Dict[str, Any]] = None, purpose: Optional[str] = None,
                   key: Optional[str] = None, mention_ids: Optional[set] = None) -> None:
    key = key or reason
    asked = datetime.now(timezone.utc)
    st.due[key] = asked + timedelta(seconds=max(0.0, float(delay_s)))
    if mention_ids is not None:
        st.mention_ids[key] = set(mention_ids)
    else:
        st.mention_ids.pop(key, None)

    async def _later():
        cancelled = False
        try:
            await asyncio.sleep(delay_s)
            # Started: it is ``waking`` now, no longer the next wake. Its
            # mentions are fixed now; later asks rearm a follow-up.
            ids: Optional[set] = None
            if st.pending.get(key) is task:
                st.due.pop(key, None)
                ids = st.mention_ids.pop(key, None)
            if not attempt:
                st.running.add(reason)
            follow_up = bool(rearmed or (attempt and reason in REARM_REASONS))
            if follow_up and reason == "mention" and ids is not None:
                # Keyed on the mentions themselves, not "anything pending":
                # with the mind path on nearly every inbound line waits, so
                # the global check almost never skipped.
                ids = set(await _still_waiting(sorted(ids)))
            if follow_up and reason == "mention" and ids is not None and not ids:
                if await has_pending_escalations():
                    print(f"[mind] follow-up {reason} wake: its mentions are handled — the rest of the inbound "
                          "goes to the noticer")
                    request_wake("messages", delay_s=FOLLOW_UP_MESSAGES_DELAY_S)
                else:
                    print(f"[mind] follow-up {reason} wake skipped: nothing is waiting any more")
            elif follow_up and ids is None and not await has_pending_escalations():
                print(f"[mind] follow-up {reason} wake skipped: nothing is waiting any more")
            elif attempt and reason == "nightly" and await _nightly_ran_since(asked):
                print("[mind] nightly retry skipped: another nightly ran while it waited")
            elif attempt:
                from contextlib import nullcontext

                from services.call_purpose import purpose_scope

                kw = {k: v for k, v in (profile or {}).items() if v is not None}
                if ids is not None:
                    kw["mention_ids"] = sorted(ids)
                with (purpose_scope(purpose) if purpose else nullcontext()):
                    await wake(reason, extra=extra, required_tools=required_tools, attempt=attempt, **kw)
            elif ids is not None:
                await wake(reason, extra=extra, required_tools=required_tools, mention_ids=sorted(ids))
            else:
                await wake(reason, extra=extra, required_tools=required_tools)
        except asyncio.CancelledError:
            cancelled = True
        except Exception as exc:  # noqa: BLE001
            print(f"[mind] requested {reason} wake failed: {exc}")
        finally:
            if not attempt:
                st.running.discard(reason)
            if st.pending.get(key) is task:
                st.pending.pop(key, None)
                st.due.pop(key, None)
                st.mention_ids.pop(key, None)
            again = st.rearm.pop(reason, None) if not attempt else None
            if again is not None and not cancelled and st is _state:
                _schedule_wake(st, reason, delay_s=again["delay_s"], extra=again["extra"],
                               required_tools=again["required_tools"], rearmed=True,
                               mention_ids=again.get("mention_ids"))

    try:
        task = asyncio.get_running_loop().create_task(_later())
    except RuntimeError:
        st.due.pop(key, None)
        return
    st.pending[key] = task


def pending_wake_due() -> Optional[datetime]:
    """When the soonest requested wake (a coalesced ask, a retry) is due,
    or None. In-process; ``/api/mind/now`` folds it into ``next_wake_at``."""
    st = _state
    due = [st.due[k] for k, t in st.pending.items() if k in st.due and not t.done()]
    return min(due) if due else None


async def recent(limit: Optional[int] = 20, *, since: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """The mind's ledger, newest first (``limit=None``: all since ``since``)."""
    from sqlalchemy import desc, select

    from services.database import LedgerEventModel, async_session

    q = select(LedgerEventModel).where(LedgerEventModel.kind == "mind")
    if since is not None:
        naive = since.astimezone(timezone.utc).replace(tzinfo=None) if since.tzinfo else since
        q = q.where(LedgerEventModel.created_at >= naive)
    async with async_session() as s:
        rows = (await s.execute(q.order_by(desc(LedgerEventModel.created_at), desc(LedgerEventModel.id))
                                .limit(limit))).scalars().all()
    out = []
    for r in rows:
        try:
            detail = json.loads(r.detail_json) if r.detail_json else {}
        except ValueError:
            detail = {}
        row = {"id": r.id, "at": (r.created_at.isoformat() + "Z") if r.created_at else None,
               "source": r.source, "outcome": r.outcome, "note": r.reason, "turn_id": r.ref_id,
               "tools": detail.get("tools", []), "surfaces": detail.get("surfaces", []),
               "delivered": detail.get("delivered", False)}
        # The wake's journal entry, when it acted (``thought_journal``).
        if isinstance(detail.get("thought_id"), str) and detail["thought_id"]:
            row["thought_id"] = detail["thought_id"]
        out.append(row)
    return out


# ---- the owner's window ---------------------------------------------------------------

LOG_PUSH_WINDOW_S = 300  # a push counts as this wake's when sent within the turn's timeout before its row


async def log(days: int = 7) -> Dict[str, Any]:
    """The wakes of the last ``days``, each with the pushes it sent (from
    ``push_log``, by the mind's thread and time)."""
    from sqlalchemy import select

    from services.database import PushLogModel, async_session

    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    wakes = await recent(limit=400, since=since)

    pushes: List[Any] = []
    # A push from a wake is logged under the wake's journal entry
    # (it opens the entry); older ones are under the mind's thread.
    by_thought = {w["thought_id"]: w for w in wakes if w.get("thought_id")}
    try:
        naive_since = (since - timedelta(seconds=LOG_PUSH_WINDOW_S)).replace(tzinfo=None)
        async with async_session() as s:
            pushes = (await s.execute(
                select(PushLogModel).where(
                    PushLogModel.conversation_id.in_([MIND_CONVERSATION_ID, *by_thought]),
                    PushLogModel.sent_at >= naive_since)
            )).scalars().all()
    except Exception as exc:  # noqa: BLE001
        print(f"[mind] log: push ledger unavailable: {exc}")

    # A push belongs to the first wake recorded after it was sent (the
    # row is written when the turn ends), never to a later one as well.
    for w in wakes:
        w["pushes"] = []
    oldest_first = sorted((w for w in wakes if _parse_iso(w.get("at")) is not None),
                          key=lambda w: _parse_iso(w["at"]))
    for row in sorted(pushes, key=lambda r: r.sent_at or datetime.min):
        entry_wake = by_thought.get(row.conversation_id)
        if entry_wake is not None:
            entry_wake["pushes"].append({"id": row.id, "title": row.title, "opened": row.opened_at is not None,
                                         "held": row.held_reason, "url": row.url})
            continue
        sent = _aware(row.sent_at)
        if sent is None:
            continue
        for w in oldest_first:
            at = _parse_iso(w["at"])
            if at + timedelta(seconds=5) >= sent and (at - sent).total_seconds() <= LOG_PUSH_WINDOW_S:
                w["pushes"].append({"id": row.id, "title": row.title, "opened": row.opened_at is not None,
                                    "held": row.held_reason, "url": row.url})
                break
    return {"days": days, "wakes": wakes}


async def open_intentions() -> List[Dict[str, Any]]:
    """Live ``intention`` memories with the wake, if any, that is waiting on each."""
    from sqlalchemy import or_, select

    from services.database import MemoryModel, ScheduledEventModel, async_session
    from services.scheduled_events_service import linked_memory_id

    now = datetime.utcnow()
    async with async_session() as s:
        rows = (await s.execute(
            select(MemoryModel).where(
                MemoryModel.memory_type == "intention",
                or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > now),
            ).order_by(MemoryModel.created_at.desc()).limit(200)
        )).scalars().all()
        events = (await s.execute(
            select(ScheduledEventModel).where(
                ScheduledEventModel.status.in_(("pending", "processing")),
                ScheduledEventModel.event_metadata.isnot(None),
            ).order_by(ScheduledEventModel.next_fire_at.asc())
        )).scalars().all()
    waiting: Dict[str, Any] = {}
    for ev in events:
        mid = linked_memory_id(ev.event_metadata)
        if mid and mid not in waiting:
            try:
                why = (json.loads(ev.event_metadata or "{}") or {}).get("why")
            except ValueError:
                why = None
            waiting[mid] = {"event_id": ev.id, "next_fire_at": _iso(ev.next_fire_at), "next_fire_why": why or ev.description}
    out = []
    for r in rows:
        w = waiting.get(r.id, {})
        out.append({"id": r.id, "content": r.content, "created_at": _iso(r.created_at), "valid_until": _iso(r.valid_until),
                    "event_id": w.get("event_id"), "next_fire_at": w.get("next_fire_at"),
                    "next_fire_why": w.get("next_fire_why")})
    return out


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.isoformat() + ("" if dt.tzinfo else "Z")
