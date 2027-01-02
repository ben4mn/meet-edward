// Settings → Work → Improving myself: Edward builds these himself, so no
// card has a status to set. Ellis can put one first, drop one (with Undo, and
// it can be brought back) or ask for a change.

import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { WishlistPanel } from "../components/settings/WishlistPanel.tsx";
import { ToastProvider } from "../components/ui/Toast.tsx";
import { reloadHeld } from "../lib/buildReload.ts";

const originalFetch = globalThis.fetch;
const sent: { method: string; url: string; body: unknown }[] = [];

function wish(id: string, over: Record<string, unknown> = {}) {
  return { id, title: `Wish ${id}`, why: "Because.", detail: null, status: "open", priority: 2, source: "edward",
    conversation_id: null, times_wanted: 1, created_at: new Date().toISOString(), updated_at: new Date().toISOString(), ...over };
}

beforeEach(() => {
  sent.length = 0;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    if (method !== "GET") {
      sent.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null });
      return json(wish("new"));
    }
    return json({ items: [
      wish("w1"),
      wish("w2", { title: "Read my own logs" }),
      wish("w3", { title: "Date old lines", status: "done", pr_url: "https://github.com/ben4mn/meet-edward/pull/7" }),
      wish("w4", { title: "Sing", status: "declined" }),
      wish("w5", { title: "Name the senders", status: "building" }),
    ] });
  }) as typeof fetch;
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

const ui = () => (
  <ToastProvider>
    <WishlistPanel />
  </ToastProvider>
);

describe("WishlistPanel", () => {
  it("asks Ellis for no status: a wish being built has no buttons, one next up can go first or be dropped", async () => {
    render(ui());
    await screen.findByText("Read my own logs");
    assert.equal(screen.queryAllByRole("radio").length, 0, "nothing to approve or move along");
    assert.equal(screen.queryByRole("button", { name: "Drop Name the senders" }) === null, true);
    fireEvent.click(screen.getByRole("button", { name: "Do this first: Read my own logs" }));
    await waitFor(() => assert.deepEqual(sent, [{ method: "PATCH", url: sent[0]?.url, body: { priority: 1 } }]));
    assert.match(sent[0].url, /\/api\/wishlist\/w2$/);
  });

  it("drops one with Undo", async () => {
    render(ui());
    await screen.findByText("Read my own logs");
    fireEvent.click(screen.getByRole("button", { name: "Drop Read my own logs" }));
    await waitFor(() => assert.deepEqual(sent.map((s) => s.body), [{ status: "declined" }]));
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => assert.deepEqual(sent.map((s) => s.body), [{ status: "declined" }, { status: "open" }]));
  });

  it("links what is done to its change, and brings a dropped one back", async () => {
    render(ui());
    fireEvent.click(await screen.findByRole("button", { name: /^done/i }));
    assert.equal(screen.getByRole("link", { name: /see the change/i }).getAttribute("href"), "https://github.com/ben4mn/meet-edward/pull/7");
    fireEvent.click(screen.getByRole("button", { name: /^dropped/i }));
    fireEvent.click(await screen.findByRole("button", { name: "Bring back Sing" }));
    await waitFor(() => assert.deepEqual(sent.map((s) => s.body), [{ status: "open" }]));
  });

  it("asks for a change", async () => {
    render(ui());
    await screen.findByText("Read my own logs");
    // The form lives in a sheet so Edward's own wishes lead the page.
    assert.equal(screen.queryByLabelText(/what should i be able to do/i) === null, true);
    fireEvent.click(screen.getByRole("button", { name: /ask for a change/i }));
    fireEvent.change(await screen.findByLabelText(/what should i be able to do/i), { target: { value: "Watch the garage camera" } });
    fireEvent.change(screen.getByLabelText(/why it matters/i), { target: { value: "Packages." } });
    fireEvent.click(screen.getByRole("button", { name: /add it/i }));
    await waitFor(() => assert.deepEqual(sent[0]?.body, { title: "Watch the garage camera", why: "Packages." }));
  });

  // The sheet's fields are one-line inputs, which a deploy's reload only waits
  // for while focused; the phone drops focus when the PWA goes to the
  // background.
  it("holds a new build's reload while a wish is half written, and lets go when the sheet closes", async () => {
    render(ui());
    await screen.findByText("Read my own logs");
    fireEvent.click(screen.getByRole("button", { name: /ask for a change/i }));
    const title = await screen.findByLabelText(/what should i be able to do/i);
    assert.equal(reloadHeld(), false, "an empty sheet holds nothing");
    fireEvent.change(title, { target: { value: "Watch the garage camera" } });
    fireEvent.blur(title);
    assert.equal(reloadHeld(), true, "a reload would lose the wish");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => assert.equal(reloadHeld(), false, "closed: nothing on screen to lose"));
  });
});
