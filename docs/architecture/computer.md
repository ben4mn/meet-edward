# Edward's computer: his shell, two browsers, his eyes, your calendar, his sessions

Edward has a real computer: a home of his own, a shell that stays open, a file editor, a browser, and the means to read what is on this Mac. This file says what each part is, what the sandbox stops, and, just as important, what it doesn't.

Everything here is a tool in the one toolset ([tool-loop.md](tool-loop.md#the-toolset)). What a turn may do with it is the turn's policy and the rails below, never a hidden tool.

## His home, shell and files

`services/computer/`.

**`~/edward-home`** (`EDWARD_HOME`) is his. `home.ensure_home()` lays it out at start: `bin/` (on his PATH), `skills/`, `projects/`, `downloads/`, `jobs/`, a Python environment made on first use, and `.trash/`, the editor's undo. His own commands and skills are seeded into it once and are then his to change (`services/loops_seed.py`).

**The shell** (`shell.py`) is one persistent `bash` per conversation, so a directory or a variable set in one call is there in the next.

- A non-zero exit is a normal result. A tool error means the harness stopped something: a timeout, memory, a full disk, a refused rail.
- Limits: 900 s a command (`EDWARD_SHELL_TIMEOUT_S`), 2 GB of memory (`EDWARD_SHELL_MAX_RSS_MB`), four shells at once (`EDWARD_SHELL_MAX_SESSIONS`), and a floor of free disk (`EDWARD_SHELL_MIN_FREE_GB`). These watchdogs hold with guardrails off too.
- Long output is cut for the model and kept whole in his home.
- A command that changed something its output doesn't mention (a second Chrome, a nearly full disk) gets a line saying so (`facts.py`). No command is refused for the words in it, except the few Homebrew upgrades that would break the running backend.

**The editor** (`editor.py`) runs in the backend, outside the sandbox, so it applies the same rails itself and opens every file through `rails.open_checked`, which checks the opened file rather than the path it was given.

## The rails

With `EDWARD_GUARDRAILS=on`, the default. One table (`services/computer/rails.py`) is rendered into the macOS Seatbelt profile for the shell (`profile.py`) and into the checks the editor, `look` and file attachments use, so they refuse the same things. Change both by changing the table, and keep the manual's Rails paragraph in step.

| He can't | Why |
|---|---|
| read, replace, move or link his own credentials: the session key, the setup code, `.env` | code in a shell could act as you without the model ever seeing the key ([trust-boundary.md](trust-boundary.md#his-own-credentials-are-not-his-to-read)) |
| connect to the backend, the frontend or the WhatsApp bridge (ports 8000, 3000, 8080) | a borrowed session, or a message sent past `send_message` |
| connect to either of Edward's databases (:5432, :5433), by port or socket | a stray command could empty production; the test cluster's superuser can read files outside the sandbox |
| write to the live checkout, his own sandbox profile, either database's files, or the python@3.12 and postgresql@16 kegs | a broken file there takes him down at the next restart |
| rename a directory above any of those | a rule names a path, so moving a parent would carry it away |
| launch or script Google Chrome | a second Chrome hijacks the first |
| launch or script any other app (allowed in his and your turns with `EDWARD_OWN_INITIATIVE=free`) | sends go through `send_message`, not through the Messages app |
| signal a process he didn't start | stopping Postgres or the backend |
| mount a disk image | it could cover a protected folder |

His shell's environment is an allowlist: no API keys and no `DATABASE_URL`. Output and file views are redacted before the model reads them. When a command hits a rail, the result names which (`rails.rail_hint`).

He may `pip install` into his own environment, use npm and uv, and `brew install` ordinary formulae. A formula that runs its own sandbox while installing can fail; the others are the better route.

If the sandbox can't be applied, `bash` refuses to run rather than run without it. `EDWARD_COMPUTER_SANDBOX=off` is an emergency switch; `EDWARD_GUARDRAILS=off` is the considered one, and gives him a plain shell as your user with his own database on hand.

The kegs and ports are this project's own setup, marked `ADAPT:` in `services/computer/rails.py`. `HOMEBREW_PREFIX` moves the kegs; [ADAPTING.md](../ADAPTING.md) has the rest.

## What the sandbox is (and isn't)

**It guards against accidents and a talked-into command. It is not a containment boundary.** The shell runs as your macOS user, and may read and write most of what you can.

### What the sandbox does not prevent

- **Reading your files.** Apart from his credentials, what you can read, he can read.
- **Files that other programs run later**: shell start-up files, `~/Library/LaunchAgents`, Homebrew's `bin`. Something planted there runs outside the sandbox. The launchers search the system's own directories first for that reason.
- **The network.** He can reach the internet, and machines on your LAN.
- **Programs the backend starts itself**, such as his headless browser, inherit the backend's environment.

**For real isolation, give Edward his own macOS user**, signed into only what he should have: his own home, Homebrew prefix and Messages account. Nothing of yours is then in reach but what you share with that user. It costs you the features that read your Mac (your iMessages, mail and calendar), unless that user is signed into them as well.

## Long jobs

`services/jobs.py`, `services/job_runner.py`. `~/bin/jobs run -- <command>` starts work that outlives the shell it was typed in, and a restart. It wakes him once when it ends, with the end of its output, or writes on the log of the pursuit it belongs to. There is no time limit; how busy the Mac is comes back with the answer. He calls it by its path, because `jobs` alone is bash's own.

His scripts reach the backend by leaving a file for it (`edward wake`, `log`, `note`, `wish`, `credit`), which the five-minute sweep picks up, so they work inside the sandbox ([pursuits.md](pursuits.md)).

## Coding sessions: `agents`

`services/agents/`, seeded as `~/bin/agents`. Edward starts, steers and stops Claude Code sessions on this Mac and says so afterwards.

- **Where one may run**: in a worktree or a clone of its own, or a plain folder. Never in the live checkout, never in place in a repository's own checkout, never in your worktrees (`EDWARD_HUMAN_WORKTREE_ROOTS`).
- **Whose money**: the Claude Code sign-in on this Mac, not Edward's API key, unless `AGENTS_CLAUDE_AUTH=api`. He can set a budget per session.
- **He isn't asked to watch.** A session that finishes, asks something, goes quiet or fails wakes him once (`watch.py`), from Claude Code's own hooks or the five-minute sweep.
- **You see them** in Settings → Work, yours and his, and can stop or message any (`GET /api/agents/sessions`). Yours are listed, never stopped for him.
- **From his sandbox.** `~/bin/agents` leaves the request for the backend, which runs it outside (`services/shell_bridge.py`): a coding session has to build and test. Only the named verbs, and never from a turn a friend is behind ([evolution.md](evolution.md#from-his-sandboxed-shell)).
- Sessions on his own code go live through a gate, with a way back: [evolution.md](evolution.md#putting-it-live-agents-ship).

`AGENTS_PERMISSION_MODE` (default `dontAsk`) is the mode a session runs in, and `AGENTS_SILENT_MINUTES` (30) how long quiet counts as stuck.

## Two browsers

| | `browser` | `chrome` |
|---|---|---|
| What | his own, invisible: Playwright's headless shell (`services/headless_browser.py`) | your Chrome, through the Edward extension (`services/browser_hands.py`, `chrome-extension/`) |
| Signed in as | nobody | you |
| On | always | **off** until `EDWARD_CHROME_HANDS=on` and the extension is loaded |
| Reach | http and https on the public internet; never this Mac or the LAN, checked on every request and redirect | anything you can open |

Both read, find, click, type, scroll and wait the same way. The link to the extension, and what happens when it drops, is in [screen-and-browser.md](screen-and-browser.md).

**What acts as you needs you** (`services/toolset/policy.py`). Typing outside a search box, pressing Enter in a form, attaching a file, or clicking something labelled send, post, delete, accept and the like happens in Chrome only when you are the one asking, or under `EDWARD_OWN_INITIATIVE=free` in his own turns. His own `/screen` page is his to type on.

**Money is never his** (`services/money_rails.py`), in either browser, in any turn, whoever asked and whatever the switches say: a button that pays ("Place order", "Buy now", a wallet button), a control that moves money, or typing a card number. The button's label is read from the page at the moment of the press, so a click by coordinates is judged like any other. He fills a cart, goes as far as the last step, and says it is ready.

## `look`: the picture itself

`services/toolset/look.py`. It returns images and PDFs for the model to see, not a description.

| Target | What |
|---|---|
| `attachment:<id>`, `file:<id>` | something sent to him, or uploaded in the app ([media.md](media.md)) |
| a URL | a public image or PDF |
| a path | a file on this Mac (not in a friend's ping, never a credential) |
| `screen` | this Mac's display; needs Screen Recording permission |
| `chrome` | his working tab in your Chrome, without bringing it forward |
| `browser` | his own page |

A turn carries at most 40 images and 15 MB of media, since the API refuses larger requests.

## The web (`services/toolset/web.py`)

On Claude, `web_search` and `web_fetch` are Anthropic's server tools: they run there, and results arrive inside the model's own message. Searches cost $10 per 1,000. `EDWARD_SEARCH_COUNTRY` (default `US`) and your time zone give the search its rough location.

- **Keep the basic versions.** The newer dynamic-filtering pair fails when it is bound beside Edward's other tools, and fails inside a successful response, so nothing raises.
- **The small model** searches there and fetches here.
- **Locally** (`EDWARD_SERVER_WEB_TOOLS=off`, or a model without server tools) search is Brave (`BRAVE_SEARCH_API_KEY`) and fetch is `brave_search_service.fetch_page`, which needs no key. Every hop must be a public address.

## The owner's calendar (`services/calendar_service.py`)

Calendar's own database on this Mac, read in-process and read-only. It needs Full Disk Access for the backend's python.

- **Unreadable is never an empty day.** Every failure raises `CalendarUnavailable`, and apple-mcp is the fallback when you have set it up. `GET /api/health/report` says which one served.
- Times are your zone's, and an all-day event is on your dates.
- `EDWARD_CALENDAR_SQLITE=off` uses apple-mcp only; `EDWARD_CALENDAR_DB` points elsewhere. The format is Apple's own and may change with macOS.

**Reminders** (`services/reminders_service.py`) are read the same way, every account's list together. An unknown list name answers with the lists there are, never "nothing open".

**Reading is open in every turn; changing them is for when you ask** (`TurnPolicy.may_change_owners_calendar`), or his own judgement under `EDWARD_OWN_INITIATIVE=free`.

**Changes go through one small signed program** over Apple's EventKit (`services/eventkit_service.py`; build it with `bash backend/scripts/build_eventkit.sh`).

- **Permission is a one-time step at the Mac**: `bash backend/scripts/eventkit_request_access.sh`, then allow Calendars and Reminders. Until then every change answers what is missing; reading still works.
- **An unknown outcome is said as one.** If the helper started and gave no answer, the event may have been saved, and he is told to read the calendar before trying again. The same event added twice within ten minutes is not added twice.
- **One occurrence or the series**: a change to a repeating event touches that occurrence, unless he says it is for the future ones too.
- **Invitations**: he can add people to an event, but can't see whether your calendar's server sent the invitation, and says so.
