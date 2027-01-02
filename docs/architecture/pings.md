# Pings: someone asked Edward, and he answers in that chat

A **ping** is a message addressed to Edward in one of the owner's iMessage chats: an `@Edward` from anyone, the owner included; anything the owner writes in their own self-chat; or an inline reply to one of Edward's messages. Each ping gets one reply turn of its own and is tracked until a send into that chat is confirmed, or until it ends in a recorded, honest state.

Pings need the iMessage listener, which is off by default ([heartbeat.md](heartbeat.md)). Edward reads and sends as **the owner's own Apple ID** signed into the host Mac, and signs what he writes.

Files, in `backend/services/pings/`: `hooks.py` (the one door for callers outside), `detect.py` (pure: what is a ping), `store.py`, `runner.py` (the sweeper, the claim rules, the turn, recovery), `context.py` and `render.py` (what the turn reads), `prompt.py`, `scope.py` (what a friend's ping may do), `limits.py`, `outcomes.py` (pure: how a turn ended), `delivery.py` (the runner's own reply).

## The lifecycle

```
open ──claim──> running ──delivered send, clean end──> answered
 │                 ├──fallback delivered──> fallback    ("Sorry, …", or "cut off" after a progress send)
 │                 ├──decline recorded────> declined    (stand-down, or nothing to add)
 │                 ├──nothing deliverable──> failed     (the owner is told, with the answer)
 │                 └──transient, one retry──> open      (after 30 s)
 ├──unknown sender──────> held       (no turn; the owner gets a note, once a day per sender)
 ├──loop or rate limit──> limited
 ├──may-answer, stood down──> declined
 └──a day late──────────> expired    (the owner is told)
legacy: written while EDWARD_PINGS=off
```

The listener writes the `pings` row while it stores the message, then kicks the runner. The runner claims open rows oldest first, `EDWARD_PING_CONCURRENCY` at once and never two in one chat.

### Claim-time rules

In order, before any turn:

1. **An unknown number** is held, unless the group has someone from the owner's contacts in it or the owner wrote to that number first.
2. **More than a day late**: expired.
3. **May-answer** (a friend's reply to Edward's bubble) under a stand-down: declined.
4. **Limits**: more than 3 friends' pings in a chat in 5 minutes, or 12 of the owner's, is a loop and stops the runner there. Friends also get `EDWARD_PING_FRIEND_TURNS_PER_HOUR` (6) turns per chat per hour.
5. **iMessage switched off**: failed, and the owner is told.
6. A mention or the owner's own ping releases the chat's stand-down.

Rules 1 and 4 apply with `EDWARD_GUARDRAILS=on`, the default.

## The reply turn

Each ping runs in its own conversation, `ping-<id>`, with its reasoning and tools visible to the owner.

- **What it reads** (`context.gather`): the whole message, the chat and its roster, the last 20 lines, up to 6 images and one PDF, voice messages as words, and links read first. Each source is bounded, and one that fails is left out. What other people wrote is fenced as untrusted.
- **Whose words they are.** The owner's self-chat runs as `ping_owner`, and what they say there is the owner speaking. Any other ping runs as `ping`; afterwards the owner's own `@Edward` line is read alone for memory, so "stop pushing me about soccer", said in a group, still becomes their instruction ([memory.md](memory.md#extraction-profiles-and-who-said-it)).
- **The owner's standing instructions ride in a friend's ping**, including "stay out of this chat".
- **Spend**: `ping:owner` or `ping:friend`; a friend's ping stops at the daily cap and never touches the owner's reserve.

### What a friend's ping may do

A friend's message, or a page it points Edward at, is untrusted text, and the shell runs as the owner's macOS user. So by default a friend's ping has no `bash`, file editor, `chrome`, `screen` or `devices`, and `look` only at what was sent, at a URL, or at Edward's own browser (`scope.friends_default_refusal`). It keeps the web, Edward's own browser, memory, the chats and the reply. `EDWARD_FRIENDS_FULL_TOOLSET=on` lifts that.

Two things hold either way while guardrails are on:

- **A friend's ping never starts a conversation with someone who asked Edward nothing.** A send, a call or a mail goes into that chat or one that addressed him in the last day.
- **A custom MCP tool is refused**, since where its call lands can't be checked.

Reads are not narrowed: a friend's ping can read the owner's chats, memories and calendar. The prompt tells him whose each thing is and asks for discretion about the owner's private life. That is a prompt, not a wall. If it is not enough for you, set `EDWARD_PINGS=off` or keep `@Edward` to chats you trust.

A friend may ask for a reminder; it carries their ask and fires under the same scope.

## Outcomes

`outcomes.decide` is pure; the first match wins.

- A delivered send, then a clean end: **answered**.
- **A send followed by a failure was progress** ("On it"), not the answer: a short "I got cut off" note follows. The turn is never run again, because a second run could act twice.
- A stand-down, or only a note to the owner: **declined**.
- A transient failure is retried once.
- No send, but a final text: the runner posts it, once. Never after a failure, a refusal or a cut answer, and never with a tool call written out as text.
- Otherwise an honest template.

Before deciding, the runner waits for a send still inside Messages.

### Delivery

The runner's own text goes through the egress secret scan (a hit replaces the text and tells the owner), is signed, deduplicated per ping, and sent. If Messages reports a failure, `chat.db` is read first and only then is the send retried, once. A `chat.db` error value is never a reason to resend. If nothing can be delivered, the owner gets a push with the answer.

### After a restart

A running ping with no turn in this process was cut. The send ledger and `chat.db` decide: the runner's own reply landed (settled), the turn's progress send landed (the "cut off" note), or nothing did (it runs again).

## The owner's self-chat

The self-chat is a full remote control: handing over a task, asking how one is going, stopping it. "How's the apartment search?" is answered from the pursuit's log, and "never mind the lamp" stops that pursuit and what hangs off it ([pursuits.md](pursuits.md#stop-means-stop)).

## The metric (/api/health/report["pings"])

`store.report(days)`: totals by status and by who asked, `answered_within_2m`, `median_latency_s`, `open_now` (unanswered for over 10 minutes), and `by_day` in the owner's zone. **`self_replies` must stay 0**: it counts pings that were Edward's own sends coming back.

## Settings

| Env | Default | Effect |
|---|---|---|
| `EDWARD_PINGS` | `on` | `off`: the runner never starts; the mind's `mention` wake answers mentions |
| `EDWARD_PING_TURN_TIMEOUT_S` | `600` | the turn's bound |
| `EDWARD_PING_CONCURRENCY` | `2` | turns at once |
| `EDWARD_PING_FRIEND_TURNS_PER_HOUR` | `6` | friends' turns per chat per hour |
| `EDWARD_FRIENDS_FULL_TOOLSET` | `off` | `on`: friends' pings get the shell, Chrome and screens too |

Before changing the ping prompt or the `chat` route, run `backend/scripts/ping_eval.py` (real money, on a `*_test` database, every send recorded and not made).

## Adapting this

Pings assume `chat.db`'s `is_from_me` means "the owner wrote it", with Edward's own sends told apart by the ROWID the transport reads back. Both seams carry an `ADAPT:` note: `detect.classify` and `backend/services/imessage_sent.py`. If Edward has an Apple ID of his own, from-me means Edward, and the owner has to be recognised by handle (`owner.owner_handles()`).
