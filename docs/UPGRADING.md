# Upgrading to Edward 2.0

This page moves an Edward installed from the October 2026 release to 2.0 (January 2027) without losing what he knows. A fresh install needs none of this: follow the [README](../README.md#quick-start). If yours is older, start at [From the March 2026 release](#from-the-march-2026-release).

The short version: back up, pull, run `./setup.sh`, tidy `.env`, restart. The first start migrates the database in place. Plan on twenty minutes, most of it the frontend build.

## What is kept, and what goes

Your memories, documents, conversations, files, scheduled events, wishlist, password, settings and macOS permissions are kept. What is gone:

| October 2026 | Now |
|---|---|
| The Codex provider (`EDWARD_LLM_PROVIDER=codex`) | Gone. Every turn runs on the Claude API. **If you used it, get an `ANTHROPIC_API_KEY` before you upgrade.** |
| The knowledge graph (Graphiti and Kuzu) and its worker | Gone, and its queue table is dropped. Your memories were never stored only there. |
| Background workers, the Workers panel and Codex coding sessions | Gone. Long work is a job in his own shell. Coding sessions are `agents`, which uses Claude Code. |
| Hourly consolidation and "Which is right?" questions | Gone, with their tables. The nightly tidies memory instead. |
| The one block of free time at 13:00 | He paces himself: each wake picks the next, and a floor asks for one when he has done no real work for a few hours. |
| The EdwardBar companion | Gone. [Edward for Mac](architecture/desktop.md) replaces it. |
| The old hub pages | The hub is one screen with apps. The old addresses still open the right one. |

## 1. Back up

```bash
PG="$(brew --prefix postgresql@16)/bin"
mkdir -p ~/edward-backups
"$PG/pg_dump" -Fc -d edward -f ~/edward-backups/edward-october-final.dump
"$PG/pg_restore" --list ~/edward-backups/edward-october-final.dump | head    # a readable table of contents
cp .env ~/edward-backups/env-october
git rev-parse HEAD > ~/edward-backups/commit-october
```

The name stays out of the nightly backup's rotation, which only prunes its own files. **This dump is the way back**: the first start drops the tables of the features above.

## 2. Pull

From the checkout that runs Edward:

```bash
git pull
```

If you changed the code, commit your changes to a branch first and port them by hand. This release touches most files.

## 3. Run setup

```bash
./setup.sh
```

It keeps your `.env` and what is already installed, brings the Python and Node packages to the new pinned versions, and rebuilds the Swift helpers. It now also makes the test database Edward needs to check his own changes (`--no-test-db` leaves it out). `--with-graph` is no longer an option.

## 4. Update `.env`

Compare yours with [`.env.example`](../.env.example), which describes every setting.

**Delete** (nothing reads them now):

- `EDWARD_LLM_PROVIDER=codex`, `CODEX_AUTH_PATH`, `CODEX_MODELS_CACHE_PATH`, `CODEX_REQUEST_TIMEOUT_SECONDS`, `OPENAI_API_KEY`
- `EDWARD_BACKGROUND_MODEL`, `EDWARD_VOICE_MODEL`, `EDWARD_ENTITY_MODEL`, `EDWARD_MIND_MODEL`, `EDWARD_PULSE_MODEL`, the `EDWARD_*_REASONING_EFFORT` settings and `EDWARD_MIND_EFFORT_MAP` (they were the Codex route's; the Claude routes are `EDWARD_CLAUDE_<PURPOSE>_MODEL` and `_EFFORT`)
- `GRAPHITI_ENABLED`, `GRAPHITI_INGEST_ENABLED`, `GRAPHITI_DB_PATH`, `GRAPH_WORKER_URL`
- `EDWARD_CODEX_SCRATCH_ROOT`, `EDWARD_CODEX_WORKTREE_ROOTS`

**New, all optional:**

| Setting | Default | What it does |
|---|---|---|
| `EDWARD_GUARDRAILS` | `on` | One switch for the rails you already had. `off` refuses nothing ([trust-boundary.md](architecture/trust-boundary.md)). |
| `EDWARD_WAKE_FLOOR_HOURS` | `3` | How long he may go without time of his own before he is given some. Raise it to spend less. |
| `EDWARD_SELF_DEPLOY` | `on` | He puts his own tested changes live on this Mac, and back if they break. It needs Claude Code signed in; until then nothing happens ([evolution.md](architecture/evolution.md)). |
| `OPENROUTER_API_KEY` | unset | A backup model for people's turns while your Claude credit is out. |
| `ELEVENLABS_AGENT_ID` and the other call settings | unset | Phone calls ([integrations.md](architecture/integrations.md)). |

If you pinned a model with `EDWARD_CLAUDE_<PURPOSE>_MODEL`, it still wins. Remove it to take the new defaults.

The daily cap is still `EDWARD_DAILY_SPEND_CAP_USD`, $5 unless you set it. He has more time of his own now, so expect him to use more of it. His own work stops at the cap; yours has a reserve.

## 5. Restart

With the LaunchAgents, run the installer again. It also removes the old graph worker's agent:

```bash
bash scripts/install-launchagents.sh
./restart.sh
```

By hand, `./restart.sh` is enough. The first start takes a few minutes: it migrates the database and builds the frontend. Watch `/tmp/edward-backend.log`. Then open Edward and sign in as before; the app on your phone reloads itself onto the new version.

Once you are happy, the old graph file (`backend/storage/graphiti.kuzu`, unless you moved it) can be deleted.

## 6. Look through Settings once

Settings is one page now, with every switch and its value. Check these:

- **Skills.** Your switches carry over.
- **Listening and noticing.** What was off stays off. Messages, mail, noticing and the hands in your Chrome all keep your setting.
- **The Chrome extension.** If you use it, press Reload on it in `chrome://extensions`, because its files changed.
- **The iPhone widget.** Copy `scriptable/edward-widget.js` into Scriptable again if you want the new version. Your token is unchanged.
- **The kitchen kiosk.** It reloads by itself. If swiping does nothing, see the touch note in [pi-hub-setup.md](pi-hub-setup.md#display-and-touch).
- **Gmail.** The connected account stays, and you can add others beside it. `GMAIL_ACCOUNT` now names your main account; it no longer limits which may connect.

## After he has changed himself

Once Edward has put a change of his own live, your checkout has commits the public project doesn't, and a plain `git pull` may ask how to combine them. Merge:

```bash
git pull --no-rebase
./setup.sh
bash frontend/deploy-build.sh
./restart.sh
```

If git reports a conflict you would rather not resolve, `git merge --abort` puts things back, and `agents undo` in his shell (or `git revert -m 1 <his merge>`) takes his change out first. Commit or undo your own edits too: he refuses to go live over uncommitted ones.

## Rolling back

Going back needs the October database, because 2.0 dropped tables that October reads. This loses what was written since the upgrade.

```bash
# 1. Stop him
bash scripts/install-launchagents.sh --uninstall
lsof -t -iTCP:8000 -sTCP:LISTEN | xargs kill
lsof -t -iTCP:3000 -sTCP:LISTEN | xargs kill

# 2. The October database, as it was
PG="$(brew --prefix postgresql@16)/bin"
"$PG/dropdb" edward
"$PG/createdb" -O edward edward
"$PG/pg_restore" -d edward ~/edward-backups/edward-october-final.dump

# 3. The October code and settings
git checkout "$(cat ~/edward-backups/commit-october)"
cp ~/edward-backups/env-october .env
./setup.sh && bash scripts/install-launchagents.sh
```

Run the database commands as your macOS user (Homebrew's Postgres superuser), so the restored tables keep their owner, the `edward` role.

## From the March 2026 release

Go by way of October. That release's own guide covers what changed since March (the Python environment, Full Disk Access, Twilio, what he listens to), and 2.0 has not been tried on a March database directly.

```bash
git fetch && git checkout 1033c7a        # the last October 2026 commit
```

Follow [its upgrade guide](https://github.com/ben4mn/meet-edward/blob/1033c7a/docs/UPGRADING.md) until Edward runs and you can sign in. Then `git checkout main` and start this page from the top.
