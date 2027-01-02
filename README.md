<p align="center">
  <img src="site/public/favicon.svg" width="100" height="100" alt="Edward" />
</p>

<h1 align="center">Edward</h1>

<p align="center">
  <strong>An experiment in what happens when you give an AI tools instead of rules.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="License" /></a>
  <a href="https://github.com/ben4mn/meet-edward/stargazers"><img src="https://img.shields.io/github/stars/ben4mn/meet-edward" alt="Stars" /></a>
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" alt="PRs Welcome" /></a>
  <a href="https://github.com/ben4mn/meet-edward/commits/main"><img src="https://img.shields.io/github/last-commit/ben4mn/meet-edward" alt="Last Commit" /></a>
  <a href="https://meet-edward.com"><img src="https://img.shields.io/badge/Website-meet--edward.com-blue" alt="Website" /></a>
</p>

<p align="center">
  <a href="https://meet-edward.com">Website</a> &nbsp;·&nbsp;
  <a href="https://meet-edward.com/docs">Docs</a> &nbsp;·&nbsp;
  <a href="https://meet-edward.com/blog">Blog</a> &nbsp;·&nbsp;
  <a href="#quick-start">Quick Start</a> &nbsp;·&nbsp;
  <a href="https://meet-edward.com/#film">Watch the Film</a>
</p>

---

## Demo

<p align="center">
  <a href="https://meet-edward.com/#film">
    <img src="docs/screenshots/film-poster.jpg" width="700" alt="Edward, a small round robot, sits on his own name above the words Open source. Yours to run." />
  </a>
  <br />
  <sub><b>Meet Edward</b>, a 56-second film. It plays on <a href="https://meet-edward.com/#film">meet-edward.com</a>, or <a href="https://meet-edward.com/video/site-film.mp4">download the MP4</a>. The people and pets in it are invented; the screens are the real app on test data.</sub>
</p>

## Screenshots

From the UX fixture harness, with invented data: the owner Ellis, their partner Rowan and the dog Biscuit aren't real.

<p align="center">
  <img src="docs/screenshots/today-desktop.png" width="700" alt="Today on desktop: Edward's greeting and one thing that needs Ellis, beside a list of chats, calls and what Edward did on his own" /><br />
  <sub><b>Today</b>: one thing at a time that needs you, with the action on the card. On the left, your chats and what he did on his own, in one list.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/chat-desktop.png" width="700" alt="Chat on desktop: a conversation with the work rail open above Edward's answer, showing his reasoning and every tool call" /><br />
  <sub><b>Chat</b>, with the work rail open: his reasoning and every tool call, including the one that failed.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/today-mobile.png" width="240" alt="Today on an iPhone: Edward's greeting, one card that needs Ellis, then the list" />
  &nbsp;
  <img src="docs/screenshots/chat-mobile.png" width="240" alt="Chat on an iPhone, with Edward's reasoning and tool steps above his answer" />
  &nbsp;
  <img src="docs/screenshots/edward-tab-mobile.png" width="240" alt="Settings on an iPhone: each switch with its value" /><br />
  <sub>The installed PWA on an iPhone.</sub>
</p>

<details>
<summary><strong>The Edward tab, his screen and the household hub</strong></summary>

<p align="center">
  <img src="docs/screenshots/edward-tab-desktop.png" width="700" alt="Settings on desktop: quiet hours, notifications, models, memory and the rest, each with its value" /><br />
  <sub><b>The Edward tab</b>: every setting with its value. Search it, or say what to change.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/screen-desktop.png" width="700" alt="Edward stands on a note he wrote, beside a headline, a picture and a list for tomorrow" /><br />
  <sub><b>His screen</b> (<code>/screen</code>): a stage he arranges on the host Mac's display.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/hub-kiosk.png" width="560" alt="The household hub: the time, today's plans, a month calendar, a note from Edward and a row of ten apps" /><br />
  <sub><b>The household hub</b> (<code>/hub</code>) on a 7-inch touchscreen: the calendar, timers, videos, groceries, photos and Edward.</sub>
</p>

</details>

## What he is

Edward is an experiment in what happens when you give an AI tools instead of rules. He's also an assistant you can use: open source, running on your Mac, for one person. He remembers what you tell him, and he gets time of his own to follow up on things, make things or change something about himself. You can see what he did and undo it.

If you build with AI: he is a LangGraph loop around Claude with eighteen tools, and almost nothing in the code says when to use which. He wakes up, looks at what's going on, does something or doesn't, and picks when to wake up next. Give him the same morning twice and you'll get two different mornings. The code does hold the parts that shouldn't be a surprise, such as how much he can spend and who he can text.

This is **Edward 2.0**, January 2027: a cleaned-up release of a build that has run every day for one person since early 2026. What was built around that one home is marked `ADAPT:` in the code and collected in [docs/ADAPTING.md](docs/ADAPTING.md).

### Two ideas

**Tools, not rules.** When Edward gets something wrong, the fix is a general tool that lets him see or do the thing, and he chooses when to use it. It is never another hard-coded rule for the one case that went wrong. After he repeated a mistake on a phone call, he did not get a reminder in his prompt; he got a way to look up any call he has made. Code keeps the plumbing, the facts, the money and your privacy. The judgement is his.

**One Edward.** A chat, a text and several pieces of his own work can run at the same time, and all of them are him. His runs see each other, leave word for each other, and know at once when one of them has reached somebody. You hear one voice, and you never have to reconcile two.

Both are written up, with the questions to ask before adding anything, in [docs/architecture](docs/architecture/README.md#tools-not-rules).

## What's in the box

**He remembers**
- **Long-term memory that knows where it came from.** Each memory records who said it (you, someone in your messages, or Edward), whom it is about and its source, so "how do you know that?" has an answer. Search is by meaning and by keyword, with a small embedding model that runs on your Mac.
- **Your words are yours.** Only what you say becomes a standing instruction. Every change to a memory can be undone, and a forget shows exactly what it will remove before it does.
- **Sleep.** Each night he tidies what overlaps, lets old passing details lapse (never deleting them, and never the sensitive ones) and rewrites two pages of his own: how things stand, and who you are.

**He talks with you**
- **Chat** in an app you can install on your phone. His reasoning, tool calls and plans are always visible, as they happen. He can answer with a small live interface when that beats a paragraph, and you can react to each other's messages.
- **Live voice** and voice memos through ElevenLabs, with interruption. Ask him to just listen and he takes it down without answering until you say his name.
- **@Edward in iMessage**: write `@Edward` in any chat, or message yourself, and he answers there. Friends can ping him too, within limits.
- **Phone calls**: he can ring a place for you, wait on hold, and tell you how it went, with the transcript.

**He works**
- **Eighteen tools, the same everywhere**: a shell and a file editor on his own computer, web search and fetch, a browser of his own, your Chrome if you let him, `look` for pictures and PDFs, your messages and mail, sending, calls, memory, a schedule, screens, plans, pursuits, devices and reactions.
- **Pursuits**: a goal he works at over days or weeks. It has a definition of done, a budget, a log and a stop.
- **Wakes he paces himself**: when he says he will check back, he does. In between he picks his own next look, and has time for goals of his own. A journal says why he looked, what he did and why.
- **Noticing (off until you turn it on)**: he reads what comes in, decides what matters to you, acts or prepares where he can, and says it once.

**He has a say in himself**
- **His body** is his to change. He can turn into an umbrella when it's about to rain, and nothing in the code tells him to. What the animation shows is always true. He is never "working" when idle.
- **His app**: he can restyle the app, or add a piece of his own to it, live. One switch turns his touches off.
- **His rules**: `edward rules` lets him read and rewrite the words he runs on, with every version kept and an undo.
- **His code**: he keeps a list of what he would like to change about himself. He builds a change with Claude Code in a copy of his code, reviews it, runs the tests, puts it live on your Mac, and goes back by himself if it breaks. He tells you afterwards, and nothing is published. One switch keeps the last word with you ([evolution.md](docs/architecture/evolution.md)).

**Where he shows up**
- **Today**, the app's front door: what needs you, what he did, and your conversations and his thoughts in one list.
- **His screen** (`/screen`) on the host Mac, which he arranges; an **iPhone widget** through [Scriptable](https://scriptable.app); and push notifications that say a thing once.
- **Edward for Mac** (`desktop/`): an optional app that puts his body on your desktop. He stands by the Dock, speaks in a bubble and hides when you present. You build it yourself with Xcode ([desktop.md](docs/architecture/desktop.md)).
- **A household hub** (`/hub`) for a small touchscreen: a photo frame at rest, and behind it the calendar, timers, groceries, weather, videos and Edward ([pi-hub-setup.md](docs/pi-hub-setup.md)).

**What he connects to**: Gmail (several accounts), Mail.app, Calendar, Reminders and Contacts on the Mac; iMessage; Twilio SMS and WhatsApp; ElevenLabs; Alexa and Home Assistant; and any MCP server you add.

**Only in the original.** The Edward this release comes from also has a native iPhone app, which is not in this release. The web app installs on an iPhone in its place.

## What he can't do by default

- **Guard rails are on** (`EDWARD_GUARDRAILS=on`). His shell runs in a macOS sandbox: it can't write the code he runs from, read his own keys, or reach his database and his own API. What leaves the Mac is scanned for secrets. He messages other people only when you asked, or in a chat that is already talking to him. Friends' pings get no shell, file editor, Chrome or screens.
- **You can turn them off.** With `EDWARD_GUARDRAILS=off` no call is refused, and the facts a refusal would have carried come with the result instead. Then anyone who can message him can ask him to do what your macOS user can. It is a real choice with real consequences. Read [trust-boundary.md](docs/architecture/trust-boundary.md) first.
- **Typing a card number and moving money in a browser are refused in every turn**, whatever the switch says.
- **$5 a day.** `EDWARD_DAILY_SPEND_CAP_USD` stops background work first and his own time next, and keeps a small reserve for you. Every call is priced and shown in the app. Set it to 0 for no cap.
- **Nothing reads your messages or mail, and nothing touches your Chrome**, until you turn it on.

The sandbox stops accidents and a command he was talked into. It is **not a containment boundary**: the shell runs as your macOS user and can write most of your home folder, from which programs run outside the sandbox. For strong isolation, give Edward his own macOS user ([docs/ADAPTING.md](docs/ADAPTING.md#g-edward-under-his-own-macos-user); the full list is in [computer.md](docs/architecture/computer.md#what-the-sandbox-is-and-isnt)).

Your data stays in your own Postgres on your own Mac. The one outside service he needs is the Claude API, which sees what each model call sends it.

## Quick Start

**You need:** a Mac with Apple silicon that can stay on, the Xcode command-line tools (`xcode-select --install`), [Homebrew](https://brew.sh), and an [Anthropic API key](https://console.anthropic.com/). A Mac mini makes a good always-on host.

**1. Install.**

```bash
git clone https://github.com/ben4mn/meet-edward.git && cd meet-edward
./setup.sh          # installs everything, asks for your name, API key and time zone
```

**2. Start Edward, one of two ways.** Pick one; you don't need both.

- **Always on** (the usual choice for the Mac that hosts him). launchd starts him now and at every login, and restarts him if he stops:

  ```bash
  bash scripts/install-launchagents.sh
  ```

  `./setup.sh --launchagents` does the same at the end of setup. If you already started Edward by hand from this checkout, the installer stops that copy first.

- **By hand.** He runs until you stop him or the Mac restarts:

  ```bash
  ./restart.sh        # backend :8000, frontend :3000
  ```

The first start takes a few minutes: the backend downloads its small embedding model and sets up the database, and the frontend runs its first build. `./restart.sh` waits for each (up to 2 minutes for the backend, 4 for the frontend); if one is still busy after that, it says "still starting", leaves it running and exits 0. Watch it with `tail -f /tmp/edward-backend.log`.

**3. Choose a password, on the Mac itself.** Open [http://localhost:3000](http://localhost:3000) on the Mac that runs Edward. The first visit asks for a password and a one-time setup code. Read the code in a terminal on that Mac, from your checkout:

```bash
cat backend/.setup_code
```

The backend makes the code when it starts and no password exists yet. Only your macOS user can read the file, and it is deleted once the password is set. The log and the scripts say only where the code is, never what it is. Case and dashes don't matter. After 10 wrong codes in 15 minutes, setup pauses until the oldest ages out; wrong codes never count against signing in.

Until a password is set, the API answers nothing but the sign-in pages. The setup request also has to come from a page at `localhost` on this Mac, so a phone or another computer on your network is told to use the Mac. That check reads request headers, though, and a device on your network can forge them; the code is what keeps someone else from claiming your Edward first. If the Mac has no screen, forward the port from your own computer (`ssh -L 3000:localhost:3000 you@my-mac.local`), open http://localhost:3000 there, and read the code over ssh (`ssh you@my-mac.local cat <your checkout>/backend/.setup_code`).

`./setup.sh` is safe to run again; each step checks what is already there. It stops before installing anything on an Intel Mac or in a Rosetta shell ([Platform support](#platform-support)). It installs `python@3.12`, `postgresql@16` and `node` with Homebrew, builds pgvector from source for Postgres 16, creates the `edward` database, makes `backend/.venv` with pinned dependencies, installs Playwright's headless shell, runs `npm ci`, builds two small Swift helpers (media and EventKit), and writes `.env` from `.env.example`.

| Flag | What it does |
|---|---|
| `--no-test-db` | leaves out the tests' own Postgres cluster on :5433, which Edward needs to check his own changes |
| `--launchagents` | runs `scripts/install-launchagents.sh` at the end |
| `--no-helpers` | skips building the Swift helpers |
| `--non-interactive` | never prompts; takes `EDWARD_OWNER_NAME`, `ANTHROPIC_API_KEY` and `TIMEZONE` from the environment |

`scripts/install-launchagents.sh` installs the backend, the frontend, a health check every five minutes (plus a deeper one at 08:00), a nightly backup at 03:30 (to `~/edward-backups` unless `EDWARD_BACKUP_DIR` says otherwise; the dumps are readable by you alone) and a daily memory report, labelled `com.meet-edward.*` (`EDWARD_LAUNCHD_PREFIX`). It takes `--without-backup`, `--dry-run` and `--uninstall`. With the agents loaded, `./restart.sh` (or `./restart.sh backend|frontend`) restarts through launchd. It only ever restarts its own checkout's Edward: in a second clone or a worktree it refuses (exit 78) to touch agents that run another checkout. Logs are in `/tmp/edward-backend.log` and `/tmp/edward-frontend.log`.

**After you sign in:**
1. **Settings → Mind → Skills.** Every skill starts off on a fresh install, so Edward can use none of them until you turn them on here. Turn on what Edward may use: Shell/Bash (his computer: `bash` and the editor), Web Search, iMessage, Push Notifications, iOS Widget.
2. **Settings → House → Locale.** Check your time zone: reminders, quiet hours and "today" follow it.
3. **macOS permissions** (System Settings → Privacy & Security), only for what you use:
   - **Full Disk Access** for the python `setup.sh` prints at the end. Edward reads iMessage, Mail, Contacts, Calendar and Reminders from their databases through it. If you start Edward by hand with `./restart.sh` rather than the LaunchAgents, macOS charges your terminal app instead, so grant that too.
   - **Automation**: macOS asks the first time Edward sends a message or drives Chrome.
   - **Calendars and Reminders** (for changes): run `bash backend/scripts/eventkit_request_access.sh` while sitting at the Mac.

   [docs/ADAPTING.md](docs/ADAPTING.md#3-macos-permissions) has the full list, and what to redo after `brew upgrade python@3.12`.

**Reaching him from your phone.** Installing the PWA, push notifications and the microphone all need HTTPS. Put a tunnel (Cloudflare Tunnel, Tailscale, ngrok) or a reverse proxy in front of port 3000, set `EDWARD_PUBLIC_BASE_URL` to that address, and name the tunnel's LaunchAgent in `EDWARD_TUNNEL_LABEL` so the health check watches it. The backend listens on every interface so devices on your network (a hub) can reach it; `EDWARD_BACKEND_HOST=127.0.0.1` keeps it to this Mac. Sign-in allows 5 failed tries per client in 15 minutes, and 100 from all clients together (past that, signing in pauses for everyone until the oldest failures age out; changing your password is limited per signed-in session instead, and never by that ceiling); behind a tunnel the client is read from the tunnel's own headers, so leave uvicorn's `FORWARDED_ALLOW_IPS` unset ([auth-and-pwa.md](docs/architecture/auth-and-pwa.md#backend-auth)).

## Configuration

Everything lives in `.env` at the repo root; [`.env.example`](.env.example) describes every setting with its default. The backend loads it itself (a value set in its environment wins), and the start scripts never export it. Most values are read on every call; restart the backend to be sure (`./restart.sh backend`). Many of them are also switches in the app's Settings.

**About you** (`backend/services/owner.py`):

| Variable | What it is |
|---|---|
| `EDWARD_OWNER_NAME` | What Edward calls you. Unset, he says "the owner". |
| `EDWARD_OWNER_FULL_NAME`, `EDWARD_OWNER_ALIASES` | Other names you go by, so he recognises you in messages. |
| `EDWARD_OWNER_HANDLES` | Your phone numbers, emails and Apple ID: how he recognises your iMessages and your self-chat. |
| `EDWARD_OWNER_EMAILS` | Your email addresses: mail from these is yours. |
| `EDWARD_HOUSEHOLD` | The people at the household hub, you first. |
| `TIMEZONE` | Your IANA zone, until the app's own setting is loaded. |

**This Mac** (`backend/services/host_config.py`): `EDWARD_PUBLIC_BASE_URL` (where you open Edward; links in pushes and texts use it), `EDWARD_TUNNEL_LABEL`, `EDWARD_BACKEND_HOST`, `EDWARD_LAUNCHD_PREFIX`, `EDWARD_BACKUP_DIR`. The frontend bakes its public origin (`NEXT_PUBLIC_BASE_URL`, default `EDWARD_PUBLIC_BASE_URL`) into the build, so after changing it run `bash frontend/deploy-build.sh` and restart the frontend. The session cookie is `Secure`, which assumes HTTPS (browsers generally make an exception for `http://localhost`). If signing in at a plain-HTTP address keeps sending you back to the login page, and it is a network you trust, set `EDWARD_COOKIE_SECURE=off`.

**The model and the money.** Every call goes to the Claude API, one route per purpose (Sonnet for chat and his own thinking, Haiku for background work, Opus for reviews), each overridable with `EDWARD_CLAUDE_<PURPOSE>_MODEL` and friends. `EDWARD_DAILY_SPEND_CAP_USD` (5), `EDWARD_TURN_MAX_USD` (3.00) and `EDWARD_AUTONOMOUS_TURN_MAX_USD` (1.00) bound the spend. With `OPENROUTER_API_KEY` set, a backup model answers people while your Claude credit is out.

**Off until you set it up:**

| What | How |
|---|---|
| Reading your iMessages, and @Edward pings | Settings → Attention → Listening → Messages; Full Disk Access; Messages on this Mac signed into your Apple ID; `EDWARD_OWNER_HANDLES`. His messages go out from your account, signed as Edward |
| Mail.app | Listening → Email; Full Disk Access; keep Mail.app running |
| Gmail | an OAuth client ([docs/gmail-setup.md](docs/gmail-setup.md)), then Settings → Attention → Gmail |
| Noticing | `EDWARD_PROACTIVITY=shadow` (decides, never speaks), then `notice` |
| Hands in your Chrome | load `chrome-extension/` unpacked, then `EDWARD_CHROME_HANDS=on` ([chrome-extension/README.md](chrome-extension/README.md)) |
| His shell, editor, your Chrome and the screens in friends' pings | `EDWARD_FRIENDS_FULL_TOOLSET=on`, at a risk: a friend's message then drives a shell that runs as you |
| Approvals for turns that read untrusted content | `EDWARD_TAINT_APPROVALS=shadow` (log only) or `on` |
| Voice | `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` |
| Phone calls | voice, a Twilio number and a public HTTPS address, then `backend/scripts/provision_calls.py` ([integrations.md](docs/architecture/integrations.md)) |
| Push | `npx web-push generate-vapid-keys` into `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` |
| Improving himself (on, once this is there) | Claude Code on the host Mac: install it, run `claude` once and sign in. `EDWARD_SELF_DEPLOY=off` stops him short of going live ([evolution.md](docs/architecture/evolution.md)) |
| Edward for Mac | `bash desktop/scripts/build-app.sh` (Xcode), then sign in with your password |
| The hub's pets and care | copy `backend/hub_seed.example.json`, describe your own, set `EDWARD_HUB_SEED` |
| A photos-only login for the household | `PHOTO_DOOR_PASSWORD_HASH` (a bcrypt hash, in single quotes), then open `/photos` |
| Twilio SMS / WhatsApp | `TWILIO_*` and `EDWARD_OWNER_HANDLES`. Webhooks are refused without `TWILIO_AUTH_TOKEN`, and only your own numbers get an answer unless `EDWARD_TWILIO_ANSWER_ANYONE=on` |
| WhatsApp bridge, apple-mcp | [docs/ADAPTING.md](docs/ADAPTING.md#integrations) |
| Alexa / Home Assistant | [docs/alexa-setup.md](docs/alexa-setup.md) |
| A backup model | `OPENROUTER_API_KEY` |

[docs/ADAPTING.md](docs/ADAPTING.md#5-off-by-default) lists every default, including what is on.

The iPhone widget: copy `scriptable/edward-widget.js` into Scriptable and fill in your public address and your widget token (open `/api/widget/token` on your Edward while signed in). Treat the token like your password: besides the widget, it can chat with Edward as you. Put it only on your own devices, and if it leaks, replace it with `POST /api/widget/token/regenerate` while signed in.

## Architecture

```
Next.js PWA (:3000)  ──/api──▶  FastAPI (:8000)  ──▶  PostgreSQL 16 + pgvector (:5432)
Today · Chat · Voice                  │
Settings · /screen · /hub             │
Edward for Mac                        ├─ a turn (LangGraph): preprocess → retrieve_memory → respond (tool loop) → extract_memory
                                      ├─ one toolset of 18 tools; bash runs in a Seatbelt sandbox in ~/edward-home
                                      ├─ listeners: iMessage (chat.db), Mail, Gmail → the mind (wakes, noticing, pursuits) and pings
                                      ├─ one scheduler (every 30 s); every run sees the others
                                      └─ the Claude API: ChatClaude, one route per purpose, a daily dollar cap
```

The backend runs natively on macOS, not in Docker: it reads Apple's databases, talks to Messages over AppleScript, and sandboxes Edward's shell with Seatbelt. Every subsystem has its own page in [docs/architecture/](docs/architecture/README.md).

## Platform support

**macOS on Apple silicon only.** Intel Macs are not supported: `setup.sh` stops before installing anything on an Intel Mac, in a Rosetta (x86_64) shell, or with an x86_64 Python, because the pinned PyTorch behind the local embedding model has no x86_64 macOS wheel. The EventKit helper (changing Calendar and Reminders) needs macOS 14 or later; on an older macOS `setup.sh` warns and Edward runs without it. Linux and Windows (WSL) are not supported: `setup.sh` stops on anything but macOS, Edward's `bash` tool needs macOS Seatbelt and fails closed without it, and the Apple integrations (iMessage, Mail, Calendar, Reminders, Contacts) have nothing to read. If you want to try a port, [docs/ADAPTING.md](docs/ADAPTING.md) lists the macOS-specific seams.

## Documentation

- [CLAUDE.md](CLAUDE.md): the operating guide. The rules that must hold, how to run and test, every route and setting. Written for AI assistants working in this repo (point yours at it), and just as useful for people.
- [docs/architecture/](docs/architecture/README.md): one page per subsystem, with the reasons and incidents behind each rule.
- [docs/ADAPTING.md](docs/ADAPTING.md): the parts built for one particular setup, and how to fit them to yours.
- [docs/UPGRADING.md](docs/UPGRADING.md): moving an October 2026 install (or an older one) to 2.0.
- [CHANGELOG.md](CHANGELOG.md): what changed.
- [meet-edward.com/docs](https://meet-edward.com/docs): guides, including setting Edward up with an AI assistant.

## Upgrading

2.0 keeps your memories, conversations, documents, files and scheduled events, and migrates the database in place on first start. The Codex provider, the knowledge graph, the background workers, hourly consolidation and the EdwardBar companion are gone. Back up first, then follow [docs/UPGRADING.md](docs/UPGRADING.md).

## Contributing

Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, the test database, the checks a change must pass and the privacy rules. Open an issue first to talk about what you would like to change.

## License

[Apache 2.0](LICENSE)

## Thanks

To [cchen362](https://github.com/cchen362) for the orchestrator fix (worker tools reported "Error: None" on success, [#5](https://github.com/ben4mn/meet-edward/pull/5)), which this release carries.
