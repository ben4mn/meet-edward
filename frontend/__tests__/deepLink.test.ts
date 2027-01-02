// ?id= deep links in the settings panels. Pure.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { readParam, withoutParams } from "../lib/deepLink.ts";

describe("readParam", () => {
  it("reads a trimmed value or null", () => {
    assert.equal(readParam(new URLSearchParams("id=m-01"), "id"), "m-01");
    assert.equal(readParam(new URLSearchParams("id=%20"), "id"), null);
    assert.equal(readParam(null, "id"), null);
    assert.equal(readParam(undefined, "id"), null);
  });
});

describe("withoutParams", () => {
  it("drops the named params and keeps the rest", () => {
    assert.equal(withoutParams("/settings/memories?id=m-01&ask=rewrite&tab=all", ["id", "ask"]), "/settings/memories?tab=all");
    assert.equal(withoutParams("/settings/memories?id=m-01", ["id"]), "/settings/memories");
    assert.equal(withoutParams("/settings/memories", ["id"]), "/settings/memories");
    assert.equal(withoutParams("/settings/files?id=f#top", ["id"]), "/settings/files#top");
  });
});
