# Pursuits: a goal Edward works at over days

Everything else Edward does is one turn long. `wake_me` brings him back at a time; a pursuit brings him back to a *thing*: three quotes for a fence, a used lamp under a price, a friend's trip dates until they are settled.

Files, in `backend/services/`: `pursuit_logic.py` (pure: pacing, stopping, rendering), `pursuit_service.py` (the database), `toolset/pursue.py` (the tool), `watch_logic.py` and `watch_service.py`, `spool_service.py`, `jobs.py` and `job_runner.py`, `errands.py`, `loops_seed.py`; routes: `backend/routers/pursuits.py`.

## The shape of one

| Field | |
|---|---|
| `title`, `goal` | what it is, and **what done looks like** |
| cadence, next look | how often to look (5 minutes at least), or none when it only watches |
| watch | what arriving would matter: people, chats, senders, words |
| log | his own stamped notes, bounded; this is how he picks it up again |
| sources, ceiling, terms | where he looks, the most the owner will pay, the owner's conditions |
| counterparties | who he is dealing with, and where each one stands |
| finds | listings worth showing, each once |
| jobs | the scripts that do the repeated looking |
| budget, looks | facts shown to him and the owner |
| deadline | when to stop |
| `owner` | `owner` for the owner's tasks, `edward` for goals of his own |

The log is the design. It is not a chat thread: he curates it, it stays small, and a month-old search costs nothing to resume.

## The loop

1. The `*/5` sweep finds what is due, with no model, and asks for **one** `pursuit` wake for all of it (up to five at a time; the rest stay due).
2. The wake's pack carries each due pursuit with its goal, its terms, what changed since the last look and its log.
3. He works, then leaves a note, changes the next look, asks the owner, or closes it.

Every other wake sees the open pursuits too, so what he is committed to shapes the rest of his time.

## What stops an indefinite loop

- **The look is counted before the turn.** A wake that crashes or says nothing has still spent a look and moved the next one, so a broken pursuit can't be asked for on every sweep.
- **The deadline** closes it. The pack says which look is the last, and that he can extend it.
- **The daily spend cap** covers every wake ([llm-and-quota.md](llm-and-quota.md)).
- A pursuit's own budget and its number of looks are facts, not stops. Passing the budget tells the owner once.

A task that ended on its own gets one more wake to tell the owner what was done and why it stopped. If that says nothing within two hours, one plain note goes on Today. **The owner always hears that it ended.**

## Updates and questions

- `tell_owner(pursuit=<id>)` ties an update to the task. It lands in the chat the owner asked in, and a reply to it goes back to the task.
- How often to write follows the owner's words ("only when there's one to buy"); with none, it is his judgement, with "last heard from you 4 days ago" in the pack.
- `pursue(action="ask")` puts a question to the owner as a card ([push-and-notes.md](push-and-notes.md#a-question-is-a-card)). The rest of the task keeps moving meanwhile.

**The ceiling is a fact, never a gate**, and Edward has no way to pay: an offer over the ceiling says so in the log, and buying is the owner's to do.

## Watches and script jobs

Repeated looking should cost nothing when nothing changed.

- **A watch** (`pursue(action="watch", watch={who, chats, email_from, subject, keywords, match})`): every listener passes what it stored to `watch_service`, which puts a matching event on the log and makes the pursuit due. A watch that keeps bringing wakes that do nothing slows down by itself: its matches then arrive together, one wake every few hours, and the pack says so.
- **A script job** (`schedule(kind="script")`) runs a command of his on a cron with no model. Only a changed output, or a failure, wakes him.
- **A long job** (`~/bin/jobs run --for <id> -- COMMAND`) goes on without the shell that started it, and wakes him once when it ends, with the log. Jobs run on this Mac.
- **The outbox.** His shell can't reach the backend, so `~/edward-home/bin/edward wake|log|note|wish` drops a small file that the sweep picks up (`spool_service.py`).

Worked examples are seeded into `~/edward-home/skills/` at startup. A file he changed is never overwritten, and one he deleted stays deleted.

## His own loops

Code gives Edward senses, memory and hands; he decides what to keep an eye on. Nothing creates a loop for him. `pursue(action="start_own")` is a goal he wants for himself: learn something, make something for the house. Free wakes lead with these. In a turn the owner asked for, the goal is the owner's, whatever he calls it.

## Writing to someone for a pursuit

With the guard rails on (the default), a wake can write only to a chat that is already talking to him. A pursuit you asked for is the exception: when `send_message` names it with `loop=`, or the chat is one of its counterparties or watched chats, your ask covers the send (`pursuit_links.on_owners_errand`). It still counts against the daily breaker (`EDWARD_PROACTIVE_SEND_MAX`). Goals of his own, and pursuits somebody else's message opened, get no such cover: he leaves you a note instead.

## Choosing a loop

What makes him choose well is seeing, at the end of a turn, what will *not* come back by itself: a speak wake's pack ends with what closes when it finishes, and a watch already filled in that he may use, change or ignore. When the owner hands him something that takes days, the start result asks for the plan, the first step and when they'll next hear from him.

## Stop means stop

"Stop looking for the lamp" has to end everything, or a later wake finds a leftover intention and starts again. `errands.py` links whatever he starts (wakes, jobs, calls, intentions, promises, coding sessions) to the errand it is for, without him passing an id. A stop ends the pursuit and all of that, names each thing it ended, and lists apart from them what only looks related, for him to judge.

The stop is remembered. Every wake is shown recent stops, and a turn about to start the same thing again is told first. Work the owner asked for separately stays. What can't be taken back, such as a call already on the line, is said.

**Pausing** takes an end date or none (`pursue(action="pause", until=…)`), and a paused pursuit comes back by itself.

## The owner's side

Settings → Work → **Working on** shows every pursuit with its finds, log and spend, and Look now, Pause and Stop. Today shows a card for each, a question under what needs the owner, and on Sundays a line for each task.

Routes: `GET/POST /api/pursuits`, `GET/PATCH/DELETE /api/pursuits/{id}`, `POST /api/pursuits/{id}/check` (202).

## Adapting this

There is no list of sites or sellers in code. To teach Edward a kind of errand, write a skill file in `~/edward-home/skills/<name>/SKILL.md`, or ask him to.
