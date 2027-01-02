// Notifications lived three taps down (Edward tab → Attention →
// Notifications), its "Waiting on you" listed held sends only, and no search for
// "alerts" or "phone" found it. So: an obvious Notifications row at the top of the
// Edward tab, the same count as the tab's pip, and a panel that lists every
// waiting thing with its own Done and a Clear all.

import { describe, it, afterEach, beforeEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { PathnameContext } from "next/dist/shared/lib/hooks-client-context.shared-runtime";

import { searchSettings } from "../components/settings/settingsRooms.ts";
import { searchableIndex } from "../components/settings/settingsIndex.ts";
import { NotificationsPanel } from "../components/settings/NotificationsPanel.tsx";
import { ThemeProvider } from "../lib/theme.tsx";
import { ToastProvider } from "../components/ui/Toast.tsx";
import { edwardTabStore } from "../components/settings/useEdwardTabStatus.ts";

describe("finding Notifications by the words Ellis uses", () => {
  for (const w of ["notifications", "notification", "alerts", "push", "phone", "sent"]) {
    it(`"${w}" finds Notifications`, () => {
      const hits = searchSettings(searchableIndex(), w).map((i) => i.slug);
      assert.ok(hits.includes("notifications"), `${w}: ${hits.join(", ")}`);
    });
  }
  it(`"phone" finds Calls too`, () => {
    assert.ok(searchSettings(searchableIndex(), "phone").map((i) => i.slug).includes("calls"));
  });
});

const router = { push: () => {}, replace: () => {}, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };
const originalFetch = globalThis.fetch;
function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

const REMINDER = {
  id: "event:e9", kind: "event", tone: "info", priority: 0.5,
  title: "gift.example.com expires Dec 23. Renew or let go.", detail: "", href: "/settings/events",
  actions: [{ id: "done", label: "Done", method: "POST", url: "/api/today/event/e9/done", primary: true }],
};
const NOTE = {
  id: "note:n1", kind: "note", tone: "info", priority: 0.4, title: "Twilio campaign is live", detail: "", href: "/chat?c=abc",
  actions: [{ id: "dismiss", label: "Done", method: "POST", url: "/api/notes/n1/dismiss", primary: true }],
};

let posts: string[];
let today: Record<string, unknown>;
beforeEach(() => {
  edwardTabStore.reset();
  if (typeof window.matchMedia !== "function") {
    (window as unknown as { matchMedia: unknown }).matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  }
  posts = [];
  today = { needs: [REMINDER, NOTE], overflow: { note: 0, heartbeat: 0 } };
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (init?.method === "POST") {
      posts.push(path);
      if (path.includes("/today/event/")) today = { ...today, needs: (today.needs as unknown[]).filter((n) => n !== REMINDER) };
      if (path.includes("/notes/")) today = { ...today, needs: (today.needs as unknown[]).filter((n) => n !== NOTE) };
      return json({ ok: true });
    }
    if (path.startsWith("/api/mind/now")) return json({ approvals_waiting: 0, needs_waiting: 2, recent: [] });
    if (path.startsWith("/api/push/log")) {
      return json({ hours: 168, pushes: [{ id: "p1", title: "I'm back on Claude", source: "reach:credit", url: "/today", sent_at: new Date().toISOString(), sent: 1 }] });
    }
    if (path.startsWith("/api/push/status")) return json({ configured: true, subscriptionCount: 1 });
    if (path.startsWith("/api/today")) return json(today);
    if (path.startsWith("/api/approvals")) return json({ approvals: [] });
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
        <ThemeProvider>
          <ToastProvider>{ui}</ToastProvider>
        </ThemeProvider>
      </PathnameContext.Provider>
    </AppRouterContext.Provider>
  );
}

const settle = async () => {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 40));
  });
};

describe("the Notifications panel", () => {
  it("lists every waiting thing, not only held sends, each opening its thing", async () => {
    render(at("/settings/notifications", <NotificationsPanel />));
    await settle();
    const row = screen.getByRole("group", { name: /gift\.example/ });
    assert.ok(within(row).getByRole("button", { name: "Done" }));
    assert.equal(within(row).getByRole("link", { name: "Open" }).getAttribute("href"), "/settings/events");
    assert.ok(screen.getByRole("group", { name: /Twilio campaign/ }));
  });

  it("Clear all clears every Done, and then says nothing waits", async () => {
    render(at("/settings/notifications", <NotificationsPanel />));
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Clear all" }));
    await settle();
    assert.deepEqual(posts.sort(), ["/api/notes/n1/dismiss", "/api/today/event/e9/done"]);
    assert.ok(screen.getByText("Nothing waiting on you"));
  });

  it("what was sent is listed, each opening where it went", async () => {
    render(at("/settings/notifications", <NotificationsPanel />));
    await settle();
    const sent = screen.getAllByRole("link").find((a) => /I'm back on Claude/.test(a.textContent ?? ""));
    assert.ok(sent);
    assert.equal(sent!.getAttribute("href"), "/today");
  });
});
