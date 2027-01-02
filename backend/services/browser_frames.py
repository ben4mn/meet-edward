"""What is inside a page's embedded frames.

Why: a claim form, a job application, a booking widget and a rich text
editor often live in an ``<iframe>``. The page reader saw only the page
around it, so the job died there.

``documents`` finds the frames a person would see, frames in frames
included, and hands each over as a ``FrameTarget``: a ``CdpTarget`` like the
page itself, so the page actions of ``browser_hands`` run in it unchanged.
What is asked of the document goes to the frame (its own isolated world);
the mouse and the keys go to the tab, in the tab's own coordinates.

Chrome runs a frame of another site in a process of its own, reached
through a DevTools session under the tab's; the target's ``sessions`` says
which. Edward's own browser keeps every frame in the page's process
(``headless_browser._launch``), so it has none.

A read numbers the elements of every document in one row and leaves the way
to each frame's numbers on the page itself, next to the numbers: a click
finds its frame there, and both are gone together when the page changes.
"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

MAX_FRAMES = 12
MAX_WHOLE = 60
WORLD = "edward"

# Web components keep their insides in a document of their own (an open shadow
# root), which no page script finds by asking the page's, and ``innerText``
# leaves out. American's traveler form was a page without a single field
#. So every script asked here gets a ``document`` that looks inside
# them too, and what an element says is read as it is shown. The script stands
# first, so the log of what was asked still says what it was. On a page without
# such components both are the page's own.
_INSIDE = r"""[(document, edwardSaid) => (%s)].map((ask) => {
  const page = document, roots = [], said = Symbol('said'), parts = new Set();
  const up = (n) => n.assignedSlot || n.parentNode || n.host;
  const scan = (from) => { for (const e of from.querySelectorAll('*')) {
    if (e.shadowRoot || (from !== page && e.tagName === 'SLOT')) for (let n = e; n && !parts.has(n); n = up(n)) parts.add(n);
    if (e.shadowRoot) { roots.push(e.shadowRoot); scan(e.shadowRoot); } } };
  scan(page);
  const text = (n) => {
    if (n.nodeType === 3) return n.data.replace(/\s+/g, ' ');
    if (n.nodeType !== 1 || /^(SCRIPT|STYLE|TEMPLATE|NOSCRIPT)$/.test(n.tagName)) return '';
    const style = getComputedStyle(n);
    if (style.display === 'none' || style.visibility === 'hidden') return '';
    if (!parts.has(n)) return blocks(style, n.innerText || '');
    const given = n.tagName === 'SLOT' ? n.assignedNodes({flatten: true}) : [];
    return blocks(style, [...(n.shadowRoot || (given.length ? {childNodes: given} : n)).childNodes].map(text).join('')); };
  const blocks = (style, t) => /^(inline|contents)/.test(style.display) ? t : '\n' + t + '\n';
  const all = (from, q) => { const out = []; for (const e of from.querySelectorAll('*')) {
    if (e.matches(q)) out.push(e); if (e.shadowRoot) out.push(...all(e.shadowRoot, q)); } return out; };
  const deepest = (e, next) => { for (let n = e && e.shadowRoot && next(e.shadowRoot); n && n !== e; n = e.shadowRoot && next(e.shadowRoot)) e = n; return e; };
  const seen = { querySelectorAll: (q) => all(page, q), querySelector: (q) => all(page, q)[0] || null,
    elementFromPoint: (x, y) => deepest(page.elementFromPoint(x, y), (r) => r.elementFromPoint(x, y)) };
  const whole = new Proxy(page, { get: (_, k) => { if (k === 'activeElement') return deepest(page.activeElement, (r) => r.activeElement);
    if (Object.hasOwn(seen, k)) return seen[k]; const v = page[k]; return typeof v === 'function' ? v.bind(page) : v; } });
  Object.defineProperty(Element.prototype, said, { configurable: true, get() {
    return parts.has(this) ? text(this).replace(/[ \t]*\n\s*/g, '\n').trim() : this.innerText; } });
  const over = () => { delete Element.prototype[said]; };
  let got; try { got = ask(roots.length ? whole : page, said); } catch (e) { over(); throw e; }
  if (got instanceof Promise) return got.finally(over);
  over(); return got;
})[0]"""
# A frame that hangs (an ad whose script never ends) must not cost him the
# page around it: what is asked of one is waited for this long.
PATIENCE_S = 2.5

# The frames someone looking at this document sees, as far down as the reader
# lists its elements: not a tracker's pixel, not a hidden one. One line of a
# payment provider's (a card number's field alone) is under 20 px high.
_VISIBLE = """((whole) => { const seen = [...document.querySelectorAll('iframe, frame')].filter((f) => {
  const r = f.getBoundingClientRect();
  return r.width >= 40 && r.height >= 10 && r.right > 0 && r.left < innerWidth && (whole || (r.bottom > 0 && r.top < innerHeight * 2))
    && f.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}); });
  return seen.length ? seen : null; })(%s || window !== top)"""
_MARK = "function (id) { this.setAttribute('data-edward-frame', id); return {url: this.src, title: this.title || this.name}; }"
_CORNER = """(() => { const f = document.querySelector('[data-edward-frame="%s"]'); if (!f) return null;
  const r = f.getBoundingClientRect(), s = getComputedStyle(f);
  return {x: r.left + f.clientLeft + parseFloat(s.paddingLeft), y: r.top + f.clientTop + parseFloat(s.paddingTop)}; })()"""
_SAVE = "document.documentElement.setAttribute('data-edward-frames', %s)"
_WAY = ("(() => { try { for (const [first, last, way] of JSON.parse(document.documentElement.getAttribute('data-edward-frames')))"
        " if (first <= %d && %d <= last) return way; } catch (e) { /* no frames, or the page wrote there */ } return null; })()")


def inside(expression: str) -> str:
    """The expression, asked of the page and of what its components hold."""
    return _INSIDE.replace("%s", expression.replace(".innerText", "[edwardSaid]"), 1)


async def evaluate(target: Any, expression: str) -> Any:
    res = await target.send("Runtime.evaluate", {"expression": inside(expression), "returnByValue": True, "awaitPromise": True})
    if "exceptionDetails" in res:
        failed = res["exceptionDetails"]
        why = str((failed.get("exception") or {}).get("description") or "").split("\n")[0]
        raise RuntimeError(why or str(failed.get("text") or "page script failed"))
    return (res.get("result") or {}).get("value")


async def node(target: Any, expression: str) -> Optional[str]:
    """A handle on the element (or list) an expression finds, or None."""
    res = await target.send("Runtime.evaluate", {"expression": inside(expression)})
    return (res.get("result") or {}).get("objectId")


async def on_node(target: Any, handle: str, function: str, *args: Any) -> Any:
    res = await target.send("Runtime.callFunctionOn", {"objectId": handle, "functionDeclaration": function,
                                                       "arguments": [{"value": a} for a in args], "returnByValue": True})
    return (res.get("result") or {}).get("value")


class FrameTarget:
    """The document in an embedded frame of ``parent`` (the page, or a frame)."""

    def __init__(self, parent: Any, frame_id: str, sessions: Dict[str, str], named: Optional[Dict[str, Any]] = None):
        self.parent, self.frame_id, self.named = parent, frame_id, named or {}
        self.page = parent.page if isinstance(parent, FrameTarget) else parent
        self.way: List[str] = [*(parent.way if isinstance(parent, FrameTarget) else []), frame_id]
        self.session_id: Optional[str] = sessions.get(frame_id) or getattr(parent, "session_id", None)
        self.tab_id = parent.tab_id
        self.failed = False

    async def send(self, method: str, params: Optional[Dict[str, Any]] = None, *, timeout: float = PATIENCE_S,
                   quiet: bool = False) -> Dict[str, Any]:
        kw: Dict[str, Any] = {"quiet": True} if quiet else {}
        if method.startswith("Input."):              # the hand's: to the tab, which takes the time a page takes
            return await self.page.send(method, params, **kw)
        if self.session_id:
            kw["session_id"] = self.session_id
        params = dict(params or {})
        try:
            if method == "Runtime.evaluate":
                world = await self.page.send("Page.createIsolatedWorld", {"frameId": self.frame_id, "worldName": WORLD},
                                             timeout=timeout, **kw)
                params["contextId"] = world.get("executionContextId")
            return await self.page.send(method, params, timeout=timeout, **kw)
        except Exception:
            self.failed = True
            raise

    def listen(self, method: str, fn: Callable[[Dict[str, Any]], None]) -> Optional[Callable[[], None]]:
        listen = getattr(self.page, "listen", None)
        return listen(method, fn) if listen else None


async def _sessions(page: Any) -> Dict[str, str]:
    """Frame id → DevTools session, for the frames that run in a process of
    their own. Without one, such a frame is named and not read."""
    ask = getattr(page, "sessions", None)
    try:
        return await ask() if ask else {}
    except Exception:  # noqa: BLE001 — Chrome did not say
        return {}


async def documents(page: Any, *, whole: bool = False) -> AsyncIterator[FrameTarget]:
    """Every embedded frame a person would see on the page, outer ones first;
    ``whole``: also after scrolling, because a card form pays from up there too."""
    sessions: Optional[Dict[str, str]] = None
    around, count = [page], 0
    while around:
        parent = around.pop(0)
        try:
            handles = await node(parent, _VISIBLE % json.dumps(whole))
            found = (await parent.send("Runtime.getProperties", {"objectId": handles, "ownProperties": True})
                     ).get("result") or [] if handles else []
        except Exception:  # noqa: BLE001 — a frame that can't be read has said so where it was yielded
            continue
        for handle in [(p.get("value") or {}).get("objectId") for p in found if str(p.get("name")).isdigit()]:
            if count >= (MAX_WHOLE if whole else MAX_FRAMES):
                return
            try:
                frame_id = (await parent.send("DOM.describeNode", {"objectId": handle}))["node"]["frameId"]
                named = await on_node(parent, handle, _MARK, frame_id)
            except Exception:  # noqa: BLE001 — it left the page meanwhile
                continue
            if sessions is None:
                sessions = await _sessions(page)
            count += 1
            frame = FrameTarget(parent, frame_id, sessions, named)
            yield frame
            if not frame.failed:
                around.append(frame)


async def read(page: Any, script: Callable[[int], str]) -> Dict[str, Any]:
    """What ``script`` answers for the page and, under ``frames``, for each
    of its frames, their elements numbered on from the page's. A frame that
    can't be read is ``{url, error}``."""
    payload = await evaluate(page, script(0))
    if not isinstance(payload, dict):
        return {}
    last = len(payload.get("elements") or [])
    frames: List[Dict[str, Any]] = []
    ways: List[Any] = []
    async for frame in documents(page):
        try:
            inside = await evaluate(frame, script(last))
        except Exception as exc:  # noqa: BLE001 — one frame never costs him the page
            inside = {"url": frame.named.get("url"), "error": str(exc) or type(exc).__name__}
        if not isinstance(inside, dict):
            continue
        frames.append({**inside, "title": inside.get("title") or frame.named.get("title")})
        if inside.get("elements"):
            ways.append([last + 1, last + len(inside["elements"]), frame.way])
            last += len(inside["elements"])
    if ways:
        await evaluate(page, _SAVE % json.dumps(json.dumps(ways)))
    return {**payload, "frames": frames}


async def place(page: Any, ref: int) -> Any:
    """The document the last read numbered element ``ref`` in: the page
    itself, or one of its frames."""
    way = await evaluate(page, _WAY % (ref, ref))
    if not isinstance(way, list):
        return page
    here, sessions = page, await _sessions(page)
    for frame_id in way:
        here = FrameTarget(here, str(frame_id), sessions)
    return here


async def corner(target: Any) -> Optional[Tuple[float, float]]:
    """Where a document's own (0, 0) is in the tab; None when its frame is
    gone from the page."""
    x = y = 0.0
    while isinstance(target, FrameTarget):
        at = await evaluate(target.parent, _CORNER % target.frame_id)
        if not isinstance(at, dict):
            return None
        x, y, target = x + float(at["x"]), y + float(at["y"]), target.parent
    return x, y


async def gone(target: Any) -> bool:
    """Has the page taken this frame away (a form that closed itself)?"""
    try:
        return await corner(target) is None
    except Exception:  # noqa: BLE001 — the page around it is changing: not known yet
        return False
