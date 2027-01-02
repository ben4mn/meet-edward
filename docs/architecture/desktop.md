# Edward for Mac

A Mac app that gives Edward a body on your desktop: he stands by the Dock or on a window's title bar, says things in a bubble, listens when you click him, and otherwise is the same web app in a window. **It is a surface only.** Edward lives on the host Mac; the app holds nothing of his but a session. It is optional, and it can run on the host itself or on any other Mac that can reach it.

## Why Swift, not Electron

The product is OS behaviour: a transparent, click-through panel above other windows on every Space, the Dock's geometry, Focus, native notifications, and little memory. "The same as the web app" comes free, because the main window hosts the PWA (`/today`) in a `WKWebView`.

## Layout

`desktop/` is a Swift package (`desktop/Package.swift`) with an XcodeGen spec for the app (`desktop/project.yml`).

- **EdwardCore** (`desktop/Sources/EdwardCore/`): the pure parts, tested with `swift test` in `desktop/` and no window on the screen.
  - `BodyContract.swift`: what his body can be told, mirroring `lib/edwardBody.ts`. Change both together.
  - `ServerAddress.swift`: where Edward is. It turns what was typed (`my-mac.local:3000`, a full URL) into an origin, `http` for a local name and `https` otherwise.
  - `Presence.swift`: `/api/mind/now` to a mood and a line, with the web's priority: offline > think > attention > resting > sleepy > idle. He reads offline only after two failures, and claims nothing before the first answer.
  - `Surfaces.swift`: where he can stand (the Dock's shelf, window title bars, the floor) and how he gets there (walk, a short hop, a climb or a fall).
  - `Policy.swift`: `FocusPolicy` (when he hides, goes quiet or pauses) and `Placement` (where a mood takes him).
  - `Roam.swift`, `Perch.swift`: the part of the screen he keeps to, and the spot you put him.
  - `Commands.swift`, `Moves.swift`, `Wearing.swift`: the stream's events, his moves, the shapes he wears.
  - `Prefs.swift`, `MacSettings.swift`, `LiveVoice.swift`, `ReadAlong.swift`, `Release.swift`, `SharedPlace.swift` and the rest: settings, voice, reading along, updates, location.
- **EdwardForMac** (`desktop/Sources/EdwardForMac/`): the AppKit app. `MainWindow.swift` (the PWA, with a persistent data store), `Body.swift` (a borderless non-activating `NSPanel` on every Space), `ClayBody.swift` (the web's live Edward, `Resources/body.html`, in a clear web view that takes no clicks), `MiniLink.swift` (the stream, acks and the polling fallback), `SystemWatcher.swift`, `DesktopScanner.swift` (the Dock's Accessibility tree and the window list), `Notifier.swift`, `Updater.swift`, `AppDelegate.swift` (the menu-bar item).

The body draws at 60 frames a second only while he moves, talks or changes, 20 while he breathes, and sleeps in between.

## Connecting

- **The address.** On first launch the app asks where Edward is (`ServerAddressPrompt` in `Settings.swift`). The usual answer is `http://localhost:3000` on the host, `http://my-mac.local:3000` from another Mac on the same network, or the public URL. "Edward's address…" in the menu-bar menu changes it. It is kept in UserDefaults as `EdwardBaseURL`.
- **The session.** You sign in once, in the main window, with Edward's password. That stores the same `edward_token` cookie a browser would, and the body reads it from the web view's cookie store for its own requests. The cookie is `Secure`, so over plain HTTP WebKit may refuse to keep it: use HTTPS, or `EDWARD_COOKIE_SECURE=off` on a network you trust.
- **The stream: `GET /api/presence/desktop`** (`routers/desktop.py`, `services/desktop_link.py`). It sends `hello`, a `mind` event (the `/api/mind/now` snapshot) on connect and every 20 s, and the `screen` tool's commands as they come, with a keep-alive every 15 s. The app answers each command on `POST /api/presence/desktop/ack`. `GET /api/presence/desktop/status` says whether a Mac is connected. The response must carry `Cache-Control: no-cache, no-transform`, or a proxy such as Cloudflare buffers it and every command times out.
- **Notices.** Every push Edward sends you is also handed to each connected Mac (`desktop_link.announce`), fire and forget, so a Mac never slows or fails a push. If his body is shown and may speak, he says it in a bubble whose click opens it; otherwise it is a native notification.
- **When the stream is down**, the app polls `/api/mind/now` every 20 s and reconnects with backoff from 1 s up to 60 s.

## Edward drives it

The `screen` tool takes `screen="desktop"`; there is no separate tool.

- **Actions**: `say` (a line in a bubble), `act` (moves he picks, in order: `line="wave, joyhop, spin"`), `walk_to` and `point_at` (the place goes in `line`: `dock:<app>`, `window`, `left`, `center`, `right`, `home`, `wander`; `seconds` says how long he stays out), and `notify` (`title`, `body`).
- **The truth comes back.** A closed or silent app is a `Tool error` ("isn't connected", "didn't answer"); so is one that can't comply, for example in a Focus, hidden, or with no such app in the Dock. A wrong move name gets the list.
- **The rails**: `notify` is a reach, refused from a turn that may not push; never a secret on the screen (`secret_scan`); a dry run sends nothing.
- With several Macs connected, a command succeeds when any one of them can do it.

## The body

- **Calm but alive.** Thinking and working happen where he stands. Only something that wants you walks him to the middle of the Dock, unless you choose "I explore". The pointer on him wakes him up a little. When to move is his judgement, not a trigger's.
- **He keeps to one part of the screen** (`Roam`): the left 30 % by default, or the left half, or anywhere. `walk_to` and your own drag go anywhere; after an errand he walks home.
- **Where you put him is home.** A drop is saved at once with its display and its distance from the nearest edge, so it survives a restart, a replug and a change of resolution. Dropped on a window, he rides that window and comes down when it closes.
- **The bubble** says one thing at a time. A second note waits, and the first says "1 more". It stays while you are away from the Mac. A note he could not say because he was hidden becomes a notification.
- **His outline takes the clicks**, not the air around him (`ignoresMouseEvents` follows the pointer), and it changes with the shape he wears.
- **An auto-hidden Dock** is no shelf: he waits on the floor and rises with the icons. Without the Accessibility grant he can't see the icons and uses the Dock's band.

## Clicking him

One click offers a line to type in, with **Talk to me**, **Hide** and **Settings** (`Offer.swift`); the microphone waits for Talk to me. "When you click him" in Settings can make one click talk or open the quick chat straight away. Two clicks make him hop, more get a line or a trick, holding him makes him stretch; with easter eggs off every click offers.

- **The quick chat** (`MiniChat.swift`) is a small panel beside him that streams through `POST /api/chat`, carries on for 30 minutes, and opens in the main window with its expand button.
- **Talking is the app's own live voice** ([voice.md](voice.md)): Talk to me opens `/chat?voice=1` in the main window. The body never opens a microphone of its own; it watches the page's, so "Listening…" is true. Locking the Mac, a click on him or **Stop listening** ends it.
- **Read along** (`ReadAlongPanel.swift`) shows his thinking as it happens, from `GET /api/screen/live`. It leaves the screen while you share it or the Mac is locked.

## Settings

The main window's `/settings` is the one settings page, and this Mac's switches stand in it as two groups, "Edward on this Mac" and "This Mac" (`lib/macSettings.ts`; `EdwardCore.MacSettings` has the rows, `SettingsBridge.swift` carries them, on Edward's own pages only). The small native window keeps his address, the version with Update, what a click does and this Mac's location. They edit `BodyPrefs`, stored as JSON in UserDefaults and applied live.

- **This Mac as a device.** The app reports that the Mac is in use (`PresenceReporter.swift`), under the name you give it. Every request carries `X-Edward-Device`. Edward sees it through the `devices` tool.
- **Location** is off until you turn it on for this Mac; it is then reported every 15 minutes while awake, as a place name.
- **Open at login** uses `SMAppService`. A login item you removed in System Settings stays removed.

## Respecting the system

| State | His body | Speaks or walks | Notifications |
|---|---|---|---|
| Full-screen app on his display | hidden | — | posted (Focus applies) |
| Screen sharing | hidden | — | not posted |
| Focus, or "Quiet for an hour" | shown, still | no | posted (the system applies the Focus) |
| "Hide Edward for an hour" | hidden | — | posted |
| Sleep or lock | paused | — | not posted |
| Reduced motion | shown | poses only | posted |

Screen-sharing detection is not exhaustive: a browser tab sharing the screen is invisible to other apps. When he is hidden, the menu says why, and Show brings him back.

Window bounds need no permission, and titles are never read. **Accessibility** ("Let Edward see the Dock…") lets him walk to icons, and is optional. Focus status needs a build signed with an Apple Developer team; without it the state is unknown and he behaves normally.

## Building it

You need Xcode; the script installs XcodeGen with Homebrew when it is missing.

```bash
bash desktop/scripts/build-app.sh                            # ad hoc signed: no Apple account
EDWARD_TEAM_ID=<your team> bash desktop/scripts/build-app.sh # signed with your Apple Developer team
```

It installs `~/Applications/Edward.app`. `EDWARD_BUNDLE_PREFIX` (default `com.meet-edward`) names the app; with a team, use a prefix of your own. An ad hoc build has no Focus status, and macOS asks for its grants again after each build.

**For your other Macs**, publish a build from the host and download it in Settings → House → Edward for Mac:

```bash
bash desktop/scripts/publish-release.sh                                          # build here
EDWARD_BUILD_HOST=me@my-laptop.local bash desktop/scripts/publish-release.sh     # build on another Mac over SSH
```

- It runs `desktop/scripts/release.sh`, which makes a universal DMG, and puts it with `latest.json` and `changelog.json` in `EDWARD_DESKTOP_RELEASES` (default `~/edward-releases/desktop`). `GET /api/desktop/release` describes that build and `GET /api/desktop/download` serves it, from your own Edward and nowhere else.
- Without a team the app is re-signed with one self-signed identity the script makes and keeps in a keychain of its own (`desktop/scripts/self-sign.sh`), so the grants survive updates. `EDWARD_SELF_SIGN=off` skips it. Gatekeeper still sees an app that is not notarized: choose **Open Anyway** once.
- With `EDWARD_TEAM_ID` it exports with Developer ID and notarizes through the account in Xcode.

**Updates.** The app checks your Edward at launch, every 6 hours and on wake. Update downloads the DMG with your session, checks that it is newer, and swaps the bundle once the app has quit. Raise `MARKETING_VERSION` in `desktop/project.yml` and add the version to `desktop/changelog.json` before publishing.

## Trying him out

`swift build && .build/debug/EdwardForMac --lab script.txt --out <folder>` in `desktop/` (debug builds only, `Lab.swift`) runs his body alone: no sign-in, no notifications, its own settings, made-up displays and pictures of his own windows. `-EdwardBaseURL http://localhost:3100` points it at the UX harness ([testing.md](testing.md)).
