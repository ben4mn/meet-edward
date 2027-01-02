// The bar above a thought entry: "I acted · <reason> · <when>" and a "reached
// out" marker when he sent something. It asks for nothing.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";

import { ThoughtEntryHeader } from "../components/chat/ThoughtEntryHeader.tsx";
import type { ThoughtMeta } from "../lib/thoughtEntry.ts";

const T: ThoughtMeta = {
  kind: "mind_action",
  ledger_id: 42,
  reason: "messages",
  acted_at: new Date(Date.now() - 2 * 3600_000).toISOString(),
  outward: true,
  reached: true,
};

// Never hand a DOM node to assert (node:assert inspecting a jsdom element
// on failure kills the run); compare booleans.
const present = (el: Element | null) => el !== null;

afterEach(cleanup);

describe("ThoughtEntryHeader", () => {
  it("says he acted, why and when, and marks an outward action", () => {
    render(<ThoughtEntryHeader thought={T} />);
    assert.equal(present(screen.queryByText("I acted · reading your messages · 2h ago")), true);
    assert.equal(present(screen.queryByText("reached out")), true);
    render(<ThoughtEntryHeader thought={{ ...T, ledger_id: 7, outward: false, reached: false }} />);
    assert.equal(screen.getAllByText("reached out").length, 1, "only the one that reached someone is marked");
  });

  // A note Ellis will see on Today, or a send held for his approval, is outward
  // but reached nobody. The chip reads thought.reached; an entry written before
  // it existed says null: unknown, no chip, never a guess from outward
  // (integration review, 2026-09-27).
  it("marks only an action that reached someone (thought.reached), not a note or a held send", () => {
    render(<ThoughtEntryHeader thought={{ ...T, ledger_id: 8, outward: true, reached: false }} />);
    assert.equal(present(screen.queryByText("reached out")), false, "a note is not reaching out");
    cleanup();
    render(<ThoughtEntryHeader thought={{ ...T, ledger_id: 9, outward: true, reached: true }} />);
    assert.equal(present(screen.queryByText("reached out")), true);
    cleanup();
    render(<ThoughtEntryHeader thought={{ ...T, ledger_id: 10, outward: true, reached: null }} />);
    assert.equal(present(screen.queryByText("reached out")), false, "an older entry is unknown, not outward");
    cleanup();
    const { reached: _drop, ...older } = T;
    render(<ThoughtEntryHeader thought={{ ...older, ledger_id: 11, outward: true }} />);
    assert.equal(present(screen.queryByText("reached out")), false, "no field at all is unknown too");
  });

  it("has nothing to tap", () => {
    render(<ThoughtEntryHeader thought={T} />);
    assert.equal(present(screen.queryByRole("button")), false);
  });
});
