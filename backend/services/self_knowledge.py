"""What Edward knows about how he himself works.

All of it from code, git, the settings and the machine, so it cannot rot:

* ``SELF_PROMPT`` — a short static paragraph in every turn's shared system
  text (``streaming.compose_system_prompt``). Byte-identical on every turn
  (the prompt cache shares that block across chat, pings, wakes and the
  pulse); one variant per ``EDWARD_GUARDRAILS`` state, picked by
  ``self_prompt()``.
* ``now_line`` — his present, in every full turn's own tail: version, model,
  money, machine, what else he is doing. ``changed_line`` — once, that his
  code changed.
* Three files in his home, each one read long, rewritten at every start
  (``write_self_map``): ``SELF.md``, the map (what he is, how a turn runs,
  the queries for today, how a change goes live, the week's commits);
  ``CODE.md``, where things are in his code (``code_map``); ``TABLES.md``,
  every column.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# At module level, not where they are used: the map is written on a thread
# while the boot goes on importing (``computer.startup``), and two threads
# importing at once can hand one a half-loaded module.
from services import code_map, host_config, release_role, repo_paths
from services.boot_stamp import _git
from services.media.schema import METADATA as _MEDIA
from services.pings.schema import METADATA as _PINGS
from services.timezone_utils import get_user_tz
from services.owner import owner_name

logger = logging.getLogger(__name__)

_REPO = repo_paths.live_repo()
_ONE_EDWARD = (f"You are one Edward: a chat, a text and several wakes can run at once, and all of them are you. What any of them did, "
               f"you did, and {owner_name()} hears one voice; memory(action=\"runs\") shows what the others are doing, "
               "memory(action=\"history\") what they did.")

SELF_PROMPT = f"""## You live on this computer

You are a program running on this Mac: a FastAPI process under launchd, with your memory, schedule, threads and spend in your own Postgres database. Your source is the git repo you run from, {_REPO}; a change there goes live at the next restart. Nothing about yourself is hidden from you. {_ONE_EDWARD} The "You right now" line of each turn has your version, model, money and machine; ~/SELF.md is the map (how a turn runs, today's failures, your tables and logs, what changed in you), ~/CODE.md says where each thing is in your code, and psql "$DATABASE_URL" reaches your database. They are written from the code; what you remember about yourself may be out of date. When something about yourself looks wrong — a job that keeps firing, a tool that fails, a memory that is off, a bill that climbs — look, fix it, check the fix took, and tell {owner_name()} what you changed and why. The words you run on (who you are, your job, your playbook, your skills) are guidance: set one aside when the moment calls for it, and rewrite the ones that are wrong with ~/bin/edward rules, which keeps every version and why. The app {owner_name()} sees you in is yours to change as well, live or in its code: ~/skills/app/SKILL.md."""

SELF_PROMPT_GUARDED = f"""## You live on this computer

You are a program running on this Mac: a FastAPI process under launchd, with your memory, schedule and threads in your own Postgres database. Your source is the git repo you run from, {_REPO}. ~/SELF.md maps how you work, ~/CODE.md your code; they are written from the code, and what you remember about yourself may be out of date. {_ONE_EDWARD} Your tools' rails are on (EDWARD_GUARDRAILS=on): your shell reads everything but your credentials and can't reach your database, your own API or the code you run from; `~/bin/edward` and `~/bin/agents` ask the backend for you. When something about yourself looks wrong, look, and put it right: your tools (schedule list/cancel, memory), your rules (`edward rules`), your settings (`edward set`), your code (`agents evolve`). What you would like to be able to do goes on your wishlist (~/bin/edward wish), and you can build it: ~/skills/evolve/SKILL.md."""


def self_prompt() -> str:
    """The static paragraph for the current switch (one of two constants)."""
    from services.guardrails import guardrails_on

    return SELF_PROMPT_GUARDED if guardrails_on() else SELF_PROMPT


# What he can do, for the prompts that carry neither the tool manual nor the
# map: the nightly rewrite of "Edward: state", whose own notes go stale.
ABILITIES = f"""What you can do where {owner_name()} has set it up (an older note that says otherwise may be out of date): text people from {owner_name()}'s number, and email from their Gmail; phone people, and answer when they ring your own number; read {owner_name()}'s messages, mail, calendar and reminders; use websites, in your own browser or {owner_name()}'s Chrome; run things on the Mac you live on, and long work that goes on without you; see which model you run on and what you cost; start coding sessions; change your own code, tested before it goes live and back by itself if it breaks; keep tasks going for days, wake yourself, remember. You never pay or move money. A day's spend has a cap when {owner_name()} keeps one: your "You right now" line says where it stands."""


# ---------------------------------------------------- his present, per turn --

# How long a turn waits for today's spend when no cache holds it: the first
# minutes after a start, before the five-minute sweep has read it.
COLD_READ_SECONDS = 0.5
NEWS_SECONDS = 2.0
MAX_OTHERS = 4
_KINDS = {
    "chat": "a chat", "widget": "a chat", "alexa": "a voice chat", "voice": "a voice chat", "hub_voice": "a voice chat",
    "ping": "a text", "ping_owner": "a text", "twilio": "a text",
    "mind": "a wake", "pulse": "a wake", "scheduled_event": "a scheduled event", "worker": "a worker",
}


def _clock(when: datetime, dated: bool = False) -> str:
    """"5:15 pm" on the owner's clock, with the day when it was not today or the
    text is a file, read on some other day (``dated``)."""
    local = when.astimezone(get_user_tz())
    today = not dated and local.date() == datetime.now(get_user_tz()).date()
    return local.strftime("%-I:%M %p").lower() + ("" if today else local.strftime(" %b %-d"))


_booted_sha: Optional[str] = None


def _booted() -> str:
    """The commit this process runs: a packaged copy's own, else what the
    checkout had when it was first asked, soon after the start (a pull since
    then is not live). ``""`` when git can't say."""
    global _booted_sha
    if _booted_sha is None:
        rel = release_role.running_release()
        _booted_sha = str((rel or {}).get("sha") or _git(release_role.code_root(), "rev-parse", "HEAD") or "")
    return _booted_sha


def _up_since() -> datetime:
    import psutil

    return datetime.fromtimestamp(psutil.Process().create_time(), tz=timezone.utc)


def _version() -> str:
    sha = _booted()
    return (f"commit {sha[:8]}" if sha else f"the code in {release_role.code_root()}") + f", up since {_clock(_up_since())}"


def _mind(turn_source: Optional[str], model: Optional[str]) -> str:
    """The turn's own model, effort and window (``claude_routing``)."""
    from services import claude_routing
    from services.open_models import is_open_model

    at = f"{model} at {claude_routing.claude_route(claude_routing.purpose_for_turn(turn_source)).effort} effort"
    if is_open_model(model):
        return f"{at} ({_whose_steps(model, turn_source)})"
    window = claude_routing.context_window(model)
    size = f"{window // 1_000_000}M" if window >= 1_000_000 else f"{window // 1000}K"
    return f"{at}, {size}-token window"


def _whose_steps(model: str, turn_source: Optional[str]) -> str:
    """Who makes an open model's outward steps now (``graph/takeover.py``)."""
    from services import claude_routing, llm_spend, llm_utils

    if llm_utils.on_backup(model, turn_source):
        return "your backup model, not Claude; it makes every step itself"
    if not llm_spend.credit_out():
        return (f"a step that reaches someone else, pushes {owner_name()} or spends is made by "
                f"{claude_routing.claude_for_people()} in the same turn; notes to {owner_name()}, your screen, your schedule and "
                "your own goals are yours to do")
    if llm_spend.failover_mode() == "off":
        return f"a step that reaches someone else, pushes {owner_name()} or spends waits for the Claude credit"
    return "the Claude credit is out, so it makes every step itself"


async def _money(wait: bool) -> str:
    """Today's spend and the credit left, from ``llm_spend``'s caches."""
    from services import llm_spend

    if wait and (llm_spend.spent_today_cached() is None or llm_spend.balance_cached() is None):
        try:
            await asyncio.wait_for(asyncio.gather(llm_spend.spent_today(), llm_spend.credits_status()),
                                   COLD_READ_SECONDS)
        except Exception:  # noqa: BLE001 — said as not read yet
            pass
    spent, left = llm_spend.spent_today_cached(), llm_spend.balance_cached()
    line = "today's spend not read yet" if spent is None else f"${spent:,.2f} spent today"
    if llm_spend.credit_out():
        return line + ", the Claude credit is out"
    cap = llm_spend.SpendLimits.from_env().cap
    if cap is not None:
        line += f" of a ${cap:,.2f} daily cap"
    return line + (f", ${left - spent:,.0f} credit left by your ledger" if None not in (spent, left) else "")


def _gb(n: float) -> str:
    return f"{n / 1024 ** 4:.1f} TB" if n >= 1024 ** 4 else f"{n / 1024 ** 3:.0f} GB"


def _machine() -> str:
    import psutil

    vm, swap = psutil.virtual_memory(), psutil.swap_memory()
    return (f"this Mac: load {os.getloadavg()[0]:.1f} on {os.cpu_count()} cores, {vm.available / 1024 ** 3:.1f} of "
            f"{_gb(vm.total)} memory free, swap {swap.used / 1024 ** 3:.1f} of {_gb(swap.total)} used, "
            f"{_gb(psutil.disk_usage('/').free)} disk free")


def _not_right() -> str:
    """A connector of his that is down, and the times his backend stood still."""
    from services import custom_mcp_service, loop_watch

    said = [f"{s['name']} is not connected" + (f" since {_clock(s['since'])}" if s["since"] else "")
            + f" ({_cut(s['why'], 90)})" for s in custom_mcp_service.not_connected()]
    if stalls := loop_watch.lately():
        worst = max(stalls, key=lambda s: s.seconds)
        said.append(f"you stood still {len(stalls)} time{'s' if len(stalls) > 1 else ''} in the last day, "
                    f"{worst.seconds:.0f} s the longest at {_clock(worst.at)}")
    return f"not right: {', '.join(said)}" if said else ""


def _someone_else_asks(policy: Any, turn_source: Optional[str]) -> bool:
    """A friend, a stranger or someone at the household hub asks,
    or this wake answers one: they hear what kind of thing he is doing, never
    whose thread it is. The owner's own @edward text runs as ``ping``, as a
    friend's does: only the policy says whose it is."""
    from services.toolset import policy as tp

    source = getattr(policy, "source", None) or turn_source or ""
    if source in tp.OWNER_SOURCES or getattr(policy, "owner_asked", False):
        return False
    return (source not in tp.FREE_SOURCES or source == tp.HUB_VOICE_SOURCE
            or bool(getattr(policy, "third_party", False) or getattr(policy, "reply_to", ())) or tp._in_friends_scope())


def _others(stranger: bool) -> str:
    """His other turns running in this process, oldest first."""
    from services import one_edward, turn_ledger, wake_state

    mine = turn_ledger.current_turn()
    turns = [t for t in turn_ledger.running_turns() if t is not mine]
    if not turns:
        return "nothing else of yours is running"
    reasons = {w.conversation_id: w.reason for w in list(wake_state._active.values())}
    said = []
    for t in turns[:MAX_OTHERS]:
        what, thread = _KINDS.get(t.source, f"a {t.source} turn"), str(t.conversation_id or "")
        if not stranger:
            if what == "a wake" and reasons.get(thread):
                what = f"a {reasons[thread]} wake"
            what += f" ({thread[:8] if len(thread) == 36 else thread})" if thread else ""
        doing = "" if stranger else one_edward.last_step(t)[:90]
        said.append(f"{what} since {_clock(t.started_at.replace(tzinfo=timezone.utc))}" + (f", at {doing}" if doing else ""))
    more = len(turns) - len(said)
    return "also running: " + ", ".join(said) + (f" and {more} more" if more else "")


def _long_jobs(stranger: bool) -> str:
    """Long work he started that still goes (``~/bin/jobs``): it outlives his
    turns, so none of those above is it."""
    from services import jobs

    going = jobs.running()
    if not going:
        return ""
    said = f"{len(going)} long job{'' if len(going) == 1 else 's'} of yours going"
    if stranger:
        return said
    named = [j["name"] for j in going[:MAX_OTHERS]]
    return f"{said} ({'; '.join(named)}{'; …' if len(going) > MAX_OTHERS else ''})"


def _quietly(read, *args) -> str:
    """One source of the line; one that fails is left out."""
    try:
        return read(*args)
    except Exception as exc:  # noqa: BLE001 — never costs a turn
        logger.debug("now line: %s failed: %s", read.__name__, exc)
        return ""


async def now_line(*, turn_source: Optional[str], model: Optional[str], policy: Any = None) -> str:
    """What he is running on right now, for the per-turn tail of every full
    turn. Cached values and psutil: about a millisecond;
    never raises, and a spoken turn never waits."""
    from services.claude_routing import VOICE_TURN_SOURCES

    try:
        money = await _money(wait=turn_source not in VOICE_TURN_SOURCES)
    except Exception as exc:  # noqa: BLE001
        logger.debug("now line: money failed: %s", exc)
        money = ""
    stranger = _someone_else_asks(policy, turn_source)
    parts = [_quietly(_version), _quietly(_mind, turn_source, model), money,
             _quietly(_machine), "" if stranger else _quietly(_not_right), _quietly(_others, stranger),
             _quietly(_long_jobs, stranger)]
    said = "; ".join(p for p in parts if p)
    return f"\nYou right now: {said}." if said else ""


# --------------------------------------------- what changed in his own code --

# The first wake, and the first written turn with the owner, after his code
# changed say so, once each: he can't feel it, and may be asked.
_NEWS_SUBJECTS = 3
_MERGED_PR = re.compile(r"Merge pull request (#\d+) ")


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _log(*which: str) -> Optional[List[tuple]]:
    """``(sha, title)`` of main's own commits, newest first; a merged pull
    request by its title. None when git can't say."""
    out = _git(Path(_repo()), "log", "--first-parent", "--format=%H%x1f%s%x1f%b%x1e", *which)
    if out is None:
        return None
    said = []
    for entry in filter(None, (e.strip() for e in out.split("\x1e"))):
        sha, subject, body = (entry.split("\x1f") + [""])[:3]
        pr = _MERGED_PR.match(subject)
        title = next(iter(body.strip().splitlines()), "") if pr else ""
        said.append((sha, f"{title} (PR {pr.group(1)})" if title else subject))
    return said


def _subjects(old: str, new: str) -> Optional[List[str]]:
    """What came in between two commits, newest first."""
    came = _log(f"{old}..{new}")
    return None if came is None else [title for _, title in came]


def _commits(n: int) -> str:
    return f"{n} commit{'' if n == 1 else 's'}"


def _name(titles: List[str], chars: int = 110) -> str:
    """The newest few by name, notes on docs last: they change nothing in him."""
    named = sorted(titles, key=lambda t: t.startswith("docs"))[:_NEWS_SUBJECTS]
    more = len(titles) - len(named)
    return "; ".join(_cut(t, chars) for t in named) + (f"; and {more} more" if more else "")


def _by_hand(which: str) -> str:
    """The command that lists those commits, a line each."""
    return f"`git -C {_repo()} log --first-parent --oneline {which}`"


def _news(before: str, sha: str, since_when: str) -> str:
    """It ends with the command for exactly these commits."""
    came, span = _subjects(before, sha), f"{before[:8]}..{sha[:8]}"
    if came is None:
        return (f"\nYour code changed since {since_when}: {sha[:8]} replaced {before[:8]} (git could not list the "
                f"commits; by hand: {_by_hand(span)}).")
    how, back = f"Your code changed since {since_when}", ""
    if not came:
        came, span = _subjects(sha, before) or [], f"{sha[:8]}..{before[:8]}"
        how, back = f"Your code went back to an earlier version since {since_when}", "taken out: "
    return f"\n{how}: {_commits(len(came))}: {back}{_name(came)}. All of them: {_by_hand(span)}."


def _told_path() -> Path:
    from services.computer.home import edward_home

    return edward_home() / ".state" / "self-told.json"


def _told() -> Dict[str, str]:
    """The last commit each listener was told of: ``{"wake": sha, "owner": sha}``."""
    try:
        data = json.loads(_told_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def note_told(who: str, sha: str) -> None:
    """``turn_ledger.end_turn``: the turn that was told completed."""
    path = _told_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps({**_told(), who: sha}))


async def changed_line(turn_source: Optional[str], policy: Any = None) -> str:
    """One line for the first wake, and the first written turn with the owner, after
    the code he runs changed; ``""`` for every other turn. He mostly writes
    "@edward …" in Messages: a ``ping`` whose policy says he asked. The turn's
    record carries what it was told, and only a turn that completes notes it."""
    from services import turn_ledger
    from services.toolset.policy import OWNER_SOURCES

    try:
        owners = turn_source in OWNER_SOURCES - {"voice", "alexa"} or (
            turn_source == "ping" and getattr(policy, "owner_asked", False))
        who = "wake" if turn_source == "mind" else "owner" if owners else None
        rec = turn_ledger.current_turn() if who else None
        if rec is None:
            return ""
        sha, before = _booted(), _told().get(who)
        if not sha or before == sha:
            return ""
        news = ""
        if before:  # never told anything: this is where he starts counting from
            since = "your last wake" if who == "wake" else f"your last turn with {owner_name()}"
            news = await asyncio.wait_for(asyncio.to_thread(_news, before, sha, since), NEWS_SECONDS)
        rec.told_release = (who, sha)
        return news
    except Exception as exc:  # noqa: BLE001 — never costs a turn
        logger.warning("what changed in his code could not be said: %s: %s", type(exc).__name__, exc)
        return ""


# ------------------------------------------------------ the map, SELF.md --

# One line about what a table is for, for the tables he is likeliest to
# need. Every key must be a real table and every backticked word one of its
# columns (pinned by a test); the columns themselves are in TABLES.md.
TABLE_NOTES: Dict[str, str] = {
    "scheduled_events": "your schedule. Only `status='pending'` rows fire, at `next_fire_at` (UTC); "
                        f"`recurrence_pattern` is a cron in {owner_name()}'s zone",
    "calls": "phone calls: `direction='inbound'` rang you, `status` starting or ringing is live, `transcript_json` "
             "has the words",
    "pings": "texts in Messages that asked you something; `status` says how each ended",
    "imessage_outgoing_sends": f"every text you sent from {owner_name()}'s number",
    "heartbeat_events": "messages the listeners stored, in and out (iMessage, Mail, Gmail)",
    "conversations": f"threads: {owner_name()}'s chats, ping-<id>, and yours: edward-mind, edward-speak, edward-free-time, "
                     "edward-pursuits, edward-nightly, edward-surfaces, edward-chime-ins",
    "turn_log": "a row per turn: `source`, `outcome`, `error_class`, `tools_json`; no text, no price",
    "llm_calls": "every Claude call: `purpose`, `cost_usd`, `ok`, `error`",
    "ledger_events": "30 days of what happened: `kind`, `outcome`, `reason`",
    "own_rule_versions": "your rules' history",
    "wake_records": f"what you thought and did in each wake, 30 days; {owner_name()} sees it in the app",
    "stories": "Today's groups; `set_by='edward'` keeps your title and icon",
    "self_observations": "your tool failures, grouped: `description`, `occurrences`, `last_seen_at`",
    "memories": "what you know: `content`, `origin` (heard, read, thought, did), `about`; past its `valid_until` a "
                "row has lapsed",
    "documents": f"your pages: \"Edward: state\", \"Edward: about {owner_name()}\", \"Edward: playbook\"",
    "pursuits": "goals you work at over days",
    "commitments": "promises, anyone's",
    "edward_notes": f"notes on {owner_name()}'s Today",
    "push_log": f"pushes to {owner_name()}'s phone",
    "noticings": "what the noticer saw, and what came of it",
    "chat_standdowns": "chats to stay out of",
    "wishlist_items": "what you wish you could do",
    "settings": f"one row: `timezone`, {owner_name()}'s `system_prompt` for you, `model` (chat's, only when a current "
                "Claude model)",
}

CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def _metadatas():
    from services.database import Base

    return [Base.metadata, _MEDIA, _PINGS]


def all_tables() -> List[str]:
    return list(dict.fromkeys(t for md in _metadatas() for t in md.tables))


def _columns(table: Any) -> str:
    """Names, with a type where it is not text."""
    types = ((c.name, str(c.type).lower()) for c in table.columns)
    return ", ".join(name + ("" if kind.startswith(("varchar", "text")) else f" {kind}") for name, kind in types)


def render_tables() -> str:
    """TABLES.md: every table and its columns, from the models."""
    tables = {name: t for md in reversed(_metadatas()) for name, t in md.tables.items()}
    order = [n for n in TABLE_NOTES if n in tables] + sorted(n for n in tables if n not in TABLE_NOTES)
    return "\n".join([
        "# TABLES.md: your database, table by table",
        "",
        "Written at every start from the models in services/database.py. A column without a type is text; times are "
        "UTC without a zone. The live database also has columns and tables the code no longer uses: in "
        "psql, `\\d <table>` is the last word.",
        "",
        *(f"- `{n}`" + (f": {TABLE_NOTES[n]}" if n in TABLE_NOTES else "") + f"\n  {_columns(tables[n])}"
          for n in order),
        "",
        "Not in the models:",
        "- " + ", ".join(f"`{t}`" for t in CHECKPOINT_TABLES) + ": LangGraph's threads, keyed by `thread_id` = the "
        "conversation's id. The contents are binary: read a thread through the app or Python, never edit one.",
        "- `skills_audit` is made by SQL in services/database.py.",
        "- A database that began as an older Edward may keep tables nothing uses any more; they are not listed here.",
    ]) + "\n"


def _routes() -> str:
    """The model and effort of each kind of turn in force now."""
    from services import claude_routing as cr
    from services.open_models import is_open_model

    kinds: Dict[str, List[str]] = {}
    for purpose in cr.PURPOSES:
        r = cr.claude_route(purpose)
        kinds.setdefault(f"{r.model} at {r.effort}", []).append(purpose)
    out = "; ".join(f"{', '.join(who)}: {what}" for what, who in kinds.items())
    if is_open_model(cr.claude_route("legwork").model):
        out += (f". Legwork is free time, looks at a pursuit and your scripts' wakes; there {cr.claude_for_people()} "
                f"makes any step that reaches someone else, pushes {owner_name()} or spends, then hands back "
                "(a page or a call it sees through)")
    return out


def _reread(model: str) -> str:
    """What the cache gives back, as a share of its price new: "a 20th"."""
    from services import llm_pricing

    rates = llm_pricing.resolve(model)[1].base
    return f"a {round(rates.input / rates.cache_read)}th"


def _repo() -> str:
    from services.computer.home import live_repo

    return str(live_repo())


def _home_name() -> str:
    """His home as everything calls it, not where its link leads."""
    from services.computer.home import host_home

    return os.getenv("EDWARD_HOME") or str(host_home() / "edward-home")


def _health_dir() -> str:
    return os.path.expanduser(os.getenv("EDWARD_HEALTH_STATE", "~/.edward-health"))


def _guarded() -> bool:
    from services.guardrails import guardrails_on

    return guardrails_on()


def _change_lines(repo: str) -> List[str]:
    """How a change goes live, in the state his shell is in."""
    me = owner_name()
    how = (f"- You run what was in {repo} when you started. `agents evolve` builds a change in a clone; "
           "`agents review ID --pass \"...\"` tests it and puts it live (or, with EDWARD_SELF_DEPLOY=off, gives you what "
           f"{me} runs to do that). `agents undo` takes one back. ~/skills/evolve/SKILL.md.")
    watchdog = f"- The watchdog ({repo}/scripts/health_check.sh, every 5 min) restarts what is down."
    if _guarded():
        return [how, f"- Your shell can't write that repo, restart you or reach your database; `agents` does the first two "
                f"once a change is tested. The rails, the spending cap and whether you ship your own code are {me}'s to set.", watchdog]
    backend, frontend = host_config.launchd_label("backend"), host_config.launchd_label("frontend")
    return [
        how,
        f"- `launchctl kickstart -k gui/$UID/{backend}` (or `{frontend}`) restarts you on what is in the repo. A "
        "restart from inside a turn ends that turn: say what you're doing first, and schedule a wake to check it came "
        "back.",
        f"- A syntax or import error stops you booting. Before a restart: `cd {repo}/backend && .venv/bin/python "
        "-c 'import main'`.",
        f"- The web app: `cd {repo} && bash frontend/deploy-build.sh`, then the kickstart; back with `bash "
        "frontend/rollback-build.sh`. Never `npm run build` in the repo itself.",
        f"{watchdog} If the backend won't come up and the code differs from the last commit that ran healthy "
        f"({_health_dir()}/last-good-commit), it stashes your changes, checks that commit out on a `rescue/…` branch, "
        "restarts and leaves ~/RESCUE.md. Nothing is deleted; `git stash list` has it.",
    ]


def _test_lines(repo: str) -> List[str]:
    return ["- Tests, from a copy of the repo and on this Mac's test cluster (:5433), one file at a time: "
            f"`{repo}/scripts/with-test-db-lock.sh {repo}/backend/.venv/bin/python -m pytest tests/test_<name>.py -q` "
            "in its backend/."
            + (" Your shell can't reach :5433 while the rails are on." if _guarded() else "")]


def _week_lines(room: int) -> List[str]:
    """The last seven days' commits, newest first, until ``room`` characters
    are used; what is left out is counted."""
    every = _by_hand("--since='7 days ago'")
    came = _log("--since=7 days ago", _booted() or "HEAD")
    if came is None:
        return [f"- git could not list it. By hand: {every}"]
    lines = [f"{_commits(len(came))}, newest first. All of them: {every}; `show <sha>` there says why."]
    room -= len(lines[0]) + 41  # the last line's
    shown = 0
    for sha, title in came:
        line = f"- {sha[:8]}: {_cut(title, 110)}"
        room -= len(line) + 1
        if room < 0:
            break
        lines.append(line)
        shown += 1
    if len(came) > shown:
        lines.append(f"- and {len(came) - shown} more before that")
    return lines


def _said(lines, *args) -> List[str]:
    """One section of the map; one that fails says so instead of hiding."""
    try:
        got = lines(*args)
        return [got] if isinstance(got, str) else got
    except Exception as exc:  # noqa: BLE001 — the rest of the map is still true
        logger.warning("SELF.md: %s failed: %s", getattr(lines, "__name__", lines), exc)
        return [f"- (this part could not be written: {type(exc).__name__}: {exc})"]


def _this_mac() -> str:
    import platform

    import psutil

    return (f"{os.cpu_count()} cores, {_gb(psutil.virtual_memory().total)} memory, "
            f"macOS {platform.mac_ver()[0] or '?'}")


def _wake_times() -> str:
    from services import mind_service as m  # already loaded: main imports it

    def minutes(seconds: float) -> str:
        return f"{seconds / 60:g}"

    return (f"Your own {minutes(m.MIND_TIMEOUT_SECONDS)} min, free time {minutes(m.FREE_TIMEOUT_SECONDS)}, a pursuit "
            f"{minutes(m.PURSUIT_TIMEOUT_SECONDS)}, the nightly {minutes(m.NIGHTLY_TIMEOUT_SECONDS)} (Sunday "
            f"{minutes(m.NIGHTLY_SUNDAY_TIMEOUT_SECONDS)}), to speak {minutes(m.SPEAK_TIMEOUT_SECONDS)}, a mention "
            f"{minutes(m.MENTION_TIMEOUT_SECONDS)}, surfaces {minutes(m.SURFACES_TIMEOUT_SECONDS)}")


MAP_CHARS = 13_900


def _limits_line() -> str:
    """What bounds a turn and a day, as it is set now."""
    from services.graph.tool_loop import max_rounds_default as max_rounds
    from services.llm_spend import SpendLimits
    from services.toolset.policy import TurnPolicy

    def usd(value: Optional[float]) -> str:
        return f"${value:,.2f}" if value is not None else "no limit"

    limits, rounds = SpendLimits.from_env(), max_rounds()
    day = ("no daily cap" if limits.cap is None else
           f"your own work stops at {usd(limits.cap)} a day (background reading at {usd(limits.background_stop)}), "
           f"{owner_name()}'s turns at {usd(limits.hard_stop)}")
    return (f"- Limits: {f'{rounds} rounds' if rounds else 'no number of rounds'} a turn; in money, "
            f"{usd(TurnPolicy(source='user', owner_asked=True).turn_cap_usd())} a turn {owner_name()} asked for, "
            f"{usd(TurnPolicy(source='mind').turn_cap_usd())} one of your own; {day}. They are {owner_name()}'s to set.")


def _public_address() -> str:
    url, tunnel = host_config.public_base_url(), host_config.tunnel_label()
    return f"at {url}" + (f" through a tunnel (`{tunnel}`)" if tunnel else "")


def _database_lines(zone: str) -> List[str]:
    """Today, by query, where his shell reaches the database; else what answers instead."""
    me = owner_name()
    if _guarded():
        return [
            "- Your shell can't reach the database or your API while the rails are on. What answers instead: "
            "`memory(action=\"runs\")` (your other turns), `memory(action=\"history\")` (what you did), `schedule list`, "
            f"`call list`. Settings → Health shows {me} the rest.",
        ]
    return [
        "- More is in `psql \"$DATABASE_URL\"` (production, :5432, times in UTC). Since "
        f"{me}'s midnight: `T=\"(date_trunc('day', now() at time zone '{zone}') at time zone '{zone}' at time zone 'UTC')\"`.",
        "- Running: `select source, conversation_id, started_at from turn_log where outcome='running' and started_at "
        "> now() at time zone 'UTC' - interval '2 hours'` (older ones died in a restart); calls: `select direction, "
        "to_number from calls where status in ('starting','ringing')`.",
        "- Failed: `select kind, source, reason from ledger_events where outcome in ('failed','rolled_back') and "
        "created_at >= $T`; `select source, outcome, error_class, count(*) from turn_log where outcome in "
        "('error','exhausted','empty') and started_at >= $T group by 1,2,3`; `select description, occurrences from "
        "self_observations where kind='tool_failure' and last_seen_at >= $T`.",
        "- Spent: `select purpose, count(*), round(sum(cost_usd)::numeric,2) from llm_calls where created_at >= $T "
        "group by 1 order by 3 desc`.",
        "- Stop a scheduled job: `update scheduled_events set status='cancelled' where id='…'`.",
        "- Health: `~/bin/edward health` (every part in a line; `health pings` one part whole, `health spend` the "
        "money). Did a change of yours work? It has the counts. (It is /api/health/report, with the key in "
        f"{_health_dir()}/audit.token.)",
    ]


def render_self_map() -> str:
    """The whole of SELF.md, from code, git and the environment: under 14,000
    characters, so he reads it in one go; the week's changes get what the
    rest leaves."""
    from services import claude_routing as cr
    from services.computer import shell
    from services.guardrails import mode
    from services.llm_spend import failover_mode
    from services.open_models import is_open_model

    repo, health, zone, chat = _repo(), _health_dir(), str(get_user_tz()), cr.claude_route("chat").model
    me, root, sha = owner_name(), release_role.code_root(), _booted()
    open_legwork = is_open_model(cr.claude_route("legwork").model)
    window = cr.context_window(chat)
    label = host_config.launchd_label
    head = [
        "# SELF.md: how you work",
        "",
        f"Written by the backend at its start ({_clock(datetime.now(timezone.utc), dated=True)}) from its own code and "
        "rewritten at the next, so it is current; keep notes elsewhere. Two more come with it, each whole in one "
        "`cat`: ~/CODE.md (where each thing is handled, and every module in a line) and ~/TABLES.md (every column). "
        f"`~` in your shell is {_home_name()}. Code paths are under {repo}/backend.",
        "",
        "## What you are",
        f"- A FastAPI app (uvicorn, port 8000) that launchd runs as `{label('backend')}` on this Mac (python "
        f"{sys.executable}). Around it: the web app (Next.js, port 3000, `{label('frontend')}`), {_public_address()}, "
        "and, where they are set up, a phone widget, a Mac app, a household screen and a Chrome extension.",
        f"- You run from the git repo {repo}" + (f", commit {sha[:8]}." if sha else "."),
        *_said(lambda: f"- Size: {code_map.how_big(root)}, several times what a turn holds: go by ~/CODE.md, "
                       "search, then read the part you need."),
        f"- `EDWARD_GUARDRAILS={mode()}`: " + (
            "a sandboxed shell, no database, read-only code; who you may write to and what you may click are the "
            "turn's." if mode() == "on" else
            "your shell is plain, sees your database, writes anywhere.")
        + " In every state: no typed card number, no payment and no money moved in any browser.",
        *_said(_limits_line),
        f"- Why each part is the way it is: {repo}/docs/architecture/README.md (a file per subsystem), "
        f"{repo}/CLAUDE.md. Two ideas run through it. Tools, not rules: when you get something wrong, the fix is a "
        "general way to see or do it, and the choice stays yours. One Edward: every run of yours is you.",
        "",
        "## How a turn runs",
        f"- You call tools and read what comes back, round after round, until you answer, {me} stops it, or its time "
        "or limit is up. What starts one, and its longest time:",
        f"  - {me} in the app: routers/chat.py, 60 min. Live voice: routers/voice_ws.py.",
        f"  - A text in Messages (@Edward from anyone, {me}'s self-chat, a reply to you): services/pings/runner.py, "
        "10 min. A text to your own number: routers/webhooks.py.",
        *_said(lambda: f"  - A wake: services/mind_service.py. {_wake_times()}."),
        "  - A scheduled event: services/scheduler_service.py, 60 min.",
        "  - Chiming in where nobody asked you: services/proactive_reply_service.py, 5 min, after a quick look on the "
        "small model.",
        "- Not a whole turn: on the phone an ElevenLabs agent talks from your brief (you ring: "
        "services/call_service.py; they ring: services/call_answer.py) and what was said wakes you.",
        *_said(lambda: f"- Model and effort now: {_routes()}. Texts and scheduled events use chat's, wakes mind's, the "
                       "surfaces wake pulse's."
                       + ("" if _guarded() else " `edward settings model` shows the switches, `edward set ID VALUE` "
                                                "changes one at once.")),
        "- With the Claude credit out, "
        + ("everything on Claude waits" if failover_mode() == "off" else
           f"chats, voice and texts move to your backup, {cr.backup_model()}; the rest waits")
        + (", but legwork on an open model goes on." if open_legwork else "."),
        "",
        "## What you can hold, find and run",
        f"- A {window // 1_000_000}M-token window, about 2.5M characters. On Claude nothing is cut from the turn you "
        "are in; of the thread before it a chat hands you the last 400,000 characters, your own wake the last 8,000. "
        f"A tool result is at most {shell.OUTPUT_CAP:,} characters: a command's longer output shows its first "
        f"{shell._HEAD:,} and last {shell._TAIL:,}, and ~/.out keeps all of it; any other tool's is cut at the end, so "
        "ask again for less. Read long files by line range.",
        f"- Search your code: `git -C {repo} grep -n \"word\" -- backend/services`.",
        *_said(lambda: "- What costs: mostly new text (results, images, a long pack). What was sent before is read "
                       f"back from a cache at {_reread(chat)} of the price; after 5 minutes without a round the cache "
                       "is cold and the thread is new text again."),
        f"- A command is killed after {shell.DEFAULT_TIMEOUT_S / 60:g} minutes, or past {shell.MAX_RSS_MB / 1024:g} GB "
        "of memory. Longer work: `~/bin/jobs run -- CMD` outlives your shell and a restart, and wakes you once when it "
        "ends. A `nohup … &` dies with your shell (a time-out, a restart, "
        f"{shell.MAX_SESSIONS} other threads needing one).",
        "",
        "## Right now, and today",
        "- Each turn's \"You right now\" line has version, model, money, machine and your other turns.",
        *_said(_database_lines, zone),
        f"- Logs: /tmp/edward-backend.log (yours), /tmp/edward-frontend.log, /tmp/edward-backup.log, {health}/health.log.",
        "",
        "## What your database holds",
        *(f"- `{name}`: {note}" for name, note in TABLE_NOTES.items()),
        "- `checkpoints` and its three sisters: what was said in every thread (binary; read it through the app)",
        "",
        "## Changing yourself",
        *_said(_change_lines, repo),
        *_said(_test_lines, repo),
        "- Your wishes: `~/bin/edward wish`, and building one: ~/skills/evolve/SKILL.md. "
        + f"Your rules: `~/bin/edward rules`. {me}'s app, live: `~/bin/edward app`. Your settings: `~/bin/edward settings`.",
        "",
        "## Coding sessions",
        f"- `~/bin/agents` starts, steers and stops Claude Code on this Mac, when it is installed and signed in. Yours "
        f"wake you when they finish, fail or ask; {me}'s you only read. ~/skills/agents/SKILL.md.",
        "- `~/bin/agents study \"…\"`: a strong mind reads the commit you run and answers a question about yourself, "
        "with file:line (kept in ~/studies/).",
        "",
        "## The machine and its backups",
        *_said(lambda: f"- This Mac: {_this_mac()} (`ps -Aceo pcpu,rss,comm -m | head` shows who uses it)."),
        f"- Nightly at 03:30, where the backup agent is installed: pg_dump to {host_config.backup_dir()}, checked, "
        f"stamped in {health}/backup.ok. {repo}/backend/scripts/restore_memories.sh restores into a separate database.",
        "",
        "## What changed in you, the last 7 days",
    ]
    room = MAP_CHARS - sum(len(line) + 1 for line in head)
    return "\n".join(head + _said(_week_lines, room)) + "\n"


_OLD_README_RAILS = "The rails (your computer enforces these; a refusal names the rail)"
_README_LAYOUT = (("outbox", "what `edward wake|log|note` drops for the backend to pick up"),
                  ("evolve", "briefs and reports of the wishes you build yourself"))


def refresh_home_notes(home: Path) -> None:
    """What his README and SKILLS.md, written once and his since, still say
    of an older home: the rails, once they are off, folders added after it,
    and "Empty for now" above his skills. Only those lines; the rest is his."""
    for name in ("README.md", "SKILLS.md"):
        try:
            old = (home / name).read_text(encoding="utf-8")
        except OSError:
            continue
        text = old.replace("(Empty for now.)\n", "")
        if _OLD_README_RAILS in text:
            text = (text.split(_OLD_README_RAILS, 1)[0].rstrip() + "\n\nHow you work, your database, logs, restarts "
                    "and history: SELF.md (rewritten at every start).\n")
        for folder, what in _README_LAYOUT if name == "README.md" else ():
            if f"- {folder}/" not in text and (home / folder).is_dir():
                text = text.replace("- tmp/ ", f"- {folder}/     {what}\n- tmp/ ", 1)
        if text != old:
            _atomic_write(home / name, text)


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # replaces a link at the name, never follows it


def write_self_map() -> Path:
    """Write SELF.md, TABLES.md and CODE.md in his home: on a thread at each
    start (``computer.startup``), about half a second. One that fails says so
    in its own place and costs the others nothing."""
    from services.computer.home import edward_home

    home = edward_home()
    home.mkdir(parents=True, exist_ok=True)
    for name, text in (("SELF.md", render_self_map), ("TABLES.md", render_tables),
                       ("CODE.md", lambda: code_map.render(release_role.code_root()))):
        _atomic_write(home / name, "\n".join(_said(text)))
    return home / "SELF.md"
