// While a wake runs, Today shows what he is doing now — his latest scrubbed
// reasoning line and the tools so far (names only, from GET /api/screen/live) —
// and nothing at all when nothing runs: the strip is a claim, so it must be
// true.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { nowStrip, elapsedLabel, SPEAK_NOW_LINE, NOW_LINE_MAX } from "../lib/nowStrip.ts";
import { receiptPhrase } from "../lib/toolLabels.ts";

const T0 = Date.parse("2026-12-19T19:00:00Z");
const waking = { reason: "messages", started_at: "2026-12-19T18:59:20Z", conversation_id: "edward-mind" };

function live(over: Record<string, unknown> = {}) {
  return {
    thinking: {
      turn: "t1",
      source: "mind",
      about: "messages",
      since: "2026-12-19T18:59:21Z",
      lines: [
        { text: "Jordan asked about Sunday.", at: "2026-12-19T18:59:30Z" },
        { text: "Checking both calendars before I answer.", at: "2026-12-19T18:59:50Z" },
      ],
      receipts: [
        { tool: "memory", state: "ok", at: "2026-12-19T18:59:25Z" },
        { tool: "calendar_list", state: "running", at: "2026-12-19T18:59:55Z" },
      ],
      ...over,
    },
    folded: [],
    now: "2026-12-19T19:00:00Z",
  };
}

describe("nowStrip", () => {
  it("nothing runs: no strip, whatever the lane still holds", () => {
    assert.equal(nowStrip({ waking: null, live: live(), nowMs: T0, phrase: receiptPhrase }), null);
  });

  it("a wake: what he is doing, for how long, his latest line and the tools so far", () => {
    const v = nowStrip({ waking, live: live(), nowMs: T0, phrase: receiptPhrase });
    assert.ok(v);
    assert.equal(v.headline, "Reading your messages · 40s");
    assert.equal(v.line, "Checking both calendars before I answer.");
    assert.deepEqual(v.tools, [
      { label: "searched memory", running: false, failed: false },
      { label: "checked your calendar", running: true, failed: false },
    ]);
  });

  it("before screen/live answers, the headline alone — never a guessed line", () => {
    const v = nowStrip({ waking, live: null, nowMs: T0, phrase: receiptPhrase });
    assert.equal(v?.line, null);
    assert.deepEqual(v?.tools, []);
    assert.equal(v?.headline, "Reading your messages · 40s");
  });

  it("a speak wake shows its tools and one fixed line, never its words", () => {
    const v = nowStrip({
      waking: { ...waking, reason: "speak" },
      live: live({ about: "speak", lines: [{ text: "Mom's flight moved to 6", at: "2026-12-19T18:59:50Z" }] }),
      nowMs: T0,
      phrase: receiptPhrase,
    });
    assert.equal(v?.line, SPEAK_NOW_LINE);
    assert.equal(v?.tools.length, 2);
    assert.doesNotMatch(JSON.stringify(v), /Mom/);
  });

  it("another turn's lines (the pulse beside a wake) are not this wake's", () => {
    const v = nowStrip({ waking, live: live({ about: "surfaces" }), nowMs: T0, phrase: receiptPhrase });
    assert.equal(v?.line, null);
    assert.deepEqual(v?.tools, []);
  });

  it("the same tool twice is one chip, the latest state wins", () => {
    const v = nowStrip({
      waking,
      live: live({
        receipts: [
          { tool: "web_search", state: "ok", at: "a" },
          { tool: "web_search", state: "running", at: "b" },
          { tool: "bash", state: "error", at: "c" },
        ],
      }),
      nowMs: T0,
      phrase: receiptPhrase,
    });
    assert.deepEqual(v?.tools, [
      { label: "searched the web", running: true, failed: false },
      { label: "ran a command", running: false, failed: true },
    ]);
  });

  it("a long line is cut at a word", () => {
    const long = "word ".repeat(80).trim();
    const v = nowStrip({ waking, live: live({ lines: [{ text: long, at: "x" }] }), nowMs: T0, phrase: receiptPhrase });
    assert.ok(v?.line && v.line.length <= NOW_LINE_MAX + 1);
    assert.match(v!.line!, /…$/);
  });

  it("raw reasons never show; the pulse and an unknown reason read plainly", () => {
    assert.equal(nowStrip({ waking: { ...waking, reason: "surfaces" }, live: null, nowMs: T0 })?.headline, "Tidying my screens · 40s");
    assert.equal(nowStrip({ waking: { ...waking, reason: "zzz_new" }, live: null, nowMs: T0 })?.headline, "Thinking · 40s");
  });
});

describe("elapsedLabel", () => {
  it("seconds, then minutes", () => {
    assert.equal(elapsedLabel(0), "now");
    assert.equal(elapsedLabel(40_000), "40s");
    assert.equal(elapsedLabel(59_400), "59s");
    assert.equal(elapsedLabel(95_000), "1 min");
    assert.equal(elapsedLabel(12 * 60_000), "12 min");
    assert.equal(elapsedLabel(-5_000), "now");
  });
});
