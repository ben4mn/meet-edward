# Noticing, then speaking

How Edward reads what comes in, notices the few things that matter, and decides whether any of it reaches the owner. Where a reach then lands is [push-and-notes.md](push-and-notes.md); the wakes are [mind.md](mind.md).

Files: `backend/services/noticing_service.py`, `services/speak_gate.py` (pure), `services/prep_look.py`, `services/missed_texts.py`, `services/proactive_reply_service.py`, `services/reach_service.py`, `services/care_watch.py`.

## Turning it on

`EDWARD_PROACTIVITY`, read per call:

| Value | What runs |
|---|---|
| `off` (default) | Messages are stored and stamped, with no model call. Pings are answered and promises kept; nothing else speaks up. |
| `shadow` | The noticer and the gate run and record what they would have done. Nothing is said. |
| `notice` | The whole path. |

It needs a listener turned on ([heartbeat.md](heartbeat.md)). Go up one step at a time, and run `backend/scripts/notice_eval.py` first (real money, on a `*_test` database, every send held). Exit 2 means a case failed: leave the setting where it is.

## The path

```
inbound batch → code pre-filter → the noticer → noticings → the gate → the speaker → tell_owner
```

1. **The pre-filter** drops pings, Edward's own echoes, tapbacks, empty lines and chats that asked him to stay out. A secret in the owner's own line becomes a `security` noticing, with the value never stored.
2. **The noticer** is one call to the `background` model (`EDWARD_NOTICE_MODEL` overrides) over the new lines, the last lines of each chat, the owner's own recent lines, open noticings and what is coming up. It returns noticings: two facts that disagree, a deadline closing, someone waiting only on the owner, an offer of help he can back up. Each must cite message lines from the pack; one that cites nothing, or something that wasn't there, is dropped with its rule named in the log.
3. **A precheck** reads the chat again before a full turn is spent: if the owner has already answered, or the claim has the writer backwards, the noticing ends there (`EDWARD_NOTICE_PRECHECK`, default `on`).
4. **The gate** (`speak_gate.decide`) is pure and picks: silent, hold, journal, note, ambient, push or thread.
5. **The speaker** is a `speak` wake. It checks the claim against the sources, does what can be done, and then tells the owner once. It may also decide to drop it.

A pass that fails is marked failed and retried once by the sweep. It is never recorded as a quiet day.

## The gate

First match wins. What stays code: the spend cap, evidence, a stand-down or an open ping in that chat, too late to matter, not yet (held until the lead time before the deadline), letting the read state settle for a few minutes, and at most two speaks in one chat an hour (`EDWARD_SPEAKS_PER_CHAT_PER_HOUR`).

## Judgment over code

Some rules were right most of the time and silently wrong the rest: "the owner is already in that chat", "I said this yesterday", "this has no deadline". Under `EDWARD_SPEAK_GATE=advice` (the default) they don't silence anything. They travel with the noticing as a plain fact ("the owner replied in this chat 4 min ago") and the speaker weighs them. `strict` makes them silence again.

With guardrails on, a push in quiet hours still waits as a note, unless it is about travel that closes within three hours ([push-and-notes.md](push-and-notes.md#the-rules)).

## Act, then tell

The speaker does the part that can be done before it speaks: it looks the booking up, drafts the reply, checks the opening hours. The message to the owner then says what was done and what is left for them. A reply is drafted and marked "not sent"; sending to someone else stays the owner's choice while guardrails are on.

**Standing in** is the exception, and off by default (`EDWARD_STAND_IN` = `off` | `shadow` | `on`): answering a plain factual question, or correcting a fact the owner just got wrong, in a close one-to-one chat, never about money, health or security.

## What to prepare for is his choice

(`prep_look.py`) Edward reads each new calendar event once, with the owner's instructions and his own playbook beside it, and says whether preparing would help, with what, and how long before. The answer is kept, so most sweeps ask no model. A small word list runs beside it (`EDWARD_PREP_WORDS=off` ends it; `EDWARD_PREP_LOOK=off` ends the look). Only in `notice` mode does preparing happen.

## The texts the owner missed

(`missed_texts.py`) "Parker needs a reply" for every new text is noise. The useful card is the one the owner really passed over. So Edward reads the chats with something new, once, with the facts a person would go by: when each line came, whether it was read, what the owner wrote there since and whom else they were texting meanwhile. He says `missed` (Today shows it), `later` (and when to look again) or `fine`. The card leaves when the owner writes there. `EDWARD_MISSED_TEXTS=off` ends the cards.

## Chiming in

(`proactive_reply_service.py`) Writing in other people's threads unasked, **from the owner's number to real people**, is the riskiest thing in this file, so `EDWARD_PROACTIVE_REPLIES` is `off`. `shadow` records what he would have sent, and `on` sends it. Either way a chat that asked him to stay out, a `security` noticing and a chat at its hourly limit (`EDWARD_PROACTIVE_REPLIES_PER_CHAT_PER_HOUR`) are refused before any model is asked. Read a few weeks of shadow rows before you turn it on.

## The late-dose alert

`care_watch.py` is code, not noticing: no model, no `EDWARD_PROACTIVITY`, no spend cap. When a **timed** dose on the household hub is still unlogged 45 minutes after it was due, the owner gets one push for that pet and slot, at any hour. `window` items never alert, and a dose more than four hours late stops alerting. `EDWARD_CARE_WATCH=off` turns it off ([hub.md](hub.md)).

## The sweep and the report

The `*/5` `proactive_sweep` runs the upkeep with no model: held noticings that are due, failed passes, promises whose time came, outcomes, expiry and a 30-day prune. `GET /api/health/report` → `proactivity` shows noticed, spoken, pushed and ignored, and a verdict; a noticer that stopped reads `stalled`, one that fails reads `failing`.

## Adapting this

Every complaint or "nice catch" from the owner is worth a new fixture in `backend/services/notice_eval.py`. The existing ones are invented, so add your own kinds of day, with invented names.
