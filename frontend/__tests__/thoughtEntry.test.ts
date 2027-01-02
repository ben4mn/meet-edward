// Reading Edward's thinking. A wake that acts gets its own short thought
// conversation carrying `thought: {kind: "mind_action", ledger_id, reason,
// acted_at, outward}`. Opened, it reads as an entry — "I acted · reading your
// messages · 2h ago". Pure bits pinned here.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { describeThought, isMindAction, withThought, type ThoughtMeta } from "../lib/thoughtEntry.ts";

const NOW = new Date("2026-09-25T12:00:00Z");

function thought(over: Partial<ThoughtMeta> = {}): ThoughtMeta {
  return {
    kind: "mind_action",
    ledger_id: 42,
    reason: "messages",
    acted_at: "2026-09-25T10:00:00Z",
    outward: true,
    ...over,
  };
}

describe("isMindAction", () => {
  it("is true only for a mind_action thought", () => {
    assert.equal(isMindAction({ thought: thought() }), true);
    assert.equal(isMindAction({ thought: null }), false);
    assert.equal(isMindAction({}), false);
    assert.equal(isMindAction(null), false);
    assert.equal(isMindAction({ thought: { ...thought(), kind: "something_else" } as unknown as ThoughtMeta }), false);
  });
});

describe("describeThought", () => {
  // his own entry speaks in his voice — first person, and
  // what he was doing in words ("reading your messages"), never "messages wake".
  it("says, in his voice, that he acted, what he was doing and when", () => {
    assert.equal(describeThought(thought(), { now: NOW }), "I acted · reading your messages · 2h ago");
    assert.equal(describeThought(thought({ reason: "mention" }), { now: NOW }), "I acted · answering a mention · 2h ago");
    assert.equal(describeThought(thought({ reason: "self" }), { now: NOW }), "I acted · following up on something · 2h ago");
  });

  it("drops a missing time rather than printing it", () => {
    assert.equal(describeThought(thought({ acted_at: "" }), { now: NOW }), "I acted · reading your messages");
  });

  // Entries from turns that are not wakes (pre-deploy review, 2026-09-27):
  // thought_journal.journal_unattended_turn sets the reason to the turn's
  // source, and the header read "Edward acted · heartbeat wake" — wrong
  // (it was no wake) and internal vocabulary on the one header meant to
  // make acting obvious.
  it("names a turn that was not a wake in words, never as a wake", () => {
    const expected: Record<string, string> = {
      scheduled_event: "a scheduled job",
      heartbeat: "a message that came in",
      twilio: "a text to his number",
      worker: "a helper's task",
      briefing: "a briefing",
      background: "background work",
    };
    for (const [reason, label] of Object.entries(expected)) {
      const line = describeThought(thought({ reason }), { now: NOW });
      assert.equal(line, `I acted · ${label} · 2h ago`);
      assert.doesNotMatch(line, /wake|_|heartbeat|twilio/i, reason);
    }
  });

  it("never shows a raw reason with underscores", () => {
    assert.doesNotMatch(describeThought(thought({ reason: "codex_exec" }), { now: NOW }), /_/);
  });
});

describe("withThought", () => {
  const listed = { id: "c1", title: "Sent Parker a note", thought: null as ThoughtMeta | null };
  const loaded = { id: "c1", title: "old title", thought: thought() };

  it("keeps the list's fields and takes the thought from the loaded conversation", () => {
    const merged = withThought(listed, loaded, "c1");
    assert.equal(merged?.title, "Sent Parker a note");
    assert.equal(merged?.thought?.ledger_id, 42);
  });

  it("falls back to the loaded conversation when the list does not have it", () => {
    // Opened from Today or the Mind panel while the sidebar shows "Yours".
    assert.equal(withThought(null, loaded, "c1")?.title, "old title");
  });

  it("ignores a loaded conversation that is not the one on screen", () => {
    assert.equal(withThought(null, { ...loaded, id: "other" }, "c1"), null);
    assert.equal(withThought(listed, { ...loaded, id: "other" }, "c1")?.thought, null);
    assert.equal(withThought(null, loaded, undefined), null);
  });
});
