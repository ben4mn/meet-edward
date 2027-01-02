"""Which tabs in the owner's Chrome are Edward's, and for which task.

One working tab served everything he did there: a wake that opened a page
took the tab from the chat that was halfway through a form, every ``open``
left another tab behind, and each time the extension's link dropped (several
times a day) he forgot which tab was his. Now a task has its own and finds
it again. A task is a conversation (a chat, a wake's thread) or a pursuit
(``for_loop``), whichever thread he works on it in.

Whose a tab is decides the rest. One he opened, or that opened out of
something he pressed (``mine``), is closed when he says done, when its
pursuit is over, or after a day nobody touched it. One the owner opened he works
in once he has taken it over, and never closes or sends to another address.
A page that waits for the owner (a checkout: ``hand_over``; a ``sign_in``) is
left where it is as well.

This module remembers; ``browser_hands`` acts on Chrome. It keeps tab
numbers and tasks, no addresses, in ``~/.edward-computer/chrome-tabs.json``:
a restart is not the end of a task. Chrome never gives a number twice.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set

from services.toolset import _compat

LOOP = "loop:"
OPERATOR = "operator"
QUIET_DAY_S = 24 * 3600
# Chrome lets a page open a tab for five seconds after a press. The page says
# so first, and the tab is in Chrome's list a moment later.
OPENS_WITHIN_S = 6.0
COMES_WITHIN_S = 3.0
SAVE_EVERY_S = 60.0


@dataclass
class Tab:
    """A tab he holds."""

    id: int
    task: str                       # a conversation id, or ``loop:<pursuit id>``
    mine: bool                      # he opened it, so he closes it
    sign_in: bool = False           # when he last read it, the page wanted a login Chrome doesn't have
    used: float = 0.0               # when he last did something in it
    pressed: float = 0.0            # when he last pressed something in it
    opens: str = ""                 # what its page said it opens after that,
    opens_at: float = 0.0           # and when
    leaves: float = 0.0             # when he last did what may take him off its page
    seen: float = 0.0               # when the owner, at this Mac, was last found with it in front of them
    opener: Optional[int] = None    # the tab it opened out of: his hands go back there when it closes
    full: bool = False              # on the whole monitor
    awake: bool = False             # the extension is attached and keeps it running
    news: str = ""                  # his hands got here by themselves: how, until he has read the page


_tabs: Dict[int, Tab] = {}
_hands: Dict[str, int] = {}         # conversation -> the tab his hands are on there
_seen: Optional[Set[int]] = None    # every tab in Chrome's last list
_windows: Set[int] = set()
_saved_at = 0.0
_loop: ContextVar[Optional[str]] = ContextVar("edward_chrome_loop", default=None)


# ---- whose turn it is ----------------------------------------------------------------

def conversation() -> str:
    return str(_compat.conversation_id() or OPERATOR)


def task() -> str:
    return _loop.get() or conversation()


@contextlib.contextmanager
def for_loop(pursuit_id: Optional[str]) -> Iterator[None]:
    """What runs inside is for this pursuit: its tab, whichever thread he is
    in, and his hands stay on it. Without one, nothing changes."""
    token = _loop.set(f"{LOOP}{pursuit_id}" if pursuit_id else None)
    try:
        tab = current() if pursuit_id else None
        if tab is not None:
            _hands[conversation()] = tab.id
        yield
    finally:
        _loop.reset(token)


def whose(who: str) -> str:
    """A task in a few words, for him."""
    return f"pursuit {who[len(LOOP):]}" if who.startswith(LOOP) else "another of your threads"


# ---- the tabs ------------------------------------------------------------------------

def held() -> List[Tab]:
    """Every tab he holds, the last used first."""
    return sorted(_tabs.values(), key=lambda t: t.used, reverse=True)


def holds(tab_id: Any) -> bool:
    return tab_id in _tabs


def owners(tab_id: Any) -> bool:
    """One the owner opened, that he works in?"""
    return tab_id in _tabs and not _tabs[tab_id].mine


def of(who: str) -> List[Tab]:
    return [t for t in held() if t.task == who]


def current() -> Optional[Tab]:
    """The tab his hands are on: the pursuit's, or where he left them in
    this conversation."""
    if _loop.get():
        return next(iter(of(_loop.get())), None)
    return _tabs.get(_hands.get(conversation(), 0))


def own() -> Optional[Tab]:
    """The tab he opened for this task, for its next page."""
    return next((t for t in of(task()) if t.mine and not t.sign_in), None)


def others() -> Dict[int, str]:
    """The tabs he holds besides the one his hands are on, and what for."""
    here = current()
    return {t.id: ("yours too" if t.task == task() else f"yours, for {whose(t.task)}") + (", full screen" if t.full else "")
            for t in _tabs.values() if t is not here}


def take(tab_id: int, *, mine: bool = False) -> Optional[str]:
    """His hands on this tab. Another conversation's tab changes tasks, and
    its name is the answer; a pursuit's stays the pursuit's."""
    was, who = None, task()
    tab = _tabs.get(tab_id)
    if tab is None:
        tab = _tabs[tab_id] = Tab(tab_id, who, mine)
    elif tab.task != who and (_loop.get() or not tab.task.startswith(LOOP)):
        was, tab.task = tab.task if tab.task != conversation() else None, who
        _hands_off(tab_id)
    tab.news = ""
    _hands[conversation()] = tab_id
    touch(tab)
    save()
    return was


def join(thread: str) -> None:
    """His hands on the tab he left them on in another conversation; it stays
    that one's."""
    tab = _tabs.get(_hands.get(thread, 0))
    if tab is not None:
        _hands[conversation()] = tab.id


def touch(tab: Tab) -> None:
    tab.used, tab.awake = time.time(), True
    if tab.used - _saved_at > SAVE_EVERY_S:
        save()


def pressed(tab_id: Any) -> None:
    if tab_id in _tabs:
        _tabs[tab_id].pressed = time.time()


def leaves(tab_id: Any) -> None:
    if tab_id in _tabs:
        _tabs[tab_id].leaves = time.time()


def leaving(tab_id: Any, within_s: float) -> bool:
    """Is he on his way off the page, in a tab he opened?"""
    tab = _tabs.get(tab_id)
    return tab is not None and tab.mine and time.time() - tab.leaves < within_s


def has_read(tab_id: Any, *, sign_in: bool = False) -> None:
    tab = _tabs.get(tab_id)
    if tab is None:
        return
    tab.news = ""
    if tab.sign_in != sign_in:
        tab.sign_in = sign_in
        save()


def hand_over() -> None:
    """The page under his hands needs a step he may not take: the tab is
    the owner's from now on, like one the owner opened."""
    tab = current()
    if tab is not None and tab.mine:
        tab.mine = False
        save()


def _hands_off(tab_id: int) -> List[str]:
    off = [c for c, t in _hands.items() if t == tab_id]
    for c in off:
        del _hands[c]
    return off


def let_go(tab_id: int) -> None:
    """Not his any more: he closed it, or leaves it to the owner."""
    if _tabs.pop(tab_id, None) is not None:
        _hands_off(tab_id)
        save()


def hands_off(tab_id: int) -> None:
    """The owner took the debugger off it: it is there, and his hands are not."""
    if _hands_off(tab_id):
        save()


def finished(tab: Tab) -> None:
    """Done with, but Chrome did not answer: to be put away when it does."""
    tab.used = 0.0
    _hands_off(tab.id)
    save()


def closed(tab_id: int) -> None:
    """It closed without him closing it. A sign-in window does when he is
    through, and he is back on the page behind it: with the numbers of a
    page he has left, so nothing is pressed there until he has read it."""
    tab = _tabs.pop(tab_id, None)
    if tab is None:
        return
    behind = _tabs.get(tab.opener or 0)
    for c in _hands_off(tab_id):
        if behind is not None:
            _hands[c] = behind.id
            behind.news = f"tab {tab_id} closed; you are back on tab {behind.id}"
    save()


def full_screen(tab: Tab, on: bool) -> None:
    """One tab at a time fills the monitor."""
    for t in _tabs.values():
        t.full = on and t is tab
    save()


# ---- what Chrome says ----------------------------------------------------------------

def page_opens(tab_id: Any, url: str) -> None:
    """The page in this tab opens another. When a press of his is behind it,
    the tab that comes next is his."""
    tab = _tabs.get(tab_id)
    if tab is not None and time.time() - tab.pressed < OPENS_WITHIN_S:
        tab.opens, tab.opens_at = url, time.time()


def saw(listed: Sequence[Dict[str, Any]]) -> None:
    """Chrome's tab list, pushed on every change: what closed is let go, and
    a tab that a page of his has just opened is his."""
    global _seen, _windows
    here = {int(t["id"]): t for t in listed if t.get("id") is not None}
    for tab_id in [i for i in _tabs if i not in here]:
        closed(tab_id)
    known, windows = _seen, _windows
    _seen, _windows = set(here), {t.get("windowId") for t in here.values()}
    if known is None:
        return                                   # the first list: nothing in it is new
    for tab_id in [i for i in here if i not in known and i not in _tabs]:
        opener = _opener(here[tab_id], new_window=here[tab_id].get("windowId") not in windows)
        if opener is not None:
            _follow(opener, tab_id)


def _opener(tab: Dict[str, Any], *, new_window: bool) -> Optional[Tab]:
    """The tab of his that opened this one, if one did: its page has just
    said so (``page_opens``). What the list calls the opener is not enough:
    the owner's Cmd+T and Cmd+click beside his tab name it too, a sign-in window
    names none, and when his tab is behind it is the one in front."""
    url, named = str(tab.get("url") or ""), tab.get("openerTabId")
    if url.startswith("chrome://"):
        return None
    return next((t for t in _tabs.values() if time.time() - t.opens_at < COMES_WITHIN_S and (
        named == t.id or (named is None and new_window) or (url and url == t.opens))), None)


def _follow(opener: Tab, tab_id: int) -> None:
    opener.opens_at = 0.0
    tab = _tabs[tab_id] = Tab(tab_id, opener.task, True, used=time.time(), opener=opener.id,
                              news=f"tab {opener.id} opened a new tab, {tab_id}, and you are on it")
    for c in _hands_off(opener.id):
        _hands[c] = tab.id
    save()


# ---- kept across a restart -------------------------------------------------------------

def path() -> Path:
    from services.computer import home

    return home.computer_dir() / "chrome-tabs.json"


def save() -> None:
    global _saved_at
    _saved_at = time.time()
    try:
        path().parent.mkdir(parents=True, exist_ok=True)
        tmp = path().with_suffix(".tmp")
        tmp.write_text(json.dumps({"tabs": [asdict(t) for t in _tabs.values()], "hands": _hands}), encoding="utf-8")
        os.replace(tmp, path())
    except OSError as exc:
        print(f"[browser] his tabs were not saved: {exc}")


def load() -> None:
    global _seen
    _tabs.clear()
    _hands.clear()
    _seen = None
    try:
        kept = json.loads(path().read_text(encoding="utf-8"))
        _tabs.update({int(t["id"]): Tab(**t) for t in kept["tabs"]})
        _hands.update({str(c): int(t) for c, t in kept["hands"].items()})
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"[browser] his tabs could not be read back ({type(exc).__name__}); starting without")
