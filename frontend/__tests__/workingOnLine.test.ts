// The Work room's "Working on" row: one line on what he is after, read once when
// the room opens — "2 going · 1 new find".
import { test } from "node:test";
import assert from "node:assert/strict";
import { workingOnLine } from "../components/settings/useWorkingOnLine";

test("nothing open says what the room is for", () => {
  assert.equal(workingOnLine([]), null);
});

test("open ones are counted, paused ones said, new finds lead", () => {
  const line = workingOnLine([
    { status: "active", finds_new: 1 },
    { status: "active", finds_new: 0 },
    { status: "paused", finds_new: 2 },
    { status: "done", finds_new: 4 },
  ]);
  assert.equal(line?.line, "3 going (1 paused) · 3 new finds");
  assert.equal(line?.fresh, true);
});

test("one going, no finds", () => {
  const line = workingOnLine([{ status: "active", finds_new: 0 }]);
  assert.equal(line?.line, "1 going");
  assert.equal(line?.fresh, false);
});
