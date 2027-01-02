"""A compact trace of one chat turn, kept on the turn's final AIMessage.

Why (UX pass 2026-09-25): Edward's thinking and tool use stay visible by
design (never behind a debug flag; docs/architecture/app-shell-today-chat.md), but the
reasoning summary, the tool calls and the memory count lived only in the
SSE stream. Reload a conversation and the answer stood alone. The
streaming loop now fills a ``TraceBuilder`` as it goes and stores what it
built at ``additional_kwargs["trace"]`` on the answer it checkpoints;
``routers/conversations.serialize_checkpoint_message`` returns it as
``message.trace``:

    {"reasoning": str | None,             # the reasoning summary, capped
     "tools": [{"name": str,
                "args_summary": str | None,   # ≤ 120 chars
                "status": "ok" | "error",
                "duration_ms": int | None,
                "result_preview": str}],      # ≤ 200 chars
     "memory_hits": int | None,          # memories retrieved for the turn
     "tools_omitted": int,               # only when over MAX_TOOLS
     "duration_ms": int}                 # the whole turn (2026-11-10; absent before)

Since 2026-11-10 a tool may also carry what a reloaded receipt needs to
match the live one — each only when it says more than the preview, and all
of a turn's inside one budget (``DETAIL_BUDGET_CHARS``; the calls past it
keep only the preview):

    "result_detail": str     # ≤ RESULT_DETAIL_MAX_CHARS, its lines kept
    "code", "language"       # what a bash/code call ran (≤ CODE_MAX_CHARS)
    "output": str            # what it printed, head and tail (≤ OUTPUT_MAX_CHARS)
    "exit_code", "run_ms"    # from the shell's own trailer

A send, a ``messages`` read and a typed browser field never get a detail,
and a typed field's text is cut out of the preview too (``withhold_typed``).

What never goes in: a message body (a send tool is summarised by its
recipient only), a typed browser field (it can be a password), and any
string the egress secret scanner (``services/secret_scan.py``) flags —
that string is replaced whole. Additional kwargs are never sent back to
the model, so the
trace costs the next turn nothing.

Pure: no I/O. ``build(known=…)`` takes the live secret values from the
caller.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

TRACE_KEY = "trace"
REASONING_MAX_CHARS = 4000
ARGS_SUMMARY_MAX_CHARS = 120
RESULT_PREVIEW_MAX_CHARS = 200
MAX_TOOLS = 40
REDACTED = "[hidden: looked like a secret]"
# The longer detail. A turn's details together stay under the
# budget — 24K characters, less than one capped tool result (30K), so even a
# 400-call turn adds no more to its checkpoint than one more call would.
RESULT_DETAIL_MAX_CHARS = 3000
CODE_MAX_CHARS = 2000
OUTPUT_MAX_CHARS = 2000
DETAIL_BUDGET_CHARS = 24_000
DETAIL_FIELDS = ("result_detail", "code", "output")

# The shell and the legacy execution tools: their code and output are the work.
CODE_TOOLS: Dict[str, Tuple[str, str]] = {
    "bash": ("command", "bash"),
    "execute_shell": ("command", "bash"),
    "execute_code": ("code", "python"),
    "execute_javascript": ("code", "javascript"),
    "execute_sql": ("query", "sql"),
    "query_persistent_db": ("query", "sql"),
}
# The shell's own footer: ``[exit 0 · 1.2s]`` (``services/computer``).
BASH_TRAILER = re.compile(r"\n?\[exit (-?\d+) · ([\d.]+)s(?: · [^\]]*)?\]\s*$")
# Results that are other people's words: the short preview only.
_NO_DETAIL_TOOLS = frozenset({"messages", "read_messages", "get_messages"})

# A field typed into a page can be a password; a step list can hold one.
PRIVATE_ARG_TOOLS = frozenset({"browser_type", "browser_steps"})
# Where a send tool names who it goes to (the body is never shown).
_RECIPIENT_KEYS = ("to", "recipient", "phone_number", "chat", "chat_id", "chat_name", "contact", "jid")
_ERROR_PREFIXES = ("Tool error:", "Unknown tool:", "BLOCKED:", "Error:")

Summarizer = Callable[[str, Dict[str, Any]], Optional[str]]


def _flat(text: Any) -> str:
    return " ".join(str(text if text is not None else "").split())


def clip(text: Any, limit: int) -> str:
    """Whitespace collapsed, at most ``limit`` chars (an ellipsis when cut)."""
    s = _flat(text)
    return s if len(s) <= limit else s[: max(0, limit - 1)].rstrip() + "…"


def tool_status(result: Any) -> str:
    """``error`` for a failed, refused or unknown call, else ``ok``."""
    return "error" if str(result or "").lstrip().startswith(_ERROR_PREFIXES) else "ok"


def _default_summary(name: str, args: Dict[str, Any]) -> Optional[str]:
    for v in args.values():
        if isinstance(v, str) and v.strip():
            return f'"{v}"'
    return None


def _is_send(name: str) -> bool:
    return "send" in (name or "").lower()


def is_typing(name: str, args: Any) -> bool:
    """A call that types into a page: its text can be a password."""
    if name in PRIVATE_ARG_TOOLS:
        return True
    return (name in ("chrome", "browser") and isinstance(args, dict)
            and str(args.get("action") or "").lower() in ("type", "steps"))


# What a send said (never shown; its recipient is).
_BODY_KEYS = ("text", "message", "body", "content", "caption", "subject")


def withhold_typed(name: str, args: Any, text: Any) -> Any:
    """A result with what the call typed or sent cut out ("Typed '…'"): the
    browser tools echo what they typed, and a send's reply may quote its
    body.  Any other call's result is unchanged."""
    if not isinstance(text, str) or not text or not isinstance(args, dict):
        return text
    typed = set()
    if is_typing(name, args):
        for key, value in args.items():
            if key in ("action", "ref", "selector", "submit"):
                continue
            for s in _strings(value):
                if s and (len(s) >= 3 or key in ("text", "value")):
                    typed.add(s)
    elif _is_send(name):
        for key in _BODY_KEYS:
            for s in _strings(args.get(key)):
                if len(s.strip()) >= 3:
                    typed.add(s)
    if not typed:
        return text
    for s in sorted(typed, key=len, reverse=True):
        text = text.replace(repr(s)[1:-1], "…").replace(s, "…")
    return text


def args_summary(name: str, args: Any, summarize: Optional[Summarizer] = None) -> Optional[str]:
    """A short line for what the call was asked to do, or None when that
    would show something private."""
    if not isinstance(args, dict) or name in PRIVATE_ARG_TOOLS:
        return None
    if is_typing(name, args):
        return "type" if str(args.get("action")).lower() == "type" else "steps"
    if _is_send(name):
        who = next((args[k] for k in _RECIPIENT_KEYS if isinstance(args.get(k), (str, int)) and str(args[k]).strip()),
                   None)
        return clip(f"to: {who}", ARGS_SUMMARY_MAX_CHARS) if who is not None else None
    try:
        text = (summarize or _default_summary)(name, args)
    except Exception:  # noqa: BLE001 — a summary is decoration
        text = None
    return clip(text, ARGS_SUMMARY_MAX_CHARS) if text else None


def _reasoning_texts(message: Any) -> List[str]:
    ak = getattr(message, "additional_kwargs", None) or {}
    items = ak.get("reasoning_items") if isinstance(ak, dict) else None
    out: List[str] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        for part in item.get("summary") or []:
            if isinstance(part, dict) and part.get("type") == "summary_text":
                text = str(part.get("text") or "").strip()
                if text:
                    out.append(text)
    return out


def _scrub(text: Optional[str], known: Optional[Mapping[str, str]]) -> Optional[str]:
    if not text:
        return text
    try:
        from services.secret_scan import find_credential_paths, find_secrets

        if find_secrets(text, known) or find_credential_paths(text):
            return REDACTED
    except Exception:  # noqa: BLE001 — if the scan breaks, keep nothing
        return REDACTED
    return text


def _strings(value: Any, depth: int = 0):
    if isinstance(value, str):
        yield value
    elif depth < 6 and isinstance(value, Mapping):
        for v in value.values():
            yield from _strings(v, depth + 1)
    elif depth < 6 and isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v, depth + 1)


def args_hold_a_secret(args: Any, known: Optional[Mapping[str, str]] = None) -> bool:
    """Whether any string in a call's arguments looks like a secret. Asked
    of the WHOLE arguments, not of the summary: a summary is the first 60
    characters, and a key cut off at 60 no longer has a key's shape — the
    scan passes it, and its opening characters are shown."""
    try:
        from services.secret_scan import find_secrets

        # Secret values only. A credential *path* is judged on the summary
        # itself (``_scrub``): a file edit whose text merely mentions ".env"
        # should still say which file it edited.
        return any(find_secrets(text, known) for text in _strings(args))
    except Exception:  # noqa: BLE001 — if the scan breaks, show nothing
        return True


def scrub_summary(summary: Optional[str], args: Any, known: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """A tool call's summary as it may be shown — live in ``tool_start``
    (2026-11-09: that event goes out before the boundary has looked at the
    call, and it carried a refused command's secret) or kept in the trace."""
    if not summary:
        return summary
    if _scrub(summary, known) == REDACTED or args_hold_a_secret(args, known):
        return REDACTED
    return summary


def clip_block(text: Any, limit: int, tail: int = 0) -> str:
    """At most ``limit`` chars with its lines kept: the head and the last
    ``tail`` chars, with what fell between counted on a line of its own."""
    s = str(text if text is not None else "").strip("\n")
    if len(s) <= limit:
        return s
    probe = f"\n… [{len(s)} characters not kept] …\n"
    room = max(0, limit - len(probe))
    tail = min(tail, room // 2)
    head = room - tail
    dropped = len(s) - head - tail
    marker = f"\n… [{dropped} characters not kept] …" + ("\n" if tail else "")
    return s[:head].rstrip() + marker + (s[len(s) - tail:] if tail else "")


def _detail(name: str, args: Any, result: str) -> Dict[str, Any]:
    """What a reloaded row shows beyond the preview."""
    if is_typing(name, args) or _is_send(name) or name in _NO_DETAIL_TOOLS:
        return {}
    out: Dict[str, Any] = {}
    if name in CODE_TOOLS:
        arg, language = CODE_TOOLS[name]
        code = args.get(arg) if isinstance(args, dict) else None
        if isinstance(code, str) and code.strip():
            out["code"] = REDACTED if args_hold_a_secret(args) else clip_block(code, CODE_MAX_CHARS)
            out["language"] = language
        output = result
        m = BASH_TRAILER.search(result)
        if m:
            output = result[:m.start()]
            out["exit_code"] = int(m.group(1))
            try:
                out["run_ms"] = int(float(m.group(2)) * 1000)
            except ValueError:
                pass
        output = output.strip()
        if output:
            out["output"] = clip_block(output, OUTPUT_MAX_CHARS, tail=OUTPUT_MAX_CHARS // 3)
        return out
    body = result.strip()
    if body and (len(body) > RESULT_PREVIEW_MAX_CHARS or "\n" in body):
        out["result_detail"] = clip_block(result, RESULT_DETAIL_MAX_CHARS)
    return out


class TraceBuilder:
    """Filled by the streaming loop as the turn runs; ``build`` at the end."""

    def __init__(self, summarize: Optional[Summarizer] = None):
        self._summarize = summarize
        self._deltas: List[str] = []
        self._summaries: List[str] = []
        self._tools: List[Dict[str, Any]] = []
        self._omitted = 0
        self._fallback: Optional[str] = None

    def note_fallback(self, model: Any, *, credit_out: bool = True) -> None:
        """The turn ran on the backup model : said once."""
        if self._fallback is None:
            self._fallback = f"On the backup model ({model}) instead of Claude" + (
                ": the Claude credit is out." if credit_out else ".")

    def note_reasoning_delta(self, text: Any) -> None:
        if isinstance(text, str) and text and sum(len(t) for t in self._deltas) < REASONING_MAX_CHARS * 2:
            self._deltas.append(text)

    def note_response(self, message: Any) -> None:
        """The reasoning summaries a model response carried (once each)."""
        try:
            for text in _reasoning_texts(message):
                if text not in self._summaries:
                    self._summaries.append(text)
        except Exception:  # noqa: BLE001
            pass

    def note_tool(self, name: str, args: Any, result: Any, duration_ms: Optional[float]) -> None:
        if len(self._tools) >= MAX_TOOLS:
            self._omitted += 1
            return
        try:
            if isinstance(result, (dict, list)):
                result = json.dumps(result, default=str)
            name = str(name or "?")
            status = tool_status(result)
            result = withhold_typed(name, args, str(result if result is not None else ""))
            entry = {
                "name": name,
                "args_summary": scrub_summary(args_summary(name, args, self._summarize), args),
                "status": status,
                "duration_ms": int(duration_ms) if duration_ms is not None else None,
                "result_preview": clip(result, RESULT_PREVIEW_MAX_CHARS),
            }
            try:
                entry.update(_detail(name, args, result))
            except Exception:  # noqa: BLE001 — the detail is extra; the row stays
                pass
            self._tools.append(entry)
        except Exception:  # noqa: BLE001 — bookkeeping never breaks a turn
            pass

    def _reasoning(self) -> Optional[str]:
        text = "\n\n".join(self._summaries) if self._summaries else "".join(self._deltas).strip()
        if not text:
            return None
        return text if len(text) <= REASONING_MAX_CHARS else text[: REASONING_MAX_CHARS - 1].rstrip() + "…"

    def build(self, memory_hits: Optional[int], known: Optional[Mapping[str, str]] = None,
              duration_ms: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """The trace, or None when the turn had nothing to show (no
        reasoning, no tools, no memories). ``duration_ms`` is the whole
        turn's, for "Thought for 14s" after a reload."""
        reasoning = self._reasoning()
        if not reasoning and not self._tools and not memory_hits and not self._fallback:
            return None
        budget = DETAIL_BUDGET_CHARS
        tools = []
        for t in self._tools:
            t = {**t, "args_summary": _scrub(t["args_summary"], known),
                 "result_preview": _scrub(t["result_preview"], known)}
            for field in DETAIL_FIELDS:
                if field in t:
                    t[field] = _scrub(t[field], known)
            size = sum(len(t.get(f) or "") for f in DETAIL_FIELDS)
            if size > budget:
                # Past the turn's budget: the preview only, as before.
                for f in (*DETAIL_FIELDS, "language", "exit_code", "run_ms"):
                    t.pop(f, None)
            else:
                budget -= size
            tools.append(t)
        trace: Dict[str, Any] = {"reasoning": _scrub(reasoning, known), "tools": tools,
                                 "memory_hits": int(memory_hits) if memory_hits is not None else None}
        if self._omitted:
            trace["tools_omitted"] = self._omitted
        if self._fallback:
            trace["fallback"] = self._fallback
        if duration_ms is not None:
            trace["duration_ms"] = max(0, int(duration_ms))
        return trace


def trace_kwargs(trace: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """``additional_kwargs`` for the answer: {"trace": …} or {}."""
    return {TRACE_KEY: trace} if trace else {}


def trace_of(message: Any) -> Optional[Dict[str, Any]]:
    """The trace a checkpointed assistant message carries, if any."""
    if getattr(message, "type", None) != "ai":
        return None
    ak = getattr(message, "additional_kwargs", None) or {}
    t = ak.get(TRACE_KEY) if isinstance(ak, dict) else None
    return t if isinstance(t, dict) else None


# What a turn looked up: the chat or the person a
# ``messages`` call read, as stable keys — ``chat:<chat_id>`` and
# ``contact:<name or handle, lowercased>``. Extraction stamps them on the
# facts the turn kept (``source_ref.looked_up``); a later look at the same
# chat finds what was kept there and when (``toolset/messaging``).
_LOOKUP_CHAT_ACTIONS = frozenset({"thread", "participants"})
_LOOKUP_PERSON_ACTIONS = frozenset({"recent", "who"})


def lookup_keys(tool_calls: Any) -> List[str]:
    """The lookup keys of a turn's tool calls, in order, each once. Tolerant
    of {name, args} and of args given as a JSON string. Pure."""
    out: List[str] = []
    for call in tool_calls or []:
        if not isinstance(call, dict) or call.get("name") != "messages":
            continue
        args = call.get("args")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                continue
        if not isinstance(args, dict):
            continue
        action = str(args.get("action") or "").strip().lower()
        key = None
        if action in _LOOKUP_CHAT_ACTIONS and str(args.get("chat_id") or "").strip():
            key = f"chat:{str(args['chat_id']).strip()}"
        elif action in _LOOKUP_PERSON_ACTIONS:
            who = _flat(args.get("contact") or args.get("query") or "").lower()
            key = f"contact:{who}" if who else None
        if key and key not in out:
            out.append(key)
    return out


def known_secrets_safely() -> Optional[Mapping[str, str]]:
    """The live secret values to scrub (``secret_scan.known_secrets``);
    None when they cannot be read (the shape rules still run)."""
    try:
        from services.secret_scan import known_secrets

        return known_secrets()
    except Exception:  # noqa: BLE001
        return None
