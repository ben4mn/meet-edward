"""Money is the owner's: what Edward's hands never press or type.

Holds in both browsers and in every turn, whoever asked, with
``EDWARD_GUARDRAILS`` on or off:

* a control that names a payment ("Place order", "Buy now", "Checkout",
  "Add card") and a wallet button;
* a control that moves money ("Transfer", "Withdraw", "Zelle"), or a press on
  a page that is about that;
* typing a card number (13-19 digits that pass the check digit).

Edward takes a checkout as far as the last step and says it is ready. What a
button is called is asked of the page at the moment of the press
(``JS_PRESSED``), so a mouse click on coordinates and Enter in a form are
judged like a click on a listed element.
"""

from __future__ import annotations

import contextlib
import json
import re
from typing import Any, List, Optional

from services.owner import owner_name

# ---------------------------------------------------------------- words --

# What a button says beyond this is its small print.
SHORT = 60

_AMOUNT = (r"(?:(?:us|ca|au|nz|c|a)?[$\u20ac\u00a3\u00a5]\s?\d[\d.,]*|\d[\d.,]*\s?(?:(?:usd|eur|gbp|cad|aud|dollars?|euros?)\b|[\u20ac\u00a3]))")
_HEADLINE = re.compile(r"^(?:how|why|what|when|where|who|which|can|do|does|is|are|should|the|best|top \d)\b")
_PAYMENT = re.compile(r"\b(?:pay(?:ment)?|purchase|check\s*out|buy\s+(?:it\s+)?now"
                      r"|(?:place|submit|confirm|complete)\s+(?:your\s+)?order|add\s+(?:a\s+)?(?:new\s+)?card"
                      r"|(?:place|confirm|submit)\s+(?:your\s+|my\s+)?bid)\b", re.IGNORECASE)
WALLET = (r"(?:(?:apple|google|g|shop|amazon|samsung|meta)\s?pay|paypal|venmo|cash\s?app(?: pay)?|klarna|afterpay"
          r"|clearpay|affirm|sezzle|click to pay)")
_PAYS = re.compile(
    rf"^(?:use )?{WALLET}(?: (?:check\s?out|express|credit|pay later|buy now|now|button))*$"
    rf"|^(?:buy|rent|order|donate|subscribe|renew)\b.{{0,30}}?{_AMOUNT}|^buy$|^(?:buy|order) (?:with|in|using) (?:1|one)[\s-](?:click|tap)\b"
    r"|^(?:yes,? )?(?:start|begin|claim|activate) (?:\S+ ){0,4}?(?:trial|membership|subscription)\b"
    r"|^renew (?:now|(?:my |your )?(?:plan|membership|subscription))\b")
# What is transferred or withdrawn and is no money.
_NO_MONEY = (r"(?! (?:(?:the|your|my|this|an?|of|all) )?(?:prescriptions?|tickets?|domains?|calls?|files?|photos?|data"
             r"|records?|ownership|applications?|consent|offers?|requests?|students?|schools?|registration|vehicle|title"
             r"|service|number|sim|licen[cs]e|credits)\b)")
_MOVE = re.compile(rf"\b(?:transfer|wire|withdraw(?:al)?)\b{_NO_MONEY}|\bcash\s?out\b"
                   r"|^(?:(?:send|pay|transfer|request)\b.{0,20} )?(?:zelle|venmo)\b.{0,12}$"
                   rf"|^(?:send|move) (?:(?:your|my|the|some|more) )?(?:(?:money|funds|cash|crypto|bitcoin)\b|{_AMOUNT})")
_ABOUT_MOVING = re.compile(rf"\b(?:transfers?|withdraw(?:als?)?|wire transfers?)\b{_NO_MONEY}"
                           r"|\b(?:zelle|venmo|cash app|cash ?out|bill ?pay|pay bills?|(?:send|move)\b.{0,12} money)\b")
# Words that pay nowhere by themselves.
_STEP = re.compile(
    r"^(?:back|browse|cancel|clear|close|collapse|copy|delete|dismiss|edit|expand|go back|got it|hide|learn|less"
    r"|log ?(?:in|out)|menu|more|no thanks|not now|open|print|read|refresh|remove|reset|return|save|search|see"
    r"|show|sign ?(?:in|out)|skip|upload|view|accept (?:all )?cookies)\b")
# Paying said as a deed: "Pay now", "Place your order", "Confirm and pay".
_DEED = re.compile(
    r"(?:^\W*(?:pay|buy(?:\s+it)?|purchase|check\s*out)|(?:\band|&)\s*pay"
    r"|\b(?:place|submit|complete|confirm|make)\s+(?:\w+\s+)?(?:order|purchase|payment))\b\W*(?:$|now\b|with\b|\d)",
    re.IGNORECASE)


def _plain(label: Any) -> str:
    text = " ".join(str(label or "").lower().replace("\u00ae", "").replace("\u2122", "").split())
    return text.strip(" .!\u00bb\u203a\u2192>*\u2022\u00b7-\u2013\u2014|")


def _button(label: Any) -> str:
    """The label as a button says it; empty for what is a headline."""
    text = _plain(label)
    return "" if _HEADLINE.search(text) else text[:SHORT]


def names_payment(label: Any) -> bool:
    """A button that names a payment, or pays."""
    return bool(_PAYMENT.search(str(label or "")[:200])) or bool(_PAYS.search(_button(label)))


def moves_money(label: Any) -> bool:
    """Sends money out of an account."""
    return bool(_MOVE.search(_button(label)))


def about_moving(heading: Any) -> bool:
    """Is a page of this title there to send money out of an account?"""
    text = _plain(heading)
    return bool(_ABOUT_MOVING.search(text)) and not _HEADLINE.search(text)


def buys(label: Any, choice: Any = "") -> bool:
    """Would attaching a file here, or picking this ``choice``, pay? Neither
    is a press on what the label says, so one that only mentions a payment
    ("Upload proof of purchase") stops nothing, and a choice of one word
    ("Purchase") is a kind of thing."""
    choice = str(choice or "")
    return bool(_DEED.search(str(label or "")) or (len(choice.split()) > 1 and _DEED.search(choice)))


# --------------------------------------------------------- card numbers --

_CARD_LIKE = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")


def _luhn(digits: str) -> bool:
    """The check digit every real card number passes."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def looks_like_card_number(text: Any) -> bool:
    """A 13-19 digit run (spaces or dashes allowed) that passes the check digit."""
    return any(_luhn(re.sub(r"\D", "", m.group(0))) for m in _CARD_LIKE.finditer(str(text or "")))


# ------------------------------------------------------------- refusals --


class PressRefused(RuntimeError):
    """A press or some typing his hands do not make; the message says why."""


def card_refusal() -> str:
    return (f"that looks like a card number — payment details are {owner_name()}'s to type; "
            "tell them where it's needed")


def payment_refusal(label: Any, url: Optional[str] = None) -> str:
    return (f"“{str(label or '').strip()[:60]}” is a payment step — {owner_name()} does those themselves; "
            f"tell them it's ready{f' at {url}' if url else ''}")


def moving_refusal(label: Any, about: str = "") -> str:
    under = f" under “{about.strip()[:60]}”" if about else ""
    return (f"“{str(label or '').strip()[:60]}”{under} moves {owner_name()}'s money — they do that themselves; "
            "tell them what you would do and where")


def label_refusal(label: Any, url: Optional[str] = None) -> Optional[str]:
    """Why a control of this name isn't pressed, or None."""
    if moves_money(label):
        return moving_refusal(label)
    return payment_refusal(label, url) if names_payment(label) else None


# ---------------------------------------------------- before every press --

# What a press on an element would do, as the page says it: every name it has,
# and those of what lies at its middle, inside it or on top (``covered``). A
# field has none. ``aside``: it opens or shuts something, or sends a small form
# of its own (a promo code, an address for a newsletter).
JS_PRESSED = r"""((el) => {
  const flat = (s) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, 400);
  const names = (e) => [e.innerText, e.getAttribute('aria-label'), e.title,
    /^(submit|button|image|reset)$/.test(e.type || '') ? e.value || e.alt : '',
    ...String(e.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map((i) => (i && e.getRootNode().getElementById(i) || {}).textContent),
    ...[...e.querySelectorAll('img[alt]')].map((i) => i.alt)].map(flat).filter(Boolean);
  const FIELD = 'select, textarea, input:not([type=submit]):not([type=button]):not([type=image]):not([type=reset]),'
    + '[contenteditable=true], [role=radio], [role=checkbox], [role=switch], [role=option], [role=tab],'
    + '[role=menuitemradio], [role=combobox], [role=textbox], [role=searchbox]';
  const PRESS = 'button, a[href], [role=button], input[type=submit]';
  const aside = (e) => { if (e.matches('summary, [aria-expanded], [aria-haspopup], [aria-pressed]')) return true;
    for (let n = e.parentElement, up = 0; n && up < 4; n = n.parentElement, up += 1) {
      const held = [...n.querySelectorAll('input, select, textarea')].filter((i) => !/^(hidden|submit|button|image|reset)$/.test(i.type));
      if (!held.length) continue;
      const says = flat([held[0].name, held[0].id, held[0].placeholder, held[0].type, held[0].getAttribute('aria-label'), n.innerText].join(' '));
      return held.length === 1 && n.querySelectorAll(PRESS).length < 2 && says.length < 200
        && /promo|coupon|discount|voucher|gift|referral|newsletter|e-?mail|search/i.test(says)
        && !/[$€£]\s?\d|\b(visa|card|pay|total|order)\b/i.test(says.replace(/gift card/gi, '')); }
    return false; };
  const r = el.getBoundingClientRect(), top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  const holds = (a, n) => { for (n; n = n.assignedSlot || n.parentNode || n.host) if (n === a) return true; return false; };
  const inside = top && el !== top && holds(el, top) && top.closest(PRESS);
  const over = top && !holds(el, top) && !holds(top, el) ? top.closest(PRESS) : null;
  const at = el.closest('button, a[href], [role=button], [role=link], input, label') || el;
  const goes = (e) => e.matches('a[href]') && !/^(#|javascript:|$)/i.test(e.getAttribute('href').trim());
  if (!over && (el.matches(FIELD) || (at.tagName === 'LABEL' && at.control && at.control.matches(FIELD))))
    return {names: null};
  const all = [...names(el), ...(at !== el ? names(at) : []), ...(inside && inside !== el ? names(inside) : []), ...(over ? names(over) : [])];
  return {names: [...new Set(all)].slice(0, 8), link: goes(over || at), aside: !over && aside(at),
    covered: over ? names(over)[0] || 'something' : ''}; })"""

_JS_ABOUT = ("[location.href, document.title, ...[...document.querySelectorAll('h1, [role=dialog] h2, dialog h2')]"
             ".map((h) => h.innerText)].slice(0, 8)")

# What Enter (or the space bar) would press where the cursor is: the button it
# is on, or the one that sends its form. A form without one, or a field outside
# any, may do anything: a press without a name.
_JS_ENTER = r"""((space) => { const el = document.activeElement, pressed = """ + JS_PRESSED + r""";
  if (!el || el === document.body) return null;
  if (/^I?FRAME$/.test(el.tagName)) return {frame: true};
  const field = el.matches('input, select') && !/^(submit|button|image|reset)$/.test(el.type);
  if (el.matches('textarea, [contenteditable=true]') || (space && field)) return null;
  const first = !field ? (el.matches('button, a, input, [role]') || el.innerText.length < 200) && el
    : el.form && [...document.querySelectorAll('button, input')]
      .find((e) => e.form === el.form && /^(submit|image)$/.test(e.type) && !e.disabled);
  return first ? pressed(first) : {names: [], link: false}; })(%s)"""



def _in_chrome(page: Any) -> bool:
    from services import browser_hands as bh

    return isinstance(page, bh.ChromeTarget)


async def why_not(page: Any, facts: Any) -> Optional[str]:
    """Why his hands may not press this, or None. ``facts`` is what
    ``JS_PRESSED`` said of it; asked at the moment of every press. In his own
    browser nobody is signed in, so a link whose text only mentions paying (a
    headline) goes where it goes; the owner's Chrome, with their saved cards,
    is stricter."""
    names: Optional[List[str]] = facts.get("names") if isinstance(facts, dict) else None
    if names is None:
        return None
    from services import browser_frames
    from services.toolset.policy import is_messaging_page

    chrome, link = _in_chrome(page), bool(facts.get("link"))
    here: List[str] = []
    with contextlib.suppress(Exception):
        here = [str(s or "") for s in (await browser_frames.evaluate(page, _JS_ABOUT) or [])]
    url = here[0] if here else None
    for name in names:
        if link and not chrome and not (buys(name) or _PAYS.search(_button(name))):
            continue
        why = label_refusal(name, url)
        if why:
            return why
    if not chrome or link or facts.get("aside") or (names and _STEP.search(_button(names[0]))):
        return None
    about = next(filter(about_moving, here[1:]), "")
    if about and not is_messaging_page(url):
        return moving_refusal(names[0] if names else "this press", about)
    return None


async def why_not_enter(page: Any, key: str = "Enter") -> Optional[str]:
    """The same for a key that presses what the cursor is on, or sends the
    form it is in."""
    from services import browser_frames
    from services import browser_hands as bh

    key = bh.key_params(key)["key"]
    if key not in ("Enter", " "):
        return None
    script, facts = _JS_ENTER % json.dumps(key == " "), {"frame": True}
    with contextlib.suppress(Exception):
        facts = await browser_frames.evaluate(page, script)
    if isinstance(facts, dict) and facts.get("frame"):
        async for frame in browser_frames.documents(page, whole=True):
            with contextlib.suppress(Exception):     # not the one the cursor is in, or nobody can say
                if await browser_frames.evaluate(frame, "document.hasFocus()"):
                    facts = await browser_frames.evaluate(frame, script)
    if isinstance(facts, dict) and facts.get("frame"):
        return ("the page does not say what that key would press there: click the button itself"
                if _in_chrome(page) else None)
    return await why_not(page, facts)
