"""``browser`` and ``chrome``: Edward's two browsers as two tools.

``browser`` is his own invisible one (``services/headless_browser``):
JavaScript pages, forms and downloads that ``web_fetch`` can't read, with
none of the owner's logins. ``chrome`` is the owner's own Chrome on this Mac
through the Edward extension (``services/browser_hands``): their sessions,
in front of them. Both run browser_hands' page actions — read, find, click,
type, key, scroll, wait — against a CDP target, so the two read and click
alike. ``chrome`` needs ``EDWARD_CHROME_HANDS=on`` (off by default); off,
every action is a ``Tool error`` that says how to turn it on.

Every failure raises ``ToolFailure`` with the real reason; the executor
makes it ``Tool error: …`` plus ``is_error``.

Chrome's rails (in this module, checked before the action runs):

* **Money** (``services/money_rails``) — "place order", "buy now", "pay",
  "checkout", "add card", a transfer or withdrawal, or typing a number that
  passes the card check — is refused in every turn, in both browsers: the
  owner does those themselves. Asked again of the page at the moment of the
  press (``browser_hands``).
* **Typing outside a search box acts as the owner** — a message typed into
  Gmail or Slack goes out as them. ``type``, attaching a file, Enter, and
  ``steps`` that do these, outside ``taint_service.SEARCH_TYPING_HOSTS`` and
  Edward's own /screen, run only when the owner is the one asking in this turn.
* **Clicks that act as the owner** — an element labelled send, post, reply,
  delete, accept, unsubscribe, sign out, … — likewise. The label is read from
  the page at click time.
* **The free set** (``policy.own_wake_chrome_free``: Edward's own turns with
  ``EDWARD_OWN_INITIATIVE=free``) may type and click on any site. Each act is
  a ``browser`` ledger row (host and control label, never the text); writing
  to people through a page is also a ``reach``/``purpose`` row, counted by
  the daily loop breaker.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
from urllib.parse import urlparse

from langchain_core.tools import tool

from services import money_rails
from services.owner import owner_doc, owner_name, owner_text
from services.toolset import _compat
from services.toolset._compat import ToolFailure

BROWSER_TIMEOUT_S = 45
CHROME_TIMEOUT_S = 90

# ---- pure: the rails ---------------------------------------------------------------------

_ACTING_RE = re.compile(
    r"\b(send|post|reply|reply\s+all|publish|delete|remove|accept|decline|confirm|submit|unsubscribe"
    r"|sign\s*out|log\s*out|transfer|share|invite|rsvp|archive|forward|follow|unfollow|block)\b",
    re.IGNORECASE,
)
_ENTER_KEYS = ("enter", "return")


is_payment_label = money_rails.names_payment
looks_like_card = money_rails.looks_like_card_number


def is_acting_label(label: Optional[str]) -> bool:
    return bool(label) and bool(_ACTING_RE.search(str(label)))


def _host(url: Optional[str]) -> str:
    return (urlparse(str(url or "")).hostname or "").lower()


def typing_is_searching(url: Optional[str], policy: Any = None) -> bool:
    """Typing here can't speak for the owner: a search site or Edward's /screen —
    or, in the free set, a travel or booking search field."""
    from services.taint_service import SEARCH_TYPING_HOSTS

    if policy is not None:
        from services.toolset.policy import acts_freely, is_travel_search

        if acts_freely(policy) and is_travel_search(url):
            return True

    try:
        from services.screen_window_service import is_screen_url
    except Exception:  # noqa: BLE001
        def is_screen_url(u):  # type: ignore[no-redef]
            return False
    return _host(url) in SEARCH_TYPING_HOSTS or is_screen_url(url)


def _typing_refusal(url: Optional[str], what: str = "typing") -> str:
    host = _host(url) or "that page"
    owner = owner_name()
    return (f"{what} into {host} in {owner}'s Chrome acts as {owner} — only when they ask in this turn. "
            "tell_owner what you'd type and where, or use your own browser")


def _acting_refusal(label: str) -> str:
    owner = owner_name()
    return (f"clicking “{label.strip()[:60]}” in {owner}'s Chrome acts as {owner} — only when they ask in this "
            "turn. tell_owner what you'd do")


def _for_owner(why: str) -> str:
    """The page with that step waits for the owner: Edward's next one opens
    beside it, and ``done`` leaves it open."""
    from services import chrome_tabs

    chrome_tabs.hand_over()
    return why



# ---- seams (patched in tests) ---------------------------------------------------------------

# An element's name, never what a field holds: a password, or a letter about a
# payment, which is no payment step.
_JS_LABEL = ("(() => { const el = document.querySelector('[data-edward-ref=\"%d\"]'); if (!el) return '';"
             " const holds = /^(SELECT|TEXTAREA)$/.test(el.tagName) || el.isContentEditable;"
             " return String((holds ? '' : el.innerText) || el.getAttribute('aria-label') || el.getAttribute('title')"
             " || (/^(submit|button|reset)$/.test(el.type) ? el.value : '') || el.getAttribute('placeholder') || '')"
             ".trim().replace(/\\s+/g, ' ').slice(0, 120); })()")


async def _ref_label(ref: int, *, target: Any = None) -> str:
    """What element ``ref`` says on the page right now (the rails read it)."""
    from services import browser_hands as bh

    try:
        value = await bh._evaluate(await bh._place(bh._target(target), int(ref)), _JS_LABEL % int(ref))
    except Exception:  # noqa: BLE001 — no label is judged as no label
        return ""
    return str(value or "")


async def _chrome_url() -> str:
    from services import browser_hands as bh

    try:
        return str((await bh._info(bh._target())).get("url") or "")
    except Exception:  # noqa: BLE001
        return ""


async def chrome_refusal(action: str, *, ref: Optional[int] = None, text: Optional[str] = None,
                         key: Optional[str] = None, steps: Any = None, purpose: Optional[str] = None,
                         acts: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """Why this Chrome action may not run in this turn, or None. In one of
    Edward's own free wakes (``policy.own_wake_chrome_free``)
    ``acts`` collects each acting step — action, host, control label,
    whether it writes to people — for the ``browser`` ledger; never text."""
    owner = _compat.owner_asked()
    a = str(action or "").lower()
    if a == "steps":
        last_url: Optional[str] = None
        unknown = False  # a click, Enter or back may have navigated: the page is unknown until the next open
        for i, raw in enumerate(steps if isinstance(steps, list) else [], start=1):
            if not isinstance(raw, dict):
                continue
            before = len(acts) if acts is not None else 0
            sa = str(raw.get("action") or "").lower()
            if sa == "look":
                # browser_hands' look step activates the owner's tab and asks a second
                # model for words; the look tool returns the picture untouched.
                return "steps can't look — run the steps, then look('chrome') to see the tab"
            if sa == "open":
                last_url, unknown = str(raw.get("url") or ""), False
                continue
            why = await _single_refusal(sa, owner, ref=raw.get("ref"), text=raw.get("text"), key=raw.get("key"),
                                        url=last_url, url_unknown=unknown,
                                        purpose=raw.get("purpose") or purpose, acts=acts)
            if why:
                return why
            for act in (acts or [])[before:]:
                act["step"] = i                      # which ran, if the steps fail partway
            if sa in _NAVIGATING_STEPS:
                unknown = True
        return None
    return await _single_refusal(a, owner, ref=ref, text=text, key=key, purpose=purpose, acts=acts)


# Steps after which the tab may be on another page (review 2026-10-11: typing
# after a click was judged against the search page the steps had opened).
_NAVIGATING_STEPS = frozenset({"click", "key", "back"})


def _unknown_page_refusal(what: str) -> str:
    return (f"can't tell which page that {what} would land on — a click, Enter or back earlier in these steps "
            "may have moved the tab. Run those steps first, then do this in a call of its own")


def _strip_tool_error(text: str) -> str:
    """The executor adds ``Tool error:`` to a ToolFailure; policy's
    refusals already carry it."""
    return text[len("Tool error:"):].strip() if text.startswith("Tool error:") else text


async def _own_wake_refusal(a: str, *, label: str, key: Any, url: Optional[str], url_unknown: bool,
                            purpose: Optional[str], acts: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    """A free turn's rule: anything (money is refused before this). Writing to
    people through a page is noted for the ledger and counted by the daily loop
    breaker (``policy.breaker_refusal``)."""
    from services.toolset import policy as policy_mod

    if a not in ("click", "type", "attach", "key"):
        return None
    if a == "key" and str(key or "").strip().lower() not in _ENTER_KEYS:
        return None
    here = None if url_unknown else (url if url is not None else await _chrome_url())
    policy = _compat.current_policy()
    if a == "type" and not url_unknown and typing_is_searching(here, policy):
        return None                                  # a search: not an act
    on_messaging = policy_mod.is_messaging_page(here)
    if a == "click":
        messages = bool(label) and bool(policy_mod.MESSAGE_SEND_RE.search(label)
                                        or (on_messaging and policy_mod.ACTING_RE.search(label)))
        if not messages and not is_acting_label(label):
            return None                              # "Next", a link: not an act
    else:                                            # typing, a file, or Enter
        messages = on_messaging
    host = _host(here) or "an unplaced page"
    if messages and policy_mod._guarded():
        why = await policy_mod.breaker_refusal()
        if why:
            return _strip_tool_error(why)
    if acts is not None:
        acts.append({"action": a, "host": host, "label": (label or "")[:60], "message": bool(messages)})
    return None


async def _single_refusal(a: str, owner: bool, *, ref: Any = None, text: Any = None, key: Any = None,
                          url: Optional[str] = None, url_unknown: bool = False, purpose: Optional[str] = None,
                          acts: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    if a == "type" and text is not None and looks_like_card(str(text)):
        return _for_owner(money_rails.card_refusal())
    label = ""
    if a in ("click", "type", "select", "attach") and ref is not None:
        try:
            label = await _ref_label(int(ref))
        except (TypeError, ValueError):
            label = ""
        if a in ("select", "attach"):
            why = money_rails.payment_refusal(label or text, url) if money_rails.buys(label, text) else None
        else:
            why = money_rails.label_refusal(label, url)
        if why:
            return _for_owner(why)
    if not owner:
        from services.toolset.policy import own_wake_chrome_free

        if own_wake_chrome_free(_compat.current_policy()):
            return await _own_wake_refusal(a, label=label, key=key, url=url, url_unknown=url_unknown,
                                           purpose=purpose, acts=acts)
    if a == "click" and not owner and is_acting_label(label):
        return _acting_refusal(label)
    if owner:
        return None
    if a in ("type", "attach"):
        what = "typing" if a == "type" else "attaching a file"
        if url_unknown:
            return _unknown_page_refusal(what)
        here = url if url is not None else await _chrome_url()
        if a == "attach" or not typing_is_searching(here, _compat.current_policy()):
            return _typing_refusal(here, what)
    if a == "key" and str(key or "").strip().lower() in _ENTER_KEYS:
        if url_unknown:
            return _unknown_page_refusal("pressing Enter")
        here = url if url is not None else await _chrome_url()
        if not typing_is_searching(here):
            return _typing_refusal(here, "pressing Enter")
    return None


# ---- helpers -------------------------------------------------------------------------------

def _need(action: str, **values: Any) -> None:
    missing = [k for k, v in values.items() if v is None or (isinstance(v, str) and not v.strip())]
    if missing:
        raise ToolFailure(f"{action} needs {' and '.join(missing)}")


def _where(info: Dict[str, Any]) -> str:
    out = f"Now at {info.get('url') or '?'}" + (f" — \"{info['title']}\"" if info.get("title") else "") + "."
    for note in [info.get("note"), *(info.get("notes") or [])]:
        if note:
            out += f" ({note})"
    return out


async def _page_files(files: Any) -> List[Tuple[str, str]]:
    """``(path, name)`` for each file he named: a path, read as
    his shell reads it, or what a chat or the app gave him
    (``attachment:<id>``, ``file:<id>``). What may leave this machine is
    ``send_message``'s own rule."""
    from services.media import viewer
    from services.toolset import policy as policy_mod
    from services.toolset.messaging import _check_files

    out: List[Tuple[str, str]] = []
    for raw in [files] if isinstance(files, str) else list(files or []):
        path, name = str(raw).strip(), ""
        if re.match(r"(attachment|file):", path):
            found, name, error = await viewer.locate(path)
            if found is None:
                raise ToolFailure(f"{path}: {error}")
            path = str(found)
        path = _check_files([path], policy_mod.current_policy())[0]
        out.append((path, name or Path(path).name))
    return out


def _attached(info: Dict[str, Any]) -> str:
    into = f" to {info['into']}" if info.get("into") else ""
    return f"Attached {', '.join(info.get('attached') or [])}{into}. {_where(info)}"


def _tab_words(ids: List[int]) -> str:
    *most, last = map(str, sorted(ids))
    return f"tabs {', '.join(most)} and {last}" if most else f"tab {last}"


def _kb(n: int) -> str:
    return f"{max(1, round(n / 1024))} KB" if n < 1024 * 1024 else f"{n / (1024 * 1024):.1f} MB"


_EXT_DOWN = owner_text(
    "your hands in Chrome are down — the Edward extension is not connected on this Mac. "
    "Say so in the thread you are answering and what you can still do (your own browser and web_fetch "
    "still work). screen(bring_up) relaunches Chrome when it is down; if Chrome is up and the extension "
    "still does not connect, {OWNER} reloads it at chrome://extensions.")
_NO_TAB = " — chrome(open, url) opens one, or chrome(use, tab_id) takes one from chrome(tabs)"


def _hands_off() -> str:
    from services.browser_ext_service import HANDS_OFF

    return HANDS_OFF


def _yours_elsewhere() -> str:
    """The tabs he holds for other tasks, for when he has none here: asked for
    a film in one chat and to close it in another."""
    from services import browser_ext_service as bx
    from services import browser_hands as bh
    from services import chrome_tabs

    whose = chrome_tabs.others()
    listed = [t for t in bh.tab_list() if t.get("id") in whose]
    return f"\nYours elsewhere — use(tab_id), then done or go on:\n{bx.format_tabs(listed, others=whose)}" if listed else ""


def _chrome_failure(exc: BaseException, action: str) -> ToolFailure:
    from services import browser_ext_service as bx
    from services import browser_hands as bh

    if isinstance(exc, ToolFailure):
        return exc
    if isinstance(exc, money_rails.PressRefused):
        return ToolFailure(str(exc))
    _compat.record_failure("browser", action, exc)
    if isinstance(exc, bh.ChromeHandsOff):
        return ToolFailure(_hands_off())
    if isinstance(exc, bh.ExtensionUnavailable):
        return ToolFailure(f"chrome {action} failed: {exc}. The extension is connected; the page does not answer"
                           if bx.connected() else _EXT_DOWN)
    if isinstance(exc, bh.NoWorkingTab):
        return ToolFailure(f"{exc}{_NO_TAB}{_yours_elsewhere()}")
    return ToolFailure(f"chrome {action} failed: {type(exc).__name__}: {exc}")


def _browser_failure(exc: BaseException, action: str) -> ToolFailure:
    from services import headless_browser as hb

    if isinstance(exc, ToolFailure):
        return exc
    if isinstance(exc, money_rails.PressRefused):
        return ToolFailure(str(exc))
    _compat.record_failure("browser", f"headless:{action}", exc)
    if isinstance(exc, hb.BrowserRefused):
        return ToolFailure(f"not opening that: {exc}")
    if isinstance(exc, hb.HeadlessUnavailable):
        return ToolFailure(f"your browser isn't available: {exc}")
    return ToolFailure(f"browser {action} failed: {type(exc).__name__}: {exc}")


# ---- browser (his own) ---------------------------------------------------------------------

BrowserAction = Literal["open", "read", "find", "click", "type", "select", "attach", "key", "scroll", "back", "wait",
                        "download", "close"]


@tool
@owner_doc
async def browser(
    action: BrowserAction,
    url: Optional[str] = None,
    ref: Optional[int] = None,
    text: Optional[str] = None,
    submit: bool = True,
    key: Optional[str] = None,
    direction: Optional[str] = None,
    amount: Optional[int] = None,
    seconds: Optional[float] = None,
    query: Optional[str] = None,
    files: Optional[List[str]] = None,
) -> str:
    """Your own invisible browser. Use it for pages web_fetch can't read
    (JavaScript, blocked fetches, forms, downloads). None of {OWNER}'s logins.

    open(url) loads a page and reads it; read shows the text and numbered
    links, buttons and fields; find(query) lists matching elements;
    click(ref) / type(text, ref?, submit=true) / select(ref, text) a
    dropdown's option / attach(files, ref?) paths or attachment:<id> from a
    text / key(key) act on those numbers (they reset when the page changes —
    read again); scroll(direction, amount); back; wait(text?, seconds?);
    download(ref) clicks and saves to ~/downloads; close ends your page.
    look("browser") shows it as a picture. Only http(s); never this Mac's
    own services."""
    from services import browser_hands as bh
    from services import headless_browser as hb

    conv = _compat.conversation_id()
    a = str(action or "").strip().lower()
    try:
        if a == "open":
            _need("browser(open)", url=url)
            info = await hb.open_url(conv, str(url))
            target = await hb.target_for(conv)
            try:
                page = await bh.read_page(target=target)
            except Exception as exc:  # noqa: BLE001
                page = f"(could not read the page yet: {exc})"
            return f"Opened in your browser. {_where(info)}\n\n{page}"
        if a == "close":
            return "Closed your browser page." if await hb.close_page(conv) else "Your browser had no page open."
        if not hb.has_page(conv):
            raise ToolFailure("your browser has no page open — browser(open, url) first")
        if a == "back":
            return f"Went back. {_where(await hb.back(conv))}"
        target = await hb.target_for(conv)
        if a == "read":
            return await bh.read_page(target=target)
        if a == "find":
            _need("browser(find)", query=query)
            return await bh.find_on_page(str(query), target=target)
        if a == "click":
            _need("browser(click)", ref=ref)
            info = await bh.click(int(ref), target=target)
            await hb.guard_current(conv)
            return f"Clicked [{ref}]. {_where(info)}"
        if a == "type":
            _need("browser(type)", text=text)
            info = await bh.type_text(str(text), ref=ref, submit=bool(submit), target=target)
            await hb.guard_current(conv)
            return f"Typed {str(text)!r}{' and pressed Enter' if submit else ''}. {_where(info)}"
        if a == "select":
            _need("browser(select)", ref=ref, text=text)
            info = await bh.select_option(int(ref), str(text), target=target)
            await hb.guard_current(conv)
            return f"Picked “{info['picked']}” in [{ref}]. {_where(info)}"
        if a == "attach":
            _need("browser(attach)", files=files or None)
            info = await bh.attach_files(await _page_files(files), ref=ref, target=target)
            await hb.guard_current(conv)
            return _attached(info)
        if a == "key":
            _need("browser(key)", key=key)
            info = await bh.press_key(str(key), target=target)
            await hb.guard_current(conv)
            return f"Pressed {key}. {_where(info)}"
        if a == "scroll":
            d, n = str(direction or "down"), int(amount or 1)
            info = await bh.scroll(d, n, target=target)
            return f"Scrolled {d} ×{n}. {_where(info)}"
        if a == "wait":
            secs = float(seconds or 10)
            info = await bh.wait_for(text=text, timeout=secs, target=target)
            if info.get("matched"):
                return (f"Seen: {text!r}. " if text else "The page settled. ") + _where(info)
            raise ToolFailure(f"not seen within {secs:g}s: {text!r}. {_where(info)}")
        if a == "download":
            _need("browser(download)", ref=ref)
            got = await hb.download(conv, int(ref))
            return f"Downloaded {got['name']} ({_kb(int(got.get('bytes') or 0))}) to {got['path']}."
    except ToolFailure:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _browser_failure(exc, a) from exc
    raise ToolFailure(f"browser has no action {action!r}")


browser.metadata = {"timeout_s": BROWSER_TIMEOUT_S, "action_arg": "action"}


# ---- chrome (the owner's) ------------------------------------------------------------------

ChromeAction = Literal["tabs", "open", "use", "read", "find", "click", "type", "select", "attach", "key", "scroll",
                       "back", "wait", "fullscreen", "steps", "done"]


@tool
@owner_doc
async def chrome(
    action: ChromeAction,
    url: Optional[str] = None,
    tab_id: Optional[int] = None,
    new_tab: bool = False,
    fullscreen: Optional[bool] = None,
    ref: Optional[int] = None,
    text: Optional[str] = None,
    submit: bool = True,
    key: Optional[str] = None,
    direction: Optional[str] = None,
    amount: Optional[int] = None,
    seconds: Optional[float] = None,
    query: Optional[str] = None,
    url_contains: Optional[str] = None,
    steps: Optional[List[Dict[str, Any]]] = None,
    close_tab: bool = True,
    purpose: Optional[str] = None,
    files: Optional[List[str]] = None,
    loop: Optional[str] = None,
) -> str:
    """{OWNER}'s own Chrome on this Mac, with their logins, in front of them.
    Use it only for their session or their monitor; else your own browser.

    Each task keeps its own tab: this conversation, or a pursuit with
    loop=<its id>. tabs lists all; open(url, fullscreen?, new_tab?) goes
    there in it (fullscreen=true fills the monitor; new_tab=true adds one);
    use(tab_id) takes over one {OWNER} opened; read, find, click, type, select,
    attach, key, scroll, back and wait(text?, url_contains?, seconds?) work
    like your browser's; fullscreen(fullscreen=false) leaves full screen;
    steps runs up to 12 {action: …} objects; done when finished closes the
    tabs you opened (close_tab=false leaves them to {OWNER}) and brings your
    /screen tab back. Unless {OWNER} asked in this turn, typing beyond search
    and send/delete clicks may be refused (purpose: why, for the ledger).
    Never a payment."""
    from services import browser_ext_service as bx
    from services import browser_hands as bh
    from services import chrome_tabs, pursuit_links

    a = str(action or "").strip().lower()
    if not bh.enabled():
        # Off by default: nothing reaches the owner's Chrome.
        raise ToolFailure(_hands_off())
    acts: List[Dict[str, Any]] = []
    try:
        if a != "done" and not bx.connected():
            raise bh.ExtensionUnavailable("the Edward extension is not connected in Chrome")
        pursuit = str(loop or "").strip()
        if pursuit and a != "done":                      # done comes when the pursuit may be over
            pursuit = (await pursuit_links.check(pursuit)).id
        with chrome_tabs.for_loop(pursuit or None):
            why = await chrome_refusal(a, ref=ref, text=text, key=key, steps=steps, purpose=purpose, acts=acts)
            if why:
                raise ToolFailure(why)
            try:
                result = await _chrome_run(a, url=url, tab_id=tab_id, new_tab=new_tab, fullscreen=fullscreen, ref=ref,
                                           text=text, submit=submit, key=key, direction=direction, amount=amount,
                                           seconds=seconds, query=query, url_contains=url_contains, steps=steps,
                                           close_tab=close_tab, files=files)
            except ToolFailure as exc:
                ran = acts_that_ran(acts, str(exc)) if a == "steps" else []
                if ran:
                    await _acted("", ran, purpose)
                raise
        return await _acted(result, acts, purpose) if acts else result
    except ToolFailure:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _chrome_failure(exc, a) from exc


_FAILED_STEP_RE = re.compile(r"^(\d+)\. \S+ failed: ", re.MULTILINE)


def acts_that_ran(acts: List[Dict[str, Any]], out: str) -> List[Dict[str, Any]]:
    """The acts of a ``steps`` call that ran before the step that failed
    (``browser_hands.run_steps``: "3. click failed: …"); none when the
    output names no failed step. Pure."""
    m = _FAILED_STEP_RE.search(out or "")
    if not m:
        return []
    failed = int(m.group(1))
    return [x for x in acts if int(x.get("step") or 0) and int(x["step"]) < failed]


async def _acted(result: str, acts: List[Dict[str, Any]], purpose: Optional[str]) -> str:
    """After a free wake's acting call ran: one ``browser``
    ledger row per act — host and control label, never what was typed —
    and, for a message to people, the ``reach``/``purpose`` row
    ``send_message`` writes (the daily breaker counts it). Never raises."""
    from services import event_ledger

    policy = _compat.current_policy()
    for act in acts:
        try:
            await event_ledger.record_event_now(
                kind="browser", source=f"chrome:{act['action']}", outcome="acted", ref_id=act["host"],
                reason=(str(purpose)[:300] if act.get("message") and purpose else None),
                detail={"action": act["action"], "host": act["host"], "label": act["label"],
                        "message": bool(act.get("message")), "turn": getattr(policy, "source", None)})
        except Exception:  # noqa: BLE001
            pass
    if any(act.get("message") for act in acts):
        try:
            await event_ledger.record_event_now(
                kind="reach", source="purpose", outcome="sent", reason=str(purpose or "on my own")[:300],
                ref_id=str(acts[-1]["host"])[:80],
                detail={"who": acts[-1]["host"], "turn": getattr(policy, "source", None), "via": "chrome"})
        except Exception:  # noqa: BLE001
            pass
    return result


async def _chrome_run(a: str, *, url: Optional[str], tab_id: Optional[int], new_tab: bool, fullscreen: Optional[bool],
                      ref: Optional[int], text: Optional[str], submit: bool, key: Optional[str],
                      direction: Optional[str], amount: Optional[int], seconds: Optional[float],
                      query: Optional[str], url_contains: Optional[str], steps: Optional[List[Dict[str, Any]]],
                      close_tab: bool, files: Optional[List[str]] = None) -> str:
    from services import browser_ext_service as bx
    from services import browser_hands as bh
    from services import chrome_tabs

    try:
        if a == "tabs":
            tabs = await bx.tabs()
            held = bh.working_tab()
            head = (f"Tabs in {owner_name()}'s Chrome (you are on tab {held})" if held is not None
                    else f"Tabs in {owner_name()}'s Chrome (you are on none)")
            return head + ":\n" + bx.format_tabs(tabs, working_tab_id=held, others=chrome_tabs.others())
        if a == "open":
            _need("chrome(open)", url=url)
            info = await bh.open_page(str(url), new_tab=bool(new_tab), fullscreen=bool(fullscreen))
            try:
                page = await bh.read_page()
            except Exception as exc:  # noqa: BLE001
                page = f"(could not read the page yet: {exc})"
            fs = " Full screen." if info.get("fullscreen") else ""
            return (f"Opened in {owner_name()}'s Chrome, {'a new tab' if info.get('new') else 'your tab'} {info.get('tab_id')}. "
                    f"{_where(info)}{fs}\n\n{page}")
        if a == "use":
            _need("chrome(use)", tab_id=tab_id)
            info = await bh.use_tab(int(tab_id))
            had = f" ({chrome_tabs.whose(info['was'])} had it)" if info.get("was") else ""
            owners = "" if info.get("mine") else f" {owner_name()} opened it: it stays open when you are done."
            return f"You are on tab {tab_id} now{had}. {_where(info)}{owners} read to see it."
        if a == "read":
            return await bh.read_page()
        if a == "find":
            _need("chrome(find)", query=query)
            return await bh.find_on_page(str(query))
        if a == "click":
            _need("chrome(click)", ref=ref)
            return f"Clicked [{ref}]. {_where(await bh.click(int(ref)))}"
        if a == "type":
            _need("chrome(type)", text=text)
            info = await bh.type_text(str(text), ref=ref, submit=bool(submit))
            return f"Typed {str(text)!r}{' and pressed Enter' if submit else ''}. {_where(info)}"
        if a == "select":
            _need("chrome(select)", ref=ref, text=text)
            info = await bh.select_option(int(ref), str(text))
            return f"Picked “{info['picked']}” in [{ref}]. {_where(info)}"
        if a == "attach":
            _need("chrome(attach)", files=files or None)
            return _attached(await bh.attach_files(await _page_files(files), ref=ref))
        if a == "key":
            _need("chrome(key)", key=key)
            return f"Pressed {key}. {_where(await bh.press_key(str(key)))}"
        if a == "scroll":
            d, n = str(direction or "down"), int(amount or 1)
            return f"Scrolled {d} ×{n}. {_where(await bh.scroll(d, n))}"
        if a == "back":
            return f"Went back. {_where(await bh.back())}"
        if a == "wait":
            secs = float(seconds or 10)
            info = await bh.wait_for(text=text, url_contains=url_contains, timeout=secs)
            what = " and ".join(x for x in (f"{text!r} on the page" if text else "",
                                            f"{url_contains!r} in the URL" if url_contains else "") if x)
            if info.get("matched"):
                return (f"Seen: {what}. " if what else "The page settled. ") + _where(info)
            raise ToolFailure(f"not seen within {secs:g}s: {what}. {_where(info)}")
        if a == "fullscreen":
            res = await bh.set_fullscreen(True if fullscreen is None else bool(fullscreen))
            return "Full screen on — the tab fills the monitor." if res.get("fullscreen") else "Back to a normal window."
        if a == "steps":
            if not steps:
                raise ToolFailure("chrome(steps) needs steps: a list of {action: …} objects")
            steps = [{**x, "files": await _page_files(x["files"])} if isinstance(x, dict) and x.get("files") else x
                     for x in steps]
            try:
                out = await bh.run_steps(steps)
            except ValueError as exc:
                raise ToolFailure(f"steps not run: {exc}") from exc
            if " failed: " in out:
                raise ToolFailure(out)
            return out
        if a == "done":
            out = await bh.release(close=bool(close_tab))
            if out.get("released") is None:
                return f"You were not holding a tab in {owner_name()}'s Chrome here." + _yours_elsewhere()
            bits = [f"{did} {_tab_words(ids)}{after}" for did, ids, after in (
                ("Closed", out.get("closed"), ""), ("Let go of", out.get("left"), ", still open")) if ids]
            if out.get("left_fullscreen"):
                bits.append("left full screen")
            if out.get("screen_tab"):
                bits.append(f"your screen tab {out['screen_tab']} is back in front")
            if out.get("error"):
                bits.append(f"Chrome did not answer ({out['error']})" +
                            (": the tabs you opened close when it does" if close_tab else ""))
            return "; ".join(bits) + "."
    except ToolFailure:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _chrome_failure(exc, a) from exc
    raise ToolFailure(f"chrome has no action {a!r}")


chrome.metadata = {"timeout_s": CHROME_TIMEOUT_S, "action_arg": "action"}
