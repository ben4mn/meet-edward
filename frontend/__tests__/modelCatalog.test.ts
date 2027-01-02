// Who thinks what, as the Model panel reads GET /api/settings/models.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { whoThinksWhat } from "../lib/modelCatalog.ts";

const RAW = {
  models: [{ id: "claude-sonnet-5-5", name: "Claude Sonnet 5.5" }],
  background_model: "claude-haiku-5-5",
  voice_model: "claude-sonnet-5-5",
};

describe("whoThinksWhat", () => {
  it("names each role's model from what the server says, and nothing it does not", () => {
    assert.deepEqual(whoThinksWhat(RAW), [
      { role: "Voice", model: "Claude Sonnet 5.5", effort: null },
      { role: "Background", model: "claude-haiku-5-5", effort: null },
    ]);
  });
  it("adds chat, the mind and the pulse with their efforts, and where a wake thinks harder or lighter", () => {
    const rows = whoThinksWhat({
      ...RAW,
      chat_model: "claude-sonnet-5-5",
      chat_effort: "low",
      mind_model: "claude-sonnet-5-5",
      mind_effort: "high",
      mind_efforts: { morning: "high", mention: "medium", reflect: "xhigh", messages: "medium" },
      pulse_model: "claude-haiku-5-5",
      pulse_effort: "low",
    });
    assert.deepEqual(rows.slice(0, 3), [
      { role: "Chat", model: "Claude Sonnet 5.5", effort: "low" },
      {
        role: "Mind",
        model: "Claude Sonnet 5.5",
        effort: "high",
        detail: "Answering a mention and reading your messages at medium · reflecting on the week at xhigh",
      },
      { role: "Surfaces", model: "claude-haiku-5-5", effort: "low" },
    ]);
  });
  it("copes with junk", () => {
    assert.deepEqual(whoThinksWhat(null), []);
    assert.deepEqual(whoThinksWhat({ models: [null, "x"], chat_model: 3 }), []);
  });
});
