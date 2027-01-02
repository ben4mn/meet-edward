# Push notifications and Edward's notes

How Edward reaches the owner: one door, a push or a note, a question with buttons, and a ledger of all of it.

Files, in `backend/services/`: `reach_service.py` (the door), `offer_grammar.py`, `quiet_hours.py`, `owner_channel.py`, `push_service.py`, `push_ledger.py`, `push_apns.py`, `push_targeting.py`, `notes_service.py`, `question_card.py`, `question_service.py`, `live_activity.py`; routes: `backend/routers/push.py`, `routers/questions.py`, `routers/notes.py`; in the app: `frontend/public/sw-push.js`, `frontend/lib/notificationNav.ts`.

## One door

`reach_service.tell_owner` is the only way Edward reaches the owner unasked. It leaves a note on Today, or pushes when `urgent`. Everything goes through it (his own turns, ping failures, care alerts, spend warnings), so each reach can see what the others said.

It returns a sentence saying what happened ("Left it as a note: quiet hours…") or a `Tool error:` he can act on. A push that reaches no device becomes a note.

## The rules

Each reach has an origin, given or worked out from the turn. With `EDWARD_GUARDRAILS=on` (the default):

| Origin | Push | In quiet hours |
|---|---|---|
| `owner` (the owner's own turn), `ping:owner`, `care`, `credit` | yes | yes |
| `speak` | yes | waits as a note, except travel closing within 3 hours |
| `self`, `manual`, `mention`, `pursuit`, `scheduled_event`, `hub` | yes | waits as a note |
| `ping`, `ping:other`, `spend`, `script` | yes | waits as a note |
| `nightly`, `free`, `surfaces` | never; a note at most | note |
| unknown | refused | refused |

And for every reach:

- **Never a secret on the lock screen.** A model's message holding one is refused; a code notice has it cut out.
- **Once.** The same thing within a day is refused to a model and skipped for code. New words on the same subject go through as a follow-up.
- **High-risk words** in an unasked push go out with nothing on the lock screen, and the full text in a note.
- **The offer grammar** (say whose message and when, no filler, one question, "not sent" when something was drafted) is advice on the result, not a refusal.

With guardrails off, Edward's own words are never held or refused; the result tells him it is night, or that he said this already, and he judges. There is no daily push limit in either case.

**Quiet hours** are `EDWARD_QUIET_HOURS` (`22-7` in the owner's zone, `off` for none), read per call; Settings changes them.

**The owner's channel** is `EDWARD_OWNER_CHANNEL`: `push` (default), `imessage_self` (a text to the owner's own number) or `edward_number` (from Edward's Twilio number). Links in texts use `EDWARD_PUBLIC_BASE_URL`.

Every reach writes a `ledger_events` row (`kind="reach"`).

## Notes

A note is the default: `edward_notes`, shown on Today until it is done or runs out. Whispers, the quiet lines on Today, never push, and **notes must not be turned back into pushes**. Done (`POST /api/notes/{id}/dismiss`) is recorded and is one of the signals Edward learns from ([mind.md](mind.md#learning-from-outcomes)).

## A question is a card

`tell_owner(choices, pick, why)` and `pursue(action="ask", …)` take up to four choices, Edward's pick and one line of why. `question_card.py` builds everything from that one shape: the buttons in the app, and the numbered lines where only text can be shown.

However the owner answers (a tap, typed words, a reply on the lock screen), it ends in `question_service.answer`: their words become **their own chat turn** in the chat the question came from, quoting the question. A second tap changes nothing. A card never asks permission, and work that doesn't hang on the answer goes on.

Route: `POST /api/questions/{question_id}/answer` (202).

## Web Push

Self-hosted, with your own VAPID keys (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_CONTACT_EMAIL`); no third-party service account. Phones need HTTPS, and on an iPhone the app must be added to the Home Screen. Three failures in a row turn a subscription off.

**Every push carries a URL, and the tap goes there** (`resolveNotificationNav` → `router.push`). Don't load chat state from the click handler: on a cold start there is no app to load it into.

Routes: `GET /api/push/vapid-key`, `GET /api/push/status` (both public), `POST /api/push/subscribe`, `POST /api/push/unsubscribe`, `POST /api/push/test`, `GET /api/push/log`, `POST /api/push/ack`, `POST /api/push/snooze`, `POST /api/push/reply`.

## The ledger

`push_log` has one row per push: who sent it, what it said, whether it was held, delivered, opened or done. A snoozed push is sent again by the sweep.

## Reply from the lock screen

`POST /api/push/reply` (202) takes what the owner types on a notification and runs it as their own turn in the thread the push opens. Only pushes that are Edward speaking can be answered this way; **a held send is never approved by a reply**. It needs a client that can offer a text field, which Web Push on iPhone cannot.

## APNs, for a native app

`push_apns.py` and the `/api/push/apns/*` routes are the server half of a native iPhone client. **No such app is part of this release**, and with `APNS_TEAM_ID`, `APNS_KEY_ID` and `APNS_P8_PATH` unset all of it is inert. If you build one: register the device token, and `push_service` picks the wire. While a native device can ring, that phone's web subscription stands by, except for what can't wait.

## Live Activities

`live_activity.py` can show a long piece of work or an open question on a native app's lock screen. `EDWARD_LIVE_ACTIVITIES` is `off` by default (`working` | `on`) and needs the native app above. It keeps the reach rules: nothing starts in quiet hours unless the owner asked for the work, and nothing private is shown.

## Adapting this

To add a sender, call `reach_service.tell_owner(..., origin=…)` and give the origin a row in `reach_service.RULES`. Never call a transport directly.
