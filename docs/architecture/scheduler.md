# Scheduled events and the scheduler

Reminders, tasks for later, wakes and Edward's own upkeep, all rows in `scheduled_events`, run by one in-process loop.

Files: `backend/services/scheduler_service.py` (the loop), `backend/services/scheduled_events_service.py` (the rows), `backend/services/timezone_utils.py`.

## The loop

Every 30 seconds the scheduler claims what is due (`SELECT … FOR UPDATE`, so nothing fires twice) and runs each event as its own task. **It never blocks on work**: a slow event does not delay the next one, and an event in flight is not started again. One booked for sooner than the next poll runs at its time. An ordinary event is bounded at an hour; wakes and the pulse have their own bounds. A failed recurring event still moves to its next time. The loop's liveness stamp is what the watchdog reads (`EDWARD_SCHEDULER_ALIVE_PATH`).

**Times are the owner's zone, never the host's.** A cron pattern or a time without a zone is read through `timezone_utils.local_naive_to_utc`. Python's plain `dt.astimezone()` uses the Mac's zone; where the two differ, a recurring event lands in the past and is due again the moment it finishes. Check Settings → Locale before you trust a schedule.

## What runs

| Kind | Cron | What it does |
|---|---|---|
| ordinary event | the owner's or Edward's | a turn with the full toolset, under the policy of who made it |
| `mind_wake` | once | `wake("self")`, or a pursuit's wake with its log |
| `script_job` | his | a command in his shell, no model; a changed output or a failure wakes him |
| nightly tick | `0 3 * * *` | the nightly wake ([mind.md](mind.md#the-night)) |
| `expression_pulse` | `*/15 * * * *` | a code check; a model turn only when something changed ([screen-and-browser.md](screen-and-browser.md)) |
| `proactive_sweep` | `*/5 * * * *` | code only, below |

The last three are seeded at boot, once each. They are plumbing and never show on Today. Nobody needs to seed a morning or evening tick: Edward paces himself, and the sweep's wake floor is the only backstop ([mind.md](mind.md#his-own-time)). Seeds left by an older version are cancelled at boot.

### The sweep

`proactive_sweep` is how things happen without a model asking: the outbox of his scripts, the late-dose alert, finished jobs and coding sessions, held noticings, pursuits that are due or past their deadline, snoozed pushes and the wake floor. One part failing never stops the others, and each pass prints a `[sweep] ok …` line.

## An ordinary event

- **Its thread**: `event-<id>`, with a short history of its own, never the owner's chat. Its final text goes to the thread that made it, without a turn running there.
- **Its trigger** says when it last fired, what it last concluded, why it was made, its own id and how to cancel it.
- **Its reach** follows who made it. The owner's own reminder is the owner's turn. One a friend asked for in a ping fires under the friend's scope ([pings.md](pings.md#what-a-friends-ping-may-do)).
- **Its memory**: extraction runs under the `scheduled_event` profile, so text Edward wrote to himself is never stored as the owner's words ([memory.md](memory.md#extraction-profiles-and-who-said-it)).

Each row is stamped with the errand it belongs to. An event whose errand the owner stopped is not run, and cancelling an event closes the intention behind it ([pursuits.md](pursuits.md#stop-means-stop)).

## When the credit runs out

While the Claude credit is out, an event that needs a model turn is `paused`, not failed, and runs when the credit is back. Code-only work, the late-dose alert included, goes on. Code that asks "is there one already?" must look at pending, processing and paused rows (`scheduled_events_service.LIVE_STATUSES`).

## Using it

Edward's tool is `schedule` (add, list, cancel; kinds for a task, a reminder, a wake and a script). The owner's side is `GET/POST /api/events` and `GET/PATCH/DELETE /api/events/{id}`.
