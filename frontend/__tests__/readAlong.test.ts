// Reading along on /screen: his lines come up one at a time with time to be
// read, and a finished turn is read out before the next takes over.
import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { HANDOVER_MAX_MS, NOT_READING, READ_MAX_MS, READ_MIN_MS, openOn, readMs, readOn, type ReadState } from "../app/(display)/display/lib/readAlong.ts";
import type { Reading } from "../app/(display)/display/lib/thinkingModel.ts";

const reading = (turn: string, texts: string[], ended = false): Reading => ({ turn, ended, lines: texts.map((text) => ({ key: text, text, at: "" })) });
const up = (s: ReadState) => Array.from(s.shown);

/** Runs it like the page does, from `from` to `to`; returns when each line came up. */
function run(state: ReadState, r: Reading, ending: Reading | null, from: number, to: number) {
  const at: Record<string, number> = {};
  let s = state;
  for (let t = from; t <= to; ) {
    const step = readOn(s, r, ending, t);
    for (const k of up(step.state)) if (!s.shown.has(k)) at[k] = t;
    s = step.state;
    if (step.again === null) break;
    t += step.again;
  }
  return { state: s, at };
}

describe("readMs", () => {
  it("longer lines get longer, within bounds; a backlog hurries but never flashes", () => {
    assert.equal(readMs("Looking.", 0), READ_MIN_MS);
    assert.equal(readMs("word ".repeat(80), 0), READ_MAX_MS);
    const line = "word ".repeat(20);
    assert.ok(readMs(line, 0) > 6_000);
    assert.equal(readMs(line, 3), readMs(line, 0));
    assert.ok(readMs(line, 5) < readMs(line, 0));
    assert.equal(readMs(line, 20), READ_MIN_MS);
  });
});

describe("readOn", () => {
  it("thoughts that arrive together come up one at a time, in order, none dropped", () => {
    const texts = ["One.", "Two.", "Three."];
    const { state, at } = run(NOT_READING, reading("t", texts), null, 0, 60_000);
    assert.deepEqual(up(state), texts);
    assert.equal(at["One."], 0, "the first at once");
    assert.equal(at["Two."], READ_MIN_MS);
    assert.equal(at["Three."], READ_MIN_MS * 2);
  });

  it("a thought that comes after the last was read is up at once", () => {
    const a = readOn(NOT_READING, reading("t", ["One."]), null, 0);
    assert.equal(a.again, null, "nothing to wait for");
    assert.deepEqual(up(readOn(a.state, reading("t", ["One.", "Two."]), null, 9_000).state), ["One.", "Two."]);
  });

  it("a page opened mid-turn shows everything so far", () => {
    const s = openOn(reading("t", ["One.", "Two."]));
    assert.deepEqual(up(s), ["One.", "Two."]);
    assert.equal(readOn(s, reading("t", ["One.", "Two."]), null, 0).state, s);
  });

  it("the turn ending does not cut the reading short", () => {
    const a = readOn(NOT_READING, reading("t", ["One.", "Two."]), null, 0).state;
    const { state } = run(a, reading("t", ["One.", "Two.", "So: done."], true), null, 100, 60_000);
    assert.deepEqual(up(state), ["One.", "Two.", "So: done."]);
  });

  it("a new turn waits while the last one is read, and not for long", () => {
    const a = readOn(NOT_READING, reading("a", ["One.", "Two."]), null, 0).state;
    const old = reading("a", ["One.", "Two."], true);
    const b = reading("b", ["New."]);
    const { state, at } = run(a, b, old, 100, 60_000);
    assert.equal(at["Two."], READ_MIN_MS);
    assert.equal(at["New."], READ_MIN_MS * 2);
    assert.equal(state.turn, "b");
    const long = reading("a", Array.from({ length: 24 }, (_, i) => `Line ${i} ${"word ".repeat(30)}`), true);
    const late = run(readOn(NOT_READING, { ...long, ended: false }, null, 0).state, b, long, 100, 90_000);
    assert.ok(late.at["New."] <= HANDOVER_MAX_MS + READ_MAX_MS + 100, String(late.at["New."]));
  });

  it("with the last turn read, a new one takes the lane at once", () => {
    const s = openOn(reading("a", ["One."], true));
    assert.equal(readOn(s, reading("b", ["New."]), reading("a", ["One."], true), 5).state.turn, "b");
  });
});
