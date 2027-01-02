# Changelog

What changed in each public release. To move an existing install, see [docs/UPGRADING.md](docs/UPGRADING.md).

## 2.0.0 (January 2027)

The biggest change since Edward became public. He has more say in how he looks, how he works and how he changes, and there is one of him however much is going on.

### New

- **One Edward.** His runs (a chat, a text, his own work) see each other, leave word for each other, and know at once when one of them has reached somebody.
- **Wakes he paces himself.** No fixed times of day: each wake picks the next. He learns from what happens after he acts, and keeps a playbook.
- **Pursuits.** A goal he works at over days or weeks, with a definition of done, a budget, a log and a stop. Yours, or his own.
- **Eighteen tools** (from fourteen): `pursue`, `call`, `devices` and `react` are new.
- **Phone calls** through ElevenLabs and a Twilio number of his own, with a transcript, and answering when someone rings him.
- **A body he shapes himself.** He can turn into anything, pull his own faces and make up his own moves, and every screen shows it.
- **His hand on his own app.** He can restyle the app or add a piece to it, live, and answer in chat with a small interface he writes. Every change can be undone.
- **His own rules** (`edward rules`): he can read and rewrite the words he runs on, with a history.
- **He improves himself.** He builds an item of his wishlist with Claude Code in a copy of his code, reviews it, tests it, puts it live on your Mac and goes back by himself if it breaks. You hear afterwards. On by default once Claude Code is signed in (`EDWARD_SELF_DEPLOY`), and it never leaves your Mac unless `origin` is a private repository of yours.
- **Edward for Mac** (`desktop/`): his body on your desktop, a quick chat and live voice. You build it with Xcode, and give it your Edward's address.
- **Today, one list.** Your conversations and his thoughts in one flow, one need at a time, and questions as cards you can answer.
- **Settings on one page**, with every switch and its value.
- **A new household hub**: a photo frame at rest, and behind it the calendar, clock, timers, groceries, weather, videos, photos and a drawing pad.
- **Reactions** in both directions, and a **listening log** in live voice: he takes things down until you say his name.
- **Several Gmail accounts.**
- **An optional backup model** through OpenRouter, for when your Claude credit is out.
- **Undo for memory changes**, and a nightly sleep that tidies what overlaps.

### Changed

- **The guard rails are one switch**, `EDWARD_GUARDRAILS`, on by default. Off, nothing he does is refused or held, except typing a card number or moving money in a browser.
- **Memory has one upkeep job**, the nightly, in place of hourly consolidation.
- **Default models** are the 5.6 generation of Sonnet and Opus. The daily cap is still $5.
- The hub's old pages (`/hub/lists`, `/hub/timers`, `/hub/ask` …) open the matching app.

### Removed

- The Codex provider (`EDWARD_LLM_PROVIDER=codex`) and its settings. The Claude API is the only provider for his own turns.
- The knowledge graph (Graphiti and Kuzu), its worker and its LaunchAgent.
- The background workers and the coding sessions the backend started itself.
- Hourly consolidation and its contradiction flags.
- EdwardBar, the menu-bar companion. Edward for Mac replaces it.

## October 2026

The first release built on the Claude API with a daily cap: the 14-tool set, his own sandboxed computer, wakes, @Edward pings, Today, the household hub and live voice. It replaced the March 2026 version.

## 1.0.0 (March 2026)

The first public release.
