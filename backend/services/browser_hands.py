"""Edward's hands in the owner's Chrome on this Mac.

Why: Edward should be able to do what the owner can on the
machine — the owner opens a tab and signs in, Edward takes over — and most
"put X on your screen" asks are best served by opening a tab in that
Chrome, going full screen, and coming back to the /screen tab when done.
So there is one visible browser — the owner's own Chrome, with their
logins — reached through the Edward extension (``chrome-extension/``,
``browser_ext_service`` owns the socket). The headless shell, the
screencast tile and the embed promotion that came before are gone; the
/screen page draws only what Edward makes (since 2026-09-28 a stage: his
scene and what he puts over it).

**Off by default**: ``enabled()`` is ``EDWARD_CHROME_HANDS=on``. Off,
``start()`` does nothing, every action on the owner's Chrome raises
``ChromeHandsOff`` and nothing opens, raises or relaunches Chrome. The
headless target (Edward's own browser) works either way.

Every action runs against the **working tab**: the one his hands are on in
this conversation, or the pursuit's (``chrome_tabs``, 2026-12-21: a tab for
each task, never one the owner opened). ``open_page`` goes to a page in it,
``use_tab`` takes one over, ``release`` puts them away. Actions wait for the
page to settle (ready state complete, URL and height stable) and return
where the tab is, another one when the page opened or closed it. Reads are
structured: page text plus numbered interactive elements tagged
``data-edward-ref`` in the DOM, so a click names a number, not a selector.
``run_steps`` runs a short list of actions in one call. ``look`` describes a
screenshot in words (the working tab, or the whole display).

Pure: ``format_page_read`` / ``scroll_phrase`` / ``find_elements`` /
``wheel_delta`` / ``key_params`` / ``is_settled`` / ``plan_steps`` /
``describe_hands``. Everything below ``ChromeTarget`` talks to the
extension. Every relayed command is logged as ``[browser]`` by the link.
What is inside a page's embedded frames is ``browser_frames``'s, and the
files a page is given ``browser_files``'s.

Since 2026-10-11 the page actions take an optional ``target`` (a
``CdpTarget``): none means the working tab in the owner's Chrome, as
before; a ``headless_browser.HeadlessTarget`` runs the same actions in
Edward's own invisible browser. ``screenshot_target`` takes a picture over
CDP without activating a tab (``look``); ``look`` here stays for the
operator route.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import json
import base64
import os
import time
from datetime import datetime
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, Protocol, Sequence, Set, Tuple, Union
from urllib.parse import urlparse

from services import browser_ext_service as bx
from services import browser_frames, chrome_tabs, money_rails
from services.browser_ext_service import (  # noqa: F401 — re-exported for callers
    HANDS_OFF,
    ChromeHandsOff,
    ExtensionUnavailable,
)
from services.owner import owner_name

PAGE_TEXT_CHARS = 4_000
MAX_PAGE_ELEMENTS = 120
SCROLL_STEP_PX = 600
SETTLE_TIMEOUT_S = 8.0
SETTLE_POLL_S = 0.25
SETTLE_MIN_S = 0.4
FRAME_SETTLE_S = 3.0
FRAME_SCROLL_S = 0.25
HANGS_S = 1.5                        # what he can go on without, a page that hangs is not waited for longer
MAX_STEPS = 12
STEP_ACTIONS = ("open", "click", "type", "select", "attach", "key", "scroll", "back", "wait", "find", "read",
                "fullscreen", "look")
OPTIONS_SHOWN = 8


class NoWorkingTab(RuntimeError):
    """Edward is not holding a tab: open one or take one over first."""


# ---- pure -------------------------------------------------------------------------

_TAG_WORDS = {"a": "link", "button": "button", "input": "input", "textarea": "textarea", "select": "select"}


def _element_word(e: Dict[str, Any]) -> str:
    role = str(e.get("role") or "").strip().lower()
    tag = str(e.get("tag") or "").strip().lower()
    itype = str(e.get("type") or "").strip().lower()
    if tag == "input" and itype in ("checkbox", "radio", "submit", "search", "email", "password", "number", "date", "file"):
        return itype if itype != "search" else "searchbox"
    if role and role not in ("none", "presentation"):
        return role
    return _TAG_WORDS.get(tag, tag or "element")


def _options(options: List[Any], count: Optional[int] = None) -> str:
    """A dropdown's choices, as many as a line holds."""
    shown = [" ".join(str(o).split())[:40] for o in options[:OPTIONS_SHOWN]]
    more = int(count or len(options)) - len(shown)
    return " | ".join(shown) + (f" | … {more} more" if more > 0 else "")


def _element_line(e: Dict[str, Any]) -> str:
    word = _element_word(e)
    label = " ".join(str(e.get("text") or "").split())[:120]
    bit = f"[{e['ref']}] {word}" if e.get("ref") else word
    if label:
        bit += f" {label}"
    if e.get("placeholder"):
        bit += f" (placeholder: {e['placeholder']})"
    if word == "file":
        bit += f" (takes {e.get('accept') or 'any file'}{', several' if e.get('multiple') else ''}"
        bit += f"; holds {', '.join(map(str, e['files']))})" if e.get("files") else ")"
    elif e.get("options") is not None:
        bit += f" (value: {str(e.get('value') or '')[:60]}; options: {_options(e['options'], e.get('option_count'))})"
    elif e.get("value") and word not in ("password",):
        bit += f" (value: {str(e['value'])[:60]}{', filled by Chrome' if e.get('filled') == 'chrome' else ''})"
    elif e.get("filled") is not None:
        bit += " (filled by Chrome)" if e["filled"] == "chrome" else " (filled)" if e["filled"] else " (empty)"
    if e.get("checked") is True:
        bit += " (checked)"
    if e.get("href") and word == "link":
        bit += f" → {e['href']}"
    return bit


def scroll_phrase(pos: Optional[Dict[str, Any]]) -> str:
    """'top of page, 22% visible' / 'scrolled 25% down' / 'bottom of page'."""
    if not isinstance(pos, dict):
        return ""
    try:
        y = float(pos.get("y") or 0)
        height = float(pos.get("height") or 0)
        view = float(pos.get("viewport") or 0)
    except (TypeError, ValueError):
        return ""
    if height <= 0 or view <= 0:
        return ""
    if height <= view + 2:
        return "whole page in view"
    if y <= 2:
        return f"top of page, {round(100 * view / height)}% visible"
    if y + view >= height - 2:
        return "bottom of page"
    return f"scrolled {round(100 * y / height)}% down"


def format_page_read(payload: Dict[str, Any]) -> str:
    """What Edward reads: title — URL, where he is on the page, the text, and
    the numbered interactive elements that click and type take."""
    title = " ".join(str(payload.get("title") or "").split())[:160]
    url = str(payload.get("url") or "")
    text = str(payload.get("text") or "").strip()
    if len(text) > PAGE_TEXT_CHARS:
        text = text[:PAGE_TEXT_CHARS].rstrip() + " …"
    lines = [f"{title} — {url}".strip(" —")]
    where = scroll_phrase(payload.get("scroll"))
    if where:
        lines.append(f"[{where}]")
    lines += ["", text or "(no visible text)", ""]
    els = [e for e in (payload.get("elements") or []) if isinstance(e, dict)]
    if els:
        lines.append("Interactive (click, type, select and attach use these numbers):")
        lines += _listed(els, MAX_PAGE_ELEMENTS)
    elif not payload.get("frames"):
        lines.append("(nothing interactive in view — scroll to see more)")
    return "\n".join(lines + _frame_lines(payload.get("frames") or [], str(payload.get("unread_why") or "")))


def _listed(els: List[Dict[str, Any]], room: int) -> List[str]:
    more = len(els) - max(0, room)
    return [_element_line(e) for e in els[:max(0, room)]] + ([f"… {more} more: find(query) lists them"] if more > 0 else [])


def _frame_lines(frames: List[Dict[str, Any]], unread_why: str = "") -> List[str]:
    """What the page's embedded frames hold. Together they get as much room
    as the page itself."""
    lines: List[str] = []
    unread: List[str] = []
    text_room, room = PAGE_TEXT_CHARS, MAX_PAGE_ELEMENTS
    for f in frames:
        url = str(f.get("url") or "")
        text, els = str(f.get("text") or "").strip(), f.get("elements") or []
        if f.get("error"):
            slow = " (no answer; read again)" if "did not answer" in str(f["error"]) else ""
            unread.append((urlparse(url).netloc or url or "a frame") + slow)
            continue
        if not text and not els:
            continue
        lines += ["", f"Embedded frame: {f.get('title') or 'untitled'} — {url[:200]}"]
        if len(text) > text_room:
            text = text[:text_room].rstrip() + " …"
        lines += ([text] if text_room > 0 and text else []) + _listed(els, room)
        text_room, room = text_room - len(text), room - len(els)
    if unread:
        lines += ["", f"Embedded, but not readable from here: {', '.join(dict.fromkeys(unread))}{unread_why}"]
    return lines


def find_elements(elements: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    """Elements whose text, placeholder, role, tag or href contain the query."""
    q = " ".join(str(query or "").split()).lower()
    if not q:
        return []
    out = []
    for e in elements:
        hay = " ".join([str(e.get(k) or "") for k in ("text", "placeholder", "role", "tag", "href", "type")]
                       + [str(o) for o in e.get("options") or []]).lower()
        if q in hay:
            out.append(e)
    return out


def wheel_delta(direction: str, amount: int = 1) -> tuple:
    d = str(direction or "down").strip().lower()
    n = max(1, min(int(amount or 1), 10)) * SCROLL_STEP_PX
    if d == "down":
        return (0, n)
    if d == "up":
        return (0, -n)
    if d == "right":
        return (n, 0)
    if d == "left":
        return (-n, 0)
    raise ValueError("direction must be up, down, left or right")


_KEYS = {
    **{name: ("Enter", "Enter", 13, "\r") for name in ("enter", "return", "\r", "\n")},
    "escape": ("Escape", "Escape", 27, None), "esc": ("Escape", "Escape", 27, None),
    "tab": ("Tab", "Tab", 9, "\t"), "backspace": ("Backspace", "Backspace", 8, None), "delete": ("Delete", "Delete", 46, None),
    "space": (" ", "Space", 32, " "), " ": (" ", "Space", 32, " "),
    "arrowup": ("ArrowUp", "ArrowUp", 38, None), "arrowdown": ("ArrowDown", "ArrowDown", 40, None),
    "arrowleft": ("ArrowLeft", "ArrowLeft", 37, None), "arrowright": ("ArrowRight", "ArrowRight", 39, None),
    "up": ("ArrowUp", "ArrowUp", 38, None), "down": ("ArrowDown", "ArrowDown", 40, None),
    "left": ("ArrowLeft", "ArrowLeft", 37, None), "right": ("ArrowRight", "ArrowRight", 39, None),
    "pageup": ("PageUp", "PageUp", 33, None), "pagedown": ("PageDown", "PageDown", 34, None),
    "home": ("Home", "Home", 36, None), "end": ("End", "End", 35, None),
}


def key_params(key: str) -> Dict[str, Any]:
    """CDP Input.dispatchKeyEvent params (minus type) for a named key or a
    single character — Enter, Escape, Tab, arrows, or 'f' (YouTube's
    fullscreen), 'k' (pause) and the like."""
    k = str(key or "")
    if not k:
        raise ValueError("key must be a key name (Enter, Escape, Tab, ArrowDown…) or one character")
    spec = _KEYS.get(k.strip().lower()) if k.strip() else _KEYS.get(k)
    if spec:
        name, code, vk, text = spec
    elif len(k) == 1:
        name, text = k, k
        code = ("Key" + k.upper()) if k.isalpha() else ("Digit" + k) if k.isdigit() else ""
        vk = ord(k.upper())
    else:
        raise ValueError(f"unknown key {key!r}")
    out: Dict[str, Any] = {"key": name, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
    if text is not None:
        out["text"] = text
    return out


# A date or time field shows a date its own way and takes one form only: an
# example of it, the form, and the other ways he may write it.
DATE_FIELDS = {
    "date": ("2026-12-31", "%Y-%m-%d", ("%m/%d/%Y", "%m%d%Y", "%B%d,%Y", "%b%d,%Y")),
    "time": ("14:30", "%H:%M", ("%I:%M%p", "%I%p")),
    "month": ("2026-12", "%Y-%m", ("%m/%Y", "%B%Y", "%b%Y")),
    "week": ("2026-W52", "", ()),
    "datetime-local": ("2026-12-31T14:30", "", ()),
}


def field_date(kind: str, text: str) -> str:
    """A date or time as a field of this kind takes it; what he wrote, when
    it is none he may mean (the field then turns it down)."""
    _, form, ways = DATE_FIELDS[kind]
    for way in ways:
        with contextlib.suppress(ValueError):
            return datetime.strptime("".join(text.split()), way).strftime(form)
    return text


def is_settled(prev: Optional[Dict[str, Any]], cur: Optional[Dict[str, Any]]) -> bool:
    """Two consecutive snapshots that agree, with the document complete."""
    if not prev or not cur:
        return False
    return (cur.get("ready") == "complete" and prev.get("url") == cur.get("url")
            and prev.get("height") == cur.get("height") and prev.get("ready") == cur.get("ready"))


def plan_steps(steps: Any) -> List[Dict[str, Any]]:
    """Validate a browser_steps list. ValueError names the offending step."""
    if not isinstance(steps, list):
        raise ValueError("steps must be a list of {action: …} objects")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"at most {MAX_STEPS} steps per call")
    out: List[Dict[str, Any]] = []
    for i, raw in enumerate(steps, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"step {i}: must be an object with an action")
        action = str(raw.get("action") or "").strip().lower()
        if action not in STEP_ACTIONS:
            raise ValueError(f"step {i}: action {action or '(missing)'!r} is not one of {', '.join(STEP_ACTIONS)}")
        s: Dict[str, Any] = {"action": action}
        if action == "open":
            url = str(raw.get("url") or "").strip()
            if not url:
                raise ValueError(f"step {i}: open needs a url")
            s["url"] = url
            s["new_tab"] = bool(raw.get("new_tab", False))
        elif action == "click":
            if raw.get("ref") is None:
                raise ValueError(f"step {i}: click needs a ref (number from a read/find)")
            s["ref"] = int(raw["ref"])
        elif action == "type":
            if raw.get("text") is None:
                raise ValueError(f"step {i}: type needs text")
            s["text"] = str(raw["text"])
            s["ref"] = int(raw["ref"]) if raw.get("ref") is not None else None
            s["submit"] = bool(raw.get("submit", True))
        elif action == "select":
            if raw.get("ref") is None or raw.get("text") is None:
                raise ValueError(f"step {i}: select needs a ref and the option's text")
            s["ref"], s["text"] = int(raw["ref"]), str(raw["text"])
        elif action == "attach":
            if not raw.get("files"):
                raise ValueError(f"step {i}: attach needs files")
            s["files"] = list(raw["files"])
            s["ref"] = int(raw["ref"]) if raw.get("ref") is not None else None
        elif action == "key":
            s["key"] = str(raw.get("key") or "Enter")
            key_params(s["key"])
        elif action == "scroll":
            s["direction"] = str(raw.get("direction") or "down")
            s["amount"] = int(raw.get("amount") or 1)
            wheel_delta(s["direction"], s["amount"])
        elif action == "wait":
            s["text"] = raw.get("text")
            s["url_contains"] = raw.get("url_contains")
            s["seconds"] = float(raw.get("seconds") or 10)
        elif action == "find":
            q = str(raw.get("query") or "").strip()
            if not q:
                raise ValueError(f"step {i}: find needs a query")
            s["query"] = q
        elif action == "fullscreen":
            s["on"] = bool(raw.get("on", True))
        out.append(s)
    return out


def describe_hands(status: Dict[str, Any]) -> str:
    """One phrase for the pulse trigger: where Edward's hands are. The pulse
    runs a turn when it changes, so a tab at rest is only counted: its page
    may give itself a new title every minute."""
    if status.get("enabled") is False or (status.get("extension") or {}).get("enabled") is False:
        return "off (EDWARD_CHROME_HANDS is not on)"
    if not (status.get("extension") or {}).get("connected"):
        return "the Edward extension is not connected in Chrome"
    tabs = status.get("tabs") or []
    if not tabs and status.get("working_tab") is not None:
        tabs = [{**(status.get("tab") or {}), "tab_id": status["working_tab"], "fullscreen": status.get("fullscreen")}]
    # The one on the monitor, else the one he used last.
    tab = next((t for t in tabs if t.get("fullscreen")), None) or next((t for t in tabs if not t.get("resting")), None)
    if tab is None:
        return f"idle ({len(tabs) or 'no'} tab{'s' if len(tabs) > 1 else ''} of yours open)"
    url = str(tab.get("url") or "")
    p = urlparse(url)
    where = (p.netloc.replace("www.", "") + p.path).rstrip("/") if p.netloc else url
    title = " ".join(str(tab.get("title") or "").split())[:80]
    out = f"in Chrome tab {tab['tab_id']}"
    if title or where:
        out += " — " + (f"{title} ({where[:80]})" if title and where else (title or where))
    if tab.get("fullscreen"):
        out += ", full screen"
    if len(tabs) > 1:
        out += f"; {len(tabs) - 1} more " + ("tab of yours is" if len(tabs) == 2 else "tabs of yours are") + " open"
    return out


# ---- his tabs ------------------------------------------------------------------------

_started = False
_tidier: Optional["asyncio.Task[None]"] = None


def working_tab() -> Optional[int]:
    tab = chrome_tabs.current()
    return tab.id if tab is not None else None


def tab_list() -> List[Dict[str, Any]]:
    """Chrome's tabs, as the extension last said."""
    link = bx.link()
    return link.tabs if link is not None else []


def _cached_tab(tab_id: Optional[int]) -> Optional[Dict[str, Any]]:
    return next(({"url": t.get("url"), "title": t.get("title")} for t in tab_list() if t.get("id") == tab_id), None)


def enabled() -> bool:
    """Are Edward's hands in the owner's Chrome switched on
    (``EDWARD_CHROME_HANDS=on``; off by default)?"""
    return bx.hands_enabled()


def _require_link() -> None:
    """Raise unless the hands are on and the extension is connected."""
    if not enabled():
        raise ChromeHandsOff()
    if not bx.connected():
        raise ExtensionUnavailable("the Edward extension is not connected in Chrome")


def _rests(tab: chrome_tabs.Tab) -> bool:
    return time.time() - tab.used > RESTING_S


def status(loop: Optional[str] = None) -> Dict[str, Any]:
    """The tab his hands are on in this conversation, or this pursuit's, and
    every tab he holds, the last used first."""
    tab = next(iter(chrome_tabs.of(f"{chrome_tabs.LOOP}{loop}")), None) if loop else chrome_tabs.current()
    return {"enabled": enabled(), "extension": bx.status(), "working_tab": tab.id if tab else None, "tab": _cached_tab(tab.id if tab else None),
            "fullscreen": bool(tab and tab.full),
            "tabs": [{"tab_id": t.id, "task": t.task, "mine": t.mine, "fullscreen": t.full, "resting": _rests(t),
                      **(_cached_tab(t.id) or {})} for t in chrome_tabs.held()]}


async def on_event(msg: Dict[str, Any]) -> None:
    """What the extension says of the tabs. A dropped link changes nothing:
    they are still there, and the list that comes with the next one says
    which are not."""
    if msg.get("type") == "tabs":
        chrome_tabs.saw(msg.get("tabs") or [])
    elif msg.get("method") == "Page.windowOpen":
        said = msg.get("params") or {}
        if said.get("userGesture"):                  # Chrome lets no other one through
            chrome_tabs.page_opens(msg.get("tabId"), str(said.get("url") or ""))
    elif msg.get("method") == "Page.javascriptDialogOpening":
        if (msg.get("params") or {}).get("type") == "beforeunload" and chrome_tabs.leaving(msg["tabId"], LEAVING_MS / 1000):
            # In a task: Chrome's answer comes in through the loop that waits for this.
            answer = asyncio.create_task(_yes_leave(int(msg["tabId"])))
            _answers.add(answer)
            answer.add_done_callback(_answers.discard)
    elif msg.get("name") == "detached" and msg.get("tabId") is not None:
        if (msg.get("params") or {}).get("reason") == "target_closed":
            chrome_tabs.closed(int(msg["tabId"]))
        else:
            chrome_tabs.hands_off(int(msg["tabId"]))


def start() -> None:
    """Called from the lifespan. A no-op while the hands are off."""
    global _started
    if not enabled():
        print("[browser] Chrome hands are off (EDWARD_CHROME_HANDS); the extension link is not served")
        return
    if not _started:
        chrome_tabs.load()
        bx.add_listener(on_event)
        _started = True
        if chrome_tabs.held():
            _look_after_them()
        print(f"[browser] hands ready (Edward extension link; {len(chrome_tabs.held())} tabs held)")


# ---- the working tab ----------------------------------------------------------------

class CdpTarget(Protocol):
    """Anything the page actions can drive: a tab in the owner's Chrome
    (through the extension) or a page in Edward's own headless browser
    (``headless_browser.HeadlessTarget``). Both speak CDP."""

    tab_id: Union[int, str]

    async def send(self, method: str, params: Optional[Dict[str, Any]] = None, *,
                   timeout: float = ...) -> Dict[str, Any]: ...


class ChromeTarget:
    """A tab in the owner's Chrome, reached through the extension."""

    def __init__(self, tab_id: int):
        self.tab_id = int(tab_id)

    async def send(self, method: str, params: Optional[Dict[str, Any]] = None, *, timeout: float = bx.CALL_TIMEOUT_S,
                   quiet: bool = False, session_id: Optional[str] = None) -> Dict[str, Any]:
        kw = {"quiet": True} if quiet else {}
        ask = {"tabId": self.tab_id, "method": method, "params": params or {}}
        if session_id:
            ask["sessionId"] = session_id
        res = await bx.call("cdp", ask, timeout=timeout, **kw)
        return res if isinstance(res, dict) else {}

    async def sessions(self) -> Dict[str, str]:
        """Frame id → DevTools session of the frames of other sites, which
        Chrome runs in processes of their own (``browser_frames``)."""
        return await bx.frame_sessions(self.tab_id)

    def listen(self, method: str, fn: Callable[[Dict[str, Any]], None]) -> Optional[Callable[[], None]]:
        return bx.listen_cdp(self.tab_id, method, fn)


def _target(target: Optional[CdpTarget] = None, *, looking: bool = False) -> CdpTarget:
    """The given target, else the working tab in the owner's Chrome. When his hands
    got there by themselves (``chrome_tabs.Tab.news``) he can only look: the
    numbers he knows are another page's."""
    if target is not None:
        return target
    _require_link()
    tab = chrome_tabs.current()
    if tab is None:
        raise NoWorkingTab("that pursuit has no tab in Chrome" if chrome_tabs.task().startswith(chrome_tabs.LOOP)
                           else "you are not holding a tab in Chrome")
    if tab.news and not looking:
        raise RuntimeError(f"{tab.news} — read it first")
    chrome_tabs.touch(tab)
    return ChromeTarget(tab.id)


# What a field is called: its label, and for a file input, which is nearly
# always hidden, the words of what stands before it.
_JS_NAMES = r"""
  // A label that wraps a dropdown says its options too: only its own words count.
  const words = (n) => n.nodeType === 3 ? n.data : /^(SELECT|TEXTAREA|SCRIPT|STYLE)$/.test(n.tagName) ? '' : [...n.childNodes].map(words).join(' ');
  const labelFor = (el) => {
    const say = (l) => (el.tagName === 'SELECT' ? words(l) : l.innerText || '').trim();
    if (el.id) { const l = el.getRootNode().querySelector('label[for="' + el.id.replace(/"/g, '\\"') + '"]'); if (l && say(l)) return say(l); }
    const p = el.closest('label'); return p ? say(p) : '';
  };
  const before = (el) => { for (let n = el, up = 0; n && up < 4; n = n.parentElement || n.getRootNode().host, up += 1) {
    const text = (up && n.innerText) || (n.previousElementSibling || {}).innerText || ''; if (text.trim()) return text; } return ''; };"""

_JS_READ = "((from) => {" + _JS_NAMES + r"""
  // Two screens' worth; all of a frame, because nothing scrolls inside one but a click on what is in it.
  const framed = window !== top;
  const vis = (el) => { const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2 && r.right > 0 && r.left < innerWidth && (framed || (r.bottom > 0 && r.top < innerHeight * 2)); };
  document.querySelectorAll('[data-edward-ref]').forEach((e) => e.removeAttribute('data-edward-ref'));
  document.documentElement.removeAttribute('data-edward-frames');
  const main = document.querySelector('main, [role=main], #primary, #contents, #content, article') || document.body;
  const sel = 'a[href],button,input:not([type=hidden]),textarea,select,[role=button],[role=link],[role=tab],[role=option],[role=menuitem],[role=checkbox],[role=radio],[role=switch],[contenteditable=true]';
  const holds = (a, n) => { for (n; n = n.assignedSlot || n.parentNode || n.host) if (n === a) return true; return false; };
  const controls = [...document.querySelectorAll(sel)];
  const inMain = controls.filter((el) => el !== main && holds(main, el));
  const inMainSet = new Set(inMain);
  const rest = controls.filter((el) => !inMainSet.has(el));
  const els = []; const byHref = new Map(); let i = from;
  // A file input is nearly always hidden behind a button or a drop zone: it
  // is listed wherever it is, first, by the words of what stands before it.
  const isFile = (el) => el.tagName === 'INPUT' && el.type === 'file';
  // No password is ever read, also not one the page shows in the clear, and no
  // card number or its code. A login Chrome filled in looks empty from here
  // until the first press.
  const never = /pass(?!port|eng|age|ive|ion)|pwd|\bcc-|card.?num|cc.?num|\bpan\b|cvc|cvv|csc|security.?code/i;
  const secret = (el, label) => {
    if (!/^(text|password|tel|number|search|email|url|textarea)$/.test(el.type)) return false;
    if (el.type === 'password') el.setAttribute('data-edward-secret', '');
    return el.hasAttribute('data-edward-secret') || /^(number|cvc)$/.test(el.dataset.edwardCard || '')
      || never.test([el.autocomplete, el.name, el.id, el.placeholder, label].join(' ')); };
  // What only acts like a button: some booking pages make their
  // choices plain boxes with a hand cursor, which could be read but not
  // pressed. The outermost such box, unless it holds or stands for a control listed
  // already; a long one is a list, and its parts are looked at instead.
  const hand = (el) => getComputedStyle(el).cursor === 'pointer';
  const boxes = []; let looked = 0;
  const box = (el) => {
    if (looked > 4000 || boxes.length >= 80) return;
    looked += 1;
    if (el.matches(sel) || /^(SCRIPT|STYLE|SVG|IFRAME|OPTION)$/i.test(el.tagName)) return;
    const said = (hand(el) || el.hasAttribute('onclick')) && vis(el) ? (el.innerText || '').trim() : '';
    if (said && said.length <= 300 && getComputedStyle(el).visibility !== 'hidden') {
      if (!controls.some((c) => c !== el && holds(el, c) && vis(c)) && !(el.control && vis(el.control))) { boxes.push(el); return; }
    }
    const given = el.tagName === 'SLOT' ? el.assignedElements({flatten: true}) : [];
    for (const c of given.length ? given : (el.shadowRoot || el).children) box(c);
  };
  box(document.body);
  const all = inMain.concat(rest, boxes);
  for (const el of all.filter(isFile).concat(all.filter((e) => !isFile(e)))) {
    if (!isFile(el) && !vis(el)) continue;
    const tag = el.tagName.toLowerCase();
    const isField = tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable;
    let text = ((tag === 'select' ? '' : el.innerText) || el.getAttribute('aria-label') || el.getAttribute('title') || (isField ? labelFor(el) : '') || (isFile(el) ? before(el) : '') || (isField ? '' : el.value) || '').trim().replace(/\s+/g, ' ').slice(0, 120);
    const href = el.href || null;
    if (!text && !href && !isField) continue;
    if (href && !isField) {
      const prev = byHref.get(href);
      if (prev) { if (!prev.text && text) { prev.text = text; prev.el.removeAttribute('data-edward-ref'); el.setAttribute('data-edward-ref', String(prev.ref)); prev.el = el; } continue; }
    }
    i += 1; el.setAttribute('data-edward-ref', String(i));
    const hidden = secret(el, text);
    const rec = { ref: i, tag, role: el.getAttribute('role') || (el.matches('[contenteditable=true]') ? 'textbox' : boxes.includes(el) ? 'button' : null), type: el.getAttribute('type') || null, text, href,
      placeholder: el.getAttribute('placeholder') || null,
      value: tag === 'select' ? (el.selectedOptions[0] || {}).text : (isField && !isFile(el) && !hidden) ? String(el.value || '').slice(0, 80) : null,
      filled: el.matches(':autofill') ? 'chrome' : hidden ? !!el.value : null,
      checked: (el.type === 'checkbox' || el.type === 'radio') ? !!el.checked : (el.getAttribute('aria-checked') === 'true' ? true : null), el };
    if (tag === 'select') { rec.options = [...el.options].slice(0, 200).map((o) => o.text); rec.option_count = el.options.length; }
    if (isFile(el)) { rec.accept = el.accept; rec.multiple = el.multiple; rec.files = [...el.files].map((f) => f.name); }
    if (href && !isField) byHref.set(href, rec);
    els.push(rec);
    if (els.length >= 150) break;
  }
  const out = els.map(({ el, ...r }) => r);
  const text = ((main !== document.body ? main.innerText : '') || document.body.innerText || '').replace(/\n{3,}/g, '\n\n').slice(0, 6000);
  const d = document.documentElement;
  return { url: location.href, title: document.title, text, elements: out,
    scroll: { y: window.scrollY, height: Math.max(d.scrollHeight, document.body ? document.body.scrollHeight : 0), viewport: innerHeight },
    fullscreen: !!document.fullscreenElement };
})"""

_JS_INFO = "({url: location.href, title: document.title, ready: document.readyState, height: document.documentElement.scrollHeight, fullscreen: !!document.fullscreenElement})"


_evaluate = browser_frames.evaluate
_node = browser_frames.node
_place = browser_frames.place


async def _info(target: CdpTarget) -> Dict[str, Any]:
    v = await _evaluate(target, _JS_INFO)
    return v if isinstance(v, dict) else {"url": "", "title": ""}


def _closed(tab_id: int) -> Dict[str, Any]:
    return {"tab_id": None, "url": "", "title": "", "note": f"tab {tab_id} closed by itself"}


async def _settle(target: CdpTarget, *, timeout: float = SETTLE_TIMEOUT_S) -> Dict[str, Any]:
    """Wait until the page stops changing (or the timeout), then say where it is."""
    deadline = time.monotonic() + timeout
    await asyncio.sleep(SETTLE_MIN_S)
    prev: Optional[Dict[str, Any]] = None
    cur: Dict[str, Any] = {}
    while True:
        try:
            cur = await _info(target)
        except Exception:  # noqa: BLE001 — mid-navigation the context is gone for a moment
            if isinstance(target, ChromeTarget) and not chrome_tabs.holds(target.tab_id):
                return _closed(target.tab_id)
            if await browser_frames.gone(target):
                return {}
            cur = {"url": None, "ready": "loading"}
        if is_settled(prev, cur):
            break
        if time.monotonic() >= deadline:
            cur = {**cur, "note": "the page was still changing when I stopped waiting"}
            break
        prev = cur
        await asyncio.sleep(SETTLE_POLL_S)
    out = {"tab_id": target.tab_id, "url": cur.get("url") or "", "title": cur.get("title") or ""}
    if cur.get("note"):
        out["note"] = cur["note"]
    return out


async def _settled(target: CdpTarget, place: CdpTarget) -> Dict[str, Any]:
    """The page, once it and the frame he acted in have stopped changing."""
    if place is target:
        return await _settle(target)
    return (await asyncio.gather(_settle(target), _settle(place, timeout=FRAME_SETTLE_S)))[0]


_OLD_EXTENSION = (". Chrome still runs an older Edward extension; the reload arrow on its card at chrome://extensions, or "
                  "a restart of Chrome, brings the one that can")


async def _elements(target: CdpTarget) -> Dict[str, Any]:
    payload = await browser_frames.read(target, lambda last: f"{_JS_READ}({last})")
    chrome_tabs.has_read(target.tab_id, sign_in=any(e.get("type") == "password" and e.get("filled") != "chrome"
                                                    for e in _all_elements(payload)))
    if isinstance(target, ChromeTarget) and bx.old_extension():
        payload["unread_why"] = _OLD_EXTENSION
    return payload


def _all_elements(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The page's elements and those in its frames, in the order of their numbers."""
    return [e for part in (payload, *(payload.get("frames") or [])) for e in part.get("elements") or []]


async def read_page(*, target: Optional[CdpTarget] = None) -> str:
    return format_page_read(await _elements(_target(target, looking=True)))


async def find_on_page(query: str, *, target: Optional[CdpTarget] = None) -> str:
    payload = await _elements(_target(target, looking=True))
    hits = find_elements(_all_elements(payload), query)
    if not hits:
        return (f"Nothing on the page matches {query!r} (title: {payload.get('title')!r}). "
                "read shows everything in view; scroll reveals more.")
    return format_page_read({"url": payload.get("url"), "title": payload.get("title"), "text": "", "elements": hits})


# In his own tab a link opens there, also one meant for a new tab; the owner's page
# stays where it is. What takes up no room on the page has no point: a press
# "on" it would land in the page's corner.
_JS_STAY = " if (el.tagName === 'A' && window === top) el.target = '_self';"
_JS_POINT = ("(() => { const el = document.querySelector('[data-edward-ref=\"%d\"]'); if (!el) return null;"
             " if (el.matches('input[type=file]')) return {file: true};"
             " if (el.tagName === 'SELECT' && !el.multiple && el.size < 2) return {options: [...el.options].map((o) => o.text)};%s"
             " el.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});"
             " const r = el.getBoundingClientRect(); if (!r.width && !r.height) return null;"
             " return {x: r.left + r.width / 2, y: r.top + r.height / 2,"
             " pressed: " + money_rails.JS_PRESSED + "(el)}; })()")


def _gone(ref: int) -> RuntimeError:
    return RuntimeError(f"no element [{ref}] on the page any more — read again for fresh numbers")


async def _point(target: CdpTarget, ref: int) -> Any:
    """Where an element of this document is once in view, and what pressing it does."""
    return await _evaluate(target, _JS_POINT % (ref, "" if chrome_tabs.owners(target.tab_id) else _JS_STAY))


async def _click_ref(target: CdpTarget, ref: int) -> None:
    """Click an element of this document (``_place`` says which it is in)."""
    pt = await _point(target, ref)
    if not isinstance(pt, dict):
        raise _gone(ref)
    if "file" in pt:
        raise RuntimeError(f"[{ref}] takes files, not a press: attach(files, ref={ref}) puts them in")
    if "options" in pt:
        # Chrome opens a dropdown as the Mac's own menu, which no page action can press or close.
        raise RuntimeError(f"[{ref}] is a dropdown — select(ref, text) picks one of: {_options(pt['options'])}")
    page = _page_of(target)
    _refuse(page, await money_rails.why_not(page, pt.get("pressed")))
    if not await _mouse(target, pt):
        raise _gone(ref)


def _page_of(target: CdpTarget) -> CdpTarget:
    return target.page if isinstance(target, browser_frames.FrameTarget) else target


def _refuse(page: CdpTarget, why: Optional[str]) -> None:
    """A press that spends money, and a card number, are not his hands'
    (``money_rails``). In the owner's Chrome the page waits for the owner then."""
    if why:
        if isinstance(page, ChromeTarget):
            chrome_tabs.hand_over()
        raise money_rails.PressRefused(why)


async def _mouse(target: CdpTarget, at: Dict[str, Any]) -> bool:
    """One press at a point of this document; False when its frame is gone."""
    if isinstance(target, browser_frames.FrameTarget):
        await asyncio.sleep(FRAME_SCROLL_S)      # the page around it scrolls in a process of its own
    corner = await browser_frames.corner(target)
    if corner is None:
        return False
    x, y = float(at["x"]) + corner[0], float(at["y"]) + corner[1]
    chrome_tabs.pressed(target.tab_id)
    await target.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    await target.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    await target.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
    return True


CLOSE_HEARD_S = 0.3


def _follows(act: Callable[..., Awaitable[Dict[str, Any]]]) -> Callable[..., Awaitable[Dict[str, Any]]]:
    """A press in the owner's Chrome may leave the page (``_leave``) or end in
    another tab: the page opens one, or closes the one he is on (a sign-in
    window does both). Chrome's tab list says so while the act settles and
    his hands go along (``chrome_tabs``); the answer is then about the page he
    is on."""
    @functools.wraps(act)
    async def follow(*args: Any, target: Optional[CdpTarget] = None, **kw: Any) -> Dict[str, Any]:
        target = _target(target)
        here = chrome_tabs.current()
        if here is None or here.id != target.tab_id:
            return await act(*args, target=target, **kw)
        await _leave(target)
        try:
            info = await act(*args, target=target, **kw)
        except Exception:
            await asyncio.sleep(CLOSE_HEARD_S)       # the page's end is heard a moment after the command failed
            if chrome_tabs.holds(here.id):
                raise
            info = _closed(here.id)
        now = chrome_tabs.current()
        if now is here or now is None:
            return info
        return {**info, **(await _settle(ChromeTarget(now.id))), "note": now.news}
    return follow


@contextlib.asynccontextmanager
async def _dialog_held(target: CdpTarget) -> AsyncIterator[Optional["asyncio.Future[Dict[str, Any]]"]]:
    """While he presses something: a file dialog the page asks for is held
    back — on this Mac it would stay on the screen until a hand closed it —
    and what the page meant it for arrives in the future. None when the link
    brings no events (an extension loaded before 2026-12-21)."""
    asked: "asyncio.Future[Dict[str, Any]]" = asyncio.get_running_loop().create_future()
    listen = getattr(target, "listen", None)
    stop = listen("Page.fileChooserOpened", lambda p: None if asked.done() else asked.set_result(p)) if listen else None
    if stop is None:
        yield None
        return
    try:
        await target.send("Page.enable")
        await target.send("Page.setInterceptFileChooserDialog", {"enabled": True})
        yield asked
    finally:
        stop()
        try:                                         # a dialog the owner opens in this tab is theirs to answer
            await target.send("Page.setInterceptFileChooserDialog", {"enabled": False}, timeout=HANGS_S)
        except Exception:  # noqa: BLE001 — the tab closed under the click, or it does so when the page answers again
            pass


@_follows
async def click(ref: int, *, target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    target = _target(target)
    place = await _place(target, int(ref))
    async with _dialog_held(place) as asked:
        await _click_ref(place, int(ref))
        info = await _settled(target, place)
    if asked is not None and asked.done():
        info["note"] = f"that opens a file picker: attach(files, ref={ref}) puts files in"
    return info


# ---- files and dropdowns --------------------------------------------------

DIALOG_WAIT_S = 1.5
_NO_FILE_ACCESS = ("Chrome won't let the Edward extension hand over files: at chrome://extensions, Edward → Details, "
                   f"“Allow access to file URLs” is off. {owner_name()} switches it on, once")

# The file input an element is, labels or holds; else the element itself.
_JS_ITS_FILE_INPUT = ("(() => { const q = 'input[type=file]', el = document.querySelector('[data-edward-ref=\"%d\"]');"
                      " if (!el || el.matches(q)) return el; const label = (el.closest('label') || {}).control;"
                      " if (label && label.matches(q)) return label;"
                      " const held = el.querySelectorAll(q); return held.length === 1 ? held[0] : el; })()")
# The one beside it, with no other button or field around the two: further off,
# an input is for something else.
_JS_FILE_INPUT_BESIDE = """(() => { const el = document.querySelector('[data-edward-ref="%d"]');
  const others = 'a[href], button, select, textarea, [role=button], input:not([type=file], [type=hidden])';
  for (let n = el; n; n = n.parentElement) {
    if ([...n.querySelectorAll(others)].some((c) => !el.contains(c) && !c.contains(el))) return null;
    const held = n.querySelectorAll('input[type=file]'); if (held.length) return held.length === 1 ? held[0] : null; }
  return null; })()"""
_JS_FILE_FACTS = "function () {" + _JS_NAMES + r"""
  const name = this.getAttribute('aria-label') || this.getAttribute('title') || labelFor(this) || before(this);
  return { file: this.matches('input[type=file]'), accept: this.accept, multiple: this.multiple,
    files: [...(this.files || [])].map((f) => f.name), tag: 'input', type: 'file',
    ref: this.getAttribute('data-edward-ref'), text: name.trim().replace(/\s+/g, ' ').slice(0, 120) }; }"""
_JS_FILE_INPUTS = f"[...document.querySelectorAll('input[type=file]')].map((el) => ({_JS_FILE_FACTS}).call(el))"
_JS_SELECT = r"""(([ref, want]) => { const el = document.querySelector('[data-edward-ref="' + ref + '"]'); if (!el) return null;
  if (el.tagName !== 'SELECT') return {};
  const plain = (s) => String(s).trim().replace(/\s+/g, ' ').toLowerCase(), w = plain(want), all = [...el.options];
  const like = all.filter((o) => plain(o.text).includes(w));
  const hit = all.find((o) => plain(o.text) === w) || all.find((o) => plain(o.value) === w) || (like.length === 1 ? like[0] : null);
  if (!hit) return {options: all.map((o) => o.text)};
  el.focus(); hit.selected = true;
  for (const kind of ['input', 'change']) el.dispatchEvent(new Event(kind, {bubbles: true}));
  return {picked: hit.text.trim()}; })(%s)"""


async def _input_behind(target: CdpTarget, ref: int) -> str:
    """The file input a button opens: press it with the dialog held back and
    see which one the page asks for (some are made only then); when nothing
    is asked, the one beside the button. Never another one of the page's (a
    profile picture's, say)."""
    async with _dialog_held(target) as asked:
        if asked is not None:
            await _click_ref(target, ref)
            await asyncio.wait([asked], timeout=DIALOG_WAIT_S)
            if asked.done() and asked.result().get("backendNodeId"):
                res = await target.send("DOM.resolveNode", {"backendNodeId": asked.result()["backendNodeId"]})
                return res["object"]["objectId"]
    node = await _node(target, _JS_FILE_INPUT_BESIDE % ref)
    if node is None and asked is None:
        raise RuntimeError(f"[{ref}] has no file input beside it, and which one it opens can't be seen{_OLD_EXTENSION}")
    if node is None:
        raise RuntimeError(f"pressed [{ref}] and no file input came of it — read again: it may have opened a menu")
    return node


async def _file_input(target: CdpTarget, ref: int) -> Tuple[CdpTarget, str, Dict[str, Any]]:
    """The input an element is, labels, holds or opens: where, its handle, and what it takes."""
    place = await _place(target, ref)
    node = await _node(place, _JS_ITS_FILE_INPUT % ref)
    if node is None:
        raise _gone(ref)
    facts = await browser_frames.on_node(place, node, _JS_FILE_FACTS) or {}
    if not facts.get("file"):
        node = await _input_behind(place, ref)
        facts = await browser_frames.on_node(place, node, _JS_FILE_FACTS) or {}
    return place, node, facts


async def _only_file_input(target: CdpTarget) -> Tuple[CdpTarget, str, Dict[str, Any]]:
    """The one file input of the page and its frames. Looked for without
    numbering anything anew: the next press goes by the numbers he knows."""
    found: List[Tuple[CdpTarget, int, Dict[str, Any]]] = [
        (target, i, facts) for i, facts in enumerate(await _evaluate(target, _JS_FILE_INPUTS) or [])]
    async for frame in browser_frames.documents(target):
        with contextlib.suppress(Exception):     # not readable from here, or just gone
            found += [(frame, i, facts) for i, facts in enumerate(await _evaluate(frame, _JS_FILE_INPUTS) or [])]
    if not found:
        raise RuntimeError("this page has no file input. If a button here opens a file picker, attach with that "
                           "button's number")
    if len(found) > 1:
        unread = "" if all(e.get("ref") for _, _, e in found) else " (read gives each one)"
        raise RuntimeError(f"this page has {len(found)} places for files — attach with the number of one{unread}:\n"
                           + "\n".join(_element_line(e) for _, _, e in found))
    place, i, facts = found[0]
    node = await _node(place, f"document.querySelectorAll('input[type=file]')[{i}]")
    if node is None:
        raise RuntimeError("the page is changing; read it and try again")
    return place, node, facts


def _into(facts: Dict[str, Any], ref: Optional[int]) -> str:
    """The input the files went into, as the reader calls it."""
    if facts.get("ref"):
        return f"[{facts['ref']}] {facts.get('text') or ''}".strip()
    return f"what [{ref}] opens" if ref is not None else str(facts.get("text") or "the page's only file input")


async def attach_files(files: Sequence[Union[str, Tuple[str, str]]], *, ref: Optional[int] = None,
                       target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    """Put files — paths, or (path, name) pairs — on the page. ``ref`` is the
    file input or what stands in front of it (its button, label or drop
    zone); without one, the page's only file input."""
    from services import browser_files

    target = _target(target)
    await _leave(target)                             # it may press a button first
    pairs = [(f, os.path.basename(f)) if isinstance(f, str) else (str(f[0]), str(f[1])) for f in files]
    place, node, facts = await (_only_file_input(target) if ref is None else _file_input(target, int(ref)))
    if len(pairs) > 1 and not facts.get("multiple"):
        raise RuntimeError("that input takes one file — nothing attached; one call for each")
    paths, notes = await asyncio.to_thread(browser_files.ready, pairs, str(facts.get("accept") or ""))
    try:
        await place.send("DOM.setFileInputFiles", {"files": paths, "objectId": node})
    except Exception as exc:  # noqa: BLE001
        if "Not allowed" in str(exc):
            raise RuntimeError(_NO_FILE_ACCESS) from exc
        raise
    return {**(await _settled(target, place)), "attached": [os.path.basename(p) for p in paths],
            "into": _into(facts, ref), "notes": notes}


@_follows
async def select_option(ref: int, text: str, *, target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    """Pick a dropdown's option by what it says, or by its value."""
    target = _target(target)
    place = await _place(target, int(ref))
    got = await _evaluate(place, _JS_SELECT % json.dumps([int(ref), str(text)]))
    if not isinstance(got, dict):
        raise _gone(int(ref))
    if "picked" not in got:
        raise RuntimeError(f"no option {str(text)!r} — it has: {_options(got['options'])}" if "options" in got else
                           f"[{ref}] is not a dropdown of the page's own — click it, then click the choice")
    return {**(await _settled(target, place)), "picked": got["picked"]}


async def _press(target: CdpTarget, key: str) -> None:
    params = key_params(key)
    chrome_tabs.pressed(target.tab_id)
    for t in ("keyDown", "keyUp"):
        p = {"type": t, **params}
        if t == "keyUp":
            p.pop("text", None)
        await target.send("Input.dispatchKeyEvent", p)


_JS_FIELD_KIND = "(document.querySelector('[data-edward-ref=\"%d\"]') || {}).type"
_JS_SET_DATE = r"""(([ref, value]) => { const el = document.querySelector('[data-edward-ref="' + ref + '"]'), was = el.value;
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  set.call(el, value);
  if (!el.value) { set.call(el, was); return ''; }
  for (const kind of ['input', 'change']) el.dispatchEvent(new Event(kind, {bubbles: true}));
  return el.value; })(%s)"""


async def _set_date(place: CdpTarget, ref: int, text: str) -> Optional[str]:
    """What a date or time field holds after this: it takes no typing, only a
    value. None when the element is any other field."""
    kind = str(await _evaluate(place, _JS_FIELD_KIND % ref))
    if kind not in DATE_FIELDS:
        return None
    holds = await _evaluate(place, _JS_SET_DATE % json.dumps([ref, field_date(kind, text)]))
    if not holds:
        raise RuntimeError(f"[{ref}] is a {kind} field and can't hold {text!r}: write it like {DATE_FIELDS[kind][0]}")
    return str(holds)


# A saved login goes in over whatever the field holds, and a password's field is
# marked so that no later read shows it, also not when the page does.


@_follows
async def type_text(text: str, *, ref: Optional[int] = None, submit: bool = True,
                    target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    """Text into the field the cursor is in, or ``ref``. A card number never."""
    target = _target(target)
    _refuse(target, money_rails.card_refusal() if money_rails.looks_like_card_number(text) else None)
    place = target
    holds = None
    if ref is not None:
        place = await _place(target, int(ref))
        await _click_ref(place, int(ref))
        await asyncio.sleep(0.3)
    if submit or str(text) == "\n":                 # a lone line break sends a form as Enter does
        why = await money_rails.why_not_enter(target)
        _refuse(target, why and f"Enter here presses the button of this form. {why}. Nothing was typed: type with "
                "submit=false")
    if ref is not None:
        holds = await _set_date(place, int(ref), str(text))
    if holds is None:
        await target.send("Input.insertText", {"text": str(text)})
    if submit:
        await _press(target, "Enter")
    info = await _settled(target, place)
    said = holds and f"[{ref}] holds {holds}"
    return {**info, "notes": [said]} if said else info


@_follows
async def press_key(key: str, *, target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    target = _target(target)
    _refuse(target, await money_rails.why_not_enter(target, key))
    await _press(target, key)
    return await _settle(target, timeout=3.0)


async def scroll(direction: str = "down", amount: int = 1, *, target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    dx, dy = wheel_delta(direction, amount)
    target = _target(target, looking=True)
    size = await _evaluate(target, "({w: innerWidth, h: innerHeight})")
    w, h = (size or {}).get("w", 1200), (size or {}).get("h", 800)
    await target.send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": w / 2, "y": h / 2, "deltaX": dx, "deltaY": dy})
    await asyncio.sleep(0.6)
    return {"tab_id": target.tab_id, **(await _info(target))}


async def back(*, target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    target = _target(target)
    await _leave(target)
    await _evaluate(target, "(history.back(), true)")
    return await _settle(target)


async def _says(target: CdpTarget, needle: str) -> bool:
    """Is this text (lower case) on the page, or in a frame someone would see?"""
    async def here(place: Any) -> bool:
        body = await _evaluate(place, "(document.body && document.body.innerText || '').slice(0, 200000)")
        return needle in str(body or "").lower()

    if await here(target):
        return True
    async for frame in browser_frames.documents(target):
        with contextlib.suppress(Exception):     # not readable from here, or just gone
            if await here(frame):
                return True
    return False


async def wait_for(*, text: Optional[str] = None, url_contains: Optional[str] = None, timeout: float = 10.0,
                   target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    """Wait for a word to appear on the page and/or the URL to contain a
    string — or, with neither, for the page to settle. A sign-in window may
    close meanwhile: what he waits for is then on the page behind it."""
    given, target = target, _target(target, looking=True)
    if not text and not url_contains:
        return {**(await _settle(target, timeout=timeout)), "matched": True}
    deadline = time.monotonic() + max(0.5, float(timeout))
    needle = str(text or "").lower()
    while True:
        try:
            if given is None and target.tab_id != working_tab():
                target = _target(looking=True)
            info = await _info(target)
            ok_text = await _says(target, needle) if needle else True
            ok_url = (str(url_contains) in str(info.get("url") or "")) if url_contains else True
            if ok_text and ok_url:
                tab = chrome_tabs.current() if given is None else None
                return {"tab_id": target.tab_id, "url": info.get("url"), "title": info.get("title"), "matched": True,
                        **({"note": tab.news} if tab and tab.news else {})}
        except NoWorkingTab:                         # his only tab closed
            raise
        except Exception:  # noqa: BLE001
            info = {}
        if time.monotonic() >= deadline:
            return {"tab_id": target.tab_id, "url": info.get("url"), "title": info.get("title"), "matched": False}
        await asyncio.sleep(0.5)


# A page he has typed in may ask "Leave site?" when he goes, in a dialog of the
# Mac's own that stays on this Mac's screen until a hand closes it, and nothing
# in the tab answers him meanwhile. He is going: the page can't ask for as long
# as that takes, and can again if he stayed (the owner may finish a form Edward began).
# A form in an embedded frame asks for itself; ``on_event`` says yes to that.
LEAVING_MS = 10_000
_JS_LEAVE = """((ms) => { const asks = BeforeUnloadEvent.prototype;
  const was = asks.edward = asks.edward || {value: Object.getOwnPropertyDescriptor(asks, 'returnValue')};
  was.handler = window.onbeforeunload || was.handler; window.onbeforeunload = null;
  asks.preventDefault = () => {}; Object.defineProperty(asks, 'returnValue', {get: () => '', set: () => {}, configurable: true});
  clearTimeout(was.timer);
  was.timer = setTimeout(() => { delete asks.preventDefault; delete asks.edward; Object.defineProperty(asks, 'returnValue', was.value);
    window.onbeforeunload = window.onbeforeunload || was.handler; }, ms);
  return true; })(%d)"""


async def _leave(target: CdpTarget) -> bool:
    """He may leave this page now. False when it does not answer: it hangs."""
    if chrome_tabs.owners(target.tab_id):
        return True                                  # what is lost there is the owner's: the page may ask
    chrome_tabs.leaves(target.tab_id)
    try:
        await target.send("Runtime.evaluate", {"expression": _JS_LEAVE % LEAVING_MS}, timeout=HANGS_S)
    except ExtensionUnavailable:
        return False
    except Exception:  # noqa: BLE001 — a page that can't be asked asks nothing either
        pass
    return True


_answers: Set["asyncio.Task[None]"] = set()


async def _yes_leave(tab_id: int) -> None:
    with contextlib.suppress(Exception):             # Chrome says it for the page and for the frame: one yes is enough
        await ChromeTarget(tab_id).send("Page.handleJavaScriptDialog", {"accept": True})


async def navigate(url: str, *, target: Optional[CdpTarget] = None) -> Dict[str, Any]:
    target = _target(target)
    res = await target.send("Page.navigate", {"url": url})
    info = await _settle(target)
    if res.get("errorText"):
        info["note"] = "that is a download, not a page: Chrome puts it in Downloads" if res.get("isDownload") else \
            f"it did not load ({res['errorText']})"
    return info


async def _send_to(url: str) -> Dict[str, Any]:
    """``navigate`` in the working tab, and out of a page of Chrome's own
    (chrome://downloads), which no debugger may touch: Chrome itself does
    that one."""
    try:
        return await navigate(url)
    except ExtensionUnavailable:
        raise
    except Exception:  # noqa: BLE001
        target = _target()
        await bx.call("tabs.navigate", {"tabId": target.tab_id, "url": url})
        return await _settle(target)


# ---- tabs: open / take over / full screen / hand back --------------------------------

async def open_page(url: str, *, new_tab: bool = False, fullscreen: bool = False) -> Dict[str, Any]:
    """Go to a URL in the owner's Chrome, in front: in the tab he opened for this
    task before, or a new one — never in one the owner opened, or where a sign-in
    waits for them, or on a page that hangs. What he put on the whole monitor
    stays on it unless this is to go there, so the page opens behind."""
    _require_link()
    left = chrome_tabs.current()
    in_front = {t.get("id") for t in tab_list() if t.get("active")}
    showing = None if fullscreen else next((t for t in chrome_tabs.held() if t.full and t.id in in_front), None)
    own = None if new_tab else chrome_tabs.own()
    if own is showing:
        own = None
    if own is not None:
        try:
            await bx.call(*(("tabs.info", {"tabId": own.id}) if showing else ("tabs.activate", {"tabId": own.id})))
            own = own if await _leave(ChromeTarget(own.id)) else None
        except ExtensionUnavailable:
            raise
        except Exception:  # noqa: BLE001 — closed a moment ago
            chrome_tabs.let_go(own.id)
            own = None
    if own is None:
        res = await bx.call("tabs.open", {"url": url, "active": showing is None})
        chrome_tabs.take(int((res or {}).get("tabId")), mine=True)
        _look_after_them()
        info = await _settle(ChromeTarget(working_tab()))
    else:
        chrome_tabs.take(own.id)
        info = await _send_to(url)
    notes = [info.pop("note", "")]
    if left is not None and left.sign_in:
        notes.append(f"tab {left.id} stays open: it asks for a sign-in")
    if showing is not None:
        notes.append(f"behind tab {showing.id}, which is in full screen on the monitor")
    if fullscreen:
        # The tab is the point; full screen is a bonus. A stale extension
        # once answered "unknown method" here and the whole open read as failed.
        try:
            await set_fullscreen(True)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"full screen did not take ({str(exc)[:80]}); try fullscreen again or the player's own button")
    if any(notes):
        info["note"] = "; ".join(filter(None, notes))
    tab = chrome_tabs.current()
    return {**info, "fullscreen": bool(tab and tab.full), "new": own is None}


async def use_tab(tab_id: int, *, activate: bool = True) -> Dict[str, Any]:
    """Take over an existing tab (one the owner logged in to, say). ``was`` is the
    task that had it, when it was another one of his."""
    _require_link()
    await bx.call("attach", {"tabId": int(tab_id)})
    if activate:
        await bx.call("tabs.activate", {"tabId": int(tab_id)})
    was = chrome_tabs.take(int(tab_id))
    _look_after_them()
    tab = chrome_tabs.current()
    return {"tab_id": int(tab_id), **(await _info(ChromeTarget(int(tab_id)))), "fullscreen": tab.full, "mine": tab.mine,
            "was": was}


async def set_fullscreen(on: bool = True) -> Dict[str, Any]:
    """Full screen for the working tab's window (Chrome's own, like the
    green button / F11). Off returns the window to normal."""
    target = _target(looking=True)
    await bx.call("windows.fullscreen", {"tabId": target.tab_id, "on": bool(on)})
    chrome_tabs.full_screen(chrome_tabs.current(), bool(on))
    await asyncio.sleep(1.0)
    return {"fullscreen": bool(on)}


async def release(*, close: bool = True, back_to_screen: bool = True) -> Dict[str, Any]:
    """Done here, for the task whose tab his hands are on: the tabs he opened
    for it close — or, with ``close=False``, stay and are the owner's from then on
    — and one the owner opened is let go."""
    tab = chrome_tabs.current()
    tabs = chrome_tabs.of(tab.task if tab else chrome_tabs.task())
    out: Dict[str, Any] = {"released": tabs[0].id if tabs else None, "closed": [], "left": []}
    if not tabs:
        return out
    try:
        await _put_away(tabs, out, close=close, back_to_screen=back_to_screen)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)[:160]
        for t in tabs:
            if close and t.mine:
                chrome_tabs.finished(t)              # ``tidy`` closes it once Chrome answers again
            else:
                chrome_tabs.let_go(t.id)
    return out


async def _put_away(tabs: Sequence[chrome_tabs.Tab], out: Dict[str, Any], *, close: bool = True,
                    back_to_screen: bool = True) -> None:
    """Close those of these tabs he opened (``close``) and let go of the rest.
    If one of them was what the monitor showed, /screen comes back."""
    from services.screen_window_service import is_screen_url

    listed = await bx.tabs()
    ours = {t.id for t in tabs}
    in_front = any(t.get("active") for t in listed if t.get("id") in ours)
    for t in tabs:
        if t.full:
            in_front = True
            try:
                await bx.call("windows.fullscreen", {"tabId": t.id, "on": False})
                out["left_fullscreen"] = True
                await asyncio.sleep(0.8)
            except Exception as exc:  # noqa: BLE001
                out["fullscreen_error"] = str(exc)[:120]
        shut = close and t.mine and not t.sign_in
        if shut:
            await _leave(ChromeTarget(t.id))
        try:
            await bx.call("tabs.close" if shut else "detach", {"tabId": t.id})
        except ExtensionUnavailable:
            raise
        except Exception:  # noqa: BLE001 — it closed before he did
            pass
        chrome_tabs.let_go(t.id)
        out["closed" if shut else "left"].append(t.id)
    if back_to_screen and in_front:
        for t in listed:
            if is_screen_url(str(t.get("url") or "")) and t.get("id") not in ours:
                await bx.call("tabs.activate", {"tabId": t["id"]})
                out["screen_tab"] = t["id"]
                break


# ---- tabs nobody needs any more -------------------------------------------

TIDY_EVERY_S = 600.0
RESTING_S = 600.0


async def tidy() -> None:
    """Put away the tabs of a pursuit that is over and those nobody, the owner
    included, has touched for a day. One at rest is detached meanwhile: the
    extension keeps a tab running for his hands."""
    from services import presence_service

    if not bx.connected():
        return
    listed = {t.get("id"): t for t in await bx.tabs()}
    now, over = time.time(), []
    for t in chrome_tabs.held():
        tab = listed.get(t.id) or {}
        if tab.get("active") and presence_service.owner_at_mini():
            t.seen = now                             # Chrome only knows when it came to the front
        last = max(t.used, t.seen, float(tab.get("lastAccessed") or 0) / 1000) if t.used else 0.0
        if now - last > chrome_tabs.QUIET_DAY_S or (now - last > RESTING_S and await _task_over(t)):
            over.append(t)
        elif _rests(t) and t.awake:
            await bx.call("detach", {"tabId": t.id})
            t.awake = False
    if over:
        out: Dict[str, Any] = {"closed": [], "left": []}
        await _put_away(over, out)
        print(f"[browser] tidied tabs away: closed {out['closed']}, let go of {out['left']}")


async def _task_over(tab: chrome_tabs.Tab) -> bool:
    if not tab.task.startswith(chrome_tabs.LOOP):
        return False                                 # a conversation goes on when somebody writes in it
    from services import pursuit_logic, pursuit_service

    p = await pursuit_service.get(tab.task[len(chrome_tabs.LOOP):])
    return p is None or p.status in pursuit_logic.CLOSED_STATUSES


async def _tidy_while_he_holds_any() -> None:
    while chrome_tabs.held():
        await asyncio.sleep(TIDY_EVERY_S)
        try:
            await tidy()
        except Exception as exc:  # noqa: BLE001 — Chrome went away meanwhile; next time
            print(f"[browser] tidying tabs failed: {exc}")


def _look_after_them() -> None:
    """``tidy`` now and then, for as long as he holds a tab."""
    global _tidier
    if _tidier is None or _tidier.done():
        _tidier = asyncio.get_running_loop().create_task(_tidy_while_he_holds_any(), context=contextvars.Context())


# ---- eyes ----------------------------------------------------------------------------

async def screenshot_tab() -> tuple:
    """(jpeg bytes, url) of the working tab, as Chrome draws it."""
    target = _target(looking=True)
    await bx.call("tabs.activate", {"tabId": target.tab_id})
    res = await bx.call("tabs.capture", {"tabId": target.tab_id})
    data_url = str((res or {}).get("dataUrl") or "")
    if "," not in data_url:
        raise RuntimeError("Chrome returned no image for the tab")
    info = await _info(target)
    return base64.b64decode(data_url.split(",", 1)[1]), str(info.get("url") or "")


async def screenshot_target(target: Optional[CdpTarget] = None, *, quality: int = 70) -> tuple:
    """(jpeg bytes, url) of a target — the working tab or a headless page —
    from CDP ``Page.captureScreenshot``. Never activates a tab: ``look`` may
    run from any wake, and switching the owner's active tab while they work is
    not Edward's to do."""
    target = _target(target, looking=True)
    res = await target.send("Page.captureScreenshot", {"format": "jpeg", "quality": int(quality)})
    data = str((res or {}).get("data") or "")
    if not data:
        raise RuntimeError("the page returned no image")
    info = await _info(target)
    return base64.b64decode(data), str(info.get("url") or "")


# ADAPT: seeing this Mac's display needs macOS Screen Recording permission for the backend's Python
#   How it works here: `screencapture -x` runs from the backend process, whose interpreter was granted
#   Screen Recording in System Settings → Privacy & Security; without it the capture fails with a clear error.
#   To adapt: grant Screen Recording to the Python that runs the backend (the venv's base interpreter), or
#   leave it ungranted and look("screen") answers that it could not capture the display.
async def screenshot_display() -> tuple:
    """(jpeg bytes, label) of this Mac's whole display (Screen Recording permission)."""
    import tempfile
    from pathlib import Path
    path = Path(tempfile.gettempdir()) / f"edward-display-{int(time.time() * 1000)}.jpg"
    proc = await asyncio.create_subprocess_exec("screencapture", "-x", "-t", "jpg", str(path),
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    await asyncio.wait_for(proc.wait(), timeout=10)
    if proc.returncode != 0 or not path.exists():
        raise RuntimeError("could not capture the Mac's display (Screen Recording permission?)")
    data = path.read_bytes()
    path.unlink(missing_ok=True)
    return data, "this Mac's display"


async def look(at: str = "auto") -> str:
    """A screenshot described in words: at="page" (your working tab),
    "display" (the whole monitor), "auto" (page if you hold one)."""
    import tempfile
    from pathlib import Path
    where = str(at or "auto").strip().lower()
    if where == "auto":
        where = "page" if (working_tab() is not None and enabled() and bx.connected()) else "display"
    try:
        data, url = await (screenshot_tab() if where == "page" else screenshot_display())
    except Exception as exc:  # noqa: BLE001
        if where == "page":
            return f"Could not picture your tab ({exc})."
        try:
            from services import screen_service
            snap = await screen_service.get_snapshot()
            pieces = ", ".join(p["kind"] for p in snap["scene"]["pieces"])
            return (f"Could not take a picture ({exc}). From the state: the screen shows "
                    f"{screen_service.describe_show(snap['show'])}; pieces: {pieces}.")
        except Exception:  # noqa: BLE001
            return f"Could not look at the screen: {exc}"
    path = Path(tempfile.gettempdir()) / f"edward-look-{int(time.time() * 1000)}.jpg"
    path.write_bytes(data)
    try:
        from services.attachment_vision import describe_image
        text = await describe_image(path, priority="interactive")
    except Exception as exc:  # noqa: BLE001
        text = f"(screenshot taken but the vision model failed: {exc})"
    finally:
        try:
            path.unlink()
        except OSError:
            pass
    label = f"your tab in Chrome ({url})" if where == "page" else "this Mac's display"
    return f"Looking at {label}: {text}"


# ---- batched steps -------------------------------------------------------------------

def _where(info: Dict[str, Any]) -> str:
    out = f"now at {info.get('url') or '?'}" + (f" — \"{info['title']}\"" if info.get("title") else "")
    for note in [info.get("note"), *(info.get("notes") or [])]:
        if note:
            out += f" ({note})"
    return out


async def run_steps(steps: Any) -> str:
    """Run a short list of actions in order; stop at the first failure and
    say which. Ends with where the tab is."""
    plan = plan_steps(steps)
    lines: List[str] = []
    for i, s in enumerate(plan, start=1):
        a = s["action"]
        try:
            if a == "open":
                info = await open_page(s["url"], new_tab=s["new_tab"])
                lines.append(f"{i}. open {s['url']} — {_where(info)}")
            elif a == "click":
                info = await click(s["ref"])
                lines.append(f"{i}. click [{s['ref']}] — {_where(info)}")
            elif a == "type":
                info = await type_text(s["text"], ref=s["ref"], submit=s["submit"])
                lines.append(f"{i}. type {s['text']!r}{' + Enter' if s['submit'] else ''} — {_where(info)}")
            elif a == "select":
                info = await select_option(s["ref"], s["text"])
                lines.append(f"{i}. select [{s['ref']}] {info['picked']!r} — {_where(info)}")
            elif a == "attach":
                info = await attach_files(s["files"], ref=s["ref"])
                lines.append(f"{i}. attach {', '.join(info['attached'])} to {info['into']} — {_where(info)}")
            elif a == "key":
                info = await press_key(s["key"])
                lines.append(f"{i}. key {s['key']} — {_where(info)}")
            elif a == "scroll":
                info = await scroll(s["direction"], s["amount"])
                lines.append(f"{i}. scroll {s['direction']} ×{s['amount']} — {_where(info)}")
            elif a == "back":
                info = await back()
                lines.append(f"{i}. back — {_where(info)}")
            elif a == "wait":
                info = await wait_for(text=s["text"], url_contains=s["url_contains"], timeout=s["seconds"])
                lines.append(f"{i}. wait — {'seen' if info.get('matched') else 'not seen in time'}; {_where(info)}")
            elif a == "find":
                lines.append(f"{i}. find {s['query']!r}:\n{await find_on_page(s['query'])}")
            elif a == "read":
                lines.append(f"{i}. read:\n{await read_page()}")
            elif a == "fullscreen":
                await set_fullscreen(s["on"])
                lines.append(f"{i}. fullscreen {'on' if s['on'] else 'off'}")
            elif a == "look":
                lines.append(f"{i}. look: {await look('page')}")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"{i}. {a} failed: {exc}")
            try:
                from services import event_ledger
                from services.turn_ledger import error_class

                event_ledger.record_event(
                    kind="browser", source="steps", outcome="failed",
                    reason=f"step {i} {a}: {error_class(exc)}", detail={"step": i, "action": a, "of": len(steps)},
                )
            except Exception:  # noqa: BLE001
                pass
            rest = len(plan) - i
            if rest:
                lines.append(f"({rest} later step{'s' if rest != 1 else ''} not run)")
            break
    return "\n".join(lines)


# ---- operator hands (routers/browser_ext.py) -----------------------------------------

async def act(action: str, **kw) -> Any:
    """One action by name, for the operator endpoint."""
    a = str(action or "").strip().lower()
    if a == "tabs":
        tabs = await bx.tabs()
        return {"tabs": tabs, "text": bx.format_tabs(tabs, working_tab_id=working_tab(), others=chrome_tabs.others())}
    if a == "open":
        return await open_page(str(kw.get("url") or kw.get("text") or ""), new_tab=bool(kw.get("new_tab", False)),
                               fullscreen=bool(kw.get("fullscreen", False)))
    if a == "use":
        return await use_tab(int(kw.get("tab_id") or kw.get("ref") or 0))
    if a == "done":
        return await release(close=bool(kw.get("close", True)))
    if a == "close":
        # Any tab by id, without taking it over (chrome:// pages cannot be attached).
        tab_id = int(kw.get("tab_id") or 0)
        await bx.call("tabs.close", {"tabId": tab_id})
        chrome_tabs.let_go(tab_id)
        return {"closed": tab_id}
    if a == "read":
        return {"page": await read_page()}
    if a == "find":
        return {"page": await find_on_page(str(kw.get("query") or kw.get("text") or ""))}
    if a == "click":
        return await click(int(kw.get("ref") or 0))
    if a == "type":
        return await type_text(str(kw.get("text") or ""), ref=kw.get("ref"), submit=bool(kw.get("submit", True)))
    if a == "select":
        return await select_option(int(kw.get("ref") or 0), str(kw.get("text") or ""))
    if a == "attach":
        return await attach_files(kw.get("files") or [], ref=kw.get("ref"))
    if a == "key":
        return await press_key(str(kw.get("key") or "Enter"))
    if a == "scroll":
        return await scroll(str(kw.get("direction") or "down"), int(kw.get("amount") or 1))
    if a == "back":
        return await back()
    if a == "wait":
        return await wait_for(text=kw.get("text"), url_contains=kw.get("url_contains"), timeout=float(kw.get("seconds") or 10))
    if a == "fullscreen":
        return await set_fullscreen(bool(kw.get("on", True)))
    if a == "steps":
        return {"result": await run_steps(kw.get("steps") or [])}
    if a == "look":
        return {"description": await look(str(kw.get("at") or "auto"))}
    raise ValueError("action must be one of tabs, open, use, done, close, read, find, click, type, select, attach, key, "
                     "scroll, back, wait, fullscreen, steps, look")
