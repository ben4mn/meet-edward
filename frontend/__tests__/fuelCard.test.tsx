// The fuel card (Work room) and the Usage panel: what today cost, the credit
// left, who spent it — and, on the panel, the token counts under it. The
// footnote sits behind "How this works".

import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";

import { FuelCard } from "../components/settings/FuelCard.tsx";
import { UsagePanel } from "../components/settings/UsagePanel.tsx";

const originalFetch = globalThis.fetch;
const HOUR = 3600e3;

function fuelPayload() {
  return {
    provider: "anthropic",
    claude: {
      provider: "anthropic", active: true, spent_today_usd: 3.4, credit_left_usd: 87.6, state: "ok",
      background_allowed: true, by_purpose: { "turn:chat": { calls: 4, cost_usd: 1.9 } },
      credits: { remaining_usd: 87.6, days_left: 12.4, note: "tracked locally; check console.anthropic.com for the authoritative balance" },
    },
  };
}

beforeEach(() => {
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = String(input);
    const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    if (url.includes("/api/settings/fuel")) return json(fuelPayload());
    if (url.includes("/api/usage")) {
      const stats = { input_tokens: 1_200_000, output_tokens: 80_000, requests: 412 };
      return json({
        session_start: new Date(Date.now() - 2 * HOUR).toISOString(),
        providers: { anthropic: { lifetime: stats, session: stats, by_model: { "claude-sonnet-5-5": { lifetime: stats, session: stats } } } },
      });
    }
    return new Response("{}", { status: 404 });
  }) as typeof fetch;
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

describe("FuelCard", () => {
  it("tells the day's spend and the credits left", async () => {
    render(<FuelCard />);
    await screen.findByText("Spent today $3.40 · credits left ~$88 (~12 days)");
    assert.ok(screen.getByText("Who spent today"));
    assert.ok(screen.getByText("our chats"));
    assert.ok(screen.getByText("$1.90"));
    assert.ok(screen.getByText("How this works"));
    assert.ok(screen.getByText(/console\.anthropic\.com/));
  });
});

describe("UsagePanel", () => {
  it("puts the tokens under the fuel", async () => {
    render(<UsagePanel />);
    await screen.findByText("Spent today $3.40 · credits left ~$88 (~12 days)");
    await screen.findByText("claude-sonnet-5-5");
    assert.ok(screen.getAllByText("1.3M").length >= 1, "lifetime tokens in and out");
  });
});
