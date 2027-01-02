// The Calls panel (his phone calls and the calling credits) existed at
// /settings/calls, but: - settings search found it only for "phone"/"call": not
// "calling",
//    "credits", "minutes", "twilio", "voice" or "number";
//  - the ⌘K palette never searched a panel's keywords at all;
//  - the landing's only search box searched memories;
//  - in the Work room its row sat under the sessions, the fuel and six
//    "What I did" rows — a long scroll down on the phone.

import { describe, it, afterEach, beforeEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { PathnameContext } from "next/dist/shared/lib/hooks-client-context.shared-runtime";

import { searchSettings } from "../components/settings/settingsRooms.ts";
import { SETTINGS_INDEX, searchableIndex } from "../components/settings/settingsIndex.ts";
import { buildPalette, settingPaletteItems } from "../components/layout/commandPaletteModel.ts";
import RoomPage from "../app/(app)/settings/room/[room]/page.tsx";
import { ThemeProvider } from "../lib/theme.tsx";
import { edwardTabStore } from "../components/settings/useEdwardTabStatus.ts";

const WORDS = ["phone", "call", "calls", "calling", "credits", "minutes", "twilio", "voice", "number"];

describe("finding Calls by the words Ellis uses", () => {
  for (const w of WORDS) {
    it(`settings search finds Calls for "${w}"`, () => {
      const hits = searchSettings(searchableIndex(), w).map((i) => i.slug);
      assert.ok(hits.includes("calls"), `${w}: ${hits.join(", ")}`);
    });
    it(`the ⌘K palette finds Calls for "${w}"`, () => {
      const settings = settingPaletteItems(SETTINGS_INDEX);
      const { groups } = buildPalette({ query: w, actions: [], conversations: [], settings });
      const found = groups.find((g) => g.id === "settings")?.items.map((i) => i.id) ?? [];
      assert.ok(found.includes("s:calls"), `${w}: ${found.join(", ")}`);
    });
  }
});

const router = { push: () => {}, replace: () => {}, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };
const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

const USAGE = {
  credits_used: 2000,
  credits_limit: 10000,
  credits_left: 8000,
  resets_at: "2027-01-11T00:00:00Z",
  calls_this_month: 5,
  minutes_this_month: 12,
  spent_usd_this_month: 1.2,
  avg_cost_per_min_usd: 0.1,
  est_minutes_left: 140,
  twilio_balance_usd: 18.5,
  error: null,
};

beforeEach(() => {
  edwardTabStore.reset();
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (path.startsWith("/api/calls/usage")) return json(USAGE);
    return json({}, 404);
  }) as typeof fetch;
});
afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

function at(pathname: string, ui: React.ReactNode) {
  return (
    <AppRouterContext.Provider value={router as never}>
      <PathnameContext.Provider value={pathname}>
        <ThemeProvider>{ui}</ThemeProvider>
      </PathnameContext.Provider>
    </AppRouterContext.Provider>
  );
}

const settle = async () => {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 30));
  });
};

function follows(a: Node, b: Node): boolean {
  return Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
}

describe("the Work room", () => {
  it("leads with Calls and how much calling is left, above the sessions", async () => {
    render(at("/settings/room/work", <RoomPage params={{ room: "work" }} searchParams={{}} />));
    await settle();
    const calls = screen.getAllByRole("link").filter((a) => a.getAttribute("href") === "/settings/calls");
    assert.ok(calls.length >= 1);
    const sessions = screen.getAllByText("Coding sessions")[0];
    assert.ok(follows(calls[0], sessions), "the first Calls link comes before the sessions");
    assert.match(calls[0].textContent ?? "", /About 140 minutes left/);
  });
});
