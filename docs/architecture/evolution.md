# The wishlist and evolution: how Edward changes himself

Edward keeps a list of what he wishes he could do, and builds it: a Claude Code session on a copy of his own code, his own review, a test gate, and then it goes live on your Mac, with a way back. You are told afterwards. **It is on by default and stays on your Mac**: he never opens a pull request or pushes to the public project, or to any public repository. To keep the last word yourself, turn off Settings → **Improving myself** (`EDWARD_SELF_DEPLOY=off`).

What he can change without a build (his own words, his touches to your app) is here too, and what a custom MCP server inherits from the backend.

**No self-coding loop.** An early version coded and merged its own changes on a timer. It produced nothing worth keeping and was removed. Nothing in the backend writes code or picks a wish by a clock; Edward decides to build something in a turn, the way a person uses a coding agent.

## Edward's wishlist, and evolution

`backend/services/wishlist_service.py`, `backend/routers/wishlist.py`, `frontend/components/settings/WishlistPanel.tsx`.

- **The list is his own backlog.** He files a wish with `edward wish "<title>" --why … --evidence <ids>` in his shell. It goes through the spool, so it works from the sandbox. Wishing for the same thing again raises `times_wanted` on the one row. Statuses move by themselves: `open` → `building` → `done`.
- **You see it as "Improving myself"** (Settings → Work, slug `wishlist`): building now, next up, done and dropped. You can ask for a change (`source: "owner"`), say "do this first", or drop one. His wakes are told what you asked for and what you dropped.
- **It fills from real failures.** The nightly's pack carries what kept failing this week (`backend/services/failure_facts.py`), counted by code: a recurring tool failure, his own work failing the same way, something he kept saying he can't do. He decides whether one is worth a wish. No code files it for him.
- Routes: `GET /api/wishlist`, `POST /api/wishlist`, `PATCH /api/wishlist/{id}`, `DELETE /api/wishlist/{id}`.

### What it needs

- **Claude Code**, installed and signed in on this Mac (`curl -fsSL https://claude.ai/install.sh | bash`, then `claude` once). Sessions run on that sign-in, not on Edward's API key.
- **The test database** on :5433. `./setup.sh` makes it ([testing.md](testing.md)).
- No GitHub account.

What is missing is said in one line by the command he tries, by setup's closing notes, on the switch in Settings and in `self_update` of `GET /api/health/report`. Until then he still files wishes.

### Building one: `agents evolve`, `review`

`backend/services/agents/evolve.py`, verbs of `~/edward-home/bin/agents` ([computer.md](computer.md#coding-sessions-agents)).

1. **`agents evolve <wish> --brief <file|-|text> [--budget <usd>]`** clones the running checkout to `~/edward-evolve/<name>`, on branch `evolve/<name>` from the commit that runs, and starts a Claude Code session there. The clone has no remote. His brief is wrapped in the working rules: only that clone; a failing test first; its own `*_test` database; no push, merge or restart; a report at the end. The wish is marked `building`.
2. **The watch wakes him** when the session ends, asks something or fails.
3. **`agents review <id>`** gives the facts of the branch: commits, files, diffstat, tests touched, protected paths touched, what was left uncommitted, and the report. **`agents review <id> --pass "<what you checked>"`** is his yes, for exactly those commits, and starts the next part.

### Putting it live: `agents ship`

`backend/services/agents/ship.py`, `scripts/self_gate.py`, `scripts/self_rollout.py`. A detached worker, one change at a time:

1. **Up to date.** The branch is merged with the commit that runs, in the clone.
2. **The gate** runs from the running checkout's copy, never the one under test: the backend suite on :5433 and, when `frontend/` changed, its types, tests and lint. A failing test is run again alone and then on the old code; only one the change broke counts. No test database means no gate, and nothing ships.
3. **A second review** by the `judge` model when the change touches `evolve.PROTECTED` (sign-in, the rails, money, the tests' own safety, install and restart scripts, this builder) or deletes a test. It must pass. This is the one step that spends your API credit, inside the daily cap.
4. **Live.** Refused when the checkout has edits nobody committed, is on no branch, or moved on. Otherwise: a restore point (the commit, and a database backup when `database.py` changed), a local merge, a [staged frontend build](ops-health-backups.md#the-frontend-is-a-production-build), a quiet moment (`GET /api/release/quiescent`: no turn, call or voice session under way; up to an hour), the restart, and four minutes of watching.
5. **Back by itself** when the new version does not come up or does not stay healthy: the old commit, the old build, a restart. If the Mac or the worker dies half way, the watchdog finishes the way back, and for a day after a change goes live it also takes it back if the backend or the frontend will not stay up ([ops-health-backups.md](ops-health-backups.md#a-change-of-his-that-breaks)).

**Afterwards** his journal tells you what changed, or why it came back, and a week later he is woken to see whether it did any good. `agents undo` takes the last one out again.

**What the gate does not know**: no test calls a model, so a change to his prompts is checked for breakage, not for judgement. Run `backend/scripts/judgement_eval.py` yourself when you want that (it costs money).

**The database never goes back by itself.** A change may only add to it, so the version before still runs on it. The copy made first is an ordinary nightly-format dump; restoring one is yours ([BACKUP.md](../../backend/scripts/BACKUP.md)).

### GitHub: only a private repository of your own

`evolve.may_push` decides, in code. Nothing goes out unless `origin` is not the public project, `gh` is signed in, and GitHub says the repository is **private**. Then a change that went live is pushed there too, if origin had everything that ran before (your own unpushed commits are never sent for you), and `agents pr <id>` can open a pull request for you to read first. In every other case, which is most installs, his changes stay local and he says so.

His changes are merge commits by "Edward" on your branch, so your checkout is ahead of the public project: updating is a merge ([UPGRADING.md](../UPGRADING.md#after-he-has-changed-himself)).

### Turned off

With `EDWARD_SELF_DEPLOY=off` he still builds and reviews. Then he tells you what is ready and the two commands that take it from the clone. Only you can turn the switch: his sandboxed shell is refused it, like the other switches that hold him.

### From his sandboxed shell

With guardrails on, his shell reaches neither the backend nor his own code. `agents …` and `edward rules|app|settings|set|health` therefore leave a request in a file, and the backend carries it out (`backend/services/shell_bridge.py`). Only named requests, with their arguments checked, never a command line; only from his own turns, never from one a friend is behind. So a coding session and the gate run **outside** the sandbox, as your macOS user, in the clone: they have to, to build and test. They are given no API key and no live database URL.

Two more verbs help him decide: `agents study "<question>"` has a session read the code he runs and answer with file and line, and `agents plan` shows what is left of the Claude plan the sessions run on.

## His own words: `edward rules`

`backend/services/own_rules.py`, `/api/rules/own` (from this Mac only). The prompts he runs on are his to change, and every version is kept with its reason (`own_rule_versions`), so any change can be undone.

| What | Where it lives |
|---|---|
| `character`, `job`, `own-time`, `speaking-up`, `chiming-in`, `surfaces` | a default in the code; his version replaces it in every turn that starts afterwards |
| the identity prompt, the playbook, the voice page, his skills | where they always did; a sweep every five minutes keeps a version of any change made another way |
| your standing instructions | the history of their words, and undo |

When a release changes a default under a version of his, the list says so. From his sandboxed shell it goes [through the backend](#from-his-sandboxed-shell).

## His touches to your app: the app layer

`backend/services/app_layer.py`, `GET /api/app/layer`. Files in `~/edward-home/app` are drawn over the web app within seconds, with no build: a `.css` file restyles, a `.html` file is a small piece placed beside an element he names. A piece runs in a sandboxed frame with no session and no network. Each file has versions and undo, as above. `?plain=1` shows the app without the layer, and `EDWARD_APP_LAYER=off` turns it off.

## Custom MCP servers' environment

A server you add in Settings → Servers is code chosen by a package name, run by npx or uvx on every start. `custom_mcp_service.inherited_env` gives it an allowlist (`PATH`, `HOME`, the locale, a temporary directory) plus the variables you set for that server, never the backend's own environment with its database URL and API keys. The server still runs as your macOS user, outside the sandbox, and can read your files: install only what you would run yourself. The variables you set for it are stored in plain text. More in [integrations.md](integrations.md).

## The test database rule

**Never run the backend test suite with the live `DATABASE_URL` exported.** A test run once inherited it and emptied the live database, which came back from the nightly backup. `services/sandbox_env.py` says which database is a test database, conftest uses no other, and sessions started by `agents` get no database URL but their own test one ([testing.md](testing.md)).
