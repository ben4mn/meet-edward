// Settings → Mind → Model: a read-only "who thinks what". Nothing to pick,
// and no second copy of the chat work preference (it lives in the Mind room).

import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";

import { ModelPanel } from "../components/settings/ModelPanel.tsx";

const originalFetch = globalThis.fetch;
let routing: Record<string, unknown> = {};
let status = 200;

beforeEach(() => {
  status = 200;
  routing = {
    models: [{ id: "claude-sonnet-5-5", name: "Claude Sonnet 5.5" }],
    chat_model: "claude-sonnet-5-5", chat_effort: "low",
    mind_model: "claude-sonnet-5-5", mind_effort: "high", mind_efforts: { morning: "high", reflect: "xhigh" },
    pulse_model: "claude-sonnet-5-5", pulse_effort: "low",
    voice_model: "claude-sonnet-5-5", background_model: "claude-haiku-5-5",
  };
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const ok = String(input).endsWith("/api/settings/models");
    return new Response(JSON.stringify(ok ? routing : {}), { status: ok ? status : 404, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

describe("ModelPanel", () => {
  it("says who thinks what, with the efforts and where a wake departs from them", async () => {
    render(<ModelPanel />);
    await screen.findByText("Who thinks what");
    for (const role of ["Chat", "Mind", "Surfaces", "Voice", "Background"]) assert.ok(screen.getByText(role));
    assert.equal(screen.getAllByText("Claude Sonnet 5.5").length, 4);
    assert.ok(screen.getByText("claude-haiku-5-5"), "an id the list does not name reads as itself");
    assert.ok(screen.getByText("Reflecting on the week at xhigh"));
    assert.ok(screen.getByText("All of these are set on the Mac."));
  });

  it("offers nothing to pick, and does not repeat the chat work preference", async () => {
    render(<ModelPanel />);
    await screen.findByText("Who thinks what");
    assert.equal(screen.queryByRole("radio"), null);
    assert.equal(screen.queryByText(/work in chat/i), null);
  });

  it("is never blank: no routing and no answer are both said", async () => {
    routing = {};
    render(<ModelPanel />);
    await screen.findByText("I can't tell which models I'm on right now.");
    cleanup();
    status = 500;
    render(<ModelPanel />);
    await screen.findByText("I can't read my settings right now.");
  });
});
