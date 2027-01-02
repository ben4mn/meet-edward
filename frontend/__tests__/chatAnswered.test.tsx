// Ellis answers a card and the chat it came from is at once a chat where he has
// just spoken: his words on his side, Edward at work under them, live. The
// server runs the turn by itself, so this page follows it.

import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { act, cleanup, render } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";

import { AuthProvider } from "../lib/AuthContext.tsx";
import { ChatProvider, useChat } from "../lib/ChatContext.tsx";
import { ANSWERED_EVENT, keepAnswer, normaliseQuestion, shownQuestion } from "../lib/questions.ts";

let ctx: ReturnType<typeof useChat>;
function Probe() {
  ctx = useChat();
  return null;
}

const pushed: string[] = [];
const router = { push: (u: string) => pushed.push(u), replace: () => {}, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };

type Event = Record<string, unknown>;
interface Stream {
  path: string;
  send: (...events: Event[]) => Promise<void>;
  end: () => Promise<void>;
}

const originalFetch = globalThis.fetch;
const tick = (ms = 25) => new Promise((r) => setTimeout(r, ms));
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

let streams: Stream[] = [];
let asked: string[] = [];
let threads: Record<string, Event[]> = {};
/** Is Edward at work in it, by the server. */
let working: Set<string> = new Set();
let n = 0;

function stream(path: string, signal?: AbortSignal | null): Response {
  let c!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start: (x) => { c = x; } });
  signal?.addEventListener("abort", () => {
    try { c.error(new DOMException("aborted", "AbortError")); } catch { /* closed */ }
  });
  streams.push({
    path,
    send: (...events) => act(async () => {
      for (const e of events) c.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(e)}\n\n`));
      await tick();
    }),
    end: () => act(async () => { c.close(); await tick(40); }),
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

beforeEach(() => {
  n += 1;
  streams = [];
  asked = [];
  pushed.length = 0;
  working = new Set();
  threads = {
    "t-flight": [
      { role: "user", content: "get me home Sunday" },
      {
        role: "assistant",
        content: "Two are left.",
        asks: [{ id: `ask-${n}`, question: "Which flight home?", choices: [{ label: "Southwest" }, { label: "United" }], pick: 1, answer: null }],
      },
    ],
    other: [{ role: "user", content: "hi" }, { role: "assistant", content: "hey" }],
  };
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    asked.push(`${init?.method ?? "GET"} ${path}`);
    if (path.startsWith("/api/auth/status")) return json({ configured: true, authenticated: true });
    if (path.startsWith("/api/conversations/latest")) return json({ updated_at: null });
    if (path.startsWith("/api/conversations?")) return json({ conversations: [], has_more: false });
    const run = path.match(/^\/api\/chat\/([^/]+)\/(processing|stream|stop)/);
    if (run?.[2] === "processing") return json({ processing: working.has(run[1]) });
    if (run?.[2] === "stream") return working.has(run[1]) ? stream(path, init?.signal) : json({ detail: "none" }, 404);
    if (run) return json({ stopped: true });
    if (path === "/api/chat") return stream(path, init?.signal);
    const thread = path.match(/^\/api\/conversations\/([^/?]+)$/);
    if (thread && threads[thread[1]]) return json({ id: thread[1], title: thread[1], messages: threads[thread[1]], cc_sessions: [] });
    return json({});
  }) as typeof fetch;
});

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
  window.history.replaceState({}, "", "/");
});

async function open(id: string) {
  try { window.localStorage.setItem("edward_auth_hint", "1"); } catch { /* none */ }
  render(
    <AppRouterContext.Provider value={router as never}>
      <AuthProvider>
        <ChatProvider>
          <Probe />
        </ChatProvider>
      </AuthProvider>
    </AppRouterContext.Provider>,
  );
  await act(async () => { await tick(30); });
  await show(id);
}

const show = (id: string) => act(async () => { await ctx.loadConversation(id); await tick(); });
/** As lib/answerQuestion.ts does it: the card says so on this page, then the chat is told. */
const answered = (thread: string, words = "United", newThread = false) =>
  act(async () => {
    const card = threads["t-flight"][1].asks as Event[];
    keepAnswer(normaliseQuestion(card[0])!, { text: words, choice: 1, thread });
    window.dispatchEvent(new window.CustomEvent(ANSWERED_EVENT, { detail: { thread, words, newThread, beat: "shimmy" } }));
    await tick(40);
  });
const said = () => ctx.messages.map((m) => `${m.role}: ${m.content}`);
const reads = (id: string) => asked.filter((a) => a === `GET /api/conversations/${id}`).length;

describe("an answer on a card, in the chat it came from", () => {
  it("is Ellis's own line there, and what Edward does about it streams under it", async () => {
    await open("t-flight");
    working.add("t-flight");
    await answered("t-flight");
    assert.equal(streams[0].path, "/api/chat/t-flight/stream?after=0");
    assert.deepEqual(said().slice(-2), ["user: United", "assistant: "]);
    assert.equal(ctx.isLoading, true);
    await streams[0].send({ type: "content", conversation_id: "t-flight", content: "Booking the 9:05." });
    assert.equal(said().at(-1), "assistant: Booking the 9:05.");
    await streams[0].send({ type: "done", conversation_id: "t-flight" });
    await streams[0].end();
    assert.equal(ctx.streamingMessageId, null);
    assert.deepEqual(said(), ["user: get me home Sunday", "assistant: Two are left.", "user: United", "assistant: Booking the 9:05."]);
    assert.equal(asked.some((a) => a === "POST /api/chat"), false, "his answer is a turn already: nothing is sent again");
  });

  it("over before the page could follow: the thread is read again", async () => {
    await open("t-flight");
    const before = reads("t-flight");
    threads["t-flight"].push({ role: "user", content: "United" }, { role: "assistant", content: "Booked." });
    await answered("t-flight");
    assert.equal(streams.length, 0);
    assert.ok(reads("t-flight") > before);
    assert.equal(said().at(-1), "assistant: Booked.");
  });

  it("answered from another screen: this one stays as it is until he opens that chat", async () => {
    await open("other");
    working.add("t-flight");
    await answered("t-flight");
    assert.deepEqual(said(), ["user: hi", "assistant: hey"]);
    assert.equal(streams.length, 0);
    threads["t-flight"].push({ role: "user", content: "United" });
    await show("t-flight");
    await act(async () => { await tick(40); });
    assert.equal(streams.length, 1);
    assert.equal(said().filter((s) => s === "user: United").length, 1, "the server had saved his words: said once");
  });

  it("waits for the answer that is streaming here, and what he queued waits for it", async () => {
    await open("t-flight");
    await act(async () => { void ctx.sendMessage("and a hotel?"); await tick(); });
    working.add("t-flight");
    await answered("t-flight");
    assert.deepEqual(streams.map((s) => s.path), ["/api/chat"]);
    await act(async () => { ctx.queueMessage("thanks"); await tick(); });
    await streams[0].send({ type: "content", conversation_id: "t-flight", content: "Looking." }, { type: "done", conversation_id: "t-flight" });
    await streams[0].end();
    assert.deepEqual(streams.map((s) => s.path), ["/api/chat", "/api/chat/t-flight/stream?after=0"]);
    assert.deepEqual(said().slice(-2), ["user: United", "assistant: "]);
    assert.equal(ctx.queuedMessages.length, 1);
  });

  it("Stop there stops Edward, not only this page's reading of him", async () => {
    await open("t-flight");
    working.add("t-flight");
    await answered("t-flight");
    await streams[0].send({ type: "content", conversation_id: "t-flight", content: "Part" });
    await act(async () => { ctx.stopGeneration(); await tick(40); });
    assert.equal(asked.includes("POST /api/chat/t-flight/stop"), true);
    assert.equal(ctx.messages.at(-1)!.wasInterrupted, true);
    assert.equal(ctx.isLoading, false);
  });

  it("a chat that could not take it gave it one of its own: that opens, on the chat page only", async () => {
    await open("t-flight");
    await answered("t-new", "United", true);
    assert.deepEqual(pushed, []);
    window.history.replaceState({}, "", "/chat?c=t-flight");
    await answered("t-new", "United", true);
    assert.deepEqual(pushed, ["/chat?c=t-new"]);
  });
});

describe("Ellis types in the chat a card waits in", () => {
  it("one of its choices: the server takes it as the answer, and the card closes as soon as it has", async () => {
    await open("t-flight");
    const q = ctx.messages[1].asks![0];
    assert.equal(shownQuestion(q).answer, null);
    await act(async () => { void ctx.sendMessage("United"); await tick(); });
    const asks = threads["t-flight"][1].asks as Event[];
    const answer = { text: "United", choice: 1, thread: "t-flight" };
    threads["t-flight"][1] = { ...threads["t-flight"][1], asks: [{ ...asks[0], answer }] };
    assert.equal(reads("t-flight"), 1);
    await streams[0].send({ type: "content", conversation_id: "t-flight", content: "Booking it." });
    assert.equal(reads("t-flight"), 2);
    assert.deepEqual(shownQuestion(q).answer, answer);
    await streams[0].send({ type: "content", conversation_id: "t-flight", content: " Done." });
    assert.equal(reads("t-flight"), 2, "asked once");
  });

  it("words of his own: the card stands while Edward reads them, and goes with his answer when they settled it", async () => {
    await open("t-flight");
    await act(async () => { void ctx.sendMessage("the later one"); await tick(); });
    await streams[0].send({ type: "content", conversation_id: "t-flight", content: "United it is." });
    assert.equal(shownQuestion(ctx.messages[1].asks![0]).answer, null, "still his to tap");
    const [first, second] = threads["t-flight"];
    threads["t-flight"] = [first, { ...second, asks: null }, { role: "user", content: "the later one" }, { role: "assistant", content: "United it is." }];
    await streams[0].send({ type: "done", conversation_id: "t-flight" });
    await streams[0].end();
    assert.equal(ctx.messages[1].asks, undefined);
    assert.deepEqual(said().slice(-2), ["user: the later one", "assistant: United it is."], "said once");
  });
});

describe("a question Edward asks while Ellis is talking to him", () => {
  const turn = async (tool: string) => {
    await open("other");
    const before = reads("other");
    await act(async () => { void ctx.sendMessage("find me a hotel"); await tick(); });
    await streams[0].send(
      { type: "tool_start", conversation_id: "other", tool_name: tool },
      { type: "tool_end", conversation_id: "other", tool_name: tool, result: "ok" },
      { type: "content", conversation_id: "other", content: "Two are free." },
    );
    const asks = [{ id: `hotel-${n}`, question: "Which hotel?", choices: [{ label: "Ace" }, { label: "Line" }], pick: 0, answer: null }];
    threads.other.push({ role: "user", content: "find me a hotel" }, { role: "assistant", content: "Two are free.", asks });
    await streams[0].send({ type: "done", conversation_id: "other" });
    await streams[0].end();
    return reads("other") - before;
  };

  it("is a card under his answer as soon as the turn is over", async () => {
    assert.equal(await turn("tell_owner"), 1);
    assert.equal(ctx.messages.at(-1)!.asks![0].question, "Which hotel?");
  });

  it("a turn in which he asked nothing is not read again", async () => {
    assert.equal(await turn("web_search"), 0);
  });
});
