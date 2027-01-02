//. : text was cut by a hard line under the header and above the composer; now
// the transcript fades out where it slides under chrome. And while Edward works
// the composer says what a typed line will do: it queues.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";

import { EDGE_FADE } from "../lib/chatColumn.ts";
import { composerPlaceholder } from "../lib/composerAction.ts";
import { InputBar } from "../components/chat/InputBar.tsx";
import { AuthProvider } from "../lib/AuthContext.tsx";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { PathnameContext, SearchParamsContext } from "next/dist/shared/lib/hooks-client-context.shared-runtime";
import { ChatProvider } from "../lib/ChatContext.tsx";

afterEach(cleanup);

describe("soft edges", () => {
  it("a mask that fades both edges of the transcript", () => {
    assert.match(EDGE_FADE, /mask-image/);
    assert.match(EDGE_FADE, /transparent/);
  });
  it("the transcript's scroller wears it", () => {
    const src = readFileSync(path.join(process.cwd(), "components/chat/ChatWindow.tsx"), "utf8");
    assert.match(src, /EDGE_FADE/);
  });
});

describe("composerPlaceholder", () => {
  const s = { message: "", fileCount: 0, isLoading: false, canStop: false, isRecording: false, voiceEnabled: true };
  it("at rest: Message Edward", () => assert.equal(composerPlaceholder(s), "Message Edward"));
  it("while he works: a typed line queues", () => {
    assert.equal(composerPlaceholder({ ...s, isLoading: true, canStop: true }), "Queue a message, I'll read it when I'm done");
  });
  it("no queue to put it in: no promise", () => {
    assert.equal(composerPlaceholder({ ...s, isLoading: true, canStop: true, canQueue: false }), "Message Edward");
  });
});

describe("the composer while he works", () => {
  it("says a typed line queues; its name stays Message Edward", () => {
    const original = globalThis.fetch;
    globalThis.fetch = (async () => new Response(JSON.stringify({ conversations: [], has_more: false }), { status: 200 })) as typeof fetch;
    try {
      const router = { push: () => {}, replace: () => {}, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };
      render(
        <AppRouterContext.Provider value={router as never}>
          <PathnameContext.Provider value="/chat">
            <SearchParamsContext.Provider value={new URLSearchParams("")}>
              <AuthProvider>
                <ChatProvider>
                  <InputBar onSend={() => {}} isLoading canStop />
                </ChatProvider>
              </AuthProvider>
            </SearchParamsContext.Provider>
          </PathnameContext.Provider>
        </AppRouterContext.Provider>,
      );
    } finally {
      globalThis.fetch = original;
    }
    const box = screen.getByRole("textbox", { name: "Message Edward" });
    assert.equal(box.getAttribute("placeholder"), "Queue a message, I'll read it when I'm done");
  });
});
