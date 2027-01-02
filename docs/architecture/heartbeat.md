# The heartbeat: what comes in

How the owner's messages and mail reach Edward: three listeners, one small cycle, and the hand-off to the mind. In the app this is called **Listening**; owner-facing copy never says "heartbeat" or "triage".

**Every listener is off on a fresh install.** The owner turns each on in Settings → Listening (`heartbeat_config.imessage_enabled`, `email_enabled`, `gmail_enabled`). With iMessage off, nobody can ping Edward from Messages and noticing has nothing to read.

## The listeners

(`backend/services/heartbeat/`)

| Listener | Reads | Needs |
|---|---|---|
| `listener_imessage.py` | `~/Library/Messages/chat.db`, a look about every 10 s | Full Disk Access for the backend's python, `EDWARD_OWNER_HANDLES` |
| `listener_email.py` | Apple Mail's Envelope Index (`EDWARD_MAIL_ENVELOPE_INDEX`) | Full Disk Access, Mail set up on the host Mac |
| `listener_gmail.py` | Gmail's history API, every connected account from its own cursor | Gmail OAuth ([gmail-setup.md](../gmail-setup.md)) |

They **store events and nothing else**: one `heartbeat_events` row per message, deduplicated by `source_id`. The rules they share:

- **The watermark moves after the store**, so a failed write is read again rather than lost.
- **Old mail is skipped.** A message received more than a day ago is passed over while the mark still moves, so an outage does not come back as a flood.
- **Only an iMessage can ask Edward anything.** An `@edward` in a mail's subject starts nothing: anyone can write one.
- After its commit, each listener tells `watch_service.kick` which ids it stored, so a pursuit that watches for them becomes due ([pursuits.md](pursuits.md#watches-and-script-jobs)).
- `listener_state()` says when the last clean poll was; `GET /api/heartbeat/status` and the health report show it. An unreadable source is reported, never an empty day.

The iMessage listener also decides what is a **ping** and writes its row in the same transaction, under a SAVEPOINT, so a failure there costs the ping row and never the message. Edward's own sends coming back through `chat.db` are recognised by the ROWID the transport read back. See [pings.md](pings.md#the-lifecycle).

## The cycle

`heartbeat_service.run_heartbeat_cycle` takes the pending events, oldest first, strips SMS compliance footers (`inbound_text.py`) and gives the batch to `mind_path.run_mind_cycle`:

1. `identity_filter` drops what the owner wrote themselves, keeps one mention per chat, and skips what the owner already answered in the batch. This is bookkeeping, not judgement.
2. Everything else is handed to the noticer (`noticing_service.request_notice`), which does what `EDWARD_PROACTIVITY` allows ([noticing.md](noticing.md)).

Pings never enter the cycle (`triage_status='ping'`): the ping runner owns them. With `EDWARD_PINGS=off` a mention asks for a `mention` wake instead.

There is no classifier, score or urgency model between a message and the mind. An earlier design had one; its rules grew with every miss and still relayed what the owner had already read.

## Stand-downs

`heartbeat/standdown.py`, table `chat_standdowns`. When someone in a chat tells Edward to stay out, he records it himself (`messages(action="stand_down")`). It binds his own turns in that chat for 24 hours; a fresh `@Edward` there, or the owner's own ping, releases it at once. Nothing else does.

## On Today

Escalated events fold into one need per thread, and "Done" (`POST /api/today/heartbeat/{event_id}/done`) stamps them `owner:done`. Which unanswered texts are worth a card is a judgement of its own ([noticing.md](noticing.md#the-texts-the-owner-missed)).

## Routes

`GET /api/heartbeat/status`, `PATCH /api/heartbeat/config`, `GET /api/heartbeat/events`, `GET /api/heartbeat/recent-senders`, `POST /api/heartbeat/triage/run` (run a cycle now).

## Adapting this

The listeners read macOS databases directly, so they are tied to a Mac signed into the owner's Messages and Mail. A new source is one more module that writes `heartbeat_events` rows with a stable `source_id` and calls `watch_service.kick` after its commit; nothing downstream needs to know where an event came from.
