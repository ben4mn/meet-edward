// The presence hero at the top of Today (UX pass 2026-09-26): the date,
// the live Edward and his greeting, then one quiet line that only says
// what real signals say — no "Watching iMessage…" template, no jargon,
// never an error message.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { glanceLine, heroBeat, keepTogether, shortClock } from "../components/today/heroModel.ts";
import type { TodayPresence } from "../components/today/todayModel.ts";
import { EMPTY_MIND_NOW, type MindNow } from "../lib/mindNowApi.ts";

const tz = "America/Chicago";
const now = new Date("2026-09-26T23:30:00Z"); // Sat 6:30 pm Springfield

const presence = (over: Partial<TodayPresence["mind"]> = {}, listening: string[] | null = ["imessage", "calendar"]): TodayPresence => ({
  listening,
  last_look_at: "2026-09-26T23:20:00Z",
  mind: {
    last_wake_at: "2026-09-26T22:20:00Z",
    last_reason: "messages",
    last_outcome: "left_alone",
    last_line: "Left Theo's thread alone.",
    next_wake_at: "2026-09-27T12:00:00Z",
    next_wake_reason: "morning",
    ...over,
  },
});

const mind = (over: Partial<MindNow> = {}): MindNow => ({ ...EMPTY_MIND_NOW, ...over });

describe("shortClock", () => {
  it("soon is minutes, today is a clock, then tomorrow and weekdays", () => {
    assert.equal(shortClock("2026-09-27T00:08:00Z", { now, tz }), "in 38 min");
    assert.equal(shortClock("2026-09-27T01:00:00Z", { now, tz }), "8:00 pm");
    assert.equal(shortClock("2026-09-27T01:30:00Z", { now, tz }), "8:30 pm");
    assert.equal(shortClock("2026-09-27T12:00:00Z", { now, tz }), "tomorrow 7:00 am");
    assert.equal(shortClock("2026-09-29T23:00:00Z", { now, tz }), "Tue 6:00 pm");
    assert.equal(shortClock("2026-10-09T15:00:00Z", { now, tz }), "Oct 9");
  });
  it("a time already past is a clock too", () => {
    assert.equal(shortClock("2026-09-26T12:02:00Z", { now, tz }), "7:02 am");
  });
});

describe("glanceLine", () => {
  const base = { presence: { ...presence({}, ["imessage", "email", "gmail"]), spent_today_usd: 1.837 }, mindNow: null, mood: "idle" as const, status: "Resting" };

  it("says what he listens to, once each, and what today cost", () => {
    assert.deepEqual(glanceLine(base), ["Listening to messages and mail", "$1.84 spent today"]);
  });
  it("never claims to listen when he does not, and says nothing it does not know", () => {
    assert.deepEqual(glanceLine({ ...base, presence: presence({}, []) }), ["Not reading messages"]);
    assert.deepEqual(glanceLine({ ...base, presence: presence({}, null) }), []);
    assert.deepEqual(glanceLine({ ...base, presence: null }), []);
  });
  it("what is wrong comes first, whatever the mood", () => {
    const m = mind({ hands: { connected: false, down_for_s: 600 }, quota: { exhausted: true, resets_at: null } });
    for (const mood of ["idle", "attention"] as const) {
      assert.deepEqual(glanceLine({ ...base, mindNow: m, mood }).slice(0, 2), ["My hands in your Chrome are down", "Resting, my credit is out"]);
    }
    assert.equal(glanceLine({ ...base, mindNow: mind({ hands: { connected: null, down_for_s: null } }) }).some((x) => /Chrome/.test(x)), false);
  });
  it("offline claims nothing about now", () => {
    assert.deepEqual(glanceLine({ ...base, mood: "offline", status: "Offline" }), ["Offline"]);
  });
  it("a part's words stay together", () => {
    assert.equal(keepTogether("$1.84 spent today"), "$1.84\u00a0spent\u00a0today");
  });
});

describe("heroBeat", () => {
  const mounted = 1_000_000;
  it("plays a beat that happened as the page opened (the day's wave)", () => {
    assert.equal(heroBeat({ beat: "wave", key: 1, at: mounted - 500 }, mounted), "wave");
  });
  it("never replays an old beat from another screen", () => {
    assert.equal(heroBeat({ beat: "nod", key: 3, at: mounted - 60_000 }, mounted), null);
    assert.equal(heroBeat(null, mounted), null);
  });
  it("plays every beat after the page opened", () => {
    assert.equal(heroBeat({ beat: "acted", key: 4, at: mounted + 5_000 }, mounted), "acted");
  });
});

import { clockOnly, isContinuation } from "../components/today/heroModel.ts";

describe("clockOnly", () => {
  it("a lower-case clock for list rows", () => {
    assert.equal(clockOnly("2026-09-26T22:10:00Z", tz), "5:10 pm");
    assert.equal(clockOnly("2026-09-26T14:00:00Z", tz), "9:00 am");
    assert.equal(clockOnly("nope", tz), "");
  });
});

describe("isContinuation", () => {
  it("a streamed line that grows keeps its words; a new line starts over", () => {
    assert.equal(isContinuation("Evening, ", "Evening, Ellis."), true);
    assert.equal(isContinuation("", "Evening"), true);
    assert.equal(isContinuation("Morning, Ellis.", "Evening, Ellis."), false);
  });
});

// Review 2026-09-26 (greeting-stale-after-action): the greeting on screen
// must not go on claiming something Ellis has just done.
import { greetingWithout } from "../components/today/heroModel.ts";

describe("greetingWithout", () => {
  const line = "Evening, Ellis. Biscuit's 6 o'clock meds are still waiting, and Jordan wants an answer about Sunday.";
  const carprofen = { kind: "dose", title: "Biscuit · Carprofen 100mg", detail: "Due 18:00, 42 min late." };
  const probiotic = { kind: "dose", title: "Biscuit · Probiotic", detail: "Due 18:00." };
  const jordan = { kind: "approval", title: "Send this to Jordan?", detail: "" };
  const vetMail = { kind: "email", title: "Patel Vet emailed you: Can Biscuit come in Thursday at 9?", detail: "" };
  it("keeps a clause while any need it names is still there", () => {
    assert.equal(greetingWithout(line, [carprofen], [probiotic, jordan]), line);
  });
  it("drops the clause once every need it names is done", () => {
    assert.equal(greetingWithout(line, [carprofen, probiotic], [jordan]), "Evening, Ellis. Jordan wants an answer about Sunday.");
    assert.equal(greetingWithout(line, [jordan], [carprofen, probiotic]), "Evening, Ellis. Biscuit's 6 o'clock meds are still waiting.");
    assert.equal(greetingWithout(line, [carprofen, probiotic, jordan], []), "Evening, Ellis.");
  });
  it("a need of another kind naming the same pet does not keep the meds clause", () => {
    assert.equal(greetingWithout(line, [carprofen, probiotic], [jordan, vetMail]), "Evening, Ellis. Jordan wants an answer about Sunday.");
  });
  it("never touches the salutation, and leaves a line that names nothing gone", () => {
    assert.equal(greetingWithout("Morning, Ellis.", [carprofen], []), "Morning, Ellis.");
    assert.equal(greetingWithout("Quiet one today. The rain stops at noon.", [carprofen], []), "Quiet one today. The rain stops at noon.");
    assert.equal(greetingWithout(line, [], []), line);
  });
});

