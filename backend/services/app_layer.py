"""Edward's own hand on the app the owner sees him in.

Changing the app's code (``agents evolve``) takes a build, every test and a restart,
and he could not see the result: the app is behind the owner's password. So:

* **Live, in seconds**: files in ``~/edward-home/app``. A ``.css`` restyles,
  hides or reorders anything in the web app (the Mac window shows the same
  one); a ``.html`` is a piece of his own, placed beside any element he names
  with a selector, on the pages he names. No list of slots. A piece runs in
  the sandboxed frame his ``ui`` blocks run in (``AnswerUi``): no session, no
  network. The app reads :func:`layer` every few seconds.
* **Eyes**: :func:`see` opens a page of the app as the owner has it, in a headless
  browser of its own that can only read, and gives a picture and the parts of
  the page with a selector for each.
* **Undo**: each file is ``app:<name>`` in ``own_rules``, so every version and
  its why is kept. ``?plain=1`` shows the app without the layer, and the switch
  "My touches to your app" (``EDWARD_APP_LAYER``) turns it off everywhere.

What it cannot reach: the household hub and native apps. Those are code.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from services.secret_scan import redact_secrets
from services.owner import owner_name

logger = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.(css|html)$")
MAX_BYTES = 60_000  # own_rules.MAX_CHARS: past it no version could be kept
PLACES = ("before", "after", "start", "end")
_HEAD = re.compile(r"\A\s*(?:/\*(.*?)\*/|<!--(.*?)-->)", re.DOTALL)
_FIELD = re.compile(r"^\s*(on|before|after|start|end)\s*:\s*(.+?)\s*$", re.DOTALL)

APP_URL = "http://localhost:3000"
SIZES = {"phone": (390, 844), "desktop": (1280, 900)}
SEE_TIMEOUT_S = 45.0
KEEP_SHOTS = 20
# In a process of its own a sandboxed frame is drawn at half size on a phone's
# double-density screenshot (measured 2026-12-29); in the page's, as the owner sees it.
FRAMES_IN_PAGE = ("--disable-site-isolation-trials", "--disable-features=IsolateSandboxedIframes")
# A fresh browser is asked about notifications, over the page; the owner's is not.
NO_PROMPT = "try { localStorage.setItem('edward-notification-dismissed', 'true') } catch {}"


class CantSee(ValueError):
    """Said to him as it is."""


def on() -> bool:
    return (os.getenv("EDWARD_APP_LAYER") or "on").strip().lower() not in ("off", "0", "false", "no")


def app_dir() -> Path:
    from services.computer.home import edward_home

    return (edward_home() / "app").resolve()


def read_files(root: Optional[Path] = None) -> Dict[str, str]:
    """``{name: text}`` of the files that count, by name."""
    root = root or app_dir()
    out: Dict[str, str] = {}
    for path in sorted(root.iterdir()) if root.is_dir() else []:
        try:
            if NAME_RE.match(path.name) and path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_BYTES:
                out[path.name] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return out


def parse(name: str, text: str) -> Dict[str, Any]:
    """One file as the app takes it. Its first comment says where it goes:
    ``on: /today, /chat; after: section[aria-label="For you"]``. Pure."""
    item: Dict[str, Any] = {"name": name, "kind": name.rsplit(".", 1)[1], "on": [], "place": None, "at": None}
    head = _HEAD.match(text)
    for field in (head.group(1) or head.group(2) or "").split(";") if head else ():
        m = _FIELD.match(field)
        if not m:
            continue
        key, value = m.groups()
        if key == "on":
            item["on"] = [p.rstrip("/") or "/" for p in (x.strip() for x in value.split(",")) if p.startswith("/")]
        else:
            item["place"], item["at"] = key, value
    item["text"] = text
    return item


def layer(root: Optional[Path] = None) -> Dict[str, Any]:
    """What the app draws over itself, and a version that moves when it does."""
    items = []
    if root is not None or on():
        for name, text in read_files(root).items():
            item = parse(name, redact_secrets(text)[0])
            if item["kind"] == "css" or item["at"]:
                items.append(item)
    version = hashlib.sha256(repr(items).encode()).hexdigest()[:16]
    return {"version": version, "items": items}


TROUBLE = {"hid": f"it left {owner_name()} nothing to tap or type in", "froze": "the app froze with it"}


def note_trouble(version: str, why: str) -> bool:
    """A device took this version off by itself (``lib/appLayer.ts``): kept for
    :func:`listing`, once per version."""
    if version != layer()["version"] or why not in TROUBLE:
        return False
    path = app_dir() / ".trouble.json"
    path.write_text(json.dumps({"version": version, "why": why, "at": int(time.time())}), encoding="utf-8")
    logger.warning("app layer: version %s came off on a device: %s", version, TROUBLE[why])
    return True


def trouble() -> Optional[str]:
    """What is wrong with the files as they are now, once a device said so."""
    try:
        got = json.loads((app_dir() / ".trouble.json").read_text(encoding="utf-8"))
        return TROUBLE.get(got["why"]) if got["version"] == layer()["version"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def listing() -> str:
    """``edward app``."""
    out = [f"Your changes to {owner_name()}'s app, in {app_dir()}. " + (
        "Live within seconds of a save." if on() else
        f"OFF: {owner_name()} (or you) switched them off (`edward set app_touches on`).")]
    for name, text in read_files().items():
        item = parse(name, text)
        where = ", ".join(item["on"]) or "every page"
        if item["kind"] == "html":
            where += f", {item['place']} {item['at']}" if item["at"] else (
                " (NOT SHOWN: its first comment needs a place, like <!-- on: /today; after: main h1 -->)")
        out.append(f"{name}: {where}, {len(text):,} characters")
    if wrong := trouble():
        out.append(f"TAKEN OFF by {owner_name()}'s app: {wrong}. None of these files show there until you change or undo one.")
    if len(out) == 1:
        out.append("Nothing yet: the app is as it was built.")
    out.append("See it: `edward app see /today --phone`. How: ~/skills/app/SKILL.md")
    return "\n".join(out)


# ---- seeing it ----------------------------------------------------------------

# The parts of a page he can point at, each with a selector that finds it
# alone, where it sits and how it starts. And his own pieces: placed or not.
PARTS_JS = r"""
() => {
  const quote = (s) => '"' + s.replace(/["\\]/g, '\\$&') + '"';
  const only = (sel, el) => { try { const f = document.querySelectorAll(sel); return f.length === 1 && f[0] === el; } catch { return false; } };
  const name = (el) => {
    const tag = el.tagName.toLowerCase(), tries = [];
    for (const a of ['data-testid', 'aria-label', 'aria-labelledby', 'role', 'placeholder'])
      if (el.getAttribute(a)) tries.push(`${tag}[${a}=${quote(el.getAttribute(a))}]`);
    if (el.id && !/^(:|radix|react)/.test(el.id)) tries.unshift('#' + CSS.escape(el.id));
    tries.push(tag);
    return tries.find((t) => only(t, el));
  };
  const selector = (el) => {
    const own = name(el);
    if (own) return own;
    const path = [];
    for (let at = el; at && at !== document.body; at = at.parentElement) {
      const n = name(at);
      if (n) { path.unshift(n); break; }
      path.unshift(`${at.tagName.toLowerCase()}:nth-child(${[...at.parentElement.children].indexOf(at) + 1})`);
    }
    const whole = path.join(' > ');
    return only(whole, el) ? whole : null;
  };
  const out = [];
  const want = 'header,nav,main,aside,footer,section,article,form,h1,h2,h3,[role],[aria-label],[data-testid]';
  const all = [...document.querySelectorAll(want)], small = (el) => el.matches('button,a');
  // The page's sections first, its buttons with what room is left.
  for (const el of [...all.filter((e) => !small(e)), ...all.filter(small)]) {
    if (out.length >= 80) break;
    if (el.closest('[data-edward-app]') || el.closest('svg')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 24 || r.height < 12) continue;
    const at = selector(el);
    if (at) out.push({ at, box: [r.x, r.y, r.width, r.height].map(Math.round),
                       text: (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60) });
  }
  return { parts: out, placed: [...document.querySelectorAll('[data-edward-app]')].map((e) => e.dataset.edwardApp),
           path: location.pathname };
}
"""


def _address(page: str, base: str, plain: bool) -> str:
    if not page.startswith("/") or page.startswith("//"):
        raise CantSee("say the page as a path in the app: /today, /chat, /settings")
    where = urlsplit(base)
    if where.scheme != "http" or where.hostname not in ("localhost", "127.0.0.1"):
        raise CantSee("only the app on this Mac: http://localhost:3000, or a build of yours on another port")
    url = base.rstrip("/") + page
    return url + ("&" if "?" in page else "?") + "plain=1" if plain else url


async def _only_read(route: Any, base: str, draft: Optional[Dict[str, Any]]) -> None:
    """Every request of the page: nothing it sends changes anything, a draft
    stands in for the live layer, and the rest of the web is as guarded as
    for his own browser."""
    from services import headless_browser as hb

    req, here = route.request, urlsplit(route.request.url)
    if (here.hostname, here.port) != (urlsplit(base).hostname, urlsplit(base).port):
        await hb._route_guard(route, req)
    elif req.method not in ("GET", "HEAD"):
        await route.fulfill(status=204, body="")
    elif draft is not None and here.path == "/api/app/layer":
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(draft))
    elif here.path == "/api/greeting/stream":  # fresh=1 has a model write a new one
        await route.continue_(url=req.url.split("?")[0])
    else:
        await route.continue_()


async def see(page: str = "/today", *, size: str = "desktop", light: bool = False, plain: bool = False,
              draft: Optional[str] = None, base: str = APP_URL, whole: bool = False) -> Dict[str, Any]:
    """A picture of a page of the app, and its parts."""
    import asyncio

    from services import auth_service
    from services import headless_browser as hb

    if size not in SIZES:
        raise CantSee(f"size is one of {', '.join(SIZES)}")
    url = _address(page, base, plain)
    standing = None
    if draft:
        root = Path(draft).expanduser().resolve()
        if not root.is_dir():
            raise CantSee(f"no folder {root}")
        standing = layer(root)
    items = [] if plain else (standing or layer())["items"]
    try:
        pw, browser = await hb._launch_renderer((*FRAMES_IN_PAGE, *hb.DRAW_3D_ARGS))
    except Exception as exc:  # noqa: BLE001
        raise CantSee(f"the headless browser did not start: {exc}") from exc
    try:
        width, height = SIZES[size]
        ctx = await browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2 if size == "phone" else 1,
                                        color_scheme="light" if light else "dark", service_workers="block",
                                        accept_downloads=False, has_touch=size == "phone", is_mobile=size == "phone")
        if base == APP_URL:  # his own app, as the owner has it; never handed to another port
            from datetime import timedelta

            await ctx.add_cookies([{"name": auth_service.COOKIE_NAME, "url": base, "httpOnly": True,
                                    "value": auth_service.create_access_token(timedelta(minutes=5))}])
        await ctx.route("**/*", lambda route: _only_read(route, base, standing))
        await ctx.add_init_script(NO_PROMPT)
        tab = await ctx.new_page()
        errors: List[str] = []
        # The block on service workers trips over every sandboxed frame: not his.
        tab.on("pageerror", lambda e: "serviceWorker" in str(e) or errors.append(str(e)[:200]))

        async def look() -> Dict[str, Any]:
            await tab.goto(url, wait_until="domcontentloaded", timeout=30_000)
            await tab.wait_for_timeout(4000)  # the app paints, asks, and draws the layer
            found = await tab.evaluate(PARTS_JS)
            found["off"] = await tab.evaluate("() => localStorage.getItem('edward:app-layer-off')")
            shots = app_dir() / ".seen"
            shots.mkdir(parents=True, exist_ok=True)
            path = shots / f"{page.split('?')[0].strip('/').replace('/', '-') or 'home'}-{size}-{int(time.time())}.png"
            await tab.screenshot(path=str(path), full_page=whole)
            for old in sorted(shots.glob("*.png"), key=lambda p: p.stat().st_mtime)[:-KEEP_SHOTS]:
                old.unlink(missing_ok=True)
            return {"picture": str(path), **found}

        got = await asyncio.wait_for(look(), timeout=SEE_TIMEOUT_S)
    except asyncio.TimeoutError as exc:
        raise CantSee(f"{url} did not finish loading in {SEE_TIMEOUT_S:.0f} s") from exc
    except Exception as exc:  # noqa: BLE001 — playwright's own words help him
        raise CantSee(f"{url}: {str(exc)[:300]}") from exc
    finally:
        try:
            await browser.close()
        finally:
            await pw.stop()
    if urlsplit(page).path != got["path"]:
        got["note"] = f"{page} went on to {got['path']}"
    got["missing"] = [f"{i['name']}: nothing here matches {i['at']}" for i in items
                      if i["kind"] == "html" and shown_on(i["on"], got["path"]) and i["name"] not in got["placed"]]
    got["errors"] = errors[:5]
    return got


def shown_on(paths: List[str], path: str) -> bool:
    """Whether a file with these ``on`` paths is on this page (the app's own
    rule: ``frontend/lib/appLayer.ts``). Pure."""
    return not paths or any(path == p or path.startswith(p.rstrip("/") + "/") for p in paths)


def said(got: Dict[str, Any]) -> str:
    """:func:`see` as the text his shell prints."""
    out = [f"picture: {got['picture']} (open it with look)"]
    out += [got["note"]] if got.get("note") else []
    out += [f"TAKEN OFF: {TROUBLE['hid']}, so the app dropped your files; this is the app as built"] if got.get("off") else []
    out += [f"placed: {', '.join(got['placed'])}"] if got["placed"] else []
    out += [f"NOT PLACED: {m}" for m in got["missing"]] + [f"page error: {e}" for e in got["errors"]]
    out.append("parts (selector | x, y, width, height | how it starts):")
    out += [f"  {p['at']} | {', '.join(map(str, p['box']))} | {p['text']}" for p in got["parts"]]
    return "\n".join(out)
