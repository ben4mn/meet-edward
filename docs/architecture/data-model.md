# The data model

The main Postgres tables and what each holds. `backend/services/database.py` is the source of truth; `init_db` creates tables, runs the raw migrations in place, and drops retired tables in dated batches (evolution, 2026-09-12; the engine layer, 2026-09-18; the knowledge graph, consolidation and the old heartbeat learners in 2.0). It runs at every backend start, so an older install is migrated by starting the new code. Every naive timestamp column is UTC — stamp it from Python in UTC, never with the server's `now()` (it writes the session zone). `conftest.clean_db`'s truncate list is pinned against the models (`tests/test_engine_tables_dropped.py`).

## Core

- `settings` - Assistant configuration (model, system prompt — the default persona names the owner through `{OWNER}` —, `timezone`, `home_city` (where the owner lives, in their words), `password_hash`)
- `conversations` - Conversation metadata and titles (`source`, `channel`, `notified_user`, `search_tags`, `message_count`; `owner_said` / `owner_said_at`: the owner's last words there and when, for the flow; `context_pack` holds a thought's pack, and a journal entry's `thought` meta with `"kind": "mind_action"`)
- `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` - LangGraph persistence (langgraph-checkpoint-postgres never deletes; `gc_checkpoints.py` prunes superseded checkpoints after the nightly backup , [ops-health-backups.md](ops-health-backups.md#maintenance-scripts))
- `memories` - Long-term memory with vector embeddings (`memory_type`, `origin`, `about`, `tier` (kept for the API, read by nothing), `temporal_nature`, `source_type`, `importance`, `confidence`, `reinforcement_count`, `used_count` (cited), `last_used_at`, `shown_count` / `last_shown_at` (reached a final context), `last_accessed`, `access_count`, `valid_until`, `source_ref` JSON, `source_conversation_id`; [memory.md](memory.md))
- `documents` - Document store with vector embeddings (goals, dossiers, narratives, `Edward: state`, `Edward: about the owner`, `Edward: playbook`)
- `memory_changes` - What a night's tidy or an audit did to a memory (`stamp`, `memory_id`, `action`, `into_id`, `by`, `why`, `before_json`, `after`); `memories.reviewed_at` says when a row was last read again
- `memory_enrichments` - Reflection output (queries + results) loaded on the next turn
- `commitments` - Who owes what to whom, by when (owner, Edward or someone else), written from messages and turns ([memory.md](memory.md))
- `entities`, `entity_mentions` - Entity extraction
- `open_loops` - Guessed loose ends; nothing writes them any more, Today shows what is left
- `external_contacts` - SMS/WhatsApp contact to conversation mapping (`last_channel` for reply routing)
- `scheduled_events` - Reminders, messages, tasks, and Edward's plumbing (the pulse, the nightly tick, `wake_me`, `proactive_sweep`; retired seeds are cancelled at boot) with `event_metadata`
- `skills` - Integration enabled state
- `skills_audit` - Who switched a skill on or off, and when
- `custom_mcp_servers` - User-added MCP server configurations (`env_vars` in plaintext — keep tokens out of them)
- `files` - Persistent file storage metadata
- `persistent_databases` - Named PostgreSQL schema metadata (each a schema `edward_db_<name>`, owned by the Postgres superuser role — why backups run as that role)
- `widget_state`, `widget_tokens` - The iPhone widget's content and access tokens
- `usage_events` - Token usage per turn (`source` = the turn's source)
- `widget_cards` - What Edward has drawn on the widget: one row per card (`kind`, `title`, `note`, the `spark` it took up, a riddle's kept `answer` and `answered_at`, `source`), the newest 600 kept (`services/widget_card_store.py`); the pulse reads it so he doesn't draw the same card twice ([screen-and-browser.md](screen-and-browser.md))
- `message_reactions` - An emoji the owner or Edward put on a message of a chat ([app-shell-today-chat.md](app-shell-today-chat.md#reactions)). Keyed by conversation, message, who and emoji; goes with its conversation.

## The mind, the ledgers, trust

- `ledger_events` - One narrow table for what a health check wants beyond turns ([ledgers.md](ledgers.md)): `mind` (a wake: source = the reason, outcome, `detail` ≤ 600 chars with tools, surfaces, delivered, `thought_id`, `decay`), `acted` (an unattended turn that ran code), `decision`/`pulse`, `rate_gate`, `scheduled_event`, `browser`, `voice_session`, `voice_handoff`, `egress`, `taint`, `approval`, `forget`, `memory_report`, `care_alert` (the late-dose alert), and since 2026-10-11 `notice` (a noticing pass), `speak` (a speak turn), `reach` (every `reach_service.tell_owner` call; `ref_id` = its dedupe key). `surplus` / `controller` rows from the retired surplus queue age out with the 30-day retention
- `turn_log` - One row per LLM turn from every entry point (no message text)
- `wake_records` - What a finished wake thought and did, for its opened record in the flow: `ledger_id` (its `mind` row, the key), `woke_for`, `thinking_json`, `did_json`, `closing`, `tools_json`, `model`, `seconds`; pruned with the 30-day ledgers
- `stories`, `story_records` - The names Edward gives to runs of related records in the flow, and which records each holds (`services/story_service.py`)
- `own_rule_versions` - Every version of the words Edward runs on that he or the owner changed (`edward rules`): the rule, the text, why, when and in which thread
- `self_observations`, `self_observation_hits` - Tool failures and other self-observations, collapsed by signature, with one hit row per occurrence
- `user_signals` - The owner's implicit verdicts from the UI (`today_action`, `chat_stopped`, `push_reply`, …)
- `llm_calls` - The pay-per-token ledger (2026-10-10): one row per Claude call priced in dollars (tokens by kind, thinking, web searches, `cost_usd`, purpose, priority, the turn); the daily spend cap and the optional credits view read it; kept 400 days (`services/llm_spend.py`)
- `pending_approvals` - Sends the taint gate held for the owner's approval (only with `EDWARD_TAINT_APPROVALS=on`)
- `chat_standdowns` - Chats Edward stays out of, with expiries
- `edward_notes` - Edward's notes on Today: the mind's notes (kind `mind`), the heartbeat's whispers (`whisper`), ideas (`idea`); `dismissed_at` when the owner pressed "Done"; `resolved_at` / `resolved_reason` / `resolution` when it was settled another way; `pursuit_id` when it is an update on a pursuit; `ask_json` when it asks the owner something: the card's `choices`, `pick` and `why`, the `thread` it was asked from and, once answered, the `answer` ([push-and-notes.md](push-and-notes.md))
- `pursuits` - A goal Edward works at over days ([pursuits.md](pursuits.md)): `title`, `goal`, `status` (active / paused / done / given_up), `owner` (the owner's errand or Edward's own goal), its rhythm (`cadence_seconds`, `next_check_at`, `checks` / `max_checks`, `deadline`, `resume_at`), its money (`budget_usd` / `spent_usd`, `ceiling_usd`), its log (`notes_json`), what it watches (`watch_json`), sources, counterparties and finds, the script jobs it owns (`jobs_json`, `job_runs_json`), the question it waits on (`waiting_json`) and what Edward does next (`next_step`)
- `noticings` - Edward's private noticings (2026-10-11, `services/noticing_service.py`): one row per thing the noticer (or code: a security line, a care alert) saw — `origin` (noticer / care / code / sweep), `kind`, `category`, the `claim` (never shown on a glanceable surface), `sources_json` (`hb:<event id>` refs), `chat_identifier`, `who_json`, `dedupe_key`, `closes_at`, the gate's `decision` / `decision_reason` / `floor_push`, `status` (open / held / shadow / silent / spoken / dropped / failed / expired) with `due_at` and `attempts`, the delivery (`surfaced_at`, `channel`, `push_log_id`, `note_id`, `thought_id`) and its `outcome` (opened / acted / seen / dismissed / ignored / rejected). Naive UTC; pruned at 30 days by the sweep ([noticing.md](noticing.md))
- `wishlist_items` - The changes Edward means to make to himself (status open/planned/building/done/declined, `times_wanted`, the evidence and the PR)
- `calls` - One phone call each, placed or answered: who, the goal, state, cost, transcript, and Edward's review of it ([voice.md](voice.md))
- `proactive_config` - The dossier thresholds (the proactive jobs themselves are wakes)

## Heartbeat and messaging

- `heartbeat_events` - iMessage / calendar / mail events the listeners store (`notified_at`, `notification_batch_id`, `mind_attempts`). iMessage rows get an explicit `id` at insert (the describer and the ping row need it before the commit), `triage_status='ping'` (an open ping: never the mind path, escalations or Today), and `raw_data` keys `edward_echo` (`rowid` / `inflight` / `hash` / `signature`: Edward's own send coming back, stored `dismissed`), `ping` (`{"kind", "ping_id"}`), `message_guid`, `thread_originator_guid`; `full_text` keeps 4,000 chars
- `heartbeat_config` - Listener tracks, intervals, owner handles (`EDWARD_OWNER_HANDLES` adds to them). `imessage_enabled` defaults **off** — reading every iMessage is opt-in and needs Full Disk Access. `mind_enabled` defaults on and no longer chooses anything: every cycle runs the mind path, and the status route always reports it on
- `heartbeat_feedback` - Old "right call?" answers on what Edward did with a message; nothing writes or reads it any more
- `imessage_outgoing_sends` - The iMessage send ledger. Each row carries what the send's read-back found: `message_rowid` / `message_guid` (the chat.db row it became), `text_norm_hash` (the normalised text the listener's echo check compares), `route`, `chat_guid`, `ok`, `error`, `text_len`, `ping_id`, `purpose` (`tool` / `reply` / `fallback` / `limit` / `ack`), `turn_source`, `confirmed_at`. Only `ok` rows count as Edward's: the in-memory echo index (`services/imessage_sent.py`, rebuilt from 30 days of ok rows at start) and every dedupe read them. `sent_at` and `confirmed_at` are timestamptz — **bind aware UTC only** (a naive cutoff missed a row stamped "now" on a host whose zone is not UTC). Kept 90 days. An existing table gets the columns from `services/pings/schema.py`'s `ALTERS`; existing rows read `ok = true`.
- `imessage_chat_conversations` - iMessage chat → conversation mapping
- `pings` - One row per message that asked Edward something (an `@Edward` mention, the owner's self-chat, a reply to Edward's bubble): `source_ref` (`imessage:<rowid>`, unique), `kind`, `must_answer`, `from_owner`, `third_party`, `sender_known`, the chat (`chat_identifier`, `chat_guid`, `chat_name`, `is_group`), the whole `text` (≤ 10,000 chars), `status` (open → running → answered / fallback / declined / failed; held, limited, expired; `legacy` while `EDWARD_PINGS=off`), attempts and the reply's timing. The listener writes it inside its own transaction under a SAVEPOINT (`services/pings/hooks.py::create_ping`), so a failed ping row never costs the message. A SQLAlchemy Core table on its own MetaData (`services/pings/schema.py`), created by `init_db`; naive UTC; kept 90 days ([pings.md](pings.md))
- `media_items` - One row per piece of media Edward has seen (`services/media/schema.py`). Naive UTC; kept ([media.md](media.md))
- `contact_identity_aliases` - Handles that belong to the same person
- `interrupt_deliveries` - Unread since the interrupt ladder was retired (2026-10-11); kept for an older install's history
- `gmail_credentials`, `email_actions`, `email_sender_prefs`, `email_unsub_queue` - Gmail and email management

## Push, presence, surfaces, hub

- `push_subscriptions` - Where a push can land: Web Push endpoints and keys (`failed_count`, `last_seen_at`, `muted`), and the APNs devices of an iPhone app of your own build (`kind="ios-native"`), which this release does not ship
- `live_activity_tokens` - Live Activity update tokens of such an app; empty without one
- `push_log` - The push ledger: one row per notification sent to the owner's devices, whichever sender, with `opened_at` / `snoozed_until`, the `transport` asked, and the pursuit or note it was about
- `presence_beacons` - The device record: which screens are awake, whose they are and, when a device shares it, where (`services/device_service.py`)
- `screen_state` - Edward's screen on the host Mac (one row, id `mini` — a name kept for existing installs: the stage's scene, the lines he said, the owner's hold (`asked_at` / `asked_until`) and what is on top; the old `layout*` columns are read only to convert a stored 6×4 layout)
- `hub_canvas`, `display_config` - The household screen canvas; the display, hub and who-is-at-the-hub settings (JSON rows by id)
- `pets` - The household's pets on the hub board, planted once into an empty board from `EDWARD_HUB_SEED` (`backend/hub_seed.example.json`); empty without a seed ([hub.md](hub.md))
- `care_items` - One dose slot each: a bowl, a pill, a supplement (hub)
- `care_events` - Logged gives, with `given_by` attribution (hub)
- `hub_list_items` - Shopping / household list lines (hub)

## Gone

Dropped by `init_db` when an older install starts this version, so back up before you upgrade ([UPGRADING.md](../UPGRADING.md)): the consolidation tables (`memory_connections`, `memory_flags`, `consolidation_cycles`, `consolidation_config`) and `graph_ingest_queue`; the legacy triage engine's `triage_results` and `triage_decisions` and its learners' tables (`services/database.py::BATCH_A_DROPPED_TABLES`). Earlier releases dropped the evolution tables (2026-09-12) and some 80 engine-layer tables (2026-09-18).

Left in place and read by nothing, for an install that still wants their history: `codex_calls`, `llm_meter_samples`, `llm_rate_gate_state`, `orchestrator_tasks`, `orchestrator_config`, `claude_code_sessions`, and a very old install's `waitlist_signups`.
