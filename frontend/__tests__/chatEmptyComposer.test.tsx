//. : on an empty chat the hero floated mid-screen with the composer 400 px
// below it. Now hero, greeting, composer and the ways in are one centred group;
// the composer drops to the bottom once the first message is sent — the same
// InputBar, never remounted (its draft and focus stay). And one Edward per
// screen: on desktop the header's bust steps back on chat while the hero is on
// screen, as the phone bar's does.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import React from "react";
import { act, cleanup, render, screen } from "@testing-library/react";

import { ChatEmptyState } from "../components/chat/ChatEmptyState.tsx";
import { ChatEmptyWays } from "../components/chat/ChatEmptyWays.tsx";
import { chatLayout } from "../lib/chatRoute.ts";

afterEach(cleanup);

const FEED = {
  needs: [{ id: "n1", kind: "calendar", tone: "info", priority: 1, title: "Call with the contractor", detail: "", href: "", actions: [] }],
  conversations: [{ id: "c1", title: "Cabin weekend", source: "user", updated_at: "", href: "/chat?c=c1" }],
};
async function* words() {
  yield "Hey.";
}

describe("chatLayout", () => {
  it("a new, empty chat is centred; anything else docks the composer", () => {
    const base = { messages: 0, conversationId: undefined, isVoiceMode: false, isLoadingConversation: false };
    assert.equal(chatLayout(base), "centered");
    assert.equal(chatLayout({ ...base, messages: 1 }), "docked");
    assert.equal(chatLayout({ ...base, conversationId: "c1" }), "docked");
    assert.equal(chatLayout({ ...base, isVoiceMode: true }), "docked");
    assert.equal(chatLayout({ ...base, isLoadingConversation: true }), "docked");
  });
});

describe("the empty chat's group", () => {
  it("the hero can leave the ways in to go under the composer", async () => {
    render(
      <>
        <ChatEmptyState ways={false} loadFeed={async () => FEED as never} greeting={{ stream: words, once: async () => "Hey." }} />
        <ChatEmptyWays />
      </>,
    );
    const need = await screen.findByRole("link", { name: /call with the contractor/i });
    const hero = document.querySelector("[data-empty-hero]")!;
    assert.equal(hero.contains(need), false, "the ways sit outside the hero (under the composer)");
    assert.equal(screen.getAllByRole("link", { name: /call with the contractor/i }).length, 1, "once");
    await act(async () => {});
  });

  it("the page keeps one InputBar in one place: hero, composer, then the ways", () => {
    const src = readFileSync(path.join(process.cwd(), "app/(app)/chat/page.tsx"), "utf8");
    const at = (re: RegExp) => src.search(re);
    const iWindow = at(/<ChatWindow\s/);
    const iInput = at(/<InputBar\s/);
    const iWays = at(/<ChatEmptyWays\s/);
    assert.ok(iWindow > 0 && iInput > iWindow && iWays > iInput, "order");
    assert.equal(src.split(/<InputBar\s/).length - 1, 1, "one composer element, never a second for the empty state");
  });
});

describe("one Edward per screen on desktop", () => {
  it("the header's bust steps back on chat while the hero is on screen", () => {
    const src = readFileSync(path.join(process.cwd(), "components/layout/DesktopSide.tsx"), "utf8");
    assert.match(src, /data-side-bust/);
    assert.match(src, /heroOn && pathname === "\/chat"/);
  });
});
