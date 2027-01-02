// The settings page: every switch with its value, a row to every panel, and a
// field that finds the row or hands the ask to Edward. The rows come from the
// server; the page never decides what a switch means.

import { describe, it, afterEach, beforeEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, fireEvent, act, within } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { PathnameContext } from "next/dist/shared/lib/hooks-client-context.shared-runtime";

import { SettingsDashboard } from "../components/settings/SettingsDashboard.tsx";
import { ToastProvider } from "../components/ui/Toast.tsx";
import { ThemeProvider } from "../lib/theme.tsx";
import { takeHandover } from "../lib/homeHandoff.ts";
import { edwardTabStore } from "../components/settings/useEdwardTabStatus.ts";
import { askWords, hourWords, matchRows, panelsOnly, quietWindow, type Board, type BoardRow } from "../components/settings/settingsBoard.ts";
import { SETTINGS_INDEX } from "../components/settings/settingsIndex.ts";

function row(p: Partial<BoardRow> & { id: string; title: string }): BoardRow {
  return {
    detail: "", kind: "link", value: null, on: null, shown: "", options: [], custom_hint: null,
    default: null, default_shown: null, changed: false, more: false, link: null, words: "", ...p,
  };
}

const QUIET = row({ id: "quiet_hours", title: "Quiet hours", kind: "hours", value: "22-7", shown: "10 pm to 7 am", default: "22-7", default_shown: "10 pm to 7 am", words: "night sleep quieter" });
const MAIL = row({ id: "listen_mail", title: "Mail", detail: "I read the mail.", kind: "toggle", value: "on", on: true });
const VOICE = row({
  id: "speak_up", title: "Proactive messages", kind: "choice", ends: ["Only if you ask", "When it matters"], value: "off", shown: "Only when you ask",
  options: [{ value: "off", label: "Only when you ask", detail: "", sample: "I say nothing until you ask." }, { value: "notice", label: "When it matters", detail: "" }],
});
const BOARD: Board = {
  asks: ["Be quieter at night"],
  credit: null,
  lately: [{ id: "listen_mail", title: "Mail", who: "edward", at: new Date().toISOString(), from: "off", from_shown: "Off", to_shown: "On", undo: true }],
  sections: [
    { id: "quiet", label: "Alerts and access", title: "Quiet hours", detail: "", icon: "moon", lead: "quiet_hours", shown: "10 pm to 7 am", rows: [QUIET] },
    { id: "notifications", label: "Alerts and access", title: "Notifications", detail: "When I speak up", icon: "bell", lead: "speak_up", shown: "Only if asked", rows: [VOICE, row({ id: "notifications", title: "Notification history", link: "/settings/notifications" })] },
    { id: "messages", label: "Alerts and access", title: "Messages and mail", detail: "What I hear", icon: "wave", shown: "Mail", rows: [MAIL, row({ id: "calls", title: "Calls", link: "/settings/calls", more: true }), row({ id: "gmail", title: "Gmail accounts", link: "/settings/gmail", more: true })] },
  ],
};

const pushed: string[] = [];
const router = { push: (h: string) => pushed.push(h), replace() {}, back() {}, forward() {}, refresh() {}, prefetch() {} };
const originalFetch = globalThis.fetch;
let sent: { id: string; value: unknown }[] = [];
let boardStatus = 200;
let refuse: string | null = null;

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

beforeEach(() => {
  pushed.length = 0;
  sent = [];
  boardStatus = 200;
  refuse = null;
  takeHandover();
  edwardTabStore.reset();
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (path === "/api/settings/board" && init?.method === "PATCH") {
      const body = JSON.parse(String(init.body));
      sent.push(body);
      if (refuse) return json({ detail: refuse }, 400);
      const was = BOARD.sections.flatMap((s) => s.rows).find((r) => r.id === body.id)!;
      if (was.kind === "toggle") {
        const on = body.value === true || body.value === "on";
        return json({ ...was, on, value: on ? "on" : "off", shown: on ? "On" : "Off", changed: true, section: "messages", section_shown: on ? "Mail" : "Off", lately: [] });
      }
      const label = was.options.find((o) => o.value === body.value)?.label ?? `now ${body.value}`;
      return json({ ...was, value: body.value, shown: label, changed: true, section: "quiet", section_shown: label, lately: null });
    }
    if (path === "/api/settings/board") return json(BOARD, boardStatus);
    if (path.startsWith("/api/mind/now"))
      return json({ now: new Date().toISOString(), waking: null, last: null, recent: [], next_wake_at: null, approvals_waiting: 2, unread_thoughts: 0, quota: { exhausted: false, resets_at: null }, hands: { connected: true, down_for_s: null } });
    return json({}, 404);
  }) as typeof fetch;
});
afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

const settle = () => act(async () => void (await new Promise((r) => setTimeout(r, 40))));

async function page() {
  const view = render(
    <AppRouterContext.Provider value={router as never}>
      <PathnameContext.Provider value="/settings">
        <ThemeProvider>
          <ToastProvider>
            <SettingsDashboard />
          </ToastProvider>
        </ThemeProvider>
      </PathnameContext.Provider>
    </AppRouterContext.Provider>,
  );
  await settle();
  return view;
}

const open = (name: RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("the settings page", () => {
  it("opens as closed sections, each with its value", async () => {
    await page();
    assert.equal(screen.getByRole("heading", { level: 1 }).textContent, "Settings");
    assert.equal(screen.getByRole("button", { name: /Quiet hours.*10 pm to 7 am/ }).getAttribute("aria-expanded"), "false");
    assert.ok(screen.getByRole("heading", { name: "Alerts and access" }));
    assert.ok(!screen.queryByRole("switch", { name: "Mail" }));
  });

  it("opens one section at a time, where it stands", async () => {
    await page();
    open(/^Messages and mail/);
    assert.equal(screen.getByRole("switch", { name: "Mail" }).getAttribute("aria-checked"), "true");
    open(/^Notifications/);
    assert.equal(screen.getByRole("button", { name: /^Messages and mail/ }).getAttribute("aria-expanded"), "false");
    await act(async () => void (await new Promise((r) => setTimeout(r, 450))));
    assert.ok(!screen.queryByRole("switch", { name: "Mail" }), "what was inside leaves");
  });

  it("says what waits on Ellis, closed and open", async () => {
    await page();
    open(/^Notifications.*2 waiting/);
    const history = screen.getByRole("link", { name: /^Notification history/ });
    assert.equal(history.getAttribute("href"), "/settings/notifications");
    assert.match(history.textContent ?? "", /2 waiting on you/);
  });

  it("keeps the rest of a section one tap away", async () => {
    await page();
    open(/^Messages and mail/);
    assert.ok(!screen.queryByRole("link", { name: /^Calls/ }));
    open(/^2 more$/);
    assert.ok(screen.getByRole("link", { name: /^Calls/ }));
  });

  it("a switch changes on the server, and the section says so", async () => {
    await page();
    open(/^Messages and mail/);
    fireEvent.click(screen.getByRole("switch", { name: "Mail" }));
    await settle();
    assert.equal(screen.getByRole("switch", { name: "Mail" }).getAttribute("aria-checked"), "false");
    assert.ok(screen.getByRole("button", { name: /^Messages and mail\s*Off/ }));
    assert.ok(screen.getByRole("button", { name: /^Edward.*Mail: Off/ }), "and Edward says it once");
    assert.deepEqual(sent, [{ id: "listen_mail", value: false }]);
  });

  it("a slider says what each stop sounds like, and sets it once as it is let go", async () => {
    await page();
    open(/^Notifications/);
    assert.ok(screen.getByText("I say nothing until you ask."));
    const slider = screen.getByRole("slider", { name: "Proactive messages" });
    fireEvent.change(slider, { target: { value: "1" } });
    assert.deepEqual(sent, []);
    fireEvent.pointerUp(slider);
    await settle();
    assert.deepEqual(sent, [{ id: "speak_up", value: "notice" }]);
  });

  it("quiet hours move by the hour, and can be off", async () => {
    await page();
    open(/^Quiet hours/);
    fireEvent.keyDown(screen.getByRole("slider", { name: "Quiet from" }), { key: "ArrowRight" });
    await settle();
    open(/^Turn quiet hours off/);
    await settle();
    assert.deepEqual(sent.map((s) => s.value), ["23-7", "off"]);
  });

  it("Edward's line holds the last changes, and undoes one", async () => {
    await page();
    open(/^Edward.*1 thing changed lately/);
    assert.ok(screen.getByText(/Was Off, now On\. I did/));
    open(/^Undo Mail/);
    await settle();
    assert.deepEqual(sent, [{ id: "listen_mail", value: "off" }]);
  });

  it("in the Mac app its own rows stand among them, and change in the app", async () => {
    const asked: unknown[] = [];
    let rows = [
      { ...row({ id: "mac_size", title: "Size" }), kind: "choice", section: "mac", shown: "Usual", value: "1" },
      { ...row({ id: "mac_mute", title: "Mute him" }), kind: "toggle", section: "mac", on: false, value: "off" },
    ];
    (window as unknown as Record<string, unknown>).webkit = {
      messageHandlers: { edwardMacSettings: { postMessage: async (m: { id?: string }) => {
        asked.push(m);
        if (m.id) rows = rows.map((r) => (r.id === m.id ? { ...r, on: true, value: "on" } : r));
        return rows;
      } } },
    };
    try {
      await page();
      open(/^Edward on this Mac/);
      fireEvent.click(screen.getByRole("switch", { name: "Mute him" }));
      await settle();
      assert.equal(screen.getByRole("switch", { name: "Mute him" }).getAttribute("aria-checked"), "true");
      assert.deepEqual(asked, [{}, { id: "mac_mute", value: true }]);
      assert.deepEqual(sent, [], "never the server's");
    } finally {
      delete (window as unknown as Record<string, unknown>).webkit;
    }
  });

  it("a link to one section opens it and brings it into view, once", async () => {
    const seen: string[] = [];
    const real = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function () { seen.push(this.id); };
    const was = window.location.href;
    window.history.replaceState(null, "", "/settings?open=messages");
    try {
      await page();
      assert.equal(screen.getByRole("button", { name: /^Messages and mail/ }).getAttribute("aria-expanded"), "true");
      fireEvent.click(screen.getByRole("switch", { name: "Mail" }));
      await settle();
      assert.deepEqual(seen, ["set-messages"]);
    } finally {
      window.history.replaceState(null, "", was);
      Element.prototype.scrollIntoView = real;
    }
  });

  it("a refused change goes back and says why", async () => {
    refuse = "Not on this copy of me.";
    await page();
    open(/^Messages and mail/);
    fireEvent.click(screen.getByRole("switch", { name: "Mail" }));
    await settle();
    assert.equal(screen.getByRole("switch", { name: "Mail" }).getAttribute("aria-checked"), "true");
    assert.ok(screen.getByText("Not on this copy of me."));
  });

  it("an ask finds the row, and Enter hands it to Edward in a new chat", async () => {
    const { container } = await page();
    fireEvent.focus(screen.getByRole("searchbox"));
    fireEvent.click(screen.getByRole("button", { name: "Be quieter at night" }));
    const hits = container.querySelector("[data-setting-hits]") as HTMLElement;
    assert.ok(within(hits).getByRole("button", { name: /Quiet hours/ }));
    fireEvent.submit(screen.getByRole("search"));
    assert.deepEqual(pushed, ["/chat"]);
    assert.equal(takeHandover()?.text, askWords("Be quieter at night"));
  });

  it("unread switches still leave every panel, and say so", async () => {
    boardStatus = 500;
    await page();
    assert.match(screen.getByRole("status").textContent ?? "", /can't read my switches/);
    open(/^Memory/);
    assert.ok(screen.getByRole("link", { name: /^Memories/ }));
    assert.equal(panelsOnly().sections.flatMap((s) => s.rows).length, SETTINGS_INDEX.length);
  });

  it("has the five rooms' health, this device, and All settings once", async () => {
    const { container } = await page();
    open(/^Edward/);
    assert.equal(container.querySelectorAll('a[href="/settings/all"]').length, 1);
    for (const room of ["mind", "memory", "attention", "work", "house"])
      assert.ok(container.querySelector(`a[href="/settings/room/${room}"]`), room);
    open(/^This device/);
    assert.ok(screen.getByRole("button", { name: /Sign out/ }));
    assert.ok(screen.getByRole("radio", { name: "System" }));
  });
});

describe("the page's words", () => {
  it("an ask that names no row finds none, and one that does ranks its title first", () => {
    assert.deepEqual(matchRows(BOARD, "paint the fence"), []);
    assert.equal(matchRows(BOARD, "stop reading my mail")[0].id, "listen_mail");
  });
  it("hours read as Ellis says them", () => {
    assert.deepEqual([0, 7, 12, 22].map(hourWords), ["12 am", "7 am", "12 pm", "10 pm"]);
    assert.deepEqual(quietWindow("22-7"), [22, 7]);
    assert.equal(quietWindow("off"), null);
  });
});
