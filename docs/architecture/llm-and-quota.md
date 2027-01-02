# Models, the prompt cache and the spend cap

Which model every call uses and how it is paid for. The Claude API is the one provider Edward needs (`ANTHROPIC_API_KEY`). Every call is priced in dollars and a daily cap, $5 by default, keeps his own work from running away. An open model through OpenRouter can stand in while the credit is out, if you give him a key for it.

**Every model call goes through the builders in `services/llm_utils.py`** (`build_chat_llm`, `build_background_llm`). They return `ChatClaude`, the one adapter, written on the `anthropic` SDK itself because it prices and gates each request. Nothing in the runtime uses `langchain_anthropic`.

## Claude: the default provider

`services/claude_routing.py`, `claude_chat_model.py`, `llm_errors.py`.

**One table, a model and an effort per purpose** (`claude_routing.DEFAULT_ROUTES`):

| purpose | model, effort | tail cache | used by |
|---|---|---|---|
| `chat` | `claude-sonnet-5-6`, medium | 5m | your chat, pings, scheduled events |
| `mind` | `claude-sonnet-5-6`, high | 5m | every wake, the nightly included |
| `legwork` | the mind's | the mind's | his own errands: free time, a look at a pursuit |
| `pulse` | `claude-haiku-5-5`, high | 5m | composing the widget and the screens |
| `background` | `claude-haiku-5-5`, high | 5m | memory extraction, entities, noticing, photo descriptions |
| `voice` | `claude-sonnet-5-6`, low | 1h | spoken turns |
| `judge` | `claude-opus-5-6`, high | 5m | the evals' second opinion |

- **Change a row** with `EDWARD_CLAUDE_<PURPOSE>_MODEL`, `_EFFORT`, `_MAX_TOKENS`, `_THINKING_DISPLAY`, `_CACHE_TTL` or `_STATIC_TTL`. They are read per call, so there is no restart when they are in the environment the backend reads. A bad value is ignored with one warning. `EDWARD_SPEAK_MODEL` and `EDWARD_NOTICE_MODEL` move only the speaker and the noticer.
- **Model ids are fixed strings.** An id from old settings or an old thread that is no longer current becomes the purpose's model; it never reaches the API.
- **Max tokens cover thinking and the answer**: 32K for chat and mind, 16K for pulse, background and judge, 8K for voice.
- **Requests** use adaptive thinking and never set a temperature, a prefill or a forced tool choice. Failures become one `LLMProviderError` whose `retryable` is true for overloads, 5xx, 429 and dropped connections. A refusal is a sentence, not an exception. A whole request is bounded at `CLAUDE_REQUEST_TIMEOUT_SECONDS` (300).
- **Within a turn** the raw response blocks, thinking included, are replayed exactly as they came; older turns are rebuilt from text and tool calls.
- **Check it live** with `backend/scripts/claude_smoke.py` (a few cents).

## Choosing routes: the model benchmark

The table came from a benchmark on real tasks of the original install, on the 5.5 models. What it found still explains the rows: Sonnet at medium tied Opus at medium on ping replies at under half the cost and twice the speed; Haiku at high beat Sonnet at low on extraction and noticing. **Never run an agentic route at Sonnet low**: it was the weakest agent tested. Voice uses it only because the first spoken word comes soonest.

Chat and the mind share a model on purpose: a cache belongs to one model, so they read each other's ([below](#the-prompt-cache)). Move the two together. If the judgement check ([testing.md](testing.md)) fails on a route, put it on a stronger model with `EDWARD_CLAUDE_MIND_MODEL`.

## The prompt cache

- **One static block per model.** Your prompt, his character, the tool manual and the fixed directives are the same bytes on every route, cached for an hour. Nothing per-turn goes in it: no clock, no memory, no name of a chat.
- **The route's own prompt and the conversation** follow, cached for five minutes, with a breakpoint on your last message.
- **Per-turn facts** (memories, the time, a closing instruction) ride as a system message after that, so the prefix never changes.
- To see it working, read the `[claude-cache]` line each request logs: uncached, read and written tokens, and its price. A prompt edit that puts something changing into the static block shows up there as writes on every turn.

## Pay per token: the Claude spend ledger and the daily cap

`services/llm_spend.py`, `services/llm_pricing.py`, table `llm_calls`.

**The ledger.** Each request, successful or not, writes one row: model, purpose, tokens, searches, dollars, latency and the turn it belongs to. `llm_pricing.py` is the only price table. An unknown model is priced at the dearest rate of its family, so the cap over-counts rather than under-counts. Rows are kept 400 days.

**The cap** is over your local day:

| who | stops at | default |
|---|---|---|
| background work (extraction, noticing) | cap × `EDWARD_BACKGROUND_SPEND_SHARE` (0.6) | $3 |
| Edward's own turns: wakes, the pulse, events he made, friends' pings, the hub's voice | `EDWARD_DAILY_SPEND_CAP_USD` (5) | $5 |
| you | cap + `EDWARD_INTERACTIVE_RESERVE_USD` (3) | $8 |

- An empty or 0 cap is no cap.
- Background work done for your own turn, such as remembering what you just told him, runs on your limit. Otherwise an instruction given late in the day would be lost.
- A refused background call raises `LLMRateLimitDeferred` and waits. A refused turn of yours raises `LLMSpendCapReached`, whose message is a sentence he can say.
- The check runs before a request, so a day can end one request over. The day's total is cached for 30 seconds and read again near a limit. If the table can't be read, the call goes through: you must be answered.
- One turn has its own cap: `EDWARD_TURN_MAX_USD` (3) when you ask, `EDWARD_AUTONOMOUS_TURN_MAX_USD` (1) otherwise, 0 for none ([tool-loop.md](tool-loop.md#the-tool-loop)).

**The credit left is optional, and a fact rather than a limit.** There is no API for the balance, so it is counted from what you tell him: `EDWARD_CREDITS_START_USD` with `EDWARD_CREDITS_START_DATE` for prepaid credit, or `EDWARD_CREDIT_GRANT_USD` with `EDWARD_CREDIT_GRANT_DAY` (and `EDWARD_CREDIT_EXTRA_USD`) for a monthly grant. A reading of the real balance (`edward credit AMOUNT`) corrects the count. Unset, every view says it isn't tracked, and console.anthropic.com stays the authority.

**Warnings** (`services/spend_watch.py`, no model call): once per floor as tracked credit falls to `EDWARD_CREDIT_WARN_USD` (50, 20, 5), and once on a day that passes `EDWARD_SPEND_PACE_WARN_USD` (40). `EDWARD_SPEND_ALERTS=off` silences them.

**Where to see it**: the Fuel card in Settings, `GET /api/settings/fuel`, and `GET /api/health/spend` (today by purpose and by model, the limits, a daily series).

## The gate and the spend labels

`services/llm_rate_gate.py`. Every request passes the gate first: it asks the spend rules, and keeps background calls five seconds apart so loops that wake together don't stampede.

Each call carries a label: `mind:<reason>`, `pulse`, `ping:owner`, `ping:friend`, `turn:<source>`, or the calling module's name. The label says who spent the money and whose limit applies. **A call someone is waiting for, made at background priority, is a bug.** New work of Edward's own belongs inside `llm_spend.own_work_scope()`, so it stops at the cap and not in your reserve.

## When the credit is out

"Your credit balance is too low" is a fact, not a retry. His own work waits, one probe an hour looks for the credit's return, and you hear once when it goes and once when it is back.

**The backup model.** With an `OPENROUTER_API_KEY`, people's turns run meanwhile on `EDWARD_BACKUP_MODEL` (`claude_routing.backup_model`), an open model that OpenRouter serves through the same Messages API. Same tools, same stream. Without the key there is no backup, and `EDWARD_LLM_FAILOVER=off` turns it off with one. Only hosts that keep no prompts and train on none are used (`services/open_models.py`). A turn stays on the model it began on.

**An open model on a route.** A route's model may also be an OpenRouter id, which makes sense for `legwork`: reading and looking things up. When such a turn reaches a step that messages a person, spends or ships something, Claude takes over inside the same turn and decides that step itself (`services/graph/takeover.py`).
