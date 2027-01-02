"""What a friend's ping may do (docs/architecture/pings.md).

**The default** (public release): a ping from someone who is not
the owner gets every tool but the ones that act
as the owner on the owner's own machine — the shell and the file editor
(``bash``, ``str_replace_based_edit_tool``), the owner's signed-in Chrome
(``chrome``, every action), the screens in the owner's home and on the
owner's desk (``screen``, every action), and ``look`` at the owner's display
or Chrome, at a file on the Mac or at one the owner uploaded, and
``devices`` (where the owner is). ``look`` at
what was sent in a chat (``attachment:<id>``, ``media:<id>``), at an http(s)
URL or at Edward's own headless browser stays, and so do the web, Edward's
own browser, memory, the chats, the reply and the stand-down. The refusal
is an honest ``Tool error:`` that says only the owner can turn it on. A
prompt injection in a friend's message (or in a page or file they point
Edward at) then cannot reach code execution as the owner's macOS user.

``EDWARD_FRIENDS_FULL_TOOLSET=on`` gives a friend's ping Edward's **full
toolset** — the shell, his browsers, his screens — bounded by the per-chat
rate (``limits``), Edward's own spend share, the loop breaker and the egress
secret scan. The owner's own pings keep everything either way.

One rail holds in both modes, because it is not about access: **Edward never
starts or joins someone else's conversation unasked.** A send from a
friend's ping — the send tools, a phone call, apple-mcp's ``messages`` and
``mail`` send operations (the taint gate's own list), typing into the owner's
Chrome outside a search box — goes into that ping's chat, or into a chat
that has addressed Edward in the last day; never to someone who asked him
nothing.

A friend may ask for a reminder or a task for later. The event carries
their ask (the ping stamp, ``third_party``) and its turn runs in the same
scope (``hooks.friend_event_scope``, set by the scheduler), so the rail holds
when it fires. What Edward says about the owner to the friend is judgment,
carried by the prompt (``prompt.THIRD_PARTY``), not a tool rule.

A custom MCP tool (a server the owner installed; ``toolset.names.is_custom_mcp``)
is refused outright in a friend's ping: it may post, mail or pay through its
own service, and where its call lands can't be checked against that rule.

``refusal(name, args)`` is called by the tool executor's boundary step for
every call in a turn (``graph.tool_loop._boundary_check``) while a friend's ping is current. It returns the reason without
the ``Tool error:`` prefix, or None. The refusals are model-facing: they
name the owner with the ``{OWNER}`` token, rendered once at import.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from services.owner import owner_text
from services.pings import hooks

logger = logging.getLogger(__name__)

ADDRESSED_HOURS = 24
SEND_TOOLS = frozenset({"send_message", "send_imessage", "send_sms", "send_whatsapp", "call"})
# apple-mcp multiplexes reads and sends through one tool per app; the taint
# gate's list is the source of truth, this copy only when it can't be read.
_SEND_OPERATIONS_FALLBACK: Dict[str, FrozenSet[str]] = {
    "mail": frozenset({"send"}),
    "messages": frozenset({"send", "schedule"}),
}
# Where each send tool is addressed, first set wins: send_message
# (chat_id | to), the legacy tools (recipient, chat_id/contact, phone_number)
# and apple-mcp's ``messages`` (phoneNumber) and ``mail`` (to).
TARGET_ARGS = ("chat_id", "to", "recipient", "contact", "phone_number", "phoneNumber")
# More people a mail reaches.
EXTRA_TARGET_ARGS = ("cc", "bcc")
TYPING_TOOLS = frozenset({"browser_type", "browser_steps"})

TYPING_REFUSAL = owner_text(
    "typing into {OWNER}'s Chrome for someone who isn't {OWNER} goes only into a search box — anything else "
    "there speaks as {OWNER}. Answer here instead.")
# ``{name}`` / ``{target}`` are filled per call with str.replace, so a tool
# name or a handle with braces in it can't break the sentence.
_CUSTOM_MCP_REFUSAL = owner_text(
    "{name} comes from a server {OWNER} installed, and I can't check who or what it reaches — for someone "
    "who isn't {OWNER}, that's {OWNER}'s call. Answer here, and if they want it done, tell {OWNER} what.")
_NOT_ASKED_REFUSAL = owner_text(
    "{target} hasn't asked you anything, and the person asking here isn't {OWNER} — starting a conversation "
    "with someone else is {OWNER}'s call. Answer here, and if they want something passed on, tell {OWNER} "
    "what and to whom.")


# ---- the friends' default ---------------------------------------------------

FRIENDS_FULL_TOOLSET_ENV = "EDWARD_FRIENDS_FULL_TOOLSET"
# Code that runs as the owner's macOS user: the toolset's computer and the
# legacy runners (the legacy loop drops them too; these catch a stray call).
COMPUTER_TOOLS = frozenset({"bash", "str_replace_based_edit_tool", "execute_shell", "execute_code",
                            "execute_javascript", "execute_sql"})
# The owner's signed-in Chrome: the toolset's ``chrome`` and the legacy hands
# (``browser_open``, ``browser_read`` … — Edward's own headless browser is
# ``browser``, no underscore, and stays).
CHROME_TOOLS = frozenset({"chrome"})
SCREEN_TOOLS = frozenset({"screen"})
# Where the owner is, and what they are using.
DEVICE_TOOLS = frozenset({"devices"})
# ``look`` targets a friend's ping may use: what was sent in a chat, a URL,
# Edward's own headless page.
_LOOK_OK_RE = re.compile(r"^(?:attachment:|media:|https?://)", re.I)
_LOOK_OWN_BROWSER = "browser"

COMPUTER_REFUSAL = owner_text(
    "my computer (the shell and the file editor) runs as {OWNER} on {OWNER}'s Mac, so it stays off when "
    "someone who isn't {OWNER} asks — only {OWNER} can turn that on. Answer from what you know, the web "
    "(web_search, web_fetch, your own browser) and the chats; if it needs your computer, tell {OWNER}.")
CHROME_REFUSAL = owner_text(
    "{OWNER}'s Chrome is signed in as {OWNER}, so I don't use it when someone who isn't {OWNER} asks — only "
    "{OWNER} can turn that on. Your own browser (browser) and web_fetch still work.")
SCREEN_REFUSAL = owner_text(
    "the screens are in {OWNER}'s home and on {OWNER}'s desk, so they stay as they are when someone who "
    "isn't {OWNER} asks — only {OWNER} can turn that on. Answer here.")
DEVICES_REFUSAL = owner_text(
    "{OWNER}'s devices and where they are stay between {OWNER} and me. Answer here; if it matters, tell {OWNER} what "
    "was asked.")
LOOK_REFUSAL = owner_text(
    "when someone who isn't {OWNER} asks, I look only at what was sent in a chat (attachment:<id>, "
    "media:<id>), a link (http/https) or my own browser (browser) — not {OWNER}'s screen, {OWNER}'s Chrome "
    "or files on {OWNER}'s Mac; only {OWNER} can turn that on.")


def friends_full_toolset() -> bool:
    """``EDWARD_FRIENDS_FULL_TOOLSET=on``: a friend's ping gets the full
    toolset (shell, Chrome and screens included). Read per call."""
    return (os.getenv(FRIENDS_FULL_TOOLSET_ENV) or "").strip().lower() in ("on", "1", "true", "yes")


def _as_toolset(name: str, args: Any) -> Tuple[str, Any]:
    """A retired name as the toolset call it maps to (``names.alias_call``),
    so ``execute_shell`` or ``look_at_screen`` meets the same rule."""
    try:
        from services.toolset.names import alias_call

        mapped = alias_call(name, args)
    except Exception:  # noqa: BLE001
        mapped = None
    return mapped if mapped is not None else (name, args)


def _look_allowed(args: Any) -> bool:
    target = str((args or {}).get("target") or "").strip() if isinstance(args, dict) else ""
    return bool(_LOOK_OK_RE.match(target)) or target.lower() == _LOOK_OWN_BROWSER


def friends_default_refusal(name: str, args: Any) -> Optional[str]:
    """Why a friend's ping may not make this call under the default, or
    None. Pure but for the env switch: callers check that the current ping
    is a friend's."""
    if friends_full_toolset():
        return None
    n, a = _as_toolset(str(name or ""), args)
    if n in COMPUTER_TOOLS:
        return COMPUTER_REFUSAL
    if n in CHROME_TOOLS or n.startswith("browser_"):
        return CHROME_REFUSAL
    if n in SCREEN_TOOLS:
        return SCREEN_REFUSAL
    if n in DEVICE_TOOLS:
        return DEVICES_REFUSAL
    if n == "look" and not _look_allowed(a):
        return LOOK_REFUSAL
    return None


def custom_mcp_refusal(name: str) -> str:
    return _CUSTOM_MCP_REFUSAL.replace("{name}", str(name))


def _is_custom_mcp(name: str) -> bool:
    try:
        from services.toolset.names import is_custom_mcp

        return is_custom_mcp(name)
    except Exception:  # noqa: BLE001
        return False


def _send_operations() -> Dict[str, FrozenSet[str]]:
    try:
        from services.taint_service import GATED_SEND_OPERATIONS

        return dict(GATED_SEND_OPERATIONS)
    except Exception:  # noqa: BLE001
        return dict(_SEND_OPERATIONS_FALLBACK)


def _operation(args: Any) -> str:
    return str((args or {}).get("operation") or "").strip().lower() if isinstance(args, dict) else ""


def is_send(name: str, args: Any = None) -> bool:
    """A call that reaches a person: a send tool, or apple-mcp's ``messages``
    / ``mail`` with a send operation. Pure but for the taint gate's list."""
    n = str(name or "")
    if n in SEND_TOOLS or n.startswith("whatsapp_send"):
        return True
    ops = _send_operations().get(n)
    return ops is not None and _operation(args) in ops


def _values(value: Any) -> List[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if v and str(v).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()] if "@" in text else [text]


def send_targets(args: Any) -> List[str]:
    """Everyone a send call is addressed to, as given: the first target
    argument that is set (all of it, for a list of recipients) plus a mail's
    cc and bcc. Pure."""
    if not isinstance(args, dict):
        return []
    out: List[str] = []
    for key in TARGET_ARGS:
        if args.get(key):
            out += _values(args[key])
            break
    for key in EXTRA_TARGET_ARGS:
        if args.get(key):
            out += _values(args[key])
    return out


def _types_off_search(name: str, args: Any) -> bool:
    """Typing in the owner's Chrome that lands anywhere but a search box (the
    taint gate's test; the site of a bare ``browser_type`` is unknown here)."""
    if name not in TYPING_TOOLS:
        return False
    try:
        from services.taint_service import is_gated_send

        return bool(is_gated_send(name, args, current_url=None))
    except Exception:  # noqa: BLE001 - unsure: it would speak as the owner
        return True


async def _addressed_recently(chat: str, hours: float = ADDRESSED_HOURS) -> bool:
    return await hooks.addressed_recently(chat, hours)


def _not_asked(target: str) -> str:
    return _NOT_ASKED_REFUSAL.replace("{target}", str(target))


async def refusal(name: str, args: Any) -> Optional[str]:
    """Why a friend's ping may not make this call, or None (it may). With
    ``EDWARD_GUARDRAILS=off`` always None."""
    from services.guardrails import guardrails_on

    if not guardrails_on():
        return None
    ctx = hooks.current_scope()
    if not ctx or not ctx.get("third_party"):
        return None
    n = str(name or "")
    default = friends_default_refusal(n, args)
    if default:
        return default
    if _is_custom_mcp(n):
        return custom_mcp_refusal(n)
    if _types_off_search(n, args):
        return TYPING_REFUSAL
    if not is_send(n, args):
        return None
    for target in send_targets(args):
        if hooks.same_chat(ctx, target):
            continue
        try:
            if await _addressed_recently(target, ADDRESSED_HOURS):
                continue
        except Exception as exc:  # noqa: BLE001 - when unsure, don't start a conversation
            logger.warning("pings: addressed_recently failed in scope: %s", hooks.brief_error(exc))
        return _not_asked(target)
    return None
