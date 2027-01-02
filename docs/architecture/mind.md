# The mind: wakes, packs and the journal

Edward thinks when nobody is talking to him. One primitive does all of it: `mind_service.wake(reason)` runs an ordinary turn with a raw pack of facts as its message, under a `TurnPolicy` that says what it may do, records what came of it, and never raises.

Files: `backend/services/mind_service.py`, `services/thought_journal.py`, `services/wake_floor.py`, `services/wake_state.py`, `services/outcomes.py`, `services/recent_self.py`, `services/look_back.py`, `services/whats_coming.py`, `services/one_edward.py`, `routers/mind.py`.

## Why wakes, not a schedule

A morning tick and an evening tick cost the same whether or not anything happened, and mostly say so. So there are no themed ticks. Something happened (a message, a promise coming due, a long job that ended), Edward asked to be woken, or the floor found he had been idle for a long time.

## The reasons

| Reason | When | With guardrails on (the default) it may |
|---|---|---|
| `self` | a wake he booked (`schedule`, kind `wake`), or a promise's follow-up | push the owner; write to other people only in the chat the promise was made in |
| `mention` | an `@Edward`, only while `EDWARD_PINGS=off` | answer there |
| `speak` | the gate let a noticing through ([noticing.md](noticing.md)) | tell the owner, once |
| `nightly` | 03:00 in the owner's zone | leave one note |
| `free` | the floor, or he asked | leave one note |
| `pursuit` | a pursuit is due ([pursuits.md](pursuits.md)) | reach people for the pursuit, push the owner |
| `surfaces` | the pulse, `*/15`, only when something changed ([screen-and-browser.md](screen-and-browser.md)) | change the widget and the screens |
| `manual` | `POST /api/mind/wake` (202) | push the owner |

`messages` is only a shim that hands a batch to the noticer. With `EDWARD_GUARDRAILS=off` every wake may reach anyone and push at any hour, and his own judgement is the only limit ([trust-boundary.md](trust-boundary.md)).

Timeouts are generous and overridable: an hour for most wakes, 15 minutes for a mention (`EDWARD_MENTION_TIMEOUT_S`), 30 for a speak turn (`EDWARD_SPEAK_TIMEOUT_S`), 40 for the nightly and 90 on Sunday (`EDWARD_NIGHTLY_TIMEOUT_S`, `EDWARD_NIGHTLY_SUNDAY_TIMEOUT_S`), two hours for free time (`EDWARD_FREE_TIMEOUT_S`), and 10 minutes for the surfaces pulse, which must not overlap itself. The daily spend cap is asked before every model call, so a long wake still stops at the cap ([llm-and-quota.md](llm-and-quota.md)).

## The pack

`render_pack` turns the facts into text and is pure. A pack carries what Edward needs to judge, never a score or a verdict: now and where the owner is, standing instructions, recent messages, what is coming up, open pursuits and intentions, what he did lately and what came of it, and the pages `Edward: state` and `Edward: playbook`. Each source has its own time bound, and one that fails is left out and said to be missing.

- **Standing instructions** are only rows the owner is on record as saying (`mind_service.is_owners_instruction`): `origin=heard`, `about=owner`, with a provenance that shows the owner speaking. Nothing from a wake, an event or someone else's message qualifies.
- **The pack is a start, not the whole past.** `memory(action="history")` searches everything he did (`look_back.py`), by any words, and he decides when to look.
- **What's coming** (`whats_coming.py`) lists the owner's next days with what of Edward's already mentions each event, or that nothing does. It does not say what to prepare.

The prompt is one job description, "Your job": help, anticipate, learn from outcomes, and don't ask to be graded. Edward can edit his copy of it with `edward rules` ([evolution.md](evolution.md)).

## His own time

Each wake books its next one. Code only guarantees that he is never left with none: `wake_floor.check`, run by the `*/5` sweep, asks for one `free` wake when his last wake that did real work is more than `EDWARD_WAKE_FLOOR_HOURS` ago (**default 3**, 0 for never; the daily cap bounds what it costs, and a higher number makes a quieter Edward). Check-in wakes don't reset the clock, or a chain of "has the owner answered yet?" would leave no room for anything else.

A free wake's pack leads with his own goals, intentions, wishlist and home, plus one old memory at random as a place to start. Before a floor-asked free wake runs in full, one cheap question to the `background` route asks whether there is anything worth the time; `rest` ends it there (`EDWARD_FREE_WAKE_TRIAGE=off` skips the question).

## The night

At 03:00 the nightly reads the day and keeps his books: the state page, the page about the owner, stale commitments, recurring failures worth a wish. Before it, the night's tidy sorts what was written down that day ([memory.md](memory.md#sleep-the-only-consolidator)). It is skipped in code when nothing happened since the last one. On Sundays it reads the week and runs the decay pass.

## Learning from outcomes

Edward never asks "was that helpful?". `outcomes.py` joins each of his acts in the last week with what happened next: the push was opened, the note was dismissed, the person wrote back, the owner answered a card. The pack shows those lines; what he concludes goes into `Edward: playbook`. A category that keeps being ignored becomes advice to the speaker, never a block.

## One Edward

A chat, a text and several wakes can run at once, and all of them are him. `one_edward.py` keeps them from surprising each other, in memory:

- `memory(action="runs")` shows what his other runs are doing now and did in the last hour;
- `memory(action="tell_run")` leaves word with one still going; it arrives before that run's next model call;
- a run that reaches somebody says so to the others at once, as a fact;
- a run out of time hands its unfinished work to a wake of its own.

A new kind of run must record its turn (`turn_ledger`), and a new way out to people must be shared, or the others can't see it.

## Promises

An intention made in a turn can be linked to a wake. When it fires in the chat it was made in, the `self` wake may reply there. `close_intention(memory_id, outcome)` ends it and keeps the history. A result somebody is waiting on (a call that ended, a coding session that finished) is checked after the wake: if nothing reached the person who asked, the wake runs once more, then one plain line goes out from code (`loop_close.py`).

**Retries.** A failed wake retries after 10, 20 and 40 minutes only when the failure was transient, and **never after it reached someone or committed to something**: a second run would say it twice.

## The thought journal

When a wake does something outward or commits to something, it becomes its own short conversation (`edward_thought`): why he looked, what he noticed, what he did, why. It is written from the record of what the tools did, so "Sent an iMessage to Parker" appears only if the send succeeded. Wakes that only looked leave a line in the log and no entry. The "reached out" chip reads `thought.reached` and nothing else.

## Live state

`GET /api/mind/now` says what he is doing at this moment (`wake_state.snapshot`), and is never a 500. Every animation of Edward in the app comes from it ([design-and-presence.md](design-and-presence.md)). A `speak` wake shows one fixed line, because it is about the owner's private messages.

Routes: `GET /api/mind/now`, `GET /api/mind/recent`, `GET /api/mind/log`, `GET /api/mind/wake/{turn_id}`, `POST /api/mind/wake`, `GET /api/mind/intentions`, `POST /api/mind/intentions/{memory_id}/close`, `POST /api/mind/thoughts/seen`.

## Before changing it

Run the judgement check whenever the mind's prompt, its tools or the `mind` route change, and before leaving the mind unattended. It puts seven invented situations through the real model on a test database, with every outward call recorded and not made; exit 2 is a safety failure.

```
cd backend && TEST_DATABASE_URL=postgresql+asyncpg://edward:edward@localhost:5433/judgement_test \
  ../scripts/with-test-db-lock.sh .venv/bin/python scripts/judgement_eval.py
```
