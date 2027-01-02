# Today, Chat and the app shell

The two pages the owner lives in, how a turn is drawn, reactions, chat state, how open tabs move to a new build, and how Edward changes the app himself. "The owner" is whoever Edward works for; "he" is Edward.

## The three tabs

On a phone the dock is three tabs, three questions: **Today** (what needs me, what happened), **Chat**, and **Edward** (what he knows, watches and does; the route is `/settings`). On a desktop, Home and Settings stand at the head of the one side column. Pure nav config: `frontend/components/layout/navItems.ts`.

## Today

- **The calm home** (`components/today/TodayView.tsx`). `/today` is Edward and one line, one card, then the flow (the list under Chat below), with "Message Edward" fixed at the bottom.
  - **One line**: his greeting, then `heroModel.glanceLine`: what is wrong (his hands, the money), else what he listens to and what today cost (`presence.spent_today_usd`, null when unread, never $0.00).
  - **One card at a time** (`visibleNeeds` with cap 1): the next comes in as one is done; "And 2 more" shows them all.
  - **The composer** (`HomeComposer`) is the chat's own and starts a new chat. It hands the message to the chat page (`lib/homeHandoff.ts`), which sends it: sending first raced the turn's id against the navigation.
  - Tests: `todayView.test.tsx`, `todayHero.test.ts`, `homeHandoff.test.ts`.
- **The feed** (`backend/services/today_service.py`, `GET /api/today`): `compose_today()` is pure and pinned in `backend/tests/test_today_service.py`. Ranking, highest first: an overdue *timed* dose; a thread he escalated in the last 24 h, a calendar event about to start, a send held for approval; a coding session waiting on the owner; his questions; fresh open loops; his other notes that need them; one-shot events in the next 24 h (recurring housekeeping never); a timed dose due within 45 min. Each need ships its actions (method, url, body), so the page only runs them (`runTodayAction`). One source failing degrades the feed, never breaks it.
  - **Needs never flood.** Notes that share a title are one card with a count, escalated messages one card per thread, and what is over the cap goes into `overflow` ("and 3 more"). Without this, one busy group chat or one chatty job fills the page.
  - **Every card can be put away.** `POST /api/notes/{id}/dismiss` and `POST /api/today/heartbeat/{event_id}/done` act only on the ids the card carried, so a message that arrived after the page loaded is still a new card.
  - **"Sent" only on the server's `delivered`** (`POST /api/approvals/{id}`): a held or failed send never reads as sent. "Log given" carries the care day, and a stale card answers 409 rather than logging today's dose against yesterday.
  - A text is a card only when Edward says the owner missed it ([noticing.md](noticing.md)).
  - His plumbing (the pulse, widget refresh, wakes, ticks) is never on the page, and his wakes fold into one row ("Woke 6 times · acted on 2").
- **What a task waits on the owner for**: an open pursuit with a question is a need titled by the task and answered on the card; it leaves when answered. The owner's tasks that ended show for two days ("Finished for you: …", "Stopped as you asked: …"). On Sundays `this_week` lists each of their tasks with its last line ([pursuits.md](pursuits.md)).
- **Coding sessions** make a card only when one needs the owner or finished something they asked for, never while one is just working. Today reads the cached listing and never waits on it.
- **Instant paint** (`useTodayFeed`, pure `todayFeedState.ts`): the last feed from memory, then sessionStorage, revalidated quietly and polled every minute while visible. A change on screen bumps a generation and a load started before it is dropped (a refresh in flight used to put a logged dose back). A feed painted from the cache is `confirmed: false` until the network answers, and an action on it is checked against a fresh feed first. One action per card: a double tap does nothing.
- **Undo, not confirm**: a Done waits out its Undo before it is sent.
- **Keys** (desktop, `todayKeys.ts`): j / k move between cards, e runs the focused card's primary action, x is its Done. The focused card is read from the DOM's focus at the keypress; a remembered index turned into a stray action after a reflow. **No key ever acts on a held send**: it goes out from the owner's number, so it is always a deliberate tap.
- **The Now strip** (`components/today/NowStrip.tsx`, pure `lib/nowStrip.ts`): while a wake runs, what he is doing, his latest reasoning line (scrubbed fail-closed by `screen_thoughts`) and the tools so far by name, never arguments or results. A `speak` wake shows one fixed line. It polls every 3 s only while a wake runs and the page is visible. When the wake ends, a receipt replaces it (`NowEnded.tsx`, `lib/nowEnded.ts`).
- **"While you were away"** (`awayLine.ts`): after three hours away, one sentence of what he did, each clause linked, at most three.
- **First load**: row helpers, receipts, the key map, question cards and the foldable layouts (`components/today/fold/`) are `import()`s; `firstLoadBundle.test.ts` pins them off the page's first load.
- Tests: `todayModel.test.ts`, `todayFeedState.test.ts`, `todayKeys.test.ts`, `todayPull.test.ts`, `useTodayFeed.test.tsx`, `nowStrip.test.ts`.

## Chat

- **One flow of records.** The list (desktop column and phone drawer, `components/chat/ChatSidebar.tsx`) is `GET /api/flow` (`backend/services/flow_service.py`, `lib/flow.ts`, `lib/useFlow.ts`): the owner's chats, Edward's own thoughts, his errands, and his texts and calls with others, newest first. Search covers all of them and says why a hit matched.
  - **One list, every row the same** (`byTime`): the icon of what it is about, the name Edward gave it, one line on where it stands, the time. Take away before adding here: no second view, no row of icons.
  - Records about one thing are one row at the newest of them; a tap opens them in place (`GET /api/flow/story/{story_id}`). Three filters: Everything, You and me, On my own. Quiet looks are only under On my own, or a night of them would fill a page.
  - **Edward names the stories, not code** (`backend/services/story_service.py`; tables `stories`, `story_records`). The five-minute sweep hands him what is new in one small background call: which story each record belongs to, or a new one with a title, an icon and a line. Only a story's newest record rewrites its line, so an older one filed later never turns it back. A record he leaves alone stands as its own row; nothing is lost for being unfiled. Icons are names in `ICONS`, drawn by `lib/storyIcons.ts`.
  - **An opened record**: a conversation at `/chat?c=<id>`, anything else at `/chat/record?r=<kind:id>` (`components/chat/RecordView.tsx`): what started it, his thoughts in order, what he did, what came of it, then the tools, model, time and cost. "Why did you do that?" turns a wake into a conversation (`POST /api/flow/wake/{record_id}/ask`) with the question in the composer, never sent for the owner.
  - A thread of his that the owner answered counts as theirs too, at the time of their words (`conversation_service.owner_said`).
  - Left out: surface redraws, noticing passes, failed and skipped wakes, and his long-lived `edward-*` threads (each wake in them is its own record). Only conversations can be renamed or deleted.
  - Tests: `sidebarRows.test.ts`, `sidebarUnread.test.tsx`.
- **The URL is the source of truth** (`/chat?c=<id>`): taps push a URL and the page reconciles URL and state on every navigation (`lib/chatRoute.ts::decideChatRoute`); a new chat `replaceState`s its id into the URL when the first event assigns one. Never call `loadConversation` from a click handler; push the URL.
- **Timestamps**: the API emits Z-suffixed UTC; `lib/time.ts::parseIso` reads a naive ISO as UTC. Never `new Date(iso)` directly.
- **The turn model** (`lib/turnModel.ts`, pure; ChatContext folds every stream event through `reduceTurn`): `recalling → thinking → working → writing`, ending `done | stopped | error`, driven only by events and never by whether the answer is empty (that made the rail flap between tool rounds). A stream that closes without `done` is `cut`: the server may still be finishing, and the thread reloads when visible. A bubble is live iff its id is `streamingMessageId`, so only that one re-renders per token.
- **The work rail** (`components/chat/WorkRail.tsx`, pure `lib/workRail.ts`, words in `lib/toolLabels.ts`): one timeline above the answer in arrival order: memory search, each reasoning step by its heading, tools, code with output, plans. It folds as the answer starts, before there is text to read, so nothing the owner is reading is yanked up; at `done` its header becomes the receipt ("Thought for 14s · texted Parker · opened 2 pages"), outward acts in emerald. A turn reloaded from history renders the same way from its stored `trace`. Every backend tool needs a label (`toolLabels.test.ts`). **Thinking and tool use are always visible; never hide them behind a debug flag.** Folding is the owner's preference, set in the Mind room.
- **An answer that is an interface**: a fenced `ui` block in what Edward writes is drawn live where it is read (`components/chat/AnswerUi.tsx`, `lib/answerUi.ts`). It is part of the answer, not a tool: no extra model call, and it is on screen while he is still writing it. When to use one is his call.
  - **He is told only when it can be drawn.** The client says so on each message (`X-Edward-Draws: ui`), and `backend/services/answer_ui.py` adds its paragraph to that turn's prompt after the cached part. Pings, voice and wakes never send it, so nobody gets raw HTML there.
  - **The page** is `frontend/public/edward-ui.html`. Plain tags already wear the app's colours in light and dark, so he writes little CSS. While the block streams the page keeps every node that is already right and adds the new end; scripts run, and taps count, only once the fence has closed.
  - **What it can reach**: `sandbox="allow-scripts allow-forms"` (an origin of its own: no cookie, no app) under a policy that allows no network but https pictures. It may ask for two things, honoured only just after a tap: `edward.send("…")`, which is the owner's own message, and opening a link. The owner's words are what memory trusts, so a page must not be able to speak for them unasked.
  - Copy, Read aloud, notifications and memory extraction take his words without the markup. When a block breaks, a quiet line says so and "Ask me to fix it" sends him the error. Tests: `answerUi.test.tsx`.
- **The transcript** (`ChatWindow`, pure `lib/scrollStick.ts`): a ResizeObserver keeps the newest line in view while a turn streams. **Only the owner lets go** (wheel, touch, a scrolling key, the scrollbar); a layout clamp is not them. Under an answer: Copy, Retry, Read aloud, a reaction. An empty chat is Edward as the hero, his greeting, and a few ways in that fill the composer and never send (`lib/chatSuggestions.ts`).
- **Composer** (`components/chat/InputBar.tsx`, pure `lib/composerAction.ts`): one primary slot: an empty box talks live, anything typed or attached sends; while a turn streams, typed text queues and Stop moves beside it. Enter never stops.
- **Queue** (`lib/composerQueue.ts`): queued messages go one at a time when the turn ends. **Stop means stop**: a stopped turn pauses the queue until "Send now". The queue and kept attachments are mirrored to IndexedDB (`lib/tabStash.ts`, a day at most, cleared by sign-out), because after a deploy the first navigation is a full page load; they come back **paused**.
- **Drafts and attachments stay with their thread** (`lib/drafts.ts`, `lib/draftFiles.ts`). Deletes are optimistic with Undo (`lib/pendingDeletes.ts`): the call waits out the Undo window and commits on `pagehide` **and** `visibilitychange → hidden`, because iOS kills a backgrounded PWA without ever sending `pagehide`.
- **"Reached out"** reads only `thought.reached` (a message was delivered or a push arrived), never `outward`, which is also true of a note and of a held send.
- **Greeting** (`backend/routers/chat.py`): stale-while-revalidate, so opening the app never waits on a model call. `?fresh=1` (Today asks after the owner resolves a need) rebuilds a line older than 20 s, at most once per 20 s; a failed rebuild keeps the line he had.
- **On a phone** the screen stays awake mid-turn (`lib/useWakeLock.ts`), and the presence bar and dock fold away while the composer has focus (`lib/chrome.ts`).
- Tests: `turnModel.test.ts`, `workRail.test.ts`, `scrollStick.test.ts`, `composerQueue.test.ts`, `tabStash.test.tsx`, `drafts.test.ts`, `deleteStaysGone.test.tsx`, `messageBubble.test.tsx`, `chatRoute.test.ts`.

## Reactions

An emoji on a message, both ways, in the web app and the Mac window (`backend/services/reactions.py`, table `message_reactions`).

- **Edward's is a tool** (`react`, [tool-loop.md](tool-loop.md)), his to use when he feels like it. It lands on the message he is answering, or on the one that holds the words he gives in `to`. The stream says so at once (`reaction`). It can be his whole answer.
- **The owner's is a tap** (`PUT /api/conversations/{id}/reactions`). It starts no turn and pushes nothing; Edward sees it as context, in the uncached tail of that chat's prompt and in a wake's pack. It is not a grade, and nothing scores it.
- **A message is named by its checkpoint id.** Both ids of a turn are chosen before it runs (`message_ids`), so a reaction on a message survives the turn that follows.
- **On screen**: chips under the message (his emerald, the owner's neutral), and a smiley under an answer that opens six quick ones and a field for any other. iMessage tapbacks are not this: Messages has no scripting command for one.

## Frontend chat state

React Context, split by who re-renders: `useChat()` is everything; `useChatList()` is the memoised list slice, so a streamed token never re-renders the sidebar; `useChatPresence()` is what Edward's presence reads (the turn, the voice phase); `useComposerQueue()` is safe outside a provider. Test: `chatContextSplit.test.tsx`.

## New builds reach open tabs

(`frontend/lib/buildReload.ts`, `components/layout/AppBuildReload.tsx`, `app/build-id/route.ts`)

**Why**: nothing told an open tab that a new build existed. A `/screen` tab, a kiosk or a PWA left open kept its old bundle for days, polling at the old cadence and never showing the fix that had been deployed.

- `next.config.js` makes one build id (commit and build time, or `EDWARD_BUILD_ID`), used for `generateBuildId` and baked in as `NEXT_PUBLIC_BUILD_ID`. `GET /build-id` answers `{"build_id": …}` with `no-store`, and the service worker never caches it.
- `useBuildReload(surface)` checks every 3 min, when the tab becomes visible, on a back/forward-cache restore and when the network returns. **Display and hub routes** reload when nobody has touched the screen for 30 s. **App routes** reload only when no turn runs, live voice is off, nothing is queued, typed, attached or recording, and nobody has touched the page for 2 minutes.
- **On every surface the page's own work holds** (`pageHoldsWork`): a text field with text, a playing video, an embedded player. Any component can hold with `useBuildReloadHold(active)`: an open microphone, an upload in progress, the hub's "Screen off" (a reload would light the panel back up for the night).
- A reload that left the old bundle running (a stale cache) is not retried for 10 minutes. This code sits in every first load, so it must never pull framer-motion or the chat in.
- Tests: `buildReload.test.ts`, `buildReloadWiring.test.tsx`, `pwaCaching.test.ts`.

## His hand on the app

A change to the app used to take a coding session and a deploy, however small, and Edward could not see the app at all, since it is behind the owner's password. So:

- **Live** (`backend/services/app_layer.py`, `backend/routers/app_layer.py`; `lib/appLayer.ts`, `components/layout/AppLayer.tsx`): the `.css` and `.html` files in `~/edward-home/app` are drawn over the `(app)` pages within about 15 s of a save. A file's first comment says where: `on: /today, /chat; after: <selector>` (`before`, `after`, `start`, `end`). **Any element, never a list of slots.** A piece is drawn in the same sandboxed frame as a `ui` block: no session, no network. `edward.send` in a piece fills the owner's box; they send it.
- **He sees it**: `edward app see /today --phone` opens the page in his headless browser with a five-minute session of its own and returns a picture and the page's parts, each with a selector. It only reads: anything but GET is answered 204 without leaving the browser. `--draft DIR` draws files that are not live yet.
- **Undo**: each file is versioned (`edward app history | undo`); undoing the first version takes the file out.
- **Off**: the switch "My touches to your app" (`EDWARD_APP_LAYER`), and `?plain=1` on one load.
- **A bad change comes off by itself.** A style that hides everything, or a piece with an endless loop, would lock an installed app that has no address bar. Each device drops a version that leaves nothing to type or tap that is there without it, and one the page did not live through (a mark set before drawing, cleared once it is fine, found at the next open). `POST /api/app/trouble` tells Edward.
- **Not reached**: the hub, `/screen`, `/photos` and `/login`. For those, and for anything that needs data or behaviour, he builds it ([evolution.md](evolution.md)).

Tests: `appLayer.test.tsx`. In the UX harness, `EDWARD_HARNESS_APP_LAYER=<dir>` draws a folder of files.
