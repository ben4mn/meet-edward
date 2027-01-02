// For the Edward tab's lines.
//
// Everything they say is decided here, from real signals only:
//  - the first two sentences of his own "Edward: state" page (his voice);
//  - one honest live line and a health tone per room, used by the rooms
//    list and the desktop rail alike. Mind is about his wakes and open
//    intentions — never "model · temp 0.7".

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  STATE_DOC_TITLE,
  pickStateDocument,
  stateExcerpt,
  roomLines,
  type RoomLineInput,
} from "../components/settings/edwardHomeModel.ts";
import type { MindNow, MindWakeRow } from "../lib/mindNowApi.ts";

const NOW = new Date("2026-09-26T18:00:00Z");

function row(p: Partial<MindWakeRow>): MindWakeRow {
  return { at: "2026-09-26T17:48:00Z", reason: "messages", outcome: "left_alone", line: null, thought_id: null, ...p };
}

function mind(p: Partial<MindNow> = {}): MindNow {
  const recent = p.recent ?? [];
  return {
    now: NOW.toISOString(),
    waking: null,
    last: recent[0] ?? null,
    recent,
    next_wake_at: null,
    approvals_waiting: 0,
    unread_thoughts: 0,
    quota: { exhausted: false, resets_at: null },
    hands: { connected: true, down_for_s: null },
    ...p,
  };
}

describe("pickStateDocument", () => {
  it("takes only the document titled exactly 'Edward: state'", () => {
    const docs = [
      { id: "a", title: "Edward: state of the garage" },
      { id: "b", title: "Edward: state" },
      { id: "c", title: "state" },
    ];
    assert.equal(pickStateDocument(docs)?.id, "b");
    assert.equal(STATE_DOC_TITLE, "Edward: state");
  });
  it("forgives surrounding space and case, and is null when there is none", () => {
    assert.equal(pickStateDocument([{ id: "x", title: "  edward: STATE " }])?.id, "x");
    assert.equal(pickStateDocument([{ id: "y", title: "Notes" }]), null);
    assert.equal(pickStateDocument([]), null);
  });
});

describe("stateExcerpt", () => {
  it("is the first two sentences of his prose, before any heading", () => {
    const doc =
      "I'm Edward. I keep Ellis's days light. I also watch the pets.\n\n## What I'm watching\n- Biscuit's PM doses\n";
    assert.equal(stateExcerpt(doc), "I'm Edward. I keep Ellis's days light.");
  });
  it("skips a leading title heading and markdown emphasis and links", () => {
    const doc = "# Edward: state\n\nI keep **Ellis's** days [light](https://x.y). Second one here! Third.";
    assert.equal(stateExcerpt(doc), "I keep Ellis's days light. Second one here!");
  });
  it("never leads with the page's own header line (F6, Ellis's phone 2026-12-19)", () => {
    const doc =
      "# Edward: state\n\n_Rewritten Sat Dec 19, after the 3 AM wake. A page, not a log._\n\nBiscuit's evening dose is the one thing I'm watching. Ellis is home tonight.";
    assert.equal(stateExcerpt(doc), "Biscuit's evening dose is the one thing I'm watching. Ellis is home tonight.");
    assert.equal(stateExcerpt("Updated Dec 19, 3:04 am.\n\nI'm watching the cabin booking."), "I'm watching the cabin booking.");
    assert.equal(stateExcerpt("Rewritten after the 3 AM wake.\nA page, not a log.\n\nQuiet day."), "Quiet day.");
  });
  it("does not split on a title like Mr. or Dr.", () => {
    assert.equal(
      stateExcerpt("Mr. Whiskers needs his pill at 8. Dr. Novak said so. Then more."),
      "Mr. Whiskers needs his pill at 8. Dr. Novak said so.",
    );
  });
  it("falls back to the first list items when there is no prose", () => {
    assert.equal(stateExcerpt("## Watching\n- Biscuit's PM doses\n- Parker's Saturday plans\n- Runs"), "Biscuit's PM doses. Parker's Saturday plans.");
  });
  it("clips a very long opening on a word boundary", () => {
    const long = `I ${"really ".repeat(60)}care.`;
    const out = stateExcerpt(long, { maxChars: 80 });
    assert.ok(out.length <= 81, `got ${out.length}`);
    assert.ok(out.endsWith("…"));
    assert.doesNotMatch(out, /\s…$/);
  });
  it("is empty for an empty page", () => {
    assert.equal(stateExcerpt("   \n\n"), "");
  });
});

describe("roomLines", () => {
  const base: RoomLineInput = {
    mindNow: mind({ recent: [row({ at: "2026-09-26T17:10:00Z", outcome: "acted", line: "x" })] }),
    intentions: 4,
    memory: { total: 4843, created_last_24h: 37 },
    heartbeat: { running: true, enabled: true },
    wishesOpen: 2,
    house: { overall: "healthy", problems: [], repairs: [] },
  };

  it("gives Mind his last wake and open intentions, never the model", () => {
    const l = roomLines(base, { now: NOW });
    assert.equal(l.mind.text, "Woke 50m ago · acted · 4 intentions");
    assert.equal(l.mind.tone, "ok");
    assert.doesNotMatch(l.mind.text, /temp|gpt/);
  });
  it("says Mind is thinking now while a wake runs, and warns after a failed one", () => {
    assert.equal(
      roomLines({ ...base, mindNow: mind({ waking: { reason: "mention", started_at: null, conversation_id: null } }) }, { now: NOW }).mind.text,
      "Thinking now · answering a mention",
    );
    const failed = roomLines({ ...base, mindNow: mind({ recent: [row({ outcome: "failed" })] }) }, { now: NOW });
    assert.equal(failed.mind.tone, "warn");
  });
  it("counts memories", () => {
    assert.deepEqual(roomLines(base, { now: NOW }).memory, { tone: "ok", text: "4,843 memories · 37 new today" });
  });
  it("counts live memories when the stats carry them", () => {
    assert.deepEqual(roomLines({ ...base, memory: { total: 4843, live: 4432, created_last_24h: 37 } }, { now: NOW }).memory, {
      tone: "ok",
      text: "4,432 memories · 37 new today",
    });
  });
  it("doesn't claim nothing waits on Ellis when his mind can't be read", () => {
    const l = roomLines({ ...base, mindNow: null }, { now: NOW });
    assert.deepEqual(l.attention, { tone: "neutral", text: "Watching · can't check what's waiting" });
  });
  it("marks Attention amber only when something waits on Ellis", () => {
    assert.deepEqual(roomLines(base, { now: NOW }).attention, { tone: "ok", text: "Watching · nothing waiting on you" });
    const waiting = roomLines({ ...base, mindNow: mind({ approvals_waiting: 1 }) }, { now: NOW });
    assert.deepEqual(waiting.attention, { tone: "warn", text: "Watching · 1 waiting on you" });
    assert.equal(roomLines({ ...base, heartbeat: { running: false, enabled: true } }, { now: NOW }).attention.text, "Not watching messages — paused");
    assert.equal(roomLines({ ...base, heartbeat: { running: false, enabled: false } }, { now: NOW }).attention.text, "Not watching messages — switched off");
  });
  it("counts the changes to himself next up, and says when he is out of fuel", () => {
    assert.deepEqual(roomLines(base, { now: NOW }).work, { tone: "ok", text: "2 changes to myself next up" });
    assert.deepEqual(roomLines({ ...base, wishesOpen: 0 }, { now: NOW }).work, { tone: "ok", text: "Nothing to change about myself" });
    const out = roomLines(
      { ...base, mindNow: mind({ quota: { exhausted: true, resets_at: "2026-09-29T20:00:00Z" } }) },
      { now: NOW, tz: "America/Chicago" },
    );
    assert.equal(out.work.tone, "warn");
    assert.match(out.work.text, /^Out of fuel · back Tue 3:00 pm/);
    const day = roomLines(
      { ...base, mindNow: mind({ quota: { exhausted: true, resets_at: null } }) },
      { now: NOW, tz: "America/Chicago" },
    );
    assert.equal(day.work.text, "Out of fuel");
  });
  it("reads House from the health check without crying wolf over a self-repair", () => {
    assert.deepEqual(roomLines(base, { now: NOW }).house, { tone: "ok", text: "Everything healthy" });
    const fixed = roomLines(
      { ...base, house: { overall: "repaired", problems: [], repairs: ["graph-worker restarted (exit 1) at 04:10"] } },
      { now: NOW },
    ).house;
    assert.deepEqual(fixed, { tone: "info", text: "Fixed itself · graph-worker restarted at 04:10" }, "no exit codes on Ellis's side");
    const bad = roomLines({ ...base, house: { overall: "problem", problems: ["Postgres is down"], repairs: [] } }, { now: NOW }).house;
    assert.deepEqual(bad, { tone: "bad", text: "Needs you · Postgres is down" });
  });
  it("is neutral and honest when a source can't be read", () => {
    const l = roomLines(
      { mindNow: null, intentions: null, memory: null, heartbeat: null, wishesOpen: null, house: null },
      { now: NOW },
    );
    for (const k of ["mind", "memory", "attention", "work", "house"] as const) {
      assert.equal(l[k].tone, "neutral", k);
      assert.ok(l[k].text.length > 0, k);
    }
    assert.equal(l.memory.text, "Can't count memories right now");
  });
});

// "Watches · N waiting on you" and the Attention room read what truly
// waits on Ellis — approvals and Today's needs (a held send is both: once).
import { waitingOnOwner } from "../components/settings/edwardHomeModel.ts";
import { EMPTY_MIND_NOW } from "../lib/mindNowApi.ts";

describe("waitingOnOwner", () => {
  it("is approvals or Today's needs, never unread thoughts", () => {
    assert.equal(waitingOnOwner(null), null);
    assert.equal(waitingOnOwner({ ...EMPTY_MIND_NOW, unread_thoughts: 68 }), 0);
    assert.equal(waitingOnOwner({ ...EMPTY_MIND_NOW, approvals_waiting: 1, needs_waiting: 4 }), 4);
    assert.equal(waitingOnOwner({ ...EMPTY_MIND_NOW, approvals_waiting: 2, needs_waiting: null }), 2);
  });
});
