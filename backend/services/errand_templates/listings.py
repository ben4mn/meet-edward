#!/usr/bin/env python3
"""listings.py — one marketplace search, printed the same way every time.

  python3 ~/skills/errands/listings.py craigslist -q "ddr5 32gb" -q "32gb ddr5 kit" --max 90 \\
      --must ddr5 --not wtb --not "we buy" --area sfbay
  python3 ~/skills/errands/listings.py offerup -q "ddr5 32gb" --max 90 --near oakland --near "san jose"
  python3 ~/skills/errands/listings.py ebay -q "ddr5 32gb" --max 90
  python3 ~/skills/errands/listings.py craigslist --file page.html   (a page you saved; no fetch)

Prints one line per listing, `<site> <id> $<price> <url>` (`--titles` adds
` | <title> | <where>`), sorted by price then id and deduped across the
keyword variants — no timestamps, no counters, nothing that differs between
two runs over the same listings. A script job a pursuit owns wakes you only
when what it prints changes, so this wakes you when a listing appears, sells
(drops out) or changes price, and never for a run that found the same thing.
Nothing under the ceiling prints one stable line (a quiet run is never a
change, so an emptied search must still print). A bot check, an error page
or an HTTP 403/429 prints `<site>: blocked …` and exits 3; a dead network
prints `<site>: could not fetch (<error class>)` and exits 3.

Facebook Marketplace is not here: it needs the owner's login, so it goes through
`chrome`. Standard library only. Yours to copy and change.
"""
import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

SITES = ("craigslist", "offerup", "ebay")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
BLOCK_MARKERS = ("pardon our interruption", "are you a human", "verify you are human", "verify you're human",
                 "access denied", "error page | ebay", "unusual traffic", "security check")
EBAY_PLACEHOLDER = "123456"  # "Shop on eBay", first in every results list


class Blocked(Exception):
    pass


class FetchFailed(Exception):
    pass


# ------------------------------------------------------------- urls --

def search_url(site, query, max_price=None, area="sfbay", postal=None, miles=None):
    q = urllib.parse.quote_plus(query)
    top = None if max_price is None else _num(max_price)
    if site == "craigslist":
        url = f"https://{area}.craigslist.org/search/sss?query={q}"
        if top is not None:
            url += f"&max_price={top}"
        if postal:
            url += f"&postal={urllib.parse.quote_plus(str(postal))}"
        if miles:
            url += f"&search_distance={_num(miles)}"
        return url
    if site == "offerup":
        # OfferUp places the search by the caller's IP, not by a parameter.
        return f"https://offerup.com/search?q={q}" + (f"&PRICE_MAX={top}" if top is not None else "")
    if site == "ebay":
        return f"https://www.ebay.com/sch/i.html?_nkw={q}" + (f"&_udhi={top}" if top is not None else "") + "&_sop=15"
    raise ValueError(f"unknown site {site!r}")


def _num(v):
    f = float(v)
    return str(int(f)) if f == int(f) else f"{f:.2f}"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml",
                                               "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise Blocked(f"http {exc.code}") from exc
        raise FetchFailed(f"http {exc.code}") from exc
    except Exception as exc:  # noqa: BLE001 — the class name is the stable part
        raise FetchFailed(type(exc).__name__) from exc


# ---------------------------------------------------------- parsing --

def _text(fragment):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment or "")).split())


def price_of(raw):
    """The (lowest) dollar amount in a price string, or None."""
    m = re.search(r"\$?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", str(raw or ""))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_craigslist(page):
    """The no-JS result list Craigslist ships in every search page."""
    out = []
    for m in re.finditer(r'<li class="cl-static-search-result"[^>]*>(.*?)</li>', page, re.S):
        block = m.group(1)
        href = re.search(r'<a href="([^"]+)"', block)
        if not href:
            continue
        url = html.unescape(href.group(1)).split("?")[0].split("#")[0]
        lid = url.rstrip("/").rsplit("/", 1)[-1].replace(".html", "")
        title = re.search(r'<div class="title">(.*?)</div>', block, re.S)
        price = re.search(r'<div class="price">(.*?)</div>', block, re.S)
        where = re.search(r'<div class="location">(.*?)</div>', block, re.S)
        out.append({"id": lid, "url": url, "title": _text(title.group(1) if title else ""),
                    "price": price_of(_text(price.group(1))) if price else None,
                    "where": _text(where.group(1)) if where else ""})
    return out


def parse_offerup(page):
    """The listings in OfferUp's __NEXT_DATA__ (banners and alerts skipped)."""
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return []
    found = {}

    def walk(o):
        if isinstance(o, dict):
            lid = o.get("listingId")
            if lid and "title" in o and "price" in o and str(lid) not in found:
                found[str(lid)] = {"id": str(lid), "url": f"https://offerup.com/item/detail/{lid}",
                                   "title": " ".join(str(o.get("title") or "").split()),
                                   "price": price_of(o.get("price")),
                                   "where": str(o.get("locationName") or "")}
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    return list(found.values())


def parse_ebay(page):
    """eBay's result list, older ``s-item`` markup or newer ``s-card``."""
    out, seen = [], set()
    starts = [m.start() for m in re.finditer(r'<li[^>]*class="[^"]*\bs-(?:item|card)\b[^"]*"', page)]
    for i, start in enumerate(starts):
        block = page[start:starts[i + 1] if i + 1 < len(starts) else len(page)]
        link = re.search(r'href="https?://(?:www\.)?ebay\.com/itm/(?:[^"/?]*/)?(\d+)', block)
        if not link or link.group(1) == EBAY_PLACEHOLDER or link.group(1) in seen:
            continue
        lid = link.group(1)
        seen.add(lid)
        title = re.search(r'class="[^"]*\bs-(?:item|card)__title\b[^"]*"[^>]*>(.*?)</div>', block, re.S)
        price = re.search(r'class="[^"]*\bs-(?:item|card)__price\b[^"]*"[^>]*>(.*?)</span>', block, re.S)
        where = re.search(r'(?:from|Located in) ([^<]+)<', block)
        name = _text(title.group(1) if title else "")
        name = re.sub(r"^New Listing\s*", "", name)
        out.append({"id": lid, "url": f"https://www.ebay.com/itm/{lid}", "title": name,
                    "price": price_of(_text(price.group(1))) if price else None,
                    "where": where.group(1).strip() if where else ""})
    return out


PARSERS = {"craigslist": parse_craigslist, "offerup": parse_offerup, "ebay": parse_ebay}


def looks_blocked(page):
    low = (page or "").lower()
    return any(m in low for m in BLOCK_MARKERS)


# --------------------------------------------------------- the rules --

def keep(item, a):
    p = item.get("price")
    if a.max is not None and (p is None or p > a.max):
        return False
    if a.min is not None and (p is None or p < a.min):
        return False
    title = (item.get("title") or "").lower()
    if any(w.lower() not in title for w in a.must):
        return False
    if any(w.lower() in title for w in a.exclude):
        return False
    where = (item.get("where") or "").lower()
    if a.near and not any(n.lower() in where for n in a.near):
        return False
    return True


def money(p):
    if p is None:
        return "$?"
    return f"${int(p)}" if p == int(p) else f"${p:.2f}"


def line(site, item, titles):
    out = f"{site} {item['id']} {money(item.get('price'))} {item['url']}"
    if titles:
        out += f" | {item.get('title') or ''} | {item.get('where') or ''}"
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="listings.py", description="one marketplace search, deterministic output")
    ap.add_argument("site", choices=SITES)
    ap.add_argument("-q", "--query", action="append", default=[], help="a keyword variant (repeat)")
    ap.add_argument("--max", type=float, help="the ceiling: drop anything over it")
    ap.add_argument("--min", type=float, help="drop anything under it ($0/$1 placeholders)")
    ap.add_argument("--must", action="append", default=[], help="a word every title must have (repeat)")
    ap.add_argument("--not", dest="exclude", action="append", default=[], help="drop titles with it (repeat)")
    ap.add_argument("--near", action="append", default=[], help="keep only these towns (repeat)")
    ap.add_argument("--area", default="sfbay", help="craigslist site, its subdomain (sfbay, chicago, …)")
    ap.add_argument("--postal", help="craigslist: search around this zip")
    ap.add_argument("--miles", type=float, help="craigslist: within this many miles of --postal")
    ap.add_argument("--titles", action="store_true", help="add the title and the place")
    ap.add_argument("--file", action="append", default=[], help="parse a saved page instead of fetching (repeat)")
    a = ap.parse_args(argv)
    parse = PARSERS[a.site]
    pages, problems = [], []
    if a.file:
        for path in a.file:
            with open(path, encoding="utf-8", errors="replace") as f:
                pages.append(f.read())
    else:
        if not a.query:
            ap.error("give at least one -q (or --file)")
        for q in sorted(set(a.query)):
            try:
                pages.append(fetch(search_url(a.site, q, a.max, a.area, a.postal, a.miles)))
            except Blocked as exc:
                problems.append(f"{a.site}: blocked ({exc}) — use `browser` or another site")
            except FetchFailed as exc:
                problems.append(f"{a.site}: could not fetch ({exc})")
    items = {}
    for page in pages:
        got = parse(page)
        if not got and looks_blocked(page):
            problems.append(f"{a.site}: blocked (a bot check or an error page) — use `browser` or another site")
        for it in got:
            items.setdefault(it["id"], it)
    kept = sorted((it for it in items.values() if keep(it, a)),
                  key=lambda it: (it.get("price") if it.get("price") is not None else float("inf"), it["id"]))
    for it in kept:
        print(line(a.site, it, a.titles))
    for p in sorted(set(problems)):
        print(p)
    if not kept and not problems:
        what = ", ".join(f'"{q}"' for q in sorted(set(a.query))) or "the saved page"
        top = f" under {money(a.max)}" if a.max is not None else ""
        print(f"{a.site}: nothing{top} for {what}")
    return 3 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
