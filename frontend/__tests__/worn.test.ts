import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { getWorn, setWorn } from "../lib/clay/worn";

describe("the shape he has on", () => {
  it("is one shape for every screen: only an object counts, and the same one again is no change", () => {
    setWorn({ name: "plane", parts: [] });
    const on = getWorn();
    setWorn({ name: "plane", parts: [] });
    assert.equal(getWorn(), on);
    for (const odd of [null, undefined, "plane", 3, []]) {
      setWorn({ name: "plane" });
      setWorn(odd);
      assert.equal(getWorn(), null);
    }
  });
});
