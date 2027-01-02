# Memory: the store, extraction, decay, sleep, documents

What Edward remembers, who he heard it from, how long it lasts, and how any of it is undone.

Files, in `backend/services/`: `memory_service.py` (the store, search, extraction), `memory_tidy.py` (the night), `memory_decay_service.py`, `change_history.py`, `commitment_service.py`, `reflection_service.py`, `deep_retrieval_service.py`, `entity_service.py`, `document_service.py`, `provenance_service.py`, `forget_service.py`, `correction_service.py`, `about_owner.py`, `search_tag_service.py`; tool: `toolset/memory.py`.

## The store

PostgreSQL with pgvector. Embeddings are all-MiniLM-L6-v2 (384 dimensions), on the CPU. Search is 70 % vector similarity and 30 % keyword, where rare words weigh more, so a name finds its row.

Every row says:

| Field | Values |
|---|---|
| `memory_type` | `fact`, `preference`, `context`, `instruction`, `intention` |
| `origin` | `heard` (the owner said it), `read` (in a message or on a page), `thought` (Edward concluded it), `did` (an act and its result) |
| `about` | `owner`, `contact`, `self`, `world` |
| `temporal_nature` | `timeless`, `evolving`, `temporary` |
| `valid_until` | a row past it is retired: kept, no longer retrieved |
| `source_ref` | the conversation, turn or message it came from |

Ranking is similarity, then recency, then who said it: a pin the owner confirmed (`source_ref` kind `owner_confirmed`) first, what the owner said next, Edward's own notes last. There are no tiers.

Nothing is deleted except by verified forget, by `memory(action="forget")` in the owner's own conversation, or by the owner in the Memory room.

## The memory tool

`memory` has search, history, runs, tell_run, remember, update, undo, close, why, forget, log, and doc_read, doc_write, doc_edit. Two are worth knowing:

- **`undo`** puts back what a memory or a page said before. Every change of a row's words, kind or horizon, and of a page's text, title or tags, leaves the old version in `memory_changes` (`change_history.py`), whoever made it. Undoing twice brings the change back.
- **`why`** says where a memory came from.

With `EDWARD_GUARDRAILS=on` (the default), what the owner said changes only in the owner's own turn: a wake, an event or a friend's ping gets `Tool error: … told me that themselves`. Edward's own rows he changes freely.

## Extraction profiles, and who said it

After each turn a background call reads the conversation (text only, clipped) and stores what will still be useful. The profile depends on whose turn it was:

| Profile | For | Rule |
|---|---|---|
| `chat` | the owner's own turns | may store what the owner said as `heard` |
| `heartbeat` | pings and messages from others | what others said is `read`, never the owner's word |
| `mind` | wakes | a pack is not the owner speaking: `read` or `thought`, no instructions, and usually nothing |
| `scheduled_event` | a fired event | its trigger is text Edward wrote to himself: never `heard` |

**An instruction is the owner's only when the owner said it in a turn of their own**: chat, voice, the widget, Alexa, their self-chat, or their own `@Edward` words read alone. Without this, Edward's own guesses come back a week later as the owner's standing rules, and every wake that reads them makes them look better supported. For the same reason:

- a wake, the pulse or a fired event never reinforces a row; reading your own notes is not evidence;
- what is said at the household hub is `heard` but not counted as the owner's word, since a guest may be speaking;
- an instruction keeps the scope it was given in: "you can speak up here", said in one chat, is not a rule for every chat.

Conflict detection compares a new row with live ones and adds, merges or updates. It never rewrites a pin, and never folds a one-off ("oat milk this week") into a lasting statement ("likes oat milk").

**Corrections.** "555-0134 belongs to Parker, not Mike" retires the rows that said Mike (`correction_service.py`).

**Looked-up facts about people.** When a turn finds someone's address or birthday in a chat, the row is filed under that person and remembers where it was found, so the next look starts from it.

## Horizons

- A new temporary instruction or preference gets 30 days, unless it is sensitive (below).
- A preference is `evolving` unless said otherwise; a thought is `temporary`.
- An intention lives until `close_intention`, or until an end it was given.

## Use

`last_used_at` is stamped when a memory reaches a turn's final context or an answer draws on it, except when Edward's own note is shown back to him in his own turn. `shown_count` counts every showing, so the daily report can tell "never useful" from "never shown".

## Sleep: the only consolidator

There is no consolidation loop. Each night `memory_tidy.py` reads the rows nobody has read twice, a subject at a time, with the older rows closest to them and the page about the owner. For each it says keep, fix, merge or retire. One order that became nine rows becomes one. A few of the longest-unread rows come along, so the whole store is read again over some weeks.

It may reword anything, the owner's rows included; otherwise a finished errand would stand as a rule for good. What makes that safe is the way back, not a refusal. Nothing is deleted, every change is in `memory_changes`, and the whole night can be undone with `run_memory_decay.py --revert-stamp <stamp>`. `EDWARD_NIGHTLY_TIDY=off` turns it off.

The nightly also rewrites two pages that every turn reads:

- **`Edward: state`**: what he is doing and watching. Never delete it.
- **`Edward: about the owner`**: home, people, work, standing preferences (`about_owner.py`). Money, health, accounts and security are kept off it. Turns somebody else started do not carry it. `EDWARD_ABOUT_OWNER_REFRESH=off` stops the refresh.

## Decay

After Sunday's nightly, `decay_stale_memories` stamps `valid_until` on rows past their horizon: 30 days for temporary, 60 for evolving, 180 for timeless. It never deletes. It holds:

- what the owner said, and pins;
- sensitive content in the owner's world: pets, health, family, money, someone in distress, and the names in `EDWARD_SENSITIVE_NAMES` and `EDWARD_HOUSEHOLD`;
- who people are: an address, a partner, a job, a birthday, how to reach someone;
- open intentions, rows used in the last 30 days, and lasting rows the tidy kept in the last 60.

`EDWARD_MEMORY_DECAY=hold` makes the pass a preview. `backend/scripts/run_memory_decay.py` is a dry run unless you pass `--apply`. **If you bring a store from an older Edward, run the dry run and read its list before the first Sunday.** An instruction the owner wants kept for good should be a pin.

## The commitment ledger

`commitment_service.py` keeps what somebody owes: the owner, Edward or someone else, with a due date and where it was said. Rows are written beside memory extraction; a near-duplicate is not written twice. The nightly is shown the stale ones, `EDWARD_JANITOR_BATCH` at a time, and closes what is over; code closes only one whose source is gone. `EDWARD_COMMITMENT_LEDGER=off` stops it.

## Finding more

- **Reflection** (`reflection_service.py`) asks a few follow-up queries after a turn and keeps the rows for the next one.
- **Deep retrieval** (`deep_retrieval_service.py`) rewrites a hard question into several searches, only when the message calls for it.
- **Entities** (`entity_service.py`) link memories to people. An alias is learned only when it names someone, never a pronoun or a relation, and never another person's name.
- **Search tags** (`search_tag_service.py`) name conversations.

## Documents

`document_service.py`: longer pages, searchable, with tags. The `Edward: …` pages (state, playbook, about the owner) are protected from deletion.

## Verified forget

"Forget everything about the surprise party" makes a plan first: the exact memories, pages and links it would remove, shown to the owner. Applying it deletes exactly that plan, with its history (`forget_service.py`, `POST /api/memories/forget`).

## Checking it

`backend/scripts/memory_health_report.py` writes a daily row that `GET /api/health/report` shows; it never pushes. Embedding-free tests run with `EDWARD_FAKE_EMBEDDINGS=1`.
