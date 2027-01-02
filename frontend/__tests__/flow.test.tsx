// The flow: the owner's chats and Edward's own thinking in one list
// of records, and one of them opened. Pure rules in lib/flow.ts, then the
// drawer and the record page against a fake server.

import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { PathnameContext, SearchParamsContext } from "next/dist/shared/lib/hooks-client-context.shared-runtime";

import { AuthProvider } from "../lib/AuthContext.tsx";
import { ChatProvider } from "../lib/ChatContext.tsx";
import { ToastProvider } from "../components/ui/Toast.tsx";
import { MobileChatDrawer, openChatHistory } from "../components/chat/ChatSidebar.tsx";
import { RecordView } from "../components/chat/RecordView.tsx";
import { matchParts } from "../components/chat/sidebarGroups.ts";
import { appendPage, asConversation, byTime, flowHref, mergeFresh, metaLine, typeOf, underLine, type FlowItem, type FlowRecord } from "../lib/flow.ts";
import { storyIcon } from "../lib/storyIcons.ts";
import { ANSWERED_EVENT } from "../lib/questions.ts";
import { describeThought } from "../lib/thoughtEntry.ts";

const has = (el: Element | null) => el !== null; // node prints a DOM node on failure for a very long time
const NOW = new Date().toISOString();
const item = (over: Partial<FlowItem> = {}): FlowItem => ({
  ref: "chat:c1",
  kind: "mine",
  who: "You and me",
  title: "Cabin weekend",
  line: null,
  at: NOW,
  conversation_id: null,
  source: null,
  channel: null,
  is_new: false,
  reached: null,
  live: false,
  journal: false,
  ...over,
});
const rest = (n: number) => item({ ref: `wake:${n}`, kind: "rest", who: "On my own", title: `Rest ${n}`, conversation_id: null });

describe("lib/flow", () => {
  it("a conversation opens in the chat, everything else on its own page", () => {
    assert.equal(flowHref({ ref: "chat:a b" }), "/chat?c=a%20b");
    assert.equal(flowHref({ ref: "wake:42" }), "/chat/record?r=wake%3A42");
  });

  it("a fresh first page keeps the older pages he scrolled to, once each", () => {
    const old = [rest(3), rest(2), rest(1)];
    assert.deepEqual(mergeFresh([rest(4), rest(3)], old).map((i) => i.ref), ["wake:4", "wake:3", "wake:2", "wake:1"]);
    assert.deepEqual(appendPage([rest(3), rest(2)], [rest(2), rest(1)]).map((i) => i.ref), ["wake:3", "wake:2", "wake:1"]);
  });

  it("only conversations can be renamed or deleted, and a journal entry says it is one", () => {
    assert.equal(asConversation(rest(1)), null);
    assert.equal(asConversation(item())?.id, "c1");
    assert.equal(asConversation(item({ journal: true }))?.thought?.kind, "mind_action");
  });

  it("the small line: model, time, cost; nothing it does not know", () => {
    assert.equal(metaLine({ model: null, seconds: null, cost_usd: null, tools: [] }), "");
    assert.match(metaLine({ model: "claude-sonnet-5-6", seconds: 74, cost_usd: 0.0312, tools: [] }), /^Sonnet 5\.6 · 74 s · 3 cents$/);
  });

  it("matchParts splits a search hit on « »", () => {
    assert.deepEqual(matchParts("the «vet» on Friday"), [
      { text: "the ", hit: false },
      { text: "vet", hit: true },
      { text: " on Friday", hit: false },
    ]);
  });

  it("a rested thought that the owner asked about never says he acted", () => {
    const t = { kind: "mind_action", ledger_id: 1, reason: "free", acted_at: NOW, outward: false } as const;
    assert.match(describeThought({ ...t, rested: true } as never), /^I looked and left it/);
    assert.match(describeThought(t as never), /^I acted/);
  });
});

// ---- rendered -----------------------------------------------------------------

const originalFetch = globalThis.fetch;
const pushed: string[] = [];
const replaced: string[] = [];
let asked: string[] = [];
let flows: string[] = [];
let answer: (path: string) => unknown;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}
const router = {
  push: (u: string) => void pushed.push(u),
  replace: (u: string) => void replaced.push(u),
  back: () => {},
  forward: () => {},
  refresh: () => {},
  prefetch: () => {},
};

function Shell({ children, pathname = "/chat", search = "" }: { children: React.ReactNode; pathname?: string; search?: string }) {
  return (
    <AppRouterContext.Provider value={router as never}>
      <PathnameContext.Provider value={pathname}>
        <SearchParamsContext.Provider value={new URLSearchParams(search) as never}>
          <ToastProvider>
            <AuthProvider>
              <ChatProvider>{children}</ChatProvider>
            </AuthProvider>
          </ToastProvider>
        </SearchParamsContext.Provider>
      </PathnameContext.Provider>
    </AppRouterContext.Provider>
  );
}

beforeEach(() => {
  pushed.length = replaced.length = 0;
  asked = [];
  flows = [];
  answer = () => ({ items: [], next: null });
  window.localStorage.setItem("edward_auth_hint", "1");
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (path.startsWith("/api/auth/status")) return json({ configured: true, authenticated: true });
    if (path.startsWith("/api/conversations/latest")) return json({ updated_at: null });
    if (path.startsWith("/api/conversations")) return json({ conversations: [], has_more: false });
    if (path.endsWith("/ask")) {
      asked.push(path);
      return json({ conversation_id: "wake-42" });
    }
    if (path.startsWith("/api/flow")) {
      flows.push(path);
      const body = answer(path);
      return body === null ? json({ detail: "gone" }, 404) : json(body);
    }
    return json({});
  }) as typeof fetch;
});
afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

async function openDrawer(pathname?: string, search?: string) {
  render(
    <Shell pathname={pathname} search={search}>
      <MobileChatDrawer />
    </Shell>,
  );
  act(() => openChatHistory());
  return screen.findByRole("dialog", { name: "Conversations" });
}

describe("stories from records", () => {
  const story = (id: string, count = 2) => ({ id, title: id, icon: "home", hue: 0, line: null, at: "2026-12-26T15:00:00Z", count });
  const said = (l: ReturnType<typeof byTime>) => l.map((e) => (e.kind === "item" ? e.items[0].ref : `${e.key}=${e.items.map((i) => i.ref)}`));
  it("one list by time: a story sits once, at its newest record; one of one is a plain row", () => {
    const all = [item({ ref: "a", story: story("s") }), rest(1), item({ ref: "b", story: story("lone", 1) }), item({ ref: "c", story: story("s") }), item({ ref: "d" })];
    assert.deepEqual(said(byTime(all)), ["story:s=a,c", "b", "d"]);
    assert.deepEqual(said(byTime(all, "all", true)), ["a", "wake:1", "b", "c", "d"], "a search folds nothing");
  });
  it("a story with older records folds under Everything; a filter counts what it shows", () => {
    const one = [item({ ref: "a", story: story("s", 4) })];
    assert.deepEqual(said(byTime(one)), ["story:s=a"]);
    assert.deepEqual(said(byTime(one, "mine")), ["a"]);
  });
  it("quiet looks in a row are one line, named by the oldest so an opened one stays open", () => {
    assert.deepEqual(said(byTime([rest(5), item({ ref: "a" }), rest(4), rest(3)], "solo")), ["quiet:wake:5=wake:5", "a", "quiet:wake:3=wake:4,wake:3"]);
  });
  it("somebody else's record says whose it is, once, and never that he does not know", () => {
    const other = (who: string, title: string) => underLine(item({ kind: "other", who, title, line: "Yes" }));
    assert.equal(other("Rowan and me", "Saturday"), "Rowan · Yes");
    assert.equal(other("Rowan and me", "Rowan rang me"), "Yes");
    assert.equal(other("Someone else and me", "(555) 010-0155 rang me"), "Yes");
  });
  it("a record from an older server still has a kind and an icon", () => {
    assert.equal(typeOf(item()), "chat");
    assert.equal(typeOf(rest(1)), "quiet");
    assert.equal(storyIcon("a name of tomorrow"), storyIcon("sparkles"));
  });
});

describe("the flow in the drawer", () => {
  it("a reply to a card is in the list at once, not at the next poll", async () => {
    answer = () => ({ items: [item()], next: null });
    await openDrawer();
    await screen.findByRole("link", { name: /Cabin weekend/ });
    answer = () => ({ items: [item({ ref: "chat:t1", title: "The reading chair", line: "You: Order it" }), item()], next: null });
    act(() => {
      const detail = { thread: "t1", words: "Order it", newThread: false, beat: null };
      window.dispatchEvent(new window.CustomEvent(ANSWERED_EVENT, { detail }));
    });
    const row = await screen.findByRole("link", { name: /The reading chair/ });
    assert.match(row.textContent ?? "", /You: Order it/);
  });

  it("a chat he is answering now says so", async () => {
    answer = () => ({ items: [item({ conversation_id: "c1", live: true })], next: null });
    await openDrawer();
    const chat = await screen.findByRole("link", { name: /Cabin weekend/ });
    assert.match(chat.textContent ?? "", /Working on it/);
  });

  it("their chats and Edward's thoughts in one list, whose is whose, quiet looks only under On my own", async () => {
    answer = () => ({
      items: [
        item({ ref: "wake:9", kind: "own", who: "Now", title: "Looking around", live: true, line: "Reading the calendar" }),
        item({ conversation_id: "c1" }),
        item({ ref: "wake:8", kind: "own", who: "On my own", title: "Moved the reminder", line: "Rain on Friday", reached: true }),
        rest(7),
        rest(6),
      ],
      next: null,
    });
    await openDrawer();
    const chat = await screen.findByRole("link", { name: /Cabin weekend/ });
    assert.equal(chat.getAttribute("href"), "/chat?c=c1");
    assert.equal(has(chat.querySelector('[data-mark="chat"]')), true);
    assert.equal(has(chat.querySelector("[data-row-sub]")), false, "nothing to say: no empty line");
    assert.equal(has(screen.queryByRole("button", { name: /I looked/ })), false, "quiet looks are not in the list");
    assert.ok(flows.some((p) => p.includes("types=chat%2Crequest%2Cthought%2Cdid%2Cpeople")), "nor asked for");
    const own = screen.getByRole("link", { name: /Moved the reminder/ });
    assert.equal(own.getAttribute("href"), "/chat/record?r=wake%3A8");
    assert.equal(has(own.querySelector('[data-mark="thought"]')), true);
    assert.equal(has(screen.queryByRole("button", { name: /More for Moved/ })), false, "a thought is never deleted");

    fireEvent.click(screen.getByRole("button", { name: "On my own" }));
    const looks = await screen.findByRole("button", { name: "I looked twice and left it" });
    assert.equal(has(screen.queryByText("Rest 7")), false);
    fireEvent.click(looks);
    assert.equal(has(screen.queryByText("Rest 7")), true);
  });

  it("what is about one thing is one row that opens in place, all of it; a story of one opens its record", async () => {
    const story = { id: "s1", title: "Cabin weekend", icon: "tent", hue: 2, line: "Saturday works for everyone.", at: "2026-12-26T15:00:00Z", count: 3 };
    const items = [
      item({ ref: "chat:a", title: "Which cabin?", story, type: "chat" }),
      item({ ref: "chat:b", title: "Dinner tonight", type: "chat", sorting: true }),
      item({ ref: "wake:5", kind: "own", title: "Will look again Tue 7:00pm: Has", story: { ...story, id: "s2", title: "My voice", line: "Rewritten.", count: 1 } }),
      item({ ref: "wake:3", kind: "own", who: "On my own", title: "Checked the ferry", story, type: "thought" }),
    ];
    answer = (path) => (path.includes("/story/s1") ? { ...story, items: [items[0], items[3], item({ ref: "chat:old", title: "Shall we go away?", story })] } : { items, next: null });
    await openDrawer();
    const row = await screen.findByRole("button", { name: /Cabin weekend.*Saturday works for everyone\..*3$/s });
    assert.equal(has(row.querySelector('[data-story-icon="tent"]')), true);
    assert.equal(has(screen.queryByText("Checked the ferry")), false);
    screen.getByRole("link", { name: /Dinner tonight/ });
    const one = screen.getByRole("link", { name: /My voice.*Rewritten\./s });
    assert.equal(one.getAttribute("href"), "/chat/record?r=wake%3A5");
    assert.equal(has(screen.queryByText(/Will look again/)), false);
    fireEvent.click(row);
    screen.getByRole("link", { name: /Which cabin/ });
    screen.getByRole("link", { name: /Checked the ferry/ });
    await screen.findByRole("link", { name: /Shall we go away/ });
    assert.equal(flows.filter((p) => p.includes("/story/")).length, 1);
  });

  it("the filters and the search ask the server; an empty one says so in his words", async () => {
    await openDrawer();
    fireEvent.click(await screen.findByRole("button", { name: "On my own" }));
    await screen.findByText(/I haven't done anything on my own yet/);
    assert.ok(flows.some((p) => p.includes("show=solo")));
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "vet" } });
    await screen.findByText(/couldn't find anything matching/);
    assert.ok(flows.some((p) => p.includes("q=vet")));
  });

  it("Show older adds the next page", async () => {
    answer = (path) =>
      path.includes("before=") ? { items: [item({ ref: "chat:old", title: "Last month" })], next: null } : { items: [item()], next: "cursor" };
    await openDrawer();
    fireEvent.click(await screen.findByRole("button", { name: "Show older" }));
    await screen.findByRole("link", { name: /Last month/ });
    assert.equal(has(screen.queryByRole("link", { name: /Cabin weekend/ })), true);
    assert.equal(has(screen.queryByRole("button", { name: "Show older" })), false);
  });

  it("opens beside a record too, with that record lit", async () => {
    answer = () => ({ items: [rest(42)], next: null });
    await openDrawer("/chat/record", "r=wake:42");
    fireEvent.click(await screen.findByRole("button", { name: "On my own" }));
    fireEvent.click(await screen.findByRole("button", { name: "I looked once and left it" }));
    const row = await screen.findByRole("link", { name: /Rest 42/ });
    assert.equal(row.getAttribute("aria-current"), "page");
  });
});

const record = (over: Partial<FlowRecord> = {}): FlowRecord => ({
  ...item({ ref: "wake:42", kind: "own", who: "On my own", title: "Moved the reminder" }),
  started: "A follow-up I set myself",
  blocks: [
    { type: "thought", heading: "Checking the weather", text: "It rains on Friday." },
    { type: "did", text: "Moved the reminder to Saturday" },
    { type: "decided", text: "Saturday is better." },
  ],
  can_ask: true,
  connected: [{ ref: "chat:c1", title: "Cabin weekend" }],
  meta: { model: "claude-sonnet-5-6", seconds: 74, cost_usd: 0.03, tools: [{ name: "schedule", times: 2, failed: 0 }] },
  ...over,
});

describe("an opened record", () => {
  const open = (ref = "wake:42") =>
    render(
      <Shell pathname="/chat/record" search={`r=${ref}`}>
        <RecordView recordRef={ref} />
      </Shell>,
    );

  it("reads as it happened: what started it, thoughts, acts, what came of it, what it is connected to", async () => {
    answer = () => record();
    open();
    await screen.findByRole("heading", { name: "Moved the reminder" });
    screen.getByText(/A follow-up I set myself/);
    screen.getByText("Checking the weather");
    screen.getByText("It rains on Friday.");
    screen.getByText("Moved the reminder to Saturday");
    screen.getByText("Saturday is better.");
    assert.equal(screen.getByRole("link", { name: /Cabin weekend/ }).getAttribute("href"), "/chat?c=c1");
  });

  it("a long thought shows its start, and all of it on a tap", async () => {
    const text = "word ".repeat(200) + "the end";
    answer = () => record({ blocks: [{ type: "thought", heading: null, text }] });
    open();
    const more = await screen.findByRole("button", { name: "Show all of it" });
    assert.equal(has(screen.queryByText(/the end/)), false);
    fireEvent.click(more);
    assert.equal(has(screen.queryByText(/the end/)), true);
  });

  it("asking opens it as a conversation, their question in the composer, not sent", async () => {
    answer = () => record();
    open();
    fireEvent.click(await screen.findByRole("button", { name: /^Why/ }));
    await waitFor(() => assert.equal(pushed.length, 1));
    assert.deepEqual(asked, ["/api/flow/wake/42/ask"]);
    assert.match(pushed[0], /^\/chat\?c=wake-42&prompt=Why/);
  });

  it("opened while it ran, the URL follows to the finished record", async () => {
    answer = () => record();
    open("wake:turn-abc");
    await waitFor(() => assert.deepEqual(replaced.filter((u) => u.includes("record")), ["/chat/record?r=wake%3A42"]));
  });

  it("one that is gone says so", async () => {
    answer = () => null;
    open();
    await screen.findByText("I can't find that one.");
  });
});
