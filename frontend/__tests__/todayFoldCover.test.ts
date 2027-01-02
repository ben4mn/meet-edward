// closed, one-thumb, Ellis could act on
// exactly one card — "12 more when you open up" hid the rest, and a late
// dose or a held send could be card 2. Now every need is on the cover,
// most urgent first: the first two whole, the rest one line each with their
// primary action. A held send is never folded: its words are what Ellis approves.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { coverNeeds, COVER_EXPANDED } from "../components/today/fold/coverModel.ts";
import type { TodayNeed } from "../components/today/todayModel.ts";

function need(id: string, kind = "note"): TodayNeed {
  return { id, kind, title: id, detail: "", priority: 0.5, actions: [] } as unknown as TodayNeed;
}

describe("coverNeeds", () => {
  it("keeps every need, in order", () => {
    const live = Array.from({ length: 13 }, (_, i) => need(`n${i}`));
    const out = coverNeeds(live);
    assert.equal(out.length, 13, "nothing hidden behind 'open up'");
    assert.deepEqual(out.map((c) => c.need.id), live.map((n) => n.id));
  });

  it("the first two are whole cards, the rest compact", () => {
    assert.equal(COVER_EXPANDED, 2);
    const out = coverNeeds([need("a"), need("b"), need("c"), need("d")]);
    assert.deepEqual(out.map((c) => c.compact), [false, false, true, true]);
  });

  it("a held send is never compact — Ellis approves its words", () => {
    const out = coverNeeds([need("a"), need("b"), need("send", "approval"), need("d")]);
    assert.deepEqual(out.map((c) => c.compact), [false, false, false, true]);
  });

  it("nor is a question — its choices are the card", () => {
    const asks = { ...need("ask"), ask: { id: "a", question: "Which one?", choices: [], pick: null, why: null, answer: null } };
    assert.deepEqual(coverNeeds([need("a"), need("b"), asks, need("d")]).map((c) => c.compact), [false, false, false, true]);
  });

  it("nothing waiting is an empty list", () => {
    assert.deepEqual(coverNeeds([]), []);
  });
});
