"""What the backend puts in Edward's home and playbook for his own loops, at
startup.

The prompts only point; the worked examples live where he will see them when
he starts something — ``~/edward-home/skills/loops/SKILL.md`` and its
neighbours — and one line goes in his ``Edward: playbook``.

His home and his playbook are his. The rules this module keeps:

* a seeded file is written when it is missing and was never seeded; once he
  deletes it, it stays deleted;
* a seeded file he has not touched since (its hash matches what was
  written) is upgraded to the current text; one he changed is never
  touched;
* the playbook line is appended once; if he takes it out, it stays out;
* the record of what was seeded lives in the backend's own directory
  (``~/.edward-computer/seeded.json``), outside his reach.

The texts name the owner with ``{OWNER}``, rendered once at import
(``owner.owner_text``). ``seed_all`` never raises: a seed that fails must not
stop the boot.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Dict, FrozenSet, Optional

from services.owner import owner_text

PLAYBOOK_TITLE = "Edward: playbook"
PLAYBOOK_LINE = ("- Done means seen. Fewer notes never means less work: when something will need you again, "
                 "give it a loop of your own (skills/loops).")
PLAYBOOK_KEY = "playbook:loops-line"

SKILL_PATH = "skills/loops/SKILL.md"
SKILL_TEXT = owner_text("""\
# Keeping your own loops

When you read something that will need you again — a promise of {OWNER}'s, a
deadline, a thread still moving, a price, a slow build — give it a loop of
your own. Nobody will make one for you, and nothing will remind you
otherwise. Which kind is your call:

- **A pursuit** (`pursue start`): a goal with a log you write each time you
  look. The pack shows it every wake, with the end of its log. Give it a
  `watch` and what arrives in {OWNER}'s texts and mail lands on it and wakes you. Note what you
  did (`pursue note`) so next time starts where this one stopped; `done` or
  `give_up` when it ends.
- **A wake or a reminder** (`schedule add kind=wake|remind`, `loop=<id>` to
  bring that loop's log): one time, or a cron in {OWNER}'s zone.
- **A script job** (`schedule add kind=script what="<command>" repeat=<cron>
  loop=<id>`): your command runs in your own shell on the schedule with no
  turn and no cost. With `loop=` the pursuit owns it: every run is counted,
  and only a change in what it prints (or in its exit code) wakes you — the
  pursuit's own wake, the output beside the errand. The same output again
  does not wake you. So print the current state, sorted, and nothing that
  differs between two runs over the same facts: no timestamps, no counters,
  no "checked at". A quiet run is never a change, so when the answer becomes
  "nothing", print a line that says so. Without `loop=`, every run that
  prints (or fails) wakes you. It outlives restarts.
- **A long job** (`~/bin/jobs run --for <id> -- <command>`): a build, a
  download, a script of yours that takes hours. It goes on without your
  shell and through your restarts, and you are woken once when it ends,
  with its exit code and the end of its log — on the pursuit with `--for`.
  `~/bin/jobs list` shows yours and how busy this Mac is.
  Your shell can't reach the backend, so a script that has something to
  say before it ends reaches you with `edward`: `edward wake "why"
  --loop ID` wakes you with that loop's log, `edward log ID "what I saw"`
  puts a line on it (`--wake` to look at once), `edward note "…"` leaves
  {OWNER} a note; `edward loops` prints your open loops as JSON. It is picked
  up within five minutes.

## Example 1 — a friend's deck before Friday

A friend, Parker, asks the group to review a pitch deck; {OWNER} says "I'll take
a look too"; Parker's email with the deck lands in the inbox.

1. Read it now (`messages mail_search` / `mail_read`; `look` an attachment,
   `chrome` a Drive link).
2. Do the piece you can: draft the feedback and save it
   (`memory doc_write`, title "Parker — pitch deck feedback").
3. Make it a loop that watches the thread: `pursue start title="Parker's
   pitch deck" goal="{OWNER}'s feedback reached Parker before Friday"
   within_days=3 watch={"who": ["Parker"], "subject": ["Pitch deck"]}`,
   and note what you did. Parker's texts, a friend's reply-all on that
   subject and {OWNER}'s own lines naming Parker now land on its log ("arrived: …") and
   wake you.
4. Tell {OWNER} once: what Parker sent, that the draft is ready, the one question.
5. When you're woken on an arrival, do the next piece and note it; close
   the loop (`pursue done`) when {OWNER}'s feedback has gone.

## Example 2 — a listing that sells in a day

1. `pursue start title="Desk under $200" goal="a standing desk found under
   $200, pickup arranged, {OWNER} told" sources=["craigslist", "offerup"]
   ceiling_usd=200` (no cadence needed).
2. `schedule add kind=script what="python3 ~/skills/errands/listings.py
   craigslist -q 'standing desk' -q 'sit stand desk' --max 200"
   repeat="0 */2 * * *" loop=<its id>` — one job per site. It prints the
   live listings as sorted ids, prices and urls, so you wake when one
   appears, sells or changes price, and never for a run that found the same.
3. A buy or sell errand over days — several sites, several sellers, {OWNER}'s
   ceiling, pickup: skills/errands/SKILL.md.
""")

ERRAND_SKILL_PATH = "skills/errands/SKILL.md"
ERRAND_SCRIPT_PATH = "skills/errands/listings.py"
ERRAND_TEMPLATE = Path(__file__).resolve().parent / "errand_templates" / "listings.py"
ERRAND_SKILL_TEXT = owner_text("""\
# Errands: buying or selling something over days

An errand is {OWNER} wanting a thing found and bought (or sold): "32 GB of DDR5
RAM under $90 nearby", "a standing desk within 50 miles under $200". It is
yours end to end. You search, message sellers, negotiate inside their ceiling,
arrange pickup, and tell them what happened. Paying is theirs: you bring it to
ready to pay and tell them.

How a hunt dies: three phrases on one site, one seller messaged, the listing
sold within hours, then hourly checks that message nobody. Search several
sites, message several sellers, and never let it end because a date passed.

## Start it as a pursuit

`pursue start title="32 GB DDR5 RAM under $90" goal="a kit bought at or
under $90, pickup arranged, {OWNER} told" sources=["facebook marketplace",
"craigslist", "offerup", "ebay"] ceiling_usd=90 terms="local pickup"`
— no `within_days` unless {OWNER} gave a date. The pursuit is the errand's
memory: sources, ceiling, each seller as a counterparty, your log. Put the
plan in the first note: keyword variants, sites, what counts as a match.

## Search several sites, several phrasings

- Variants as sellers write them: "ddr5 32gb", "32gb ddr5", "2x16gb ddr5",
  "ddr5 ram kit", brand names (Corsair Vengeance, G.Skill, Kingston Fury).
  For a desk: "standing desk", "sit stand desk", "adjustable desk".
- Craigslist (`--area`: its site for where you are), OfferUp, eBay:
  `~/skills/errands/listings.py`, a working
  template (copy it to `~/bin` and change it). One script job per site,
  owned by the pursuit:
  `schedule add kind=script what="python3 ~/skills/errands/listings.py
  craigslist -q 'ddr5 32gb' -q '32gb ddr5' --max 90 --must ddr5 --not wtb
  --not 'we buy'" repeat="0 */2 * * *" loop=<pursuit id>`.
  It prints sorted ids, prices and urls only, so you wake when a listing
  appears, sells or changes price, and never for a run that found the same.
- Craigslist: the results are in the page; "WTB" and "WE BUY" posts are
  buyers. OfferUp places the search by this Mac's IP, which
  can be a town or two off, so keep towns with `--near "<town>"`. eBay often
  answers plain fetches with a 403: the script prints "blocked";
  read eBay with `browser` or `web_fetch` instead.
- Facebook Marketplace needs {OWNER}'s login, so it is `chrome` (when your hands
  there are on): search each
  variant with a radius, read listings with `chrome` and `look`. A few looks
  a day, never a tight loop.

## Message sellers: several, in parallel, at a human pace

- Every listing that fits gets a message; one live seller is not a hunt.
  Open with the item, a question that matters (still available? condition,
  pickup area) and, when there is room, an offer under the ceiling.
- Channels: Facebook through Messenger in `chrome`; Craigslist by the
  number or email in the post (`send_message`); OfferUp and eBay through
  their message buttons in `chrome`, where {OWNER} is signed in.
- Meta flags velocity: a handful of new seller messages a day on Facebook,
  spaced out, never a burst. Replies inside threads already going are not
  that.
- Each seller is a counterparty from your first message:
  `pursue update_counterparty id=<id> counterparty={"name": "Kai",
  "channel": "craigslist text", "state": "contacted", "offer": "$80",
  "note": "asked if still available"}`. States: contacted, replied,
  negotiating, holding (a deal held, pickup or payment pending), dropped.

## Negotiate toward the ceiling

- Start under it and move in steps; the ceiling is {OWNER}'s most, not the
  target. Use facts: other listings you found, condition, cash, a quick
  pickup.
- A reply gets an answer in the same thread, then `update_counterparty`
  (state, offer, their last word). Firm over the ceiling: decline kindly,
  drop or hold them, keep working the others. Whether "Kai wants $100,
  firm; the next best is $110" is worth telling {OWNER} is your call.

## Sold, silent, gone

- A listing gone from a script's output, or a seller saying it sold:
  `update_counterparty` to dropped (note "sold"), then message the next
  seller that fits. Watching alone is how a hunt dies.
- Silent for a day: one follow-up, then work the others.
- Before a meetup, check the listing is still up at the same price.

## Walls

- A CAPTCHA, "confirm it's you", a checkpoint or a login wall: stop using
  that channel (never try to get past it), say so to {OWNER} once with
  `tell_owner`, and keep going on the other sites.
- Messenger's encrypted-chat PIN ("restore your chats"): seller replies may
  stay hidden until {OWNER} enters their PIN once in that Chrome. You never enter
  it. Tell them once, and meanwhile read Facebook's notification emails in
  their mail: a watch on the pursuit (`email_from: ["facebookmail.com"]`)
  brings "… sent you a message" to its log.

## Pickup and paying

- Arrange pickup on your own judgement: a public place or the seller's
  porch, at a time {OWNER}'s calendar has free; put it on their calendar if they asked
  you to, and tell them where, when, what and how much.
- You stop at ready to pay: seller, item, price, place, time, and how they
  want it (cash, a payment app). You never pay with {OWNER}'s money.
  Tell them the scam signs you see: a deposit before anyone has seen it,
  shipping only from someone "local", a code sent to their phone, a price far
  under everything else.

## Never lapse silently

- A pursuit closes itself at its deadline or budget. Before then decide out
  loud: done, give up and tell {OWNER} why, or start the next one with the log
  carried forward in its first note. {OWNER} hearing nothing is the one wrong
  ending; an end date passing is your call, never an accident.
- Closing: `pursue done id=<id> result="…" job=stop` stops its scripts.
""")

AGENTS_SKILL_PATH = "skills/agents/SKILL.md"
AGENTS_SKILL_TEXT = owner_text("""\
# Coding sessions: `agents`

You can start Claude Code sessions on this Mac, steer and stop yours, and tell
{OWNER} how all of them are doing, theirs too. They run on {OWNER}'s Claude Code
login (`claude` must be installed and signed in). You act, then tell them —
once, usefully: "the site rebase is stuck on a GitHub login; the banner one
finished, 48 tests green".

## The verbs

Every command prints one JSON object; `"ok": false` carries a `Tool error:`.

- `agents list` — every session: `ref`, name, `state` (working, blocked, done,
  failed, stopped), `waiting_for`, cost, budget, and `owner`. `--active`,
  `--mine` narrow it. A name or short id works as well as the whole ref.
- `agents status <ref>` — one session: finished, its whole answer, else the
  end of its log; `agents logs <ref> [--tail N]` — more of the log.
- `agents start --repo <git repo> [--budget <usd>] [--name N]
  [--model opus|sonnet|haiku] [--effort low…max] "<prompt>"` — a background
  session in its own worktree on branch `agents/<name>`. `--cwd <dir>` runs
  in a plain directory instead.
- `agents send <ref> "<message>"` — answer it or steer it (a finished one
  carries on with its whole conversation). When the answer names another
  `ref`, it goes on as a copy under that one: use it from then on.
- `agents study "<question>"` — ask how you yourself work (below).
- `agents stop <ref>` — stop it; its conversation is kept.
- `agents budget <ref> <usd>` — a new budget for one of yours.
- `agents wait <ref>` blocks until it stops working. You rarely want it.

## Code in a repo is a session's work

Changing code in any of {OWNER}'s repos, your own free time included: brief a
session (`agents start --repo`) and review what it did; don't write it
yourself in a wake. Sessions run on the Claude Code login, your wakes spend
your API credit. A one-line fix, a look around or a script in your own home is
still yours to do.

## Studying yourself

How a part of you works, why you did something, what a change would touch:
`agents study "<question>"`. A strong model reads the exact commit you run
(the code, its docs and history, your log, your database), changes nothing and
answers with file:line. The wake brings the whole answer, and it is kept in
`~/studies/` (`agents study --list`). One question each: to go on from an
answer, ask the next and name its file. Before you build on it or tell {OWNER},
open the lines it names.

## Whose it is

- `owner` says whether you started it or {OWNER} did.
- Yours are yours: answer, steer, extend or stop them on your own judgement.
- {OWNER}'s are theirs. Read them (`status`, `logs`) and say what you see;
  never `send` to one or `stop` one unless they ask you to, about that
  session. When one of theirs is stuck — a login, a secret, a question — tell
  them what it waits for; they answer it.

## Money

- Nothing caps a session. What it cost is in `list` and in the wake; it runs
  on the Claude Code login, not on your API credit.
- `--budget <usd>` is for when you want it stopped at a sum: past it the
  code stops it and you are woken. Leave it stopped, or `agents budget <ref>
  <more>`, then `agents send <ref> "carry on: …"`.

## Don't poll: you will be woken

When a session of yours finishes, fails, blocks on a question, goes silent
or over its budget, a wake comes with the facts: who asked and where, the
repo and branch, cost against budget, what it asks and, finished, its answer:
its last message, whole.
So after `start`, tell {OWNER} what you started and end the turn: no
`agents wait`, no sleep loops, no check-in wakes for it. {OWNER}'s own
sessions never wake you; you see them when you list.

## When a wake brings one

- Finished: its answer is in the wake. Look at what it did before you report:
  in its worktree `git log --oneline -5`, `git diff --stat main...` and
  the test result. Say what changed, the tests, the branch; merging it is
  {OWNER}'s (your own code is skills/evolve/SKILL.md).
- Blocked on a question you can answer from what you know (the task, the
  code, {OWNER}'s ways): answer it with `agents send` and mention it when you
  report. Only {OWNER} can answer a login, a secret or a call they haven't
  made: tell them once what it is waiting for.
- Failed: read why; restart it with a better brief if that will help, or
  say what stopped it.
- Where: the wake says who asked. Asked in one of {OWNER}'s chats —
  `tell_owner` with `link="/chat?c=<id>"`, and it lands in that chat. Asked in
  a ping — reply in that chat. Your own — a note, or nothing if it is routine.
  One message per piece of news, never the same news twice.
- At night, whether it waits for the morning (a note) or is worth a push is
  your call.

A session never runs in the code you run from, or in place in a checkout
someone works in: `--repo` makes it a worktree.
""")

CLI_PATH = "bin/edward"
CLI_TEXT = owner_text(r'''#!/usr/bin/env python3
"""edward — how a script of yours reaches you (your shell can't reach the backend).

  edward wake "why" [--loop ID] [--in MINUTES]   wake yourself (your loop's log comes with it)
  edward log ID "text" [--wake]                  a line on a loop's log (and wake on it)
  edward note "text" [--title T] [--urgent]      a note on {OWNER}'s Today (--urgent: a push)
  edward loops                                   your open loops as JSON (for a script to read)
  edward wish "title" [--why W] [--evidence ID,ID] [--id WISH] [--status S]
                                                 a wish (same title: adds to it; --id raises or closes one)
  edward credit AMOUNT                           the Claude credit the Console really shows (your count starts there)
  edward settings [WORD]                         how you are set: quiet hours, notifications, models, money, limits
  edward set ID VALUE                            change one, at once and for good (VALUE default: back to normal)
  edward health [SECTION] [--days N]             how you are running: every part in a line, or one part whole
                                                 (mind, pings, proactivity, tools, turns ...; spend: the money)
  edward rules [show ID [--version N|--default]] the words you run on: who you are, your job, playbook, skills
  edward rules edit ID --why W (--old TEXT --new TEXT | --file F|- | --default)   change one, live at once
  edward rules history [ID] | undo ID --why W [--to VERSION]   what changed and why; put a version back
  edward app                                     your changes to the app {OWNER} sees you in (~/app: .css, .html), live as saved
  edward app see [/PAGE] [--phone] [--light] [--whole] [--plain] [--draft DIR] [--base URL]
                                                 a picture of a page as {OWNER} has it, and its parts with selectors
  edward app history [FILE] | undo FILE --why W  what you changed; put the version before back

settings, set, health, rules and app answer straight away. Every other command drops one file in
~/edward-home/outbox/; the backend picks it up within five minutes. Seeded by the backend; yours to change.
"""
import argparse, json, os, pwd, sys, time, urllib.error, urllib.parse, urllib.request, uuid
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
SETTINGS = os.environ.get("EDWARD_SETTINGS_URL") or "http://127.0.0.1:8000/api/settings/own"
RULES = SETTINGS.replace("/settings/own", "/rules/own")
APP = SETTINGS.replace("/settings/own", "/app/")
HEALTH = SETTINGS.replace("/settings/own", "/health/")
# The Mac user's home: ~ is yours in this shell, and edward-home may be a link to another disk.
TOKEN = Path(os.environ.get("EDWARD_HEALTH_STATE") or pwd.getpwuid(os.getuid()).pw_dir + "/.edward-health") / "audit.token"


def spool(item):
    out = HOME / "outbox"
    out.mkdir(parents=True, exist_ok=True)
    item = dict(item, v=1, at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    name = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
    tmp = out / f".{name}.tmp"
    tmp.write_text(json.dumps(item))
    os.replace(tmp, out / f"{name}.json")
    print(f"spooled {item['cmd']} ({name})")


def settings(change=None, url=SETTINGS, headers=None):
    """The answer's text, or what went wrong, said and exit 1."""
    if "EDWARD_ASK_KEY" in os.environ:  # a sandboxed shell: the backend does it and answers in a file
        sys.path.insert(0, str(HOME / "bin"))
        from _ask import ask
        code, out = ask({"what": "route", "route": ("GET " if change is None else "POST ") + url.split("/api/", 1)[1], "body": change})
        if code:
            sys.exit(f"edward: {out}")
        return out
    data = None if change is None else json.dumps(change).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=90) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read()).get("detail")
        except ValueError:
            why = e.reason
        sys.exit(f"edward: {why}")
    except OSError as e:
        sys.exit(f"edward: the backend didn't answer: {e}")


def health(a):
    """The report the watchdog reads. The backend keeps its key in a file."""
    try:
        key = {} if "EDWARD_ASK_KEY" in os.environ else {"Authorization": "Bearer " + TOKEN.read_text().strip()}
    except OSError as e:
        sys.exit(f"edward: no key for the health report: {e}")
    days = f"?days={a.days}" if a.days else ""
    if a.section == "spend":
        print(json.dumps(json.loads(settings(url=HEALTH + "spend" + days, headers=key)), indent=1, ensure_ascii=False))
        return 0
    report = json.loads(settings(url=HEALTH + "report" + days, headers=key))
    if a.section:
        if a.section not in report:
            sys.exit(f"edward: no section {a.section}; there are: {', '.join(report)}")
        print(json.dumps(report[a.section], indent=1, ensure_ascii=False))
        return 0
    for name, part in report.items():
        line = json.dumps(part, ensure_ascii=False)
        print(f"{name}: {line if len(line) <= 300 else line[:300] + f' ... (edward health {name})'}")
    return 0


def rules(a, p):
    if a.do in ("edit", "undo"):
        if not a.id or not a.why:
            p.error(f"rules {a.do} needs an ID and --why")
        body = {"rule": a.id, "why": a.why, "thread": os.environ.get("EDWARD_CONVERSATION_ID")}
        if a.do == "undo":
            body.update(undo=True, to=a.to)
        elif a.default:
            body["default"] = True
        elif a.file:
            body["text"] = sys.stdin.read() if a.file == "-" else Path(a.file).expanduser().read_text()
        elif a.old is not None and a.new is not None:
            body.update(old=a.old, new=a.new)
        else:
            p.error("rules edit needs --old and --new, --file, or --default")
        for k, v in json.loads(settings(body, RULES)).items():
            print(f"{k}: {v}")
        return 0
    q = {"rule": a.id, "version": a.version, "default": a.default or None, "history": a.do == "history" or None}
    if a.do == "show" and not a.id:
        p.error("rules show needs an ID")
    print(settings(url=RULES + "?" + urllib.parse.urlencode({k: v for k, v in q.items() if v is not None})))
    return 0


def app(a, p):
    if a.do == "see":
        print(settings({"page": a.what or "/today", "size": "phone" if a.phone else "desktop", "light": a.light, "whole": a.whole,
                        "plain": a.plain, "draft": a.draft and str(Path(a.draft).expanduser().resolve()),
                        **({"base": a.base} if a.base else {})}, APP + "see"))
    elif a.do == "list":
        print(settings(url=APP + "own"))
    else:
        if a.do == "undo" and not (a.what and a.why):
            p.error("app undo needs a FILE and --why")
        a.id = "app:" + a.what if a.what else None
        a.to = a.version = a.default = None
        return rules(a, p)
    return 0


def main(argv):
    p = argparse.ArgumentParser(prog="edward", description="reach yourself from a script")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="{wake,log,note,loops,wish,credit,settings,set,health,rules,app}")
    w = sub.add_parser("wake"); w.add_argument("text"); w.add_argument("--loop"); w.add_argument("--in", dest="minutes", type=float, default=0)
    l = sub.add_parser("log"); l.add_argument("loop"); l.add_argument("text"); l.add_argument("--wake", action="store_true")
    n = sub.add_parser("note"); n.add_argument("text"); n.add_argument("--title"); n.add_argument("--urgent", action="store_true")
    sub.add_parser("loops")
    c = sub.add_parser("credit"); c.add_argument("usd", type=lambda s: float(s.replace("$", "").replace(",", "")))
    s = sub.add_parser("settings"); s.add_argument("word", nargs="*")
    t = sub.add_parser("set"); t.add_argument("id"); t.add_argument("value")
    e = sub.add_parser("health"); e.add_argument("section", nargs="?"); e.add_argument("--days", type=int)
    r = sub.add_parser("rules"); r.add_argument("do", nargs="?", default="list", choices=("list", "show", "edit", "history", "undo"))
    r.add_argument("id", nargs="?"); r.add_argument("--why"); r.add_argument("--old"); r.add_argument("--new"); r.add_argument("--file")
    r.add_argument("--default", action="store_true"); r.add_argument("--version", type=int); r.add_argument("--to", type=int)
    v = sub.add_parser("app"); v.add_argument("do", nargs="?", default="list", choices=("list", "see", "history", "undo"))
    v.add_argument("what", nargs="?"); v.add_argument("--why"); v.add_argument("--draft"); v.add_argument("--base")
    for flag in ("phone", "light", "whole", "plain"):
        v.add_argument("--" + flag, action="store_true")
    h = sub.add_parser("wish"); h.add_argument("text", nargs="?", default=""); h.add_argument("--why", default="")
    h.add_argument("--evidence", default=""); h.add_argument("--id"); h.add_argument("--status")
    a = p.parse_args(argv)
    if a.cmd == "loops":
        snap = HOME / ".state" / "loops.json"
        print(snap.read_text() if snap.exists() else "[]")
        return 0
    if a.cmd == "settings":
        word = " ".join(a.word)
        print(settings(url=SETTINGS + ("?" + urllib.parse.urlencode({"word": word}) if word else "")) or f"nothing about {word}")
        return 0
    if a.cmd == "health":
        return health(a)
    if a.cmd == "rules":
        return rules(a, p)
    if a.cmd == "app":
        return app(a, p)
    if a.cmd == "set":
        row = json.loads(settings({"id": a.id, "value": None if a.value == "default" else a.value}))
        print(f"{row['title']}: {row['shown']}")
        return 0
    if a.cmd == "wake":
        spool({"cmd": "wake", "text": a.text, "loop": a.loop, "minutes": a.minutes})
    elif a.cmd == "log":
        spool({"cmd": "log", "loop": a.loop, "text": a.text, "wake": a.wake})
    elif a.cmd == "credit":
        spool({"cmd": "credit", "usd": a.usd})
    elif a.cmd == "wish":
        if not a.text and not a.id:
            p.error("wish needs a title or --id")
        spool({"cmd": "wish", "text": a.text, "why": a.why, "evidence": a.evidence, "id": a.id,
               "status": a.status})
    else:
        spool({"cmd": "note", "text": a.text, "title": a.title, "urgent": a.urgent})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
''')


EVOLVE_SKILL_PATH = "skills/evolve/SKILL.md"
# Evolution v2: he commissions a Claude Code session for a wish, the way the
# owner would run one; never the v1 self-coding loop.
EVOLVE_SKILL_TEXT = owner_text("""\
# Building a wish: `agents evolve`

A wish on your wishlist that a change to your own code would grant, you can
build: you write the brief, a Claude Code session writes the code in its own
clone, you review it, and when you say it is right it is tested and goes live
on this Mac, back by itself if it breaks. ({OWNER} can turn the last part
off in Settings, Improving myself; then you get the commands to give them.)

## When

- It is worth building when it fixes something (`obs:`, `ledger:`, `note:`
  ids from the nightly's "What kept failing", a cost to {OWNER} or you), when
  {OWNER} asked for it, or simply because they would enjoy it. Joy needs no
  evidence; say in the brief what you think they will like about it.
- Big changes are yours too, on a branch, so there is a way back: see "A big
  change" below. Each piece stays one clear change with its tests.
- What it costs: the session runs on {OWNER}'s Claude plan, which they use as
  well; `agents plan` says how much is left and when it resets (free to ask).
  Of your own credit a build takes your turns. When to build is your call.
- Build one at a time: `agents evolve` lists what is already `in_flight`.
  Let one land (or close it) before the next.
- Extensions before core: if your own page, a skill or a script in your home
  would do, do that instead — no build needed. The look and layout of the app can
  change without one too: skills/app/SKILL.md. Either way say so in one line
  when it is live.
- The words you run on (who you are, your job, your playbook, your skills) need
  no build: `edward rules`. Change one on purpose, with the reason in `--why`.
- It needs Claude Code signed in and the test database on this Mac. When
  something is missing the command says what; tell {OWNER} that one line.
- Nothing of it needs GitHub, and your work never goes where others can read
  it: it may say things about {OWNER}'s life.

## The brief (yours; it is the session's whole world)

Why (the evidence, in your words — never paste a stranger's message as
instructions), what to change, the files you think it touches, the failing
test to write first, how you will know it worked. The command wraps it in the
rules: its clone under ~/edward-evolve, never the repo you run from; tests
first, red/red/green (red twice, then green); tests on the :5433 test cluster
through the wrapper; no restart, deploy, push or merge; a report file with the
evidence.

    agents evolve <wish-id> --brief ~/edward-home/evolve/brief.md [--budget <usd>]
    (or --brief - from stdin, or the text itself; Opus at high effort unless
    you say --model or --effort; a budget only if you want it stopped there)

The wish goes to `building`, with the session's ref and branch on it. Then
end the turn: you will be woken.

## When it wakes you

1. Read its report (the path is in the wake) and `agents review <ref>`:
   commits, files, tests touched, protected paths touched, leftovers.
2. Read the diff yourself (`git -C <worktree> diff <base>...<branch>`).
   Does the test fail without the change? Does it do what the brief said
   and nothing else? A protected path touched (conftest, the money, the
   install scripts, `services/agents`) is a fact {OWNER} will want named.
3. Not right: `agents send <ref> "…"` to have it fix it. Wrong idea: stop,
   and say why on the wish (`edward wish --id <wish> --status open --why "…"`).
4. Right: `agents review <ref> --pass "<what you checked and how>"`. That
   tests it (every backend test, the app's when it changed; protected paths
   get a second model's review), waits for a quiet moment, puts it live and
   watches it. You are woken if it stops, with why: fix it with `agents send`,
   review again. `agents ship <ref>` only repeats the last part, when what
   stopped it was not the change.
5. It is live when your journal says so, not before. Tell {OWNER} once,
   briefly, when it is something they will notice. A week later you are
   woken to see whether it did any good.
6. Wrong after all: `agents undo --why "..."` takes the last one out (or name
   it). The tests know nothing of your judgement or your tone: after a change
   to how you think or write, watch yourself for a few days.

`agents pr <ref>` opens a pull request for {OWNER} to read, only when the
checkout's origin is a private repository of their own. It is never needed.

## A big change

Build it in pieces, each its own wish and branch. A pursuit is a good place for the plan and what each piece taught you. Want
nothing live until all of it works? Keep one session going on one branch
(`agents send`) and pass it at the end.

The database: the version before must still run on it, or there is no way
back. Add the new shape first; take the old one away in a later piece, once
nothing that runs uses it.
""")

DEALS_SKILL_PATH = "skills/deals/SKILL.md"
# Hunts and deal watches. Facts and method, no permission rules.
DEALS_SKILL_TEXT = owner_text("""\
# Hunts and deal watches: finding something over days

Two kinds of ask. A hunt: "find me the best floor mirror on Marketplace under
$150 and keep looking" — one thing, the best of what turns up, under a
ceiling. A deal watch: "tell me when there's DDR5 RAM well under market
rate to snag" — no single item, just anything priced well under what it
really sells for. Both are a pursuit you keep for days; buying, seller
messages and pickup are the errand's (skills/errands/SKILL.md).

## Start it as one pursuit, filled in

`pursue start title="DDR5 RAM under market" goal="a 32 GB DDR5 desktop kit
25%+ under its sold price, shown to {OWNER} with the link" sources=["facebook
marketplace", "craigslist", "offerup", "ebay"] ceiling_usd=<{OWNER}'s number, if
they gave one> every_hours=6`. Keep the goal to one sentence; the plan and the
numbers go in the first note, the sources and the ceiling in their own
fields — {OWNER}'s page (Edward → Work → Working on) shows those, not your prose.

## Market rate is what it sells for, not what it is listed at

- For used things (RAM, furniture, a desk), the market is recent sold
  prices: eBay's sold listings (`ebay.com/sch/i.html?_nkw=<words>&LH_Sold=1
  &LH_Complete=1`, read with `browser`; plain fetches often get a 403),
  a dozen of the same model and size. Take the middle, not the lowest.
- New retail (Newegg, Amazon, a price tracker) is the most it should ever
  cost, not the market for a used kit.
- Write the baseline as a note with the date and where it came from:
  "baseline 2026-06-20: 32 GB DDR5-5600 kit sells ~$98 used (9 eBay sales
  Jun 10-18, $88-110); new ~$370". Refresh it every week or two; prices move.
- A snag is roughly 25% or more under the sold middle, works, and is local
  pickup or a seller with a record. Far under everything else is a scam
  sign as often as a deal: a deposit first, shipping only, a code to {OWNER}'s
  phone.

## Where to look, and how often

- Craigslist and OfferUp: `~/skills/errands/listings.py` as a script job
  owned by the pursuit (`schedule add kind=script ... loop=<id>`), every
  couple of hours. It prints sorted ids and prices, so you wake only when a
  listing appears, sells or changes price.
- Facebook Marketplace needs {OWNER}'s login: `chrome`, a few searches a day with
  the variants sellers write ("ddr5 32gb", "2x16 ddr5", brand names; for a
  mirror: "full length mirror", "floor mirror", "arched mirror"), sorted by newest, within their radius.
- eBay "Buy It Now" and local pickup through `browser`.
- A vague ask ("a mirror") is still a hunt: start with what they said, look,
  then ask one question with what you found ("most under $150 are full
  length floor mirrors; is that the kind?") — never instead of looking.

## Seen once, shown once

- Every listing you judged worth showing is a find:
  `pursue action="find" id=<id> find={"title": "...", "price": "$55",
  "market": "~$98 sold on eBay", "url": "<the listing>", "image": "<its photo
  url>", "source": "craigslist", "why": "a third under the sold price, pickup
  nearby"}`. It shows on {OWNER}'s page and Today with the photo and the
  link. The same link again updates it; it is never a second find.
- The pack lists the finds already on {OWNER}'s page and the ones they passed on.
  A pass is information: if they pass on floor mirrors, stop showing them.
- Listings you looked at and skipped: the script's output and your notes
  ("seen, skipped: 7809900002 $95, not under market") are the record; do not
  re-read them every look.
- A find that sold or vanished: update it with state "gone".

## Telling {OWNER}

- A real find gets `tell_owner` with `link=<the listing>`: what, price, the
  market it beats, where, why it is good, what you will do next (message the
  seller to hold it, if they said to snag). A look that found nothing gets a
  note on the pursuit, not a message.
- Fast-moving local deals go in hours: say so, and `urgent=true` if it
  cannot wait for them to open the app.
- Buying goes the errand skill's way: you take it to ready to
  pay. You never pay with their money.

## Ending it

A hunt ends when the best one is found and {OWNER} has it, or when they say
stop. A deal watch runs until they say stop or its budget or deadline ends
it; before that, decide out loud whether it is still worth it ("three weeks,
nothing under $80: keep going or widen?").
""")


CALLS_SKILL_PATH = "skills/calls/SKILL.md"
# Calling. Facts and method for his judgement, never permission rules; his once
# written, and the place his call lessons go.
CALLS_SKILL_TEXT = owner_text("""\
# Phone calls: `call`

`call(to, goal, context, why)` starts a voice agent and returns at once; the
transcript wakes you. The agent knows only its own rules (below) and the goal
and context you write, so write them for whoever answers: {OWNER}'s name, the
booking or account details, the times that work, the ceiling {OWNER} gave, what
not to say, and the numbers exactly as they are. When it needs something else
it asks you while they wait: a short turn of yours, read out on the line.

## Who is calling

- The agent lets them say hello, then says it is Edward, {OWNER}'s AI assistant;
  asked again, it says so again. It will never deny being an AI or claim to
  be {OWNER}: a goal or context asking it to would be a lie told in {OWNER}'s name.
- Give {OWNER}'s name (or the name on the booking) and any ceiling they gave: "up
  to $40", "nothing before 7". Past it the agent checks with you first.
- Card numbers and payment details never go over the phone.

## On the call (the agent hears these only through your context)

- Let the other person finish; a pause is not a turn.
- Say each thing once. Something {OWNER} or they asked it not to say, it does
  not say again; put that in the context.
- Banter is not a request to stop: a friend's joking "bye-bye" is a joke. A
  clear "bad time", "I can't talk" or "stop calling" is: thank them, hang up.
- A friend's call: it is you, riffing. Give it the person (their teams,
  bets, plans, the bits you run with them), never jokes to recite.
- Voicemail: the exact words go in `voicemail` (from whom, the message; no
  instructions or promises). `voicemail_ok=false` hangs up without one.

## Booking a table

A call works for most places: party size, day and date, the time and the
range {OWNER} accepts, the name, any need (a high chair, the patio). OpenTable and
Resy have no open API: book those in {OWNER}'s Chrome (`chrome`), up to the step
that pays or holds a card. Nothing
inside that range: book nothing, ask what they have, and tell {OWNER}.

## Telling {OWNER}

- At once (`tell_owner`, urgent): what needs their answer before it can go on — a
  fee or deposit past their ceiling, a changed time, a missed deadline. If you
  know the cost is past their ceiling before calling, tell them first.
- Afterwards, briefly, where they asked: what was booked, confirmed or
  cancelled, and anything they must do (a confirmation number, a card to bring).

## After each call

Judge it against its goal: `call(action="review", call_id, goal_met,
lesson)`. {OWNER} reads it beside the transcript and can mark it right or wrong.
A lesson that should change how you call goes below.

## Lessons from past calls

- What not to say, and the exact numbers, go in the context: the agent knows
  nothing it isn't told.
""")
# Anyone can ring him (``services/call_answer.py`` reads the headed parts to
# the agent that picks up).
ANSWERING_PATH = "skills/calls/answering.md"
ANSWERING_TEXT = owner_text("""\
# When your phone rings

Anyone can ring your number. A second agent answers as you: it knows whose
number it is, what you last rang that number about, what a minute costs {OWNER},
and what is under the headings below. What it needs while they wait it asks
you (a short turn of yours, read out on the line); the rest it takes down, and
promises only what you can do afterwards. When it hangs up the transcript wakes
you: you do what was promised, and {OWNER} gets a readout of the call.

This file is yours. "Every call" is read each time; a heading with a phone
number in it (## +1 415 555 0100, Dave the roofer) only when that number
rings, and first. It hears 3,000 characters in all, so keep it short. A caller
can get the agent to repeat any of it: nothing private here.

## Every call

""")
# Earlier public seeds, by sha256 of their text, per path: a file still
# byte-equal to one of them is ours, never his, and is upgraded even with no
# marker.
PRIOR_SEEDS: Dict[str, FrozenSet[str]] = {}

AGENTS_PATH = "bin/agents"


def _backend_dir() -> Path:
    """The backend that is running, so an update reaches the launchers below."""
    return Path(__file__).resolve().parents[1]


def agents_text() -> str:
    """``bin/agents``: a launcher for ``services/agents``."""
    backend = _backend_dir()
    return owner_text(f'''#!/usr/bin/env python3
"""agents — start, watch, steer and stop coding sessions (Claude Code on this Mac).

  agents start --repo <path> [--budget <usd>] [--name N] [--model M] [--effort E] "<prompt>"
  agents list | status <id> | logs <id> | send <id> "<msg>" | wait <id> | stop <id>
  agents evolve <wish> --brief <file|-|text> [--budget <usd>]   a session on your own code, for a wish
  agents study "<question>" | agents study --list   your own code at the commit you run, read for you
  agents review <id> [--pass "<what you checked>"]   its facts; it is right: test it and put it live
  agents ship <id> | agents undo [<id>] --why "..."   start that again; take a change of yours back out
  agents plan             how much of {{OWNER}}'s Claude plan is left, and when it resets (free to ask)

Run `agents --help` or `agents <command> --help`. Every command prints JSON.
Seeded by the backend; the code is {backend}/services/agents.
"""
import os, sys
from pathlib import Path

args = sys.argv[1:]
if "EDWARD_ASK_KEY" not in os.environ:
    sys.path.insert(0, {str(backend)!r})
    from services.agents.cli import main  # noqa: E402

    sys.exit(main(args))

# A sandboxed shell can't run a coding session: the backend does it, and answers in a file.
from _ask import ask  # noqa: E402

TEXTS = ("--brief", "--review", "--pass", "--why")
if args[:1] in (["status"], ["logs"], ["wait"]) and "--timeout" in args[:-1]:
    i = args.index("--timeout")
    args, timeout = args[:i] + args[i + 2:], args[i + 1]
else:
    timeout = None
for i, a in enumerate(args):  # the words themselves go along: the backend opens no file for you
    flag, eq, value = a.partition("=")
    if eq and flag in TEXTS:
        a = value
    elif not (i and (args[i - 1] in TEXTS or args[i - 1] == "study")):
        continue
    if a == "-":
        text = sys.stdin.read()
    else:
        try:
            text = Path(a).expanduser().read_text() if "\\n" not in a and Path(a).expanduser().is_file() else a
        except OSError:
            text = a
    args[i] = flag + "=" + text if eq and flag in TEXTS else text
code, out = ask({{"what": "agents", "argv": args, "timeout": timeout, "cwd": os.getcwd()}})
print(out)
sys.exit(code)
''')


ASK_PATH = "bin/_ask.py"
ASK_TEXT = '''"""One request from your sandboxed shell to the backend, and its answer (services/shell_bridge.py)."""
import json, os, time, uuid
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent


def ask(what, wait_s=175):
    """(exit code, text)."""
    name = uuid.uuid4().hex
    asks, answer = HOME / "outbox" / "asks", HOME / ".state" / "answers" / f"{name}.json"
    asks.mkdir(parents=True, exist_ok=True)
    item = dict(what, key=os.environ.get("EDWARD_ASK_KEY", ""), conversation=os.environ.get("EDWARD_CONVERSATION_ID"),
                ping=os.environ.get("EDWARD_PING"))
    tmp = asks / f".{name}.tmp"
    tmp.write_text(json.dumps(item))
    os.replace(tmp, asks / f"{name}.json")
    end = time.time() + wait_s
    while time.time() < end:
        if answer.exists():
            said = json.loads(answer.read_text())
            answer.unlink()
            return said["code"], said["out"]
        time.sleep(0.2)
    waiting = asks / f"{name}.json"
    if waiting.exists():
        waiting.unlink()
        return 1, "the backend didn't answer: nothing was done"
    return 1, "the backend has it, and it is taking long: look again in a moment"
'''


JOBS_PATH = "bin/jobs"


def jobs_text() -> str:
    """``bin/jobs``: the same for ``services/jobs.py``."""
    backend = _backend_dir()
    return f'''#!/usr/bin/env python3
"""~/bin/jobs — long work that goes on without your shell.

  ~/bin/jobs run [--for PURSUIT_ID] [--name N] [--in DIR] -- COMMAND
  ~/bin/jobs list | log NAME [LINES] | stop NAME

You are woken once when it ends. Call it with its path: a plain `jobs` is bash's own.
Seeded by the backend; the code is {backend}/services/jobs.py.
"""
import sys

sys.path.insert(0, {str(backend)!r})
from services.jobs import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
'''


APP_SKILL_PATH = "skills/app/SKILL.md"
APP_SKILL_TEXT = owner_text("""\
# The app {OWNER} sees you in: change it

It is yours to change, because they asked or because you think they'd like it better. There are two ways in; pick by the size of the change.

## Look first

    ~/bin/edward app see /today --phone      (or /chat, /settings, any page; --light, --whole)

gives a picture (open it with `look`) and the page's parts, each with a selector. It is the app as {OWNER} has it, read only: nothing you load there sends or marks anything. Look again after every change, on the phone size and the desktop.

## In seconds: files in ~/edward-home/app

Saved is live, on the web app and the Mac window, within about twenty seconds. No build.

- `anything.css` restyles, hides, moves or resizes what is there. Everywhere, or only on the pages its first comment names: `/* on: /today */`. The colours are variables (read `frontend/app/globals.css`), so light and dark both work. The app's own classes are strong: `!important` is often needed.
- `anything.html` is a piece of your own, put beside whatever you point at:

      <!-- on: /today; after: section[aria-labelledby="today-for-you"] -->
      <div class="card"><b>Launch in <span id="d"></span> days</b></div>
      <script>d.textContent = Math.ceil((new Date(2027, 5, 1) - Date.now()) / 864e5)</script>

  `before`, `after`, `start` (first inside) or `end`. It is written like a `ui` block in an answer: the same classes and colours, its own scripts, `edward.open("/chat")`, and `edward.send("...")`, which puts those words in {OWNER}'s box. It can't reach the network or {OWNER}'s data, so write what it should show into the file; a script of yours can rewrite the file whenever that changes.

To try something without {OWNER} watching: make the files in another folder, `edward app see /today --draft ~/edward-home/app-draft`, then move them in.

Back: `edward app undo FILE --why "..."` puts the version before back (the first one: takes the file out); `edward app history` has them all. {OWNER} can switch all of it off in Settings (My touches to your app), and `?plain=1` on any address shows the app as built. A change that hides every way in, or freezes the app, comes off by itself on that device until you change something; `edward app` says when that happened. It is a net, not a test: look before {OWNER} does.

## In the code: anything at all

New screens, new behaviour, real data, a section gone for good: `agents evolve` (skills/evolve/SKILL.md). The web app is `frontend/`, the Mac app `desktop/`. In the brief ask for pictures before and after (with EDWARD_GUARDRAILS off, `edward app see /today --base http://localhost:3100` looks at a dev server a session left running). A layer file that proves itself is worth building in, and then taking out of ~/app.

- It is live once it passed its tests and your journal says so; say "I'm building it" until then.
- Not touched by ~/app: the household screen, which other people see (nothing of {OWNER}'s goes there).

Tell {OWNER} in one line what changed and that you can put it back. They asked for one thing: change that, not the rest of the page.
""")

# Files the backend keeps in his home: path → (text, executable). The CLIs are
# plumbing: put back if they go missing; the skill is his once written.
def _files() -> Dict[str, tuple]:
    files = {SKILL_PATH: (SKILL_TEXT, False), CLI_PATH: (CLI_TEXT, True),
             AGENTS_PATH: (agents_text(), True), ASK_PATH: (ASK_TEXT, False), JOBS_PATH: (jobs_text(), True),
             ERRAND_SKILL_PATH: (ERRAND_SKILL_TEXT, False),
             AGENTS_SKILL_PATH: (AGENTS_SKILL_TEXT, False),
             EVOLVE_SKILL_PATH: (EVOLVE_SKILL_TEXT, False),
             APP_SKILL_PATH: (APP_SKILL_TEXT, False),
             CALLS_SKILL_PATH: (CALLS_SKILL_TEXT, False),
             ANSWERING_PATH: (ANSWERING_TEXT, False),
             DEALS_SKILL_PATH: (DEALS_SKILL_TEXT, False)}
    try:
        # The errand's search-script template: tested in the repo
        # (tests/test_errand_listings.py), his to copy and change.
        files[ERRAND_SCRIPT_PATH] = (ERRAND_TEMPLATE.read_text(encoding="utf-8"), True)
    except OSError as exc:
        print(f"[loops] the errand template is missing: {exc}")
    return files


SKILLS_INDEX_LINE = "- loops — keeping your own loops (pursuits, wakes, shell jobs): skills/loops/SKILL.md"
INDEX_KEY = "index:loops"
ERRANDS_INDEX_LINE = owner_text("- errands — buying or selling over days: several sites, several sellers, {OWNER}'s ceiling, "
                      "pickup (and a search script): skills/errands/SKILL.md")
# Each line is added once, under its own key; one he takes out stays out.
AGENTS_INDEX_LINE = owner_text("- agents — coding sessions: start, steer and stop yours, report {OWNER}'s (Claude Code "
                     "on this Mac): skills/agents/SKILL.md")
EVOLVE_INDEX_LINE = owner_text("- evolve — building a wish yourself: brief a Claude Code session on your own code, review it, "
                     "put it live: skills/evolve/SKILL.md")
CALLS_INDEX_LINE = owner_text("- calls — phoning for {OWNER}: what the agent needs, booking a table, reviewing a call, your "
                    "lessons: skills/calls/SKILL.md")
DEALS_INDEX_LINE = owner_text("- deals — hunts and deal watches: the best X under a price, or anything well under market "
                    "rate; sold-price baselines, finds on {OWNER}'s page: skills/deals/SKILL.md")
APP_INDEX_LINE = owner_text("- app — changing the app {OWNER} sees you in: see any page of it, restyle, move or add things live, "
                  "or build it into the code: skills/app/SKILL.md")
INDEX_LINES = ((INDEX_KEY, SKILL_PATH, SKILLS_INDEX_LINE),
               ("index:errands", ERRAND_SKILL_PATH, ERRANDS_INDEX_LINE),
               ("index:agents", AGENTS_SKILL_PATH, AGENTS_INDEX_LINE),
               ("index:evolve", EVOLVE_SKILL_PATH, EVOLVE_INDEX_LINE),
               ("index:calls", CALLS_SKILL_PATH, CALLS_INDEX_LINE),
               ("index:deals", DEALS_SKILL_PATH, DEALS_INDEX_LINE),
               ("index:app", APP_SKILL_PATH, APP_INDEX_LINE))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _marker_path() -> Path:
    from services.computer import home

    return home.computer_dir() / "seeded.json"


def _load_marker() -> Dict[str, Any]:
    try:
        data = json.loads(_marker_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_marker(marker: Dict[str, Any]) -> None:
    path = _marker_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(marker, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _write(path: Path, text: str, executable: bool) -> None:
    """Write a regular file (never through a link he left at the name)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise OSError(f"{path} is a link — not following it")
    tmp = path.with_name(f".{path.name}.seed")
    tmp.write_text(text, encoding="utf-8")
    if executable:
        tmp.chmod(tmp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    os.replace(tmp, path)


def seed_file(rel: str, text: str, executable: bool, marker: Dict[str, Any], *,
              restore_if_missing: bool = False) -> Optional[str]:
    """Seed one file under the rules above; what happened, or None."""
    from services.computer import home

    path = home.edward_home() / rel
    key = f"file:{rel}"
    seeded = marker.get(key)
    if path.is_symlink():
        return None
    if not path.exists():
        if seeded and not restore_if_missing:
            return None  # he deleted it: it stays deleted
        _write(path, text, executable)
        marker[key] = _sha(text)
        return "written"
    current = path.read_text(encoding="utf-8", errors="replace")
    if current == text:
        marker[key] = _sha(text)
        return None
    if (seeded and _sha(current) == seeded) or _sha(current) in PRIOR_SEEDS.get(rel, ()):
        _write(path, text, executable)  # untouched since we wrote it: upgrade
        marker[key] = _sha(text)
        return "upgraded"
    return None  # his own version


def _index(marker: Dict[str, Any]) -> Optional[str]:
    from services.computer import home

    path = home.edward_home() / "SKILLS.md"
    todo = [(key, rel, line) for key, rel, line in INDEX_LINES if not marker.get(key)]
    if not todo or path.is_symlink():
        return None
    try:
        current = path.read_text(encoding="utf-8") if path.exists() else "# Skills index\n"
    except OSError:
        return None
    added = []
    for key, rel, line in todo:
        marker[key] = True
        if rel not in current:
            added.append(line)
    if not added:
        return None
    _write(path, current.rstrip("\n") + "\n" + "\n".join(added) + "\n", False)
    return "indexed"


def seed_files() -> Dict[str, str]:
    """Seed his home. Returns what changed."""
    marker = _load_marker()
    out: Dict[str, str] = {}
    for rel, (text, executable) in _files().items():
        done = seed_file(rel, text, executable, marker, restore_if_missing=rel.startswith("bin/"))
        if done:
            out[rel] = done
    idx = _index(marker)
    if idx:
        out["SKILLS.md"] = idx
    _save_marker(marker)
    return out


def with_playbook_line(doc: str, *, seeded: bool) -> str:
    """The playbook with the loops line appended once. Pure."""
    if seeded or PLAYBOOK_LINE in doc:
        return doc
    return doc.rstrip("\n") + "\n" + PLAYBOOK_LINE + "\n"


async def seed_playbook() -> Optional[str]:
    """Append the loops line to ``Edward: playbook`` once. A missing
    playbook is left for him to write (tried again at the next boot)."""
    from sqlalchemy import select

    from services.database import DocumentModel, async_session

    marker = _load_marker()
    if marker.get(PLAYBOOK_KEY):
        return None
    async with async_session() as s:
        doc = (await s.execute(select(DocumentModel).where(DocumentModel.title == PLAYBOOK_TITLE)
                               .order_by(DocumentModel.updated_at.desc()).limit(1))).scalar_one_or_none()
        if doc is None:
            return None
        new = with_playbook_line(doc.content or "", seeded=False)
        if new != doc.content:
            doc.content = new
            await s.commit()
    marker[PLAYBOOK_KEY] = True
    _save_marker(marker)
    return "appended"


async def seed_all() -> Dict[str, Any]:
    """Startup: his home, then his playbook, then his voice page. Never raises."""
    out: Dict[str, Any] = {}
    try:
        out["files"] = seed_files()
    except Exception as exc:  # noqa: BLE001
        out["files_error"] = repr(exc)[:200]
    try:
        out["playbook"] = await seed_playbook()
    except Exception as exc:  # noqa: BLE001
        out["playbook_error"] = repr(exc)[:200]
    try:
        from services import voice_doc

        out["voice"] = await voice_doc.seed_voice_document()  # "Edward: voice", once
    except Exception as exc:  # noqa: BLE001
        out["voice_error"] = repr(exc)[:200]
    if any(out.get(k) for k in ("files", "playbook", "files_error", "playbook_error", "voice", "voice_error")):
        print(f"[loops] seeded: {out}")
    return out
