# The HTTP API, the chat stream and the sockets

Every route the backend serves (built from `main.app.routes`; `tests/test_doc_lint.py` fails when a served route is missing here or a listed one is not served), the chat stream's SSE events as `services/graph/streaming.py` and `routers/chat.py` emit them and `frontend/lib/api.ts` types them, and the two WebSockets. Everything is under `/api` and behind the owner's session cookie unless marked public ([auth-and-pwa.md](auth-and-pwa.md)), also before a password is set: until then only `/health`, `/`, `GET /api/auth/status`, `POST /api/auth/setup` (with the one-time setup code, from the host Mac) and the public routes answer. The frontend also serves `GET /build-id` (Next, not the backend). FastAPI's own `/docs`, `/redoc` and `/openapi.json` are public and not listed.

## Routes

| Endpoint | Description |
|----------|-------------|
| **Chat and conversations** | |
| `POST /api/chat` | Streaming chat (SSE, below); multipart for attachments and voice memos |
| `POST /api/chat/simple` | Non-streaming chat |
| `POST /api/chat/detached` | **202** — start the owner's chat turn with no stream (a notification reply). Body as `POST /api/chat`; answers `{conversation_id, turn_id, client_message_id, status, stream, processing, stop}`; with nobody following at the end, one push to `/chat?c=<id>` |
| `GET /api/chat/{conversation_id}/processing` | Whether a turn is running in that thread: `{processing, detached, seq}` — `detached` while a turn that outlives its stream runs, `seq` its last event ([tool-loop.md](tool-loop.md)) |
| `GET /api/chat/{conversation_id}/stream?after=<seq>` | Re-attach to a detached turn: its events with `seq > after`, then live until `done`; 404 when none is kept, 410 when `after` is older than the log still kept |
| `POST /api/chat/{conversation_id}/stop` | Stop a turn that outlives its stream: `{stopped}` |
| `GET /api/greeting/stream?fresh=1`, `POST /api/greeting?fresh=1` | The greeting line (stale-while-revalidate; `fresh=1` rebuilds a line older than ~20 s, at most once per 20 s) |
| `GET /api/conversations` | List (`?group=yours\|edwards`, and `chats` / `texts`, the two halves of `yours`; search, paging); a texted ask carries `asked_in`, the Messages chat it came from; journal entries carry `thought {kind, ledger_id, reason, acted_at, outward, reached, rested}`; every row a `preview` and, on a search, a `match` |
| `GET/PATCH/DELETE /api/conversations/{id}` | One conversation (messages with `trace`, `asks` (the cards to answer there), `message_id` and `reactions`; an entry first when the thread doesn't hold it), rename, delete |
| `PUT /api/conversations/{conversation_id}/reactions` | The owner puts one emoji on a message or takes it back: `{message_id, emoji, on}`. Starts no turn. 422 when it is not one emoji, 404 for a message the thread doesn't hold |
| **The flow: chats and Edward's own thinking, one list** | |
| `GET /api/flow` | Newest first (`?show=all\|mine\|own\|errands\|others\|solo`, `types` = any of `chat,request,thought,did,people,quiet`, `q`, `before` = the last page's `next`, `limit` ≤ 100): `{items, next}`, each with `ref`, `kind`, `who`, `title`, `line`, `at`, its `type` and its `story`; `sorting` is true while it waits to be filed |
| `GET /api/flow/story/{story_id}` | One story: `{id, title, icon, hue, line, at, count, items}` |
| `GET /api/flow/{kind}/{record_id}` | One record that is not a conversation (`wake`, `errand`, `call`): `blocks` (`thought`, `said`, `did`, `goal`, `decided`), `can_ask`, `meta {model, seconds, cost_usd, tools}` |
| `POST /api/flow/wake/{record_id}/ask` | The conversation in which to ask about that wake, made on the first ask: `{conversation_id}` |
| **Today and notes** | |
| `GET /api/today` | Today feed: ranked needs (with actions), digest, presence, the owner's conversations |
| `POST /api/today/heartbeat/{event_id}/done` | "Done" on a message or calendar card: `{also: [ids]}` stamps them seen (`notified_at`, batch `owner:done`) |
| `POST /api/today/event/{event_id}/done` | "Done" on an upcoming reminder's card: it leaves Today; the reminder still fires |
| `GET /api/notes?hours=&limit=` | Edward's live notes, newest first (ideas excluded) — Today's "and N more" |
| `POST /api/notes/{id}/dismiss` | "Done" on a note card: `{also: [ids]}` expires them now (rows kept for the pack) |
| `POST /api/questions/{id}/answer` | `{choice?, text?, client_id}` → **202**: the owner answers a question's card. Their own turn starts where the question came from; `already_answered` when it was ([push-and-notes.md](push-and-notes.md)) |
| `GET /api/journal/week` | The week's observations (the Journal panel) |
| **The mind** | |
| `GET /api/mind/now` | Edward's live state (the wake or pulse running, last five wakes, next wake, `approvals_waiting`, `needs_waiting`, `unread_thoughts` / `unread_thought_ids`, spend, hands, and `wearing`, the shape he has on); never a 500. `quota.period` is `day` (the spend cap, reset at the owner's local midnight); `quota.exhausted`: the Claude credit is out |
| `GET /api/mind/shape` | Only his body: `{wearing, moving}` — the shape he has on, what he asked it to do, the face he put on |
| `GET /api/mind/wake/{turn_id}` | One wake: `state` `running`, `settling`, `done` or `gone`; 404 on an id no turn can have |
| `POST /api/mind/wake` | `{reason, extra?}` → **202** `{accepted, reason, joined}`; runs as a tracked task (joins one pending or running) |
| `GET /api/mind/recent` | The mind's ledger rows |
| `GET /api/mind/log?days=` | Every wake with its pushes and journal entry |
| `GET /api/mind/intentions` | Live intentions with the event waiting on each |
| `POST /api/mind/intentions/{memory_id}/close` | "Stop watching": closes the intention and what waits on it; the memory stays |
| `POST /api/mind/thoughts/seen` | `{ids}` — receipts the owner has had on screen stop being "new" |
| **Approvals and signals** | |
| `GET /api/approvals?status=`, `GET/POST /api/approvals/{id}` | Calls held by the taint gate (only with `EDWARD_TAINT_APPROVALS=on`); `{decision}` runs the call once (`delivered` from the tool's own reply) |
| `GET/POST /api/signals` | What the owner did in the UI (allowlisted kinds) |
| **Memory and documents** | |
| `GET /api/memories` | List/search memories (filters) |
| `GET/PATCH/DELETE /api/memories/{id}` | Memory CRUD |
| `GET /api/memories/{id}/provenance` | Where a memory came from, from the record |
| `POST /api/memories/forget` | Verified forget: preview, then confirm; returns counts |
| `GET /api/memories/context` | Contact memories for a context view |
| `POST /api/memories/backfill-temporal` | Operator backfill for an install migrated from an older Edward |
| `GET/POST /api/documents`, `GET/PATCH/DELETE /api/documents/{id}` | Document store |
| **Events, pursuits, coding sessions, wishlist** | |
| `GET/POST /api/events`, `GET/PATCH/DELETE /api/events/{id}` | Scheduled events (items carry `event_type`, parsed `event_metadata`) |
| `GET /api/pursuits?include_closed=`, `POST /api/pursuits`, `GET/PATCH/DELETE /api/pursuits/{id}` | What Edward is working at over days: a goal, a cadence, a budget and his own stamped log. `PATCH` retimes, re-budgets, adds a line to the log, moves the status, passes on a find (`{find: {key, state}}`) or answers the question it waits on (`{answer}`). The owner's Stop (`{status: "given_up"}`) ends everything linked to it, and the answer says what was `stopped`, what is `still` out there and what is `related`. `DELETE` is the owner's only ([pursuits.md](pursuits.md)) |
| `POST /api/pursuits/{id}/check` | **202.** Brings the next look forward; the `*/5` sweep runs it |
| `GET /api/agents/sessions`, `GET /api/agents/sessions/{ref}/log`, `POST /api/agents/sessions/{ref}/stop`, `POST /api/agents/sessions/{ref}/message` (202), `POST /api/agents/sessions/{ref}/done` | Coding sessions (Claude Code on this Mac): the listing comes from a cache with its `age_s`; stop and message are the owner's taps and run as tasks; `done` puts a finished or answered session's Today card away |
| `POST /api/agents/event` (public in the middleware; it answers only a loopback peer with no proxy header, else 403) | The hooks of the coding sessions Edward starts, which wake him once when one ends or asks ([evolution.md](evolution.md)) |
| `POST /api/agents/review` (loopback only, as above) | The `judge` model's second review of a change of his that touches a protected path: `{verdict: "pass"\|"fail", reasons}`; a review that cannot run is a fail |
| `GET /api/release/quiescent` (loopback only, as above) | May he restart now? `{quiescent, busy}`: no turn, call or voice session under way |
| `GET /api/wishlist?status=`, `POST /api/wishlist`, `PATCH/DELETE /api/wishlist/{id}` | The changes Edward means to make to himself ("Improving myself"); each with its `pr_url` when he has built one |
| **Settings, spend, health** | |
| `GET/POST /api/settings` | Settings (a model id the provider doesn't serve → 400). `home_city` is where the owner lives; `timezone` only sets the clock |
| `GET /api/settings/board` | The settings page: `asks`, `credit`, `lately` (each switch's last change), and `sections` of rows (`id`, `title`, `detail`, `kind` toggle / choice / hours / link, `value`, `shown`, `options`, `default`, `changed`) ([settings.md](settings.md)) |
| `PATCH /api/settings/board` | `{id, value}` (`null`: back to normal): the row as it now stands; a value it can't take → 400 |
| `GET/POST /api/settings/own`, `GET/POST /api/rules/own`, `GET /api/app/own`, `POST /api/app/see` | Edward's own commands (`edward settings`, `edward set`, `edward rules`, `edward app`): this Mac only, no proxy header, no browser, no cookie. His sandboxed shell cannot reach them; they work with `EDWARD_GUARDRAILS=off` |
| `GET /api/app/layer?have=<version>`, `POST /api/app/trouble` | Edward's changes to the web app, drawn over it live: `{version, items}`, or only `{version}` when the app already has it; a device that took them off by itself says so |
| `GET /api/made`, `GET /api/made/{name}`, `DELETE /api/made/{name}` | The little HTML widgets Edward builds in his free time (`~/edward-home/widgets/*.html`), served sandboxed |
| `GET /api/settings/models` | The models and what each kind of turn runs on |
| `GET /api/settings/fuel` | The Fuel card: what was spent today, the cap and what credit is left |
| `GET /api/health/spend?days=7` | Cookie, or the audit token. Today's Claude spend by purpose and model, the daily cap, credits left (only when a grant or the prepaid start is set), a per-day series, what the spend bought |
| `GET /api/health/email` | Public (the watchdog has no cookie): `{"verdict", "summary"}` (verdict `ok`, `warn` or `unknown`) — mail's warnings only, no address or subject; kept 60 s ([ops-health-backups.md](ops-health-backups.md)) |
| `GET /api/health/report?days=7` | Cookie, or the audit token from this Mac ([ops-health-backups.md](ops-health-backups.md#the-audit-token)). Where a health check starts: turns, tools, observations, signals, events, wakes, `memory_report` (the newest daily report row), `proactivity` (mode, trust line, verdict, growth), `email` (Mail.app, Mail's index, the mail listeners, Gmail — a verdict and warnings), trust, log, storage, `spend.claude` (warns past 80 % of the daily cap), `pings` (how every ping ended — [pings.md](pings.md#the-metric-apihealthreportpings)); a section that failed is named in `unavailable` |
| `GET /api/usage` | Token usage summary (the Usage panel) |
| `GET /api/skills`, `PATCH /api/skills/{id}`, `POST /api/skills/reload` | Integrations |
| `GET /api/custom-mcp`, `PATCH/DELETE /api/custom-mcp/{id}`, `POST /api/custom-mcp/{id}/restart` | Custom MCP servers |
| `GET /api/databases`, `GET/DELETE /api/databases/{name}`, `GET /api/databases/{name}/tables`, `GET /api/databases/{name}/tables/{table}/columns` | Persistent databases |
| `GET /api/files`, `POST /api/files/upload`, `GET/PATCH/DELETE /api/files/{id}`, `GET /api/files/{id}/download` | File storage |
| `GET /api/proactive/status`, `GET/PATCH /api/proactive/config`, `GET /api/proactive/entities`, `GET /api/proactive/open-loops`, `PATCH /api/proactive/open-loops/{id}` | The wakes list, dossier thresholds, entities, open loops |
| `GET /api/debug/graph`, `GET /api/debug/health`, `GET /api/debug/memories`, `GET /api/debug/memories/stats` | Debug (graph structure, component health, memory browser) |
| `GET /health`, `GET /` | Liveness (outside `/api`) |
| **Listening, email, Alexa, devices, webhooks** | |
| `GET /api/heartbeat/status`, `PATCH /api/heartbeat/config` | Listener status and config (which listeners run — each is off until you turn it on —, intervals, owner handles; `mind_enabled` is always reported on: every cycle runs the mind path) |
| `GET /api/heartbeat/events`, `GET /api/heartbeat/recent-senders` | Stored events; recent senders for autocomplete |
| `POST /api/heartbeat/triage/run` | Ask the running heartbeat loop for an immediate cycle (operator) |
| `GET /api/email/actions`, `GET /api/email/preferences`, `PUT/DELETE /api/email/preferences/{domain}`, `GET /api/email/sender-stats`, `GET /api/email/unsub-queue`, `POST /api/email/unsub-queue/{id}/approve\|skip` | Email management |
| `GET /api/gmail/status`, `GET /api/gmail/oauth/url`, `GET /api/gmail/oauth/callback` (public, state-checked), `POST /api/gmail/disconnect` | Gmail OAuth |
| `POST /api/alexa` (public; 503 without `ALEXA_SKILL_ID`; Amazon's signature, certificate chain, timestamp and the skill id are checked, else 400), `GET /api/alexa/status`, `POST /api/alexa/test` | Alexa skill ([integrations.md](integrations.md)) |
| `GET /api/devices`, `PATCH /api/devices/{device_id}`, `PATCH /api/devices/{device_id}/sharing`, `POST /api/devices/{device_id}/fix` | The household's devices: whose each is, what it is called, whether it shares its place, and a place it reports ([integrations.md](integrations.md#devices)) |
| `POST /api/presence/beacon` (public, token in body), `GET /api/presence/state`, `PATCH /api/presence/devices/{device_id}` | Which of the owner's devices is awake (the token is the widget token, owner-equivalent); name a device |
| `GET /api/presence/desktop` (SSE), `POST /api/presence/desktop/ack`, `GET /api/presence/desktop/status`, `GET /api/desktop/release`, `GET /api/desktop/download` | Edward for Mac: his state and the `screen` tool's desktop commands, each acknowledged; the DMG you built, if any ([desktop.md](desktop.md)) |
| `POST /api/webhook/twilio`, `POST /api/webhook/twilio/whatsapp` (both public; 403 unless the `X-Twilio-Signature` is valid for `TWILIO_AUTH_TOKEN` — no token, every inbound refused), `GET /api/webhook/twilio/status` | Twilio SMS and WhatsApp inbound (processed async, answered via the API, not TwiML). Only the owner's handles get a turn; anyone else's text is held unanswered (ledger `twilio_inbound`) unless `EDWARD_TWILIO_ANSWER_ANYONE=on` |
| `GET /api/calls?limit=30`, `GET /api/calls/{id}`, `GET /api/calls/usage` | Edward's phone calls, placed and received: goal, status, summary, length, cost, and for one call its transcript and his review of it; what calling has left (ElevenLabs credits, the Twilio balance, this month's minutes) ([voice.md](voice.md#phone-calls)) |
| `POST /api/webhook/elevenlabs` (public) | ElevenLabs' post-call webhook: a call's transcript, summary, duration and cost; 401 unless `ElevenLabs-Signature` verifies, 503 without `ELEVENLABS_WEBHOOK_SECRET` |
| `POST /api/webhook/elevenlabs/ringing`, `POST /api/webhook/elevenlabs/ask` (both public) | Who is on the line as Edward's phone rings; a question the voice asks him while they wait, answered within 20 s. 401 without `ELEVENLABS_ANSWER_SECRET` in `X-Edward-Ring`, 503 with none set |
| **Push, widget, voice** | |
| `GET /api/push/vapid-key` (public), `GET /api/push/status` (public), `POST /api/push/subscribe`, `POST /api/push/unsubscribe`, `POST /api/push/test` | Web Push |
| `GET /api/push/log`, `POST /api/push/ack`, `POST /api/push/snooze` | The push ledger; a tap acks; "Snooze 1h" |
| `POST /api/push/reply` | `{text, client_id, ledger_id?, conversation_id?, …}` → **202**: answering from the notification. The owner's words run as their own detached turn in the thread the push opens; 403 for a push that never had a Reply (a held send); a retried `client_id` starts nothing ([push-and-notes.md](push-and-notes.md)) |
| `GET /api/push/devices`, `PATCH /api/push/devices/{id}` | Every device a push can land on with `rings` / `standby` / `why`, never an endpoint; `{"muted": true \| false \| null}` |
| `POST /api/push/apns/register`, `POST /api/push/apns/unregister`, `GET /api/push/live`, `POST /api/push/live/start-token`, `POST /api/push/live/activity-token` | For an iPhone app of your own build (this release ships none): its device token and Live Activities. Inert without the `APNS_*` settings |
| `GET /api/widget?token=` (public), `GET /api/widget/picture?token=` (public, token-checked), `POST /api/widget/chat` (public, token-checked), `GET /api/widget/cards`, `GET /api/widget/token`, `POST /api/widget/token/regenerate`, `POST /api/widget/refresh`, `POST /api/widget/pulse` | The iPhone widget; `cards` is what Edward drew lately, each with where it came from. The token is owner-equivalent: `POST /api/widget/chat` runs a turn as the owner; regenerate a leaked one |
| `GET /api/voice/status`, `POST /api/voice/transcribe`, `POST /api/voice/synthesize` | Voice (batch STT, TTS as MP3) |
| **Screens, browser, hub** | |
| `GET /api/screen` | Edward's screen on this Mac, the stage: the placed scene (pieces with their cells, where he stands, why, who set it), the owner's hold (`asked`, null unless one is active and something they asked for is on the page; `held_until`), the lines he said in the last 10 min, `owner_at_mini` (whether the owner is at this Mac), and what is on top ([screen-and-browser.md](screen-and-browser.md)) |
| `POST /api/screen/ask` | Type to Edward on /screen: `{text, conversation_id?}` → **202**; the owner's own detached turn, its thinking on the stage, and at its end Edward says the answer there instead of a push |
| `POST/DELETE /api/screen/show`, `PUT/DELETE /api/screen/scene`, `GET /api/screen/look?at=page\|display`, `POST /api/screen/window` | Put something on top (a POST is the owner's and holds the screen; the page's DELETE is a tap, which neither obeys nor ends a hold); set the scene as the owner (`{pieces, me?, why?, hold_minutes?}`, 422 when no piece is usable) / back to the stock scene (ends the hold); a screenshot described in words; bring up the /screen tab (needs Chrome hands) |
| `GET /api/screen/live` | His thinking while a wake or the pulse really runs (`services/screen_thoughts.py`, in memory), and between turns his recent thoughts: `{thinking: {turn, source, about, since, lines, receipts} \| null, folded, recent: [{text, at, about, kind}], now}`, tool names only; `recent` is the closing lines of his wakes from the last 12 hours, scrubbed, at most 12. Never a 500 |
| `GET /api/display/{signals,alerts,calendar,memory_ticker,now_thinking,recents,stories,vitals,working,listening}`, `GET/PATCH /api/display/settings` | The /screen and hub panels' data. Settings: `accent`, `time_of_day`, `density`, `avatar_size`, `show_panels` (legacy, ignored), and the owner's two stage switches `show_thinking` / `speak_aloud` |
| `GET /api/browser/status`, `GET /api/browser/ext/status`, `POST /api/browser/act` | Edward's hands in the owner's Chrome: off unless `EDWARD_CHROME_HANDS=on` (status says so; `act` answers 503). The tabs he holds and for which task; operator actions: tabs, open, use, done, close, read, find, click, type, select, attach, key, scroll, back, wait, fullscreen, steps, look |
| `GET /api/hub/board`, `POST/DELETE /api/hub/care/{item_id}/log` | The pet board (planted from `EDWARD_HUB_SEED`, else empty); log / undo a give (409 when `for_care_day` is not today in the settings timezone) |
| `GET /api/hub/live` | The kiosk's one poll: `?after=` the canvas and commands always, `parts=glance` (the slideshow) or `parts=home` (the counter: messages, calendar, lists, the board when pets are on); a failed part is null and named in `errors` |
| `GET /api/hub/lists`, `POST /api/hub/lists/{name}/items`, `PATCH/DELETE /api/hub/lists/items/{id}` | Household lists: items carry an `aisle`; one add may be several items (`added`, `already`) |
| `GET/POST /api/hub/messages`, `POST /api/hub/messages/{id}/seen` | Cards on the hub's home for one person of `EDWARD_HOUSEHOLD` or `everyone`; a card leaves when everyone it is for has tapped it, or it expires |
| `GET /api/hub/calendar` | The shared calendar by local day (`?start=YYYY-MM-DD&days=1..45`); `available: false` with a reason when it can't be read |
| `GET /api/hub/videos`, `POST /api/hub/videos/play`, `GET /api/hub/videos/search?q=` | The video shelf; play one; YouTube, searched |
| `GET /api/hub/weather` | Now, the next hours and the week where the house is (Open-Meteo, a town only); 503 when never read |
| `POST /api/hub/ask` | A typed question at the hub, answered as the household's (`hub_voice`), never as the owner |
| `GET/POST/DELETE /api/hub/canvas` | The household screen canvas; `GET ?after=<id>` also returns the commands Edward sent since, each once |
| `GET/POST /api/hub/who` | Who is standing at the hub (clears after 30 min idle); `GET` also returns `people`, the household from `EDWARD_HOUSEHOLD`, owner first |
| `GET/POST /api/hub/kiosk` | What the panel says about itself (secure origin, microphone, size, build), for its settings page |
| `GET /api/hub/health`, `GET/PATCH /api/hub/settings` | Hub vitals (the LaunchAgents by `EDWARD_LAUNCHD_PREFIX`, the tunnel when `EDWARD_TUNNEL_LABEL` is set, the backup folder); the panel's settings |
| `GET/POST /api/hub/photos`, `GET/PATCH/DELETE /api/hub/photos/{name}`, `GET /api/hub/photos/{name}/thumb`, `POST /api/hub/photos/{name}/rotate`, `POST /api/hub/photos/{name}/show`, `GET /api/hub/album`, `PUT /api/hub/album/order`, `POST /api/hub/album/tag` | The household album (upload converts HEIC): captions, tags, order, what the slideshow shows |
| `GET /api/photo-door/auth/status`, `POST /api/photo-door/auth/login`, `POST /api/photo-door/auth/logout` (public) | The household photo door's own session (`photo_door_token`); status returns `{authenticated, enabled}`, and a login while the door is off (no `PHOTO_DOOR_PASSWORD_HASH`) answers 403 |
| `GET/POST /api/photo-door/photos`, `GET/DELETE /api/photo-door/photos/{name}`, `GET /api/photo-door/photos/{name}/thumb`, `POST /api/photo-door/photos/{name}/rotate`, `GET/PATCH /api/photo-door/settings` | The photo door (`/photos`): the hub album and screensaver settings, nothing else; a door session or the owner's opens them; 404 while the door is off |
| **Auth** | |
| `GET /api/auth/status`, `POST /api/auth/setup`, `POST /api/auth/login` (all three public), `POST /api/auth/logout`, `POST /api/auth/change-password` | Single-user password auth. Status returns `{configured, authenticated, owner_name, setup_code_required}`; `setup_code_required` is true only while no password exists. Setup takes `{password, setup_code}` as JSON, with the one-time code from backend/.setup_code on the host Mac: 415 without `Content-Type: application/json`; 403 for an `Origin` that is not a loopback page, for a client that is not on the host Mac (`client_ip.is_local_client`), or for a missing or wrong code; 429 after 10 wrong codes per client in 15 minutes; 422 for a malformed body; 400 "A password is already set. Sign in with it."; 503 when the code file can't be written ([auth-and-pwa.md](auth-and-pwa.md#backend-auth)). Login is limited to 5 failures per client (`client_ip.client_ip`) and 100 across all clients per 15 minutes; change-password to 5 per signed-in session, outside that ceiling. Every 429 carries `Retry-After` |

Gone, and not to be documented again: `POST /api/waitlist` (router, service and model deleted), the LangSmith debug routes (`/api/debug/langsmith/status`, `/api/debug/traces/*`, `/api/debug/trace/*`, removed with `langsmith_service.py`), `/api/wakeup/*`, the evolution routes, the USPS tracking router, and since 2.0 `/api/orchestrator/*`, `/api/consolidation/*`, `/api/memory/graph/*`, `/api/settings/codex-usage`, `/api/presence/stream`, the mind's verdict route and the heartbeat's triage, act-queue, feedback and jarvis-metrics routes.

## The chat stream (SSE)

`POST /api/chat` answers `text/event-stream`: each event is `data: {json}\n\n`, and an idle gap of 10 s gets an invisible `: heartbeat\n\n` comment so a tunnel and Next don't time the stream out (`routers/chat._yield_with_heartbeats`). That wrapper runs the whole turn in one context of its own (a copy of the router's, taken as the stream starts), so the turn record holds in every step and in the post-turn work — since 2026-09-27; before, a PWA chat turn lost it after its first step, and the ten-minute "Already sent…" check never applied to PWA chat sends ([tool-loop.md](tool-loop.md#stop-leaving-and-a-send-in-flight-2026-09-27)). Every event carries `type` and `conversation_id` (`streaming.create_event`); the first event of a new chat assigns the id, which the page `replaceState`s into the URL. A crash mid-stream becomes an LLM-voiced `content` event plus `done` (`_wrap_chat_stream`), never a raw error — except when the client left (Stop, a closed tab): then the step in flight is cancelled with `CLIENT_GONE` and nothing is written back. The frontend parses the stream in `lib/api.ts::streamChatEvents()` and folds every event through `lib/turnModel.ts::reduceTurn`.

| Event type | Fields | Emitted when |
|---|---|---|
| `user_message` | `content`, `attachments[{file_id, filename, mime_type, size, transcript}]` | First, for a posted voice memo: what the owner actually said (the router, before the turn) |
| `progress` | `step`, `status` (`started`/`completed`/`error`/`exhausted`/`retrying`), `message`, `count?`, `tool_name?` | `step` is `memory_search` (retrieval), `tool_execution`, `search` (web search / page fetch), `generating` (the final answer; `retrying` when a tool call cut off by `max_tokens` is asked again — the PWA ignores it), or `tool_loop` + `exhausted` (ran out of rounds or time, or 6 failed rounds) |
| `memory_match` | `memory_id`, `memory_type`, `content_preview`, `score` | One per retrieved memory, only with `settings.debug_streaming` |
| `thinking` | `content` | The model is working between tool calls |
| `reasoning` | `content` | Reasoning-summary deltas (Claude's summarized thinking) |
| `tool_args_delta` | `tool_name`, `call_id`, `delta` | Partial JSON of a tool call the model is still writing |
| `tool_start` | `tool_name`, `args_summary?` | A tool is about to run (`args_summary` for non-execution tools, e.g. a URL, a query, a recipient, a closed intention's outcome) |
| `code` | `code`, `language` | The code / query / command an execution tool runs (python, javascript, sql, bash) |
| `execution_output` | `output`, `stream` | stdout/stderr from code execution |
| `execution_result` | `success`, `duration_ms` | Code execution finished |
| `tool_end` | `tool_name`, `result` (≤ 500 chars) | A tool finished (a boundary refusal ends here too, with the refusal as its result) |
| `plan_created` | `plan_steps[{id, title, status, result}]` | The `plan` tool made a plan |
| `plan_step_update` | `step_id`, `step_status`, `step_result` | A plan step moved |
| `plan_updated` | `plan_steps` | The plan was revised |
| `plan_completed` | `plan_steps`, `plan_summary` | The plan finished |
| `content` | `content` | Answer text deltas (and the whole answer, or an early-stop summary, in the non-streamed paths) |
| `message_ids` | `user_message_id`, `assistant_message_id` | First: what this turn's question and answer are saved under, so an app can hang a reaction on them before it reads the thread again |
| `reaction` | `message_id`, `emoji`, `by`, `on` | Edward put an emoji on one of the owner's messages here (`on`), or took it back |
| `done` | — | The turn is over: the checkpoint is written and the thread is free (extraction continues in the background) |
| `interrupted` | `content` | Declared in `EventType` and typed in `lib/api.ts`, not emitted by the backend today |

A stream that closes without `done` (a hidden tab, a dropped connection) is `cut` in the turn model: the server may still be finishing and the thread reloads when visible.

## Sockets

- `WS /api/voice/ws` — live voice (Scribe realtime + streaming TTS). The protocol is documented at the top of `routers/voice_ws.py`; client→server `start_session`, `0x01`+PCM, `commit`, `interrupt`, `end_session`; server→client `session_started`, `partial_transcript`, `transcript`, `state`, `bridge`, `response_text`, `tool_activity`, `0x02`+PCM, `response_done`, `handoff`, `handoff_done`, `error`. It checks the `edward_token` cookie itself, with or without a password set ([voice.md](voice.md)).
- `WS /api/browser/ext` — the Edward Chrome extension's link; the auth middleware never sees WebSockets. Refused (close code 4004) unless `EDWARD_CHROME_HANDS=on`, then (4003) unless the connection is direct from this Mac (a loopback peer, no `X-Forwarded-For` / `X-Forwarded-Host` / `X-Real-IP` / `Forwarded` / `CF-Connecting-IP`) with `Origin: chrome-extension://<id>` for Edward's own extension: the ID its manifest's public `key` fixes (`routers/browser_ext.EDWARD_EXTENSION_ID`), or the ones `EDWARD_CHROME_EXTENSION_ID` names instead. The log names a refused ID. A local program can still forge all of it ([screen-and-browser.md](screen-and-browser.md#edwards-hands-in-the-owners-chrome)).
