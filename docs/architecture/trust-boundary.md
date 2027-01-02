# Trust at the boundary: guardrails, secrets, taint, approvals

Edward reads what strangers write (messages, mail, web pages) and can act as you (send from your number, type in your browser). This file says what stands between the two: one switch over the rails, the protection of his own credentials, the egress scan, redaction, taint and approvals, and what he knows about himself.

## The guardrails switch

`services/guardrails.py`. **`EDWARD_GUARDRAILS` is `on` by default.** It is read per call, and only a clear `off` turns it off.

| | `on` (default) | `off` |
|---|---|---|
| His shell | Seatbelt sandbox, no `DATABASE_URL`, output redacted ([computer.md](computer.md#the-rails)) | runs as your user would, with his database on hand |
| Messages to people | the recipient rule, stand-downs, the ten-minute dedupe, the daily breaker ([tool-loop.md](tool-loop.md#the-one-send-toolsetmessagingpy)) | sent; the fact a refusal would have carried ("you sent this 4 minutes ago") rides on the result |
| Your Chrome | typing and acting clicks need you asking | free, except money |
| A friend's ping | no shell, editor, Chrome or screens; replies only where he was asked | the full toolset |
| A stranger's text | held for you | answered |
| Your memories | only your own words change them | his to change |
| Secrets | egress scan and redaction | neither |

**Off is for a Mac, and for people, you would trust with everything on it.** Anyone who can text Edward can then ask him to use all of it.

A second, smaller choice sits under `on`: **`EDWARD_OWN_INITIATIVE`**, `ask` by default. With `ask`, his own turns (wakes, the pulse, his own events) look, think, write, build and tell you things, and leave starting a conversation, acting in your Chrome and changing your calendar for when you ask. `free` lets those turns do what yours can. Stand-downs, never texting you, the egress scan and everything about a friend's ping hold either way ([tool-loop.md](tool-loop.md#turnpolicy--what-a-turn-may-do-toolsetpolicypy)).

**What neither switch touches**, because it isn't a rail on Edward:

- **Money.** In both browsers and in every turn, he never types a card number, presses a payment or moves money (`services/money_rails.py`). He takes a checkout to the last step and says it is ready. The daily and per-turn spend caps hold too ([llm-and-quota.md](llm-and-quota.md)).
- **The doors from outside**: the password, the one-time setup code, cookies, the tunnel, and the Chrome extension's loopback and ID checks ([auth-and-pwa.md](auth-and-pwa.md)).
- **The machine's health**: the shell's memory and disk watchdogs.
- **The tests' own protections** ([testing.md](testing.md)).

To add a rail: put it behind `guardrails_on()`, keep the useful fact for `off`, and read ["Tools, not rules"](README.md#tools-not-rules) first. Most mistakes need a better tool, not a new rule.

## His own credentials are not his to read

Redaction hides a key from the model, but code run in a shell can use a key without ever printing it. Somebody who talked the shell into signing a session with the backend's key would be you. So the one exception to "he may read anything" is `services/computer/rails.py::SECRET_FILES`: the session-signing key (backend/.jwt_secret), the first-password setup code (backend/.setup_code) and `.env`, in the running checkout and in `EDWARD_LIVE_REPO`.

- The sandbox denies reading, replacing, moving or linking them, and renaming any directory above them. The editor, `look` and `send_message`'s files refuse them as well, comparing the file on disk rather than the spelling of its path.
- The shell can't connect to the backend, the frontend, the WhatsApp bridge or either of Edward's databases, so a borrowed session has nowhere local to go (`rails.denied_ports`).
- `backend/start.sh` never exports `.env`: a program's start-up environment is readable by the same user's other programs. The backend loads the file itself once it runs. Leave `JWT_SECRET_KEY` unset, so the generated key stays in a file only the backend reads.

These stop accidents and a talked-into command, not a determined escape. What is left, and the separate-macOS-user setup for real isolation: [computer.md](computer.md#what-the-sandbox-is-and-isnt).

## Secrets on the way out and on the way in

`services/secret_scan.py`.

- **Out.** Before a tool runs, its outward arguments are scanned: message text and files, an email's subject, `tell_owner` (it lands on a lock screen), shell commands, URLs, search queries, text typed in a browser, and every string given to a custom MCP tool. It looks for known key shapes, JWTs, PEM blocks, and exact copies of this process's own secrets. A hit is a `Tool error:` naming the kind, never the secret, and a ledger row. `EDWARD_EGRESS_SECRET_SCAN=off` is an emergency switch.
- **In.** Every local tool's result passes `graph/tool_loop.py::redact_result` before the model, the work rail, the trace or the saved history sees it. If redaction itself breaks, the result is withheld.
- **Not covered:** Anthropic's own web search and fetch run at Anthropic, and the model reads their results inside the same response. Their inputs are checked afterwards and recorded.

## Who is asking

- **A friend's ping** doesn't get your machine: no shell, editor, Chrome or screens, and `look` only at what was sent, a public URL or his own browser (`services/pings/scope.py`). `EDWARD_FRIENDS_FULL_TOOLSET=on` changes that. Either way he starts no conversation for them with somebody who asked nothing ([pings.md](pings.md#the-reply-turn)).
- **Twilio** answers only your own handles (`EDWARD_OWNER_HANDLES`), after the signature check. Anyone else's text is held with no turn and no reply. `EDWARD_TWILIO_ANSWER_ANYONE=on` answers everybody.
- **The household hub's voice** is someone in your home, not necessarily you: its turns run as `hub_voice`, with the recipient rule and the Chrome rules.
- **Edward's own turns never text you.** `tell_owner` is how he reaches you.
- **Custom MCP tools** may reach people in ways nobody can check, so a turn that may not reach people can't use one, nor can a friend's ping.

## Taint and approvals

`services/taint_service.py`, `services/approvals_service.py`, `routers/approvals.py`.

A turn is marked tainted when it starts from, or successfully reads, something a stranger could have written: a heartbeat batch, a web page, a message, mail, your calendar. By itself the mark blocks nothing; it is a fact in `turn_log`.

`EDWARD_TAINT_APPROVALS` decides what it does: `off` (default) nothing; `shadow` logs what would have been held; `on` holds an outward call from a tainted turn until you tap Approve or Deny. Run `shadow` for a week before `on`: most replies to a mention would wait for you. An approval runs the stored call once, never skips the secret scan, and expires after 24 hours (`POST /api/approvals/{id}`). A held send never reads as sent.

## What he knows about himself

`services/self_knowledge.py`, `services/code_map.py`. Asked how he works, he looks it up instead of guessing.

- A short fixed paragraph in every turn says what he is and where to look; it has one version per guardrails setting, so he describes the limits he really has.
- One line per turn says what is true now: his version, model, spend, and what else he is doing. After a restart onto new code, he is told once what changed.
- Three files in `~/edward-home`, rewritten at each start from the code that runs: `SELF.md` (how a turn runs, what his limits are, how a change goes live), `CODE.md` (where each thing is in the code) and `TABLES.md` (every table and column). None holds a secret, and with guardrails on they leave out what his shell can't reach.
