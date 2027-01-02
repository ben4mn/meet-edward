// The phone's history button carries Edward's emerald count when he has
// something new. Information, not a demand: the dock's Edward tab still
// shows no pip for unread thoughts alone. In the flow itself a new record
// carries a dot (flow.test.tsx).

import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { PathnameContext, SearchParamsContext } from "next/dist/shared/lib/hooks-client-context.shared-runtime";

import { AuthProvider } from "../lib/AuthContext.tsx";
import { ChatProvider } from "../lib/ChatContext.tsx";
import { EdwardPresenceProvider } from "../lib/presence.tsx";
import { ToastProvider } from "../components/ui/Toast.tsx";
import { PresenceBar } from "../components/layout/PresenceBar.tsx";

const originalFetch = globalThis.fetch;
let unread = 3;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

const YOURS = [
  { id: "c1", title: "Cabin weekend", source: "user", channel: "text", notified_user: false, created_at: "2026-09-26T17:00:00Z", updated_at: "2026-09-26T17:30:00Z", message_count: 4 },
];

const router = { push: () => {}, replace: () => {}, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <AppRouterContext.Provider value={router as never}>
      <PathnameContext.Provider value="/chat">
        <SearchParamsContext.Provider value={new URLSearchParams("")}>
          <AuthProvider>
            <ToastProvider>
              <ChatProvider>
                <EdwardPresenceProvider timing={{ pollMs: 60_000, retryMs: 20 }}>{children}</EdwardPresenceProvider>
              </ChatProvider>
            </ToastProvider>
          </AuthProvider>
        </SearchParamsContext.Provider>
      </PathnameContext.Provider>
    </AppRouterContext.Provider>
  );
}

beforeEach(() => {
  unread = 3;
  window.localStorage.setItem("edward_auth_hint", "1");
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (path.startsWith("/api/mind/now"))
      return json({ now: "2026-09-26T18:00:00Z", recent: [], approvals_waiting: 0, unread_thoughts: unread, quota: { exhausted: false }, hands: { connected: true } });
    if (path.startsWith("/api/auth/status")) return json({ configured: true, authenticated: true });
    if (path.startsWith("/api/conversations/latest")) return json({ updated_at: null });
    if (path.startsWith("/api/conversations")) return json({ conversations: YOURS, has_more: false });
    return json({});
  }) as typeof fetch;
});
afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

async function settle() {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 60));
  });
}

describe("Edward has something new", () => {
  it("the phone's history button carries his pip", async () => {
    render(
      <Shell>
        <PresenceBar />
      </Shell>,
    );
    await settle();
    const history = screen.getByRole("button", { name: /Chat history/ });
    assert.match(history.getAttribute("aria-label") ?? "", /3 new from Edward/);
    assert.ok(history.querySelector("[data-unread-pip]"));
  });
});
