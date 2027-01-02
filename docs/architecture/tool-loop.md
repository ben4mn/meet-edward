# The turn: LangGraph, the toolset, the tool loop, the stream

How one turn runs, from a message to a saved answer: the graph, the 18 tools, what a turn may do with them, the one send, the loop, the trace, one turn at a time per thread, Stop, and what is kept. Models and money are in [llm-and-quota.md](llm-and-quota.md), the SSE events in [api.md](api.md#the-chat-stream-sse), and the two ideas this all follows, "Tools, not rules" and "One Edward", in the [README](README.md#tools-not-rules).

## LangGraph flow

```
preprocess → retrieve_memory → respond → extract_memory → END
                  ↓                ↓              ↓
            [pgvector search]  [tool loop]  [LLM extraction]

Tool loop (graph/tool_loop.py, both paths):
  model call ──tool calls?──yes──> run them in order ──> results (status ok/error) ──┐
       ↑                                                                              │
       └──────────────────────────── stop? (time, dollars, rounds, 6 failed rounds) ──┘
       no tool calls ──> the reply check (once) ──> the answer
```

Conversation state is saved to PostgreSQL by langgraph-checkpoint-postgres. Memories are retrieved before the answer and extracted after it ([memory.md](memory.md)).

`backend/services/graph/`: `streaming.py` holds the two entry points (`stream_with_memory_events` for chat and voice, `chat_with_memory` for wakes, pings and events), the system prompt and the SSE events. `tool_loop.py` is the one loop both run. `turn_window.py`, `tool_policy.py`, `tool_deadlines.py` and `history_window.py` are the pure decisions, `turn_trace.py` the trace, `takeover.py` the hand-over from an open model to Claude, `tools.py` the older tool bodies the toolset wraps.

## The toolset

`backend/services/toolset/`. **18 tools in one order on every surface** (`names.TOOL_ORDER`): chat, voice, pings, wakes, the pulse and events all get the same list, so they share one cached prompt and no surface is missing its hands.

| Tool | What it does |
|---|---|
| `bash`, `str_replace_based_edit_tool` | his shell and file editor ([computer.md](computer.md)) |
| `web_search`, `web_fetch` | the web |
| `browser`, `chrome` | his own invisible browser; yours, when you turn that on |
| `look` | a photo, a PDF or a screen, as a picture |
| `messages` | read iMessage, mail, calls; who someone is; stand down |
| `send_message` | the only way to text or email anyone |
| `tell_owner` | reach you: a note on Today, or a push |
| `memory` | memories, documents, his past (`history`), his other runs (`runs`, `tell_run`), `undo` |
| `schedule` | reminders, tasks, a wake for himself; your calendar and Reminders |
| `screen` | his stage, the household screen, the widget, the Mac app, the phone's lock-screen card |
| `plan` | a visible checklist |
| `pursue` | a goal he works at over days ([pursuits.md](pursuits.md)) |
| `call` | a phone call, when ElevenLabs and Twilio are set up |
| `devices` | the surfaces he is on, and which one you are using |
| `react` | an emoji on a message of yours |

- **A skill toggle only removes a tool** (`services/toolset/skills.py`): nothing else shortens the list. Custom MCP tools you install are appended, and count as reaching people ([integrations.md](integrations.md)).
- **A new tool goes last** in `TOOL_ORDER`, so the cached prefix before it never moves. It also needs a label in `frontend/lib/toolLabels.ts`.
- **The manual** (`services/toolset/manual.py`) is short and fixed: plan, act, look at the real result, fix or take another route, never give up silently. It has one version per guardrails setting, each byte-identical between turns.
- **Every failure looks the same.** A tool raises `ToolFailure` (`services/toolset/result.py`) and the model reads `Tool error: <the real reason>` with `status="error"`. Never return a failure as an ordinary string.
- **Retired names still work**: `names.alias_call` translates a call an old thread teaches, such as `send_imessage`.

## `TurnPolicy` — what a turn may do (`toolset/policy.py`)

Limits are a property of the turn, not a shorter tool list. A refusal is an honest `Tool error:` he can act on, never a missing tool.

- **`owner_asked`**: you are the one asking. It lifts the recipient rule, stand-downs and the Chrome typing rule.
- **`may_reach_people`, `may_push`, `may_schedule`, `may_wake_later`**: whether the turn may message, push, or leave something behind that runs later.
- **`reply_to`**: the chats this turn was asked in.
- **`max_turn_usd`, `deadline_s`, `max_output_tokens`**: its bounds.
- **`third_party`**: a friend's ping. What that narrows is `services/pings/scope.py`'s, asked before every call.
- **`dry_run_outward`**: an eval. Outward calls are recorded, never made.

**Defaults** (`default_policy`), when a caller sets none: your own sources (`chat`, `voice`, `widget`, `alexa`, your self-chat ping) may do everything. Edward's own turns and the hub's voice may reach people through the recipient rule. **Anything else is fail-closed**: it reaches nobody, so a new kind of turn that forgot its policy fails visibly.

**How much his own turns may do unasked** is `EDWARD_OWN_INITIATIVE`:

| | `ask` (default) | `free` |
|---|---|---|
| Messages | to a chat that asked him something, or that he is in a conversation with | to anyone, counted by the daily breaker (`EDWARD_PROACTIVE_SEND_MAX`, 15) |
| Files | from `~/edward-home` | any he may read |
| Your Chrome | search boxes and plain links | typing and clicking anywhere, except money (`EDWARD_CHROME_OWN_WAKES=search_only` keeps the old rule) |
| Your calendar and Reminders | read | read and change |
| Phone calls | when you ask | his call |

With `EDWARD_GUARDRAILS=off` every turn acts as yours does ([trust-boundary.md](trust-boundary.md#the-guardrails-switch)). Payments and card numbers are refused in every turn whatever the settings (`services/money_rails.py`).

## The one send (`toolset/messaging.py`)

`send_message(message, chat_id | to, files?, subject?)` is the only way to text or email a person. With a `subject`, or a mail id as `chat_id`, it is an email. Both pass the same checks, in this order:

1. Exactly one recipient.
2. Never you, from a turn you are not part of: `tell_owner` is how he reaches you. A reply in the chat he was asked in goes through.
3. A name must mean one person. Several matches come back as a list with their handles.
4. The turn may reach people.
5. Stand-downs hold unless you asked.
6. **The recipient rule**: you asked; or the turn was asked in this chat; or this chat addressed him in the last 24 hours; or it is a live conversation; or a wake writes for a pursuit you asked for (`loop=` names it, or the chat is one of its counterparties), counted against the daily breaker. Anyone else is your call.
7. The ten-minute dedupe: the same text to the same person isn't sent twice.
8. Files: never his credentials, and in his own turns only from his home.
9. The egress secret scan.
10. The transport, shielded from a cancel. Its failure raises.

With guardrails off, 2 and 4–8 no longer refuse; the useful fact rides on the result instead. iMessages go out from the Apple ID this Mac's Messages is signed into, which is yours unless you gave him his own (an `ADAPT:` note in `services/imessage_sent.py`; [ADAPTING.md](../ADAPTING.md)).

## The tool loop

`services/graph/tool_loop.py::run_tool_loop`. The streaming path forwards its events; the other drains them. Both get the same accounting, trace and endings.

- **One call** (`execute_call`): unreadable arguments are answered, never run; the same call that failed twice is refused the third time; the boundary checks (the ping's scope, the egress scan, taint) and the turn's policy come first; then the run under the tool's own timeout; then the failure contract, redaction, the work-rail events and the ledgers.
- **Several calls in one response** run in the order given.
- **When it goes badly**: after three rounds in which everything failed he is told to step back and think again; after six the turn stops.
- **Bounds**: 60 rounds (`EDWARD_MAX_TOOL_ROUNDS`, 0 for none); a dollar cap per turn ($3 when you asked, $1 otherwise, [settings](llm-and-quota.md#pay-per-token-the-claude-spend-ledger-and-the-daily-cap)); 300 s per model call; an hour for a streamed turn (`EDWARD_STREAM_TURN_MAX_S`); the caller's own deadline for a wake. Near the end, a tool's time is cut so 45 s remain to say what was done and what is left. The dollar cap is read before each round, so a turn can end a little over it.
- **The reply check**: asked in a chat and about to end without answering there, he is told so once. Nothing is forced. A ping's final text is its reply, and it never carries a tool call written out as text (`services/tool_markup.py`).
- **Endings are honest.** A turn that stops early says why. A closing call keeps the system prompt byte-identical and puts its instruction in a trailing note, so the cache holds.
- **Notes the loop adds are scaffolding**: marked, never read as you speaking, and removed before the thread is saved.
- **Anthropic's web search and fetch** run inside the model's response. They show on the work rail and in the trace, but the loop never executes them.

**The window.** `services/graph/turn_window.py` bounds the history before the turn; the turn itself goes whole, because changing an earlier result would break the model's own thinking and the cache. Each tool result is capped at 30,000 characters.

**The prompt's order** (`compose_system_prompt`): the fixed block first (your prompt, his character, the tool manual, the directives), then the route's own prompt, then what changes per turn. Anything that varies goes last ([why](llm-and-quota.md#the-prompt-cache)).

**The trace** (`services/graph/turn_trace.py`). His reasoning, each tool with its result and duration, and the memory hits are stored on the answer, so a reloaded chat shows the same work as the live one. Never stored: a message's body, text typed in a browser, or anything the secret scan flags.

## One turn at a time in a thread

`services/thread_turns.py`. A turn reads the thread at its start and writes it at its end, so two at once would lose one's messages. Both entry points hold a per-thread lock for the whole turn; other threads run side by side.

- Wakes and the pulse already hold the lock when they start their turn, so sources `mind` and `pulse` never take it again. Keep the name and signature of `mind_service.thread_lock(conversation_id)`.
- A turn started from inside a turn on its own thread sees that it holds the lock and runs on.
- A waiting turn gives up waiting after a long backstop, with a warning, rather than hang for ever.

## Stop, leaving, and a send in flight (2026-09-27)

- **Stop cancels the step in flight** at once (`routers/chat.CLIENT_GONE`), a slow model call included.
- **Every step of a streamed turn runs in one context** (`routers/chat._yield_with_heartbeats`). A fresh task per step would lose the turn's record after the first, and with it the send checks and the spend label.
- **The save is shielded.** Leaving right after the answer doesn't lose it; the thread is free once the save has landed.
- **A send that has started is finished and recorded** (`graph/tools._send_and_note`), so a stopped turn never leaves a text half-known.
- **A detachable client** (`services/chat_detached.py`) follows a turn that runs on its own: leaving never stops it, only its stop route does.

## Checkpoint history

The library keeps every version of every thread it ever wrote, so a long-lived thread would grow without end. Each turn trims what it saves, and `services/graph/history_window.py` keeps a tool result with the call that made it. `backend/scripts/gc_checkpoints.py` removes old versions and keeps each thread's latest.

Images and PDFs are paid for once, in their own turn: the saved thread keeps a line with their ref, and `look` opens them again ([media.md](media.md#saved-history)).
