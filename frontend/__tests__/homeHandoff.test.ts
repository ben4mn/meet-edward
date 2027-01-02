// The home's composer hands its message to the new chat, once
// (lib/homeHandoff.ts): a reload or a second mount never sends it again.
import { it } from "node:test";
import assert from "node:assert/strict";
import { handOver, takeHandover } from "../lib/homeHandoff.ts";

it("a message from the home is taken once", () => {
  assert.equal(takeHandover(), null);
  handOver({ text: "Hi" });
  assert.deepEqual(takeHandover(), { text: "Hi" });
  assert.equal(takeHandover(), null);
});
