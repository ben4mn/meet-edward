# Edward's architecture docs

The long form of CLAUDE.md: one file per subsystem, with the why, the dates and the incidents behind each rule. CLAUDE.md at the repo root is the short operating guide every AI session loads; it links here. When you change a subsystem, update its file here (and CLAUDE.md only if a rule or an index line changed). `backend/tests/test_doc_lint.py` keeps both honest: every path, symbol, route and stream event these files name must exist.

**How to read the dates.** Edward was built for one person and has run on their Mac since 2026. The dates in these files are that install's history: when a rule landed and which incident taught it. The incidents are kept because they are the reason a rule exists; the people and data in them are not. "The owner" is whoever Edward works for (you, once you set `EDWARD_OWNER_NAME`; `backend/services/owner.py`), and "the host Mac" is the always-on Mac that runs the backend (`backend/services/host_config.py` holds the host facts). Parts built around one setup are marked `ADAPT:` in the code and collected in [ADAPTING.md](../ADAPTING.md).

**How to read the guard rails.** `EDWARD_GUARDRAILS` is one switch, and this release ships with it **on**. Where a file says what the switch changes, `on` is what you have until you choose otherwise ([trust-boundary.md](trust-boundary.md)).

## Tools, not rules

When Edward gets something wrong, give him a general way to see or do it and let him choose when to use it. Never a growing list of baked-in rules, prompt inserts and cron-like jobs, each handling the one case that happened.

Before adding anything to Edward, ask:

1. **What could he not see or do?** Give him that, for every case of it, not only the one that went wrong.
2. **Who decides when it matters?** He does. Code does not pick the moment, the item or the audience for him, and a prompt does not say "if X, then Y".
3. **Is it plumbing?** Delivery, a retry, closing a dead record, money, privacy and true facts (how old a line is, what a send returned) stay in code. A judgement written as a condition does not.
4. **What can go?** A tool that covers the pattern replaces the inserts, rules and scheduled jobs made for its single cases. Delete them in the same change.

The example: he once repeated a mistake on a phone call seconds after writing its lesson down. The first fix pasted the last call's lesson into the chat that had asked for it. The one that stayed is `messages(action="calls")` (`services/call_history.py`): every call he made or took, searchable, each with its transcript and his lesson, opened when he thinks it matters.

## One Edward

Edward runs in parallel: a chat, a text and several wakes at once, each its own turn in its own thread. To the owner there is one of him. So **every run is Edward, and what any of them did, he did.** Before adding anything that thinks or acts, ask:

1. **Would his other runs know?** A new kind of run records its turn (`turn_ledger.begin_turn`), so the others can see it. A new way to reach a person goes in `one_edward.SHARED`, so they hear of it at once.
2. **Could two of him do this twice, or tell the owner two different things?** Give both the fact: who is on it, what was already said. Do not add a lock, a hold or a dedupe rule; he sees it and decides.
3. **Could he take himself for somebody else?** A sign-in code his own browser asked for and his own text in a thread are his doings. Whatever reads events must be able to see his runs.
4. **Does it speak as "the system" or "another process"?** To the owner it is always "I".

What does it today (`backend/services/one_edward.py`: in memory, no model call, no table):

- **`memory(action="runs")`**: every run going now and those that ended in the last hour, what each is for and its latest steps. `id` opens one whole. The "You right now" line names the others and the step each is on.
- **`memory(action="tell_run", id, content)`** leaves word for one run, or `all`. It arrives before that run's next model call, as a fact from himself, never as a request from the owner.
- **Reaching someone is shared unasked**: a `tell_owner`, `send_message` or `call` that worked is told to every other run in one line. Nothing is held or refused.
- **The quick look before he wakes** (`backend/services/speak_look.py`) reads his runs, so a code he asked for himself settles there. The look at what is new on the calendar (`backend/services/prep_look.py`) reads them too.
- **Work cut off is handed on** (`one_edward.hand_on`): a chime-in that runs out of time asks for a wake with what it was doing and the words it ended on.
- A run answering someone other than the owner gets only word left for it on purpose, never what the others did for the owner.

The example: a run would warn the owner about a "suspicious sign-in" that was a code another run's browser had just asked for, and two runs could send the same question seconds apart. Neither was wrong, given what it could see.

Limits: a restart forgets the live record (`memory(action="history")` and `turn_log` keep what was done); a run's closing words are shown once it has ended (`runs` for an hour, then `history`); a coding session under `agents` works for him and is not a run of him.

## The files

| File | Covers |
|---|---|
| [ops-health-backups.md](ops-health-backups.md) | The host Mac, setup, LaunchAgents and how to restart them, the production frontend build, releases and rollback, logs and access-log redaction, the health watchdog, the memory report, backups, restores, maintenance scripts |
| [testing.md](testing.md) | The test cluster on :5433, `with-test-db-lock.sh`, what tests may never reach, the doc lint, the frontend suite, the UX fixture harness, the judgement check and the other real-model evals |
| [tool-loop.md](tool-loop.md) | LangGraph, the toolset (18 tools on every surface) and `TurnPolicy`, the one send, the one tool loop (failure contract, deadlines, dollar caps, the reply check, server tools, images), the stream, prompt order, the turn trace, one turn per thread, Stop and the save, checkpoint history |
| [computer.md](computer.md) | Edward's computer: `~/edward-home`, the persistent sandboxed `bash` per thread, the file editor and the rails, and what the sandbox is not (a containment boundary); his own headless browser and the owner's Chrome as two tools, `look`, the web tools, the owner's calendar and Reminders, his long jobs, his coding sessions (`agents`) |
| [llm-and-quota.md](llm-and-quota.md) | The Claude API (`ChatClaude`, the route table, the prompt cache, the dollar ledger `llm_calls`, the daily spend cap, the optional credit view and its warnings), and the optional backup model through OpenRouter |
| [mind.md](mind.md) | `mind_service.wake` under a turn policy, the pack, the wakes he paces himself, follow-through on promises, the nightly, the state document, standing instructions, `close_intention`, retries, the thought journal, `/api/mind/now` |
| [pursuits.md](pursuits.md) | A goal he works at over days: the `pursue` tool, the stamped log that is its continuity, the sweep, the one `pursuit` wake, and what stops an indefinite loop |
| [noticing.md](noticing.md) | Proactivity is noticing: `EDWARD_PROACTIVITY`, the noticer pass, the pure `speak_gate`, the speak wake, preparing ahead, missed texts, outcomes, `notice_eval` (the late-dose alert is in [hub.md](hub.md)) |
| [trust-boundary.md](trust-boundary.md) | `EDWARD_GUARDRAILS` (on here) and what it changes, how he knows himself (`SELF.md`, `CODE.md`, `TABLES.md`), the egress secret scan, taint, the approval gate (off by default), held sends |
| [evolution.md](evolution.md) | The wishlist, how he builds changes to himself and puts them live, custom MCP servers' environment |
| [memory.md](memory.md) | The memory store, extraction profiles and who said it, reinforcement, ranking, horizons, decay, sleep (the nightly tidy), editing and undo, reflection, deep retrieval, entities, documents, commitments, provenance, forget |
| [pings.md](pings.md) | Pings: what counts, the runner (claim-time rules, the reply turn, outcomes, delivery, recovery), friends' pings and their rails (`EDWARD_FRIENDS_FULL_TOOLSET`), limits, the `pings` health metric, `EDWARD_PINGS` |
| [media.md](media.md) | `media.view` and its refs, conversion with `sips`, voice messages and video, links through `netguard`, a ping turn's media and context, images out of saved history, limits and fallbacks |
| [heartbeat.md](heartbeat.md) | The listeners (each off until you turn it on), the one cycle and the mind path, escalations on Today, the Listening digest |
| [scheduler.md](scheduler.md) | Scheduled events, routed events, the nightly and the `proactive_sweep`, which thread an event runs in, cron in the owner's zone, whose event it is, script jobs |
| [push-and-notes.md](push-and-notes.md) | `reach_service.tell_owner` (the one door: origins, quiet hours, one follow-up), the owner's channel, questions as cards, Web Push, reply from the lock screen, the push ledger, Edward's notes |
| [screen-and-browser.md](screen-and-browser.md) | The expression pulse, the widget and its fallback card, the `/screen` stage on the host Mac, Edward's hands in the owner's Chrome (off unless `EDWARD_CHROME_HANDS=on`) |
| [auth-and-pwa.md](auth-and-pwa.md) | Password auth, the first password's one-time setup code, rate limits, session renewal, public routes, the PWA's auth and caching rules, the service worker |
| [design-and-presence.md](design-and-presence.md) | Tokens, primitives, Edward the character (Pebble, and the shapes he molds himself into), truthful presence, the shell, login, one clock format |
| [app-shell-today-chat.md](app-shell-today-chat.md) | Today and the flow of records, Chat (URL, work rail, turn model, composer, drafts, attachments, queue), reactions, interfaces he writes in an answer, the app layer (his hand on the app), new builds reaching open tabs |
| [desktop.md](desktop.md) | Edward for Mac: a surface only. The PWA in a window, his body on the desktop (Dock, title bars, Focus), the link to the host, building, signing and updating |
| [settings.md](settings.md) | The Edward tab: the one page of switches, rooms, panels, deep links, Fuel |
| [hub.md](hub.md) | The household hub, the design rules that must not be improved away, the hub seed, the late-dose alert (`care_watch`) |
| [voice.md](voice.md) | Voice memos, live voice, the socket, mic sensitivity, the listening log, handoffs, errors |
| [integrations.md](integrations.md) | Skills, MCP (built-in and custom), messaging and send guards, search, hosting, files, contacts, devices, Gmail, Alexa, phone calls |
| [ledgers.md](ledgers.md) | How a health check sees Edward think: `turn_log`, tool-failure observations, `user_signals`, `ledger_events`, retention, `GET /api/health/report` |
| [data-model.md](data-model.md) | The tables |
| [api.md](api.md) | Every route, the chat stream's SSE events, the sockets |
| [incidents.md](incidents.md) | The incidents behind the rules, by date |
