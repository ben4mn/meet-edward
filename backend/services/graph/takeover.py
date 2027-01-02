"""Claude takes over inside a turn an open model began.

Legwork may run on a cheap open model (``claude_routing``'s ``legwork``
route). It reads, looks and works things out, and keeps Edward's own things: a
note on the owner's Today, his stage and the widget, his own schedule and goals. It
never makes the step that reaches somebody else, pushes the owner, spends money or
ships code. The tool loop asks here before it runs what an open model called:

* ``steps_for_claude`` — the calls that are Claude's to make, by the tiers the
  toolset already has (``toolset/names.py``) less what is his own
  (``_his_own``), what a shell command or a script it runs says, and what a
  control on a page says;
* ``hand_over`` — nothing of that response has run: it is dropped whole, and
  the mind's Claude answers the same conversation instead, with everything
  found so far, deciding for itself;
* ``hand_back`` — Claude made its step and it went through: the open model goes
  on from there. A job of many steps (a page, a call, code) stays with Claude to the end of the turn (``_whole_job``);
* ``after_failure`` — the open model's host failed (or is out of credit): the
  mind's Claude goes on from the same place. Claude's credit ran out after it
  took over: the open model it began on goes on.

While Claude's credit is out there is no handover: the open model makes the
step itself, or, with ``EDWARD_LLM_FAILOVER=off``, leaves it
(``LEFT_FOR_LATER``) and goes on. A person's turn that began on the backup
model (``llm_utils.on_backup``) keeps every step to its end.

One log line each time; the turn's own words never mention it.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from services import claude_routing, llm_spend, llm_utils, open_models
from services.graph.history_window import scaffolding_note
from services.toolset import names

logger = logging.getLogger(__name__)

LEFT_FOR_LATER = ("Tool error: not done. A step that reaches someone, spends or commits waits until your Claude credit "
                  "is back. Don't look for another way to do it: go on with what needs no such step, and say in your "
                  "closing note what is left to do.")
CLAUDES_TIERS = ("outward", "commitment", "surface")
SCRIPT_MAX_BYTES = 400_000
FOUND_CHARS = 6000
_SCRIPT = re.compile(r"\.(?:py|sh|bash|zsh|js|mjs|cjs|ts|rb|pl|applescript|scpt)$", re.I)
_INTERPRETER = re.compile(r"^(?:python[\d.]*|bash|sh|zsh|node|ruby|perl|uv|run|source|\.)$")
_READERS = frozenset({"cat", "head", "tail", "less", "grep", "rg", "sed", "awk", "wc", "ls", "diff", "stat", "file", "echo",
                      "find", "cp", "mv", "rm", "mkdir", "chmod", "touch", "jq", "cd"})
_HOUSE_TOOLS = frozenset({"edward", "mac", "agents", "jobs"})
_HANDS_OR_CODE = re.compile(
    r"\b(?:osascript|cliclick|playwright)\b|(?:^|[/;|&(\s])(?:agents\s+(?:start|run|send|evolve|pr|ship|undo|review|budget)"
    r"|mac\s+(?:click|drag|type|key|menu))\b|" + names.GH_WRITES, re.I)
_SEARCH_FIELD = re.compile(r"\b(?:search|find|filter|keywords?)\b", re.I)
_COOKIES = re.compile(r"\bcookies?\b|^accept all$", re.I)
# A button that takes a form a step further. Turning a page ("Next page") does not.
_LEADS_ON = re.compile(r"\b(?:continue|next(?!\s+(?:page|results?|slide|photo|image|picture|month|week|day)\b)|proceed|confirm|finish|done"
                       r"|complete|agree|reserve)\b", re.I)
_PRESSES = ("enter", "return", "space", " ")


def on_open_model(ctx: Any) -> bool:
    return open_models.is_open_model(ctx.model)


# -------------------------------------------------------- whose step it is --

def _makes_every_step(ctx: Any) -> bool:
    """Does the open model make the outward steps too: Claude's credit is out,
    or the turn began on the backup?"""
    if llm_spend.credit_out():
        return llm_spend.failover_mode() != "off"
    return llm_utils.on_backup(ctx.model, ctx.turn_source)


async def steps_for_claude(ctx: Any, tool_calls: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The calls of an open model's response that it may not make."""
    if not on_open_model(ctx) or _makes_every_step(ctx):
        return []
    from services.graph.tool_loop import _resolve

    by_name = {t.name: t for t in ctx.tools}
    out = []
    for call in tool_calls:
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        try:
            mine = await is_claudes(*_resolve(str(call.get("name") or ""), args, by_name), ctx.conversation_id)
        except Exception as exc:  # noqa: BLE001 — when it cannot be told, it is Claude's
            logger.warning("[takeover] could not judge %s: %s", call.get("name"), exc)
            mine = True
        if mine:
            out.append(call)
    return out


async def is_claudes(name: str, args: Dict[str, Any], conversation_id: Optional[str]) -> bool:
    """Does this call reach a person or a screen, spend, or commit to something?"""
    if names.only_reads(name) or (name == "schedule" and names.action_of(args) == "add"
                                  and str(args.get("kind") or "").strip().lower() == "wake"):
        return False  # a look at a connected app, or waking himself to look again
    if name == "screen":
        return not _own_surface(args)
    if names.tier(name, args) in CLAUDES_TIERS and not await _his_own(name, args, conversation_id):
        return True
    if name == "bash":
        command = str(args.get("command") or "")
        return names.shell_reaches_out(command) or any(map(names.shell_reaches_out, _scripts(command, conversation_id)))
    if name == "str_replace_based_edit_tool":
        return str(args.get("command") or "") != "view" and "outbox" in Path(str(args.get("path") or "")).parts
    if name in ("browser", "chrome"):
        return await _page_step(name, args, conversation_id)
    if name in names.TOOLSET_NAMES:
        return False
    from services.graph.tool_loop import is_effectful

    return is_effectful(name, args)


def _on(value: Any) -> bool:
    """A flag as the tool will read it; what cannot be told counts as on."""
    return str(value if value is not None else "").strip().lower() not in ("", "false", "0", "no", "off", "f", "n")


def _own_surface(args: Dict[str, Any]) -> bool:
    """His stage and the widget are his. The house screen is the
    household's, and a voice or an alert reaches whoever is there."""
    act = names.action_of(args)
    if str(args.get("target") or args.get("screen") or "").strip().lower() == "desktop":
        return act != "notify"
    if act == "note":
        return str(args.get("to") or "").strip().lower() == "owner"
    if act in ("show", "clear"):
        return str(args.get("screen") or "").strip().lower() in names.MAC_SCREEN_NAMES
    return not (act == "say" and _on(args.get("aloud")))


async def _his_own(name: str, args: Dict[str, Any], conversation_id: Optional[str]) -> bool:
    """A step whose tier is Claude's, on something only Edward or the owner's Today
    sees: a note, his own schedule, a goal of his own."""
    act = names.action_of(args)
    if name == "tell_owner":
        return not _on(args.get("urgent"))
    if name == "schedule" and act == "add":
        # A task or a reminder fires as a turn of its own, on its own route.
        command = str(args.get("what") or "") if str(args.get("kind") or "").strip().lower() == "script" else ""
        return not any(map(names.shell_reaches_out, [command, *_scripts(command, conversation_id)]))
    if name == "schedule" and act == "cancel":
        from services import scheduled_events_service as ses

        event = await ses.get_event(str(args.get("id") or "").strip())
        return event is None or not ses.event_is_owners(event)
    if name == "pursue" and act == "start_own":
        return True
    if name == "pursue" and act in ("done", "give_up", "stop") and args.get("id"):
        from services import pursuit_logic, pursuit_service

        goal = await pursuit_service.get(str(args["id"]).strip())
        return goal is not None and pursuit_logic.is_own(goal)
    return False


def _scripts(command: str, conversation_id: Optional[str]) -> List[str]:
    """What the scripts a command runs say: a sender is as much a send when it
    was written to a file first. Not the files it only reads, nor the house's
    own tools, whose words ``names.shell_reaches_out`` knows."""
    from services.computer import home, shell

    try:
        lex = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
        lex.commenters = ""
        words = list(lex)
    except ValueError:
        words = command.split()
    at = [Path(s["cwd"]) for s in shell.session_snapshot() if s["conversation_id"] == conversation_id and s.get("cwd")]
    at.append(home.edward_home())
    at += [home.resolve_path(there) for word, there in zip(words, words[1:]) if word == "cd"]
    at.append(home.edward_home() / "bin")
    out: List[str] = []
    runs, before = "", ""
    for word in words:
        if not word.strip(";&|()"):
            runs, before = "", ""
            continue
        first, runs = not runs, runs or Path(word).name
        run = first or bool(_SCRIPT.search(word)) or bool(_INTERPRETER.match(Path(before).name)) or "/" in word
        before = word
        if runs in _READERS or not run or word.startswith("-") or Path(word).name in _HOUSE_TOOLS:
            continue
        for path in [home.resolve_path(word)] if word.startswith(("~", "/")) else [base / word for base in at]:
            try:
                if not path.is_file():
                    continue
                data = path.read_bytes()[:SCRIPT_MAX_BYTES]
            except OSError:
                continue
            if b"\0" not in data[:1024]:  # not a program such as /usr/bin/git
                out.append(data.decode("utf-8", "replace"))
            break
    return out


async def _page_step(name: str, args: Dict[str, Any], conversation_id: Optional[str]) -> bool:
    """A press, a sent field, a choice or a file on a page that acts for
    someone, by what the control says (``browsers``' and ``money_rails``'
    own readings). One that says nothing counts."""
    from services import browser_hands, headless_browser, money_rails
    from services.toolset import browsers

    act = names.action_of(args)
    if act not in ("click", "type", "key", "select", "attach"):
        return False
    target = None
    if name == "browser":
        if not headless_browser.has_page(conversation_id):
            return False  # the tool says there is no page
        target = await headless_browser.target_for(conversation_id)
    label = str(await browsers._ref_label(int(args["ref"]), target=target)) if args.get("ref") is not None else ""
    if act == "attach":
        return True
    if act == "select":
        return money_rails.buys(label, args.get("text"))
    if act == "click":
        if _COOKIES.search(label.strip()):
            return False
        return (not label.strip() or browsers.is_acting_label(label) or browsers.is_payment_label(label)
                or money_rails.moves_money(label) or bool(_LEADS_ON.search(label)))
    if act == "type" and str(args.get("submit", True)).strip().lower() in ("false", "0", "no"):
        return False  # typed and not sent
    if act == "key" and str(args.get("key") or "").lower() not in _PRESSES:
        return False
    if _SEARCH_FIELD.search(label):
        return False
    info = await browser_hands._info(browser_hands._target(target))
    return not browsers.typing_is_searching(info.get("url"))


# ----------------------------------------------------------- who goes on --

def hand_over(ctx: Any, steps: List[Dict[str, Any]], response: Any) -> bool:
    """The turn goes to Claude and True; False while its credit is out.
    ``response`` is the one dropped."""
    began = ctx.model
    if llm_spend.credit_out():
        logger.warning("[takeover] %s: %s asked for %s; no Claude credit and the failover is off, left for later",
                       ctx.conversation_id, began, _said(steps))
        return False
    _to_claude(ctx)
    ctx.lent = not any(_whole_job(str(c.get("name") or ""), c.get("args")) for c in steps)
    _keep_findings(ctx, [response])
    logger.warning("[takeover] %s: %s asked for %s; %s takes the turn from here", ctx.conversation_id, began,
                   _said(steps), ctx.model)
    return True


def _whole_job(name: str, args: Any) -> bool:
    """Is this one step of many that only make sense in one pair of hands: a
    page being worked, a phone call, code being shipped?"""
    if name == "call":
        return True
    if name in ("browser", "chrome"):
        return names.action_of(args) in ("click", "type", "key", "select", "attach", "steps")
    return name == "bash" and isinstance(args, dict) and bool(
        names.is_unattended_code(name, args) or _HANDS_OR_CODE.search(str(args.get("command") or "")))


async def hand_back(ctx: Any, ran: List[Tuple[str, Any, bool]]) -> bool:
    """After a round of Claude's: True when the step it was asked in for went
    through and the open model goes on. ``ran`` is (name, args, ok) as run."""
    if not ctx.lent or on_open_model(ctx):
        return False
    if any(_whole_job(name, args) for name, args, _ok in ran):
        ctx.lent = False
        return False
    made = []
    for name, args, ok in ran:
        try:
            theirs = await is_claudes(name, args if isinstance(args, dict) else {}, ctx.conversation_id)
        except Exception as exc:  # noqa: BLE001 — it has run; whose it was only decides who goes on
            logger.warning("[takeover] could not judge %s after it ran: %s", name, exc)
            continue
        if theirs and not ok:
            return False  # Claude puts right what it started
        if theirs:
            made.append({"name": name, "args": args})
    if not made:
        return False
    claude = ctx.model
    ctx.model, ctx.build_llm = ctx.began_on
    ctx.lent = False
    _keep_findings(ctx)
    logger.warning("[takeover] %s: %s made %s; %s goes on", ctx.conversation_id, claude, _said(made), ctx.model)
    return True


def after_failure(ctx: Any, exc: BaseException) -> bool:
    """A model call failed: True when another model goes on from the same
    place, False when the failure is the turn's."""
    failed, ctx.lent = ctx.model, False
    if on_open_model(ctx):
        from services.llm_rate_gate import LLMRateLimitDeferred

        if llm_spend.credit_out() or isinstance(exc, (llm_spend.LLMSpendCapReached, LLMRateLimitDeferred)):
            return False
        if llm_spend.failover_mode() == "force" and llm_utils.on_backup(ctx.model, ctx.turn_source):
            return False  # a check of the backup must see it fail
        ctx.open_down = True
        _to_claude(ctx)
    elif ctx.began_on is None or ctx.open_down or not isinstance(exc, llm_spend.CreditExhausted):
        return False
    else:
        ctx.model, ctx.build_llm = ctx.began_on
    _keep_findings(ctx)
    logger.warning("[takeover] %s: %s failed (%s: %s); %s goes on", ctx.conversation_id, failed, type(exc).__name__,
                   str(exc)[:200], ctx.model)
    return True


def _said(steps: List[Dict[str, Any]]) -> str:
    return ", ".join(" ".join(filter(None, (str(c.get("name")), names.action_of(c.get("args")), _command(c))))
                     for c in steps)


def _command(call: Dict[str, Any]) -> str:
    """The shell command a response was dropped for, secrets out: it never
    ran, so this log line is the only place it can be judged from."""
    if call.get("name") != "bash" or not isinstance(call.get("args"), dict):
        return ""
    from services.secret_scan import redact_secrets

    text, _ = redact_secrets(" ".join(str(call["args"].get("command") or "").split()))
    return f"`{text[:400]}`"


def _to_claude(ctx: Any) -> None:
    from services.graph import streaming

    if ctx.began_on is None:
        ctx.began_on = (ctx.model, ctx.build_llm)
    ctx.model = model = claude_routing.claude_for_people()
    ctx.build_llm = lambda: streaming._build_llm(model, ctx.turn_source, takeover=True)


def _keep_findings(ctx: Any, dropped: Optional[List[Any]] = None) -> None:
    """What a host's own web search brought back this turn, as a loop note:
    its blocks are no use to the next host, and are not sent there."""
    from services.claude_chat_model import CLAUDE_CONTENT_KEY, from_another_host

    lines: List[str] = []
    for m in list(ctx.messages[ctx.turn_start:]) + list(dropped or []):
        if not from_another_host(m, ctx.model):
            continue
        blocks = (getattr(m, "additional_kwargs", None) or {}).get(CLAUDE_CONTENT_KEY)
        for b in blocks if isinstance(blocks, list) else []:
            if isinstance(b, dict) and str(b.get("type")) == "server_tool_use":
                lines.append(f"Searched: {json.dumps(b.get('input') or {}, ensure_ascii=False)[:300]}")
            elif isinstance(b, dict) and str(b.get("type")).endswith("_tool_result") and isinstance(b.get("content"), list):
                lines += [f"- {r.get('title') or ''} {r.get('url') or ''}".rstrip() for r in b["content"]
                          if isinstance(r, dict) and r.get("url")]
    lines = [x for x in dict.fromkeys(lines) if x not in ctx.found]
    if lines:
        ctx.found += lines
        ctx.messages.append(scaffolding_note("[SYSTEM] What your web searches this turn brought back:\n"
                                             + "\n".join(lines)[:FOUND_CHARS]))
