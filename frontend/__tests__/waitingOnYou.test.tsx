// The tab bar's pip and the landing's "1 waiting on you" counted
// Today's needs (a reminder he set, due in 11 h), but the Attention room's
// "Waiting on you" — where that line links — listed only held sends, and said
// "Nothing waiting on you". The room now lists what the count refers to, each
// with its own Done.

import { describe, it, afterEach, beforeEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, fireEvent, act, within } from "@testing-library/react";

import { WaitingOnYou } from "../components/settings/WaitingOnYou.tsx";
import { waitingRows } from "../components/settings/waitingModel.ts";
import { ToastProvider } from "../components/ui/Toast.tsx";
import { edwardTabStore } from "../components/settings/useEdwardTabStatus.ts";

const originalFetch = globalThis.fetch;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

const REMINDER = {
  id: "event:e9",
  kind: "event",
  tone: "info",
  priority: 0.5,
  title: "gift.example.com expires Dec 23. Renew or let go.",
  detail: "Scheduled in 11h 28m.",
  href: "/settings/events",
  at: new Date(Date.now() + 11 * 3600_000).toISOString(),
  actions: [
    { id: "open", label: "Open events", method: "GET", url: "/settings/events", primary: false },
    { id: "done", label: "Done", method: "POST", url: "/api/today/event/e9/done", primary: true },
  ],
};
const APPROVAL_NEED = {
  id: "approval:31",
  kind: "approval",
  tone: "warn",
  priority: 0.9,
  title: "Send this?",
  actions: [{ id: "approve", label: "Send", method: "POST", url: "/api/approvals/31", primary: true }],
};

let today: Record<string, unknown>;
let approvals: unknown[];
let posts: string[];

beforeEach(() => {
  edwardTabStore.reset();
  posts = [];
  approvals = [];
  today = { needs: [REMINDER], overflow: { note: 0, heartbeat: 0 } };
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (init?.method === "POST") {
      posts.push(path);
      return json({ ok: true });
    }
    if (path.startsWith("/api/today")) return json(today);
    if (path.startsWith("/api/approvals")) return json({ approvals });
    return json({}, 404);
  }) as typeof fetch;
});
afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

const settle = async () => {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 30));
  });
};

function view() {
  return render(
    <ToastProvider>
      <WaitingOnYou />
    </ToastProvider>,
  );
}

describe("waitingRows", () => {
  it("lists Today's needs but never a held send twice (those are answered above)", () => {
    const rows = waitingRows([REMINDER, APPROVAL_NEED] as never);
    assert.deepEqual(rows.map((r) => r.id), ["event:e9"]);
    assert.equal(rows[0].done?.url, "/api/today/event/e9/done");
    assert.equal(rows[0].href, "/settings/events");
  });
});

describe("WaitingOnYou", () => {
  it("lists the reminder the count refers to, with a Done, and never 'Nothing waiting'", async () => {
    view();
    await settle();
    const row = screen.getByRole("group", { name: /gift\.example/ });
    assert.ok(within(row).getByRole("button", { name: "Done" }));
    assert.equal(screen.queryByText("Nothing waiting on you"), null);
  });

  it("Done clears it on the server and the row leaves", async () => {
    view();
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await settle();
    assert.deepEqual(posts, ["/api/today/event/e9/done"]);
    assert.equal(screen.queryByRole("group", { name: /gift\.example/ }), null);
    assert.ok(screen.getByText("Nothing waiting on you"));
  });

  it("says nothing waits only when neither Today nor a held send does", async () => {
    today = { needs: [], overflow: {} };
    view();
    await settle();
    assert.equal(screen.getAllByText("Nothing waiting on you").length, 1);
  });

  it("a held send alone: answered in place, no empty line under it", async () => {
    today = { needs: [APPROVAL_NEED], overflow: {} };
    approvals = [{ id: 31, status: "pending", tool_name: "send_imessage", summary: "iMessage to Jordan: “hi”", conversation_id: null, created_at: new Date().toISOString() }];
    view();
    await settle();
    assert.ok(screen.getByRole("group", { name: /Held for your OK/ }));
    assert.equal(screen.queryByText("Nothing waiting on you"), null);
  });

  it("points to Today for what it can't list (past Today's caps)", async () => {
    today = { needs: [REMINDER], overflow: { note: 3, heartbeat: 0 } };
    view();
    await settle();
    const more = screen.getAllByRole("link").find((a) => a.getAttribute("href") === "/today");
    assert.ok(more);
    assert.match(more!.textContent ?? "", /3 more/);
  });
});
