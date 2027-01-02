// "Improving myself" (Settings → Work): Edward's own list of changes to
// himself. He builds them; the panel only draws what this module decides: which section an item sits in, the order inside a section, and
// the one-line meta under each title.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  describeWish,
  groupWishes,
  type WishItem,
} from "../lib/wishlist.ts";

const now = new Date("2026-09-12T12:00:00Z");

function wish(over: Partial<WishItem> = {}): WishItem {
  return {
    id: "w1",
    title: "Read my calendar without asking",
    why: "I keep guessing at Ellis's day",
    detail: null,
    status: "open",
    priority: 2,
    source: "edward",
    conversation_id: null,
    times_wanted: 1,
    created_at: "2026-09-10T12:00:00Z",
    updated_at: "2026-09-10T12:00:00Z",
    ...over,
  };
}

describe("groupWishes", () => {
  it("goes Building now, Next up, then folded Done and Dropped — only sections that have items", () => {
    const sections = groupWishes([
      wish({ id: "a", status: "done" }),
      wish({ id: "b", status: "open" }),
      wish({ id: "c", status: "building" }),
      wish({ id: "d", status: "declined" }),
      wish({ id: "e", status: "planned", updated_at: "2026-09-01T00:00:00Z" }),
    ]);
    assert.deepEqual(sections.map((s) => s.label), ["Building now", "Next up", "Done", "Dropped"]);
    assert.deepEqual(sections.map((s) => s.folded), [false, false, true, true]);
    assert.deepEqual(sections[1].items.map((i) => i.id), ["b", "e"], "planned is from when Ellis built them: next up");
    assert.deepEqual(groupWishes([]), []);
  });

  it("orders Next up by what Ellis put first, then how often he wanted it, then freshest first", () => {
    const sections = groupWishes([
      wish({ id: "old-high", priority: 1, times_wanted: 1, updated_at: "2026-09-01T00:00:00Z" }),
      wish({ id: "low", priority: 3, times_wanted: 9 }),
      wish({ id: "wanted-often", priority: 2, times_wanted: 4, updated_at: "2026-09-02T00:00:00Z" }),
      wish({ id: "wanted-once-new", priority: 2, times_wanted: 1, updated_at: "2026-09-11T00:00:00Z" }),
      wish({ id: "wanted-once-old", priority: 2, times_wanted: 1, updated_at: "2026-09-03T00:00:00Z" }),
    ]);
    assert.deepEqual(
      sections[0].items.map((i) => i.id),
      ["old-high", "wanted-often", "wanted-once-new", "wanted-once-old", "low"],
    );
  });

  it("keeps what is done freshest first regardless of priority", () => {
    const [closed] = groupWishes([
      wish({ id: "x", status: "done", priority: 1, updated_at: "2026-09-01T00:00:00Z" }),
      wish({ id: "y", status: "done", priority: 3, updated_at: "2026-09-09T00:00:00Z" }),
    ]);
    assert.deepEqual(closed.items.map((i) => i.id), ["y", "x"]);
  });
});

describe("describeWish", () => {
  it("says how often he wanted it, where it came from, and when", () => {
    assert.equal(
      describeWish(wish({ times_wanted: 3, conversation_id: "c1" }), now),
      "wanted 3× · from a chat · 2d ago",
    );
  });
  it("drops the source when there is no conversation, and says once for once", () => {
    assert.equal(describeWish(wish({ times_wanted: 1 }), now), "wanted once · 2d ago");
  });
  it("says what Ellis asked for", () => {
    assert.equal(describeWish(wish({ source: "owner", conversation_id: null }), now), "you asked · 2d ago");
  });
});
