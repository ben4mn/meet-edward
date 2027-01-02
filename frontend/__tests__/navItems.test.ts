// The mobile nav.
//
// The ThumbDock needs active-state highlighting based on the current
// pathname, since it now lives in ClientLayout and renders on every
// authenticated page. A pure helper keeps this testable.
//
// Run: node --test frontend/__tests__/navItems.test.ts

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { isNavActive, NAV_ITEMS } from "../components/layout/navItems.ts";

describe("NAV_ITEMS", () => {
  it("lists Today, Chat, Edward in dock order", () => {
    const labels = NAV_ITEMS.map((i) => i.label);
    assert.deepEqual(labels, ["Today", "Chat", "Edward"]);
  });

  it("keeps /settings as the Edward tab's route so old links survive", () => {
    const edward = NAV_ITEMS.find((i) => i.label === "Edward");
    assert.equal(edward?.href, "/settings");
    const today = NAV_ITEMS.find((i) => i.label === "Today");
    assert.equal(today?.href, "/today");
  });
});

describe("isNavActive", () => {
  it("matches /chat exactly", () => {
    assert.equal(isNavActive("/chat", "/chat"), true);
    assert.equal(isNavActive("/today", "/chat"), false);
  });

  it("matches /settings prefix for any settings subpage", () => {
    assert.equal(isNavActive("/settings", "/settings"), true);
    assert.equal(isNavActive("/settings/heartbeat", "/settings"), true);
    assert.equal(isNavActive("/settings/events", "/settings"), true);
    assert.equal(isNavActive("/chat", "/settings"), false);
  });

  it("matches /today exactly", () => {
    assert.equal(isNavActive("/today", "/today"), true);
    assert.equal(isNavActive("/chat", "/today"), false);
  });

  it("handles query strings on pathname", () => {
    assert.equal(isNavActive("/chat?c=abc", "/chat"), true);
  });
});

// The dock had a "New" button next to a "Chat" tab: two buttons that both
// land you in a chat. One tab now: tap Chat from elsewhere to open it, tap
// it again while you're there to start a fresh one.
import { chatTabAction } from "../components/layout/navItems.ts";

describe("chatTabAction", () => {
  it("opens chat from another tab", () => {
    assert.equal(chatTabAction("/today"), "open");
    assert.equal(chatTabAction("/settings/room/mind"), "open");
  });
  it("starts a new chat when already on chat", () => {
    assert.equal(chatTabAction("/chat"), "new");
    assert.equal(chatTabAction("/chat?c=abc"), "new");
  });
});

// The native tab bar (2026-09-26, design system §5): tapping a tab you are
// already on does what iOS does — Today scrolls back to the top, the Edward
// tab pops a sub-page back to its root (and scrolls when already there),
// and Chat starts a fresh conversation.
import { dockTapAction, barActions, SCROLL_TOP_EVENT } from "../components/layout/navItems.ts";

describe("dockTapAction", () => {
  it("navigates to a tab you are not on", () => {
    assert.equal(dockTapAction("/chat", "/today"), "navigate");
    assert.equal(dockTapAction("/today", "/settings"), "navigate");
    assert.equal(dockTapAction("/settings/room/mind", "/chat"), "navigate");
  });
  it("scrolls Today to the top when tapped on Today", () => {
    assert.equal(dockTapAction("/today", "/today"), "scroll-top");
    assert.equal(dockTapAction("/today?x=1", "/today"), "scroll-top");
  });
  it("starts a new chat when Chat is tapped on chat", () => {
    assert.equal(dockTapAction("/chat", "/chat"), "new-chat");
    assert.equal(dockTapAction("/chat?c=abc", "/chat"), "new-chat");
  });
  it("pops an Edward sub-page back to the Edward tab's root, and scrolls at the root", () => {
    assert.equal(dockTapAction("/settings/room/mind", "/settings"), "navigate");
    assert.equal(dockTapAction("/settings/thoughts", "/settings"), "navigate");
    assert.equal(dockTapAction("/settings", "/settings"), "scroll-top");
  });
  it("names the window event pages listen to", () => {
    assert.equal(SCROLL_TOP_EVENT, "edward:scroll-top");
  });
});

describe("barActions (the presence bar's one contextual slot)", () => {
  it("on chat: history and a new chat", () => {
    assert.deepEqual(barActions("/chat"), ["history", "new-chat"]);
    assert.deepEqual(barActions("/chat?c=abc"), ["history", "new-chat"]);
  });
  it("elsewhere: search (the command palette on a phone)", () => {
    assert.deepEqual(barActions("/today"), ["search"]);
    assert.deepEqual(barActions("/settings/room/memory"), ["search"]);
  });
});

// The Today tab's pip: a small emerald dot only when something truly waits on
// Ellis — a held send, an approval, a need on Today (Ellis's phone showed a red
// 68 for unread receipts while nothing waited on him). On the tab those things
// are on, never on Edward's.
import { todayTabBadge, edwardTabBreathes, dockChatLabel } from "../components/layout/navItems.ts";

describe("todayTabBadge", () => {
  it("is quiet when nothing waits", () => {
    assert.deepEqual(todayTabBadge({ unreadThoughts: 0, approvalsWaiting: 0, needsWaiting: 0 }), { show: false, label: "Today" });
  });
  it("never shows for unread thoughts alone — a receipt is not a demand", () => {
    assert.deepEqual(todayTabBadge({ unreadThoughts: 68, approvalsWaiting: 0, needsWaiting: 0 }), { show: false, label: "Today" });
    assert.deepEqual(todayTabBadge({ unreadThoughts: 68, approvalsWaiting: 0 }), { show: false, label: "Today" });
  });
  it("shows for what Today asks of him", () => {
    assert.deepEqual(todayTabBadge({ unreadThoughts: 0, approvalsWaiting: 0, needsWaiting: 1 }), {
      show: true,
      label: "Today, 1 thing waiting on you",
    });
    assert.deepEqual(todayTabBadge({ unreadThoughts: 5, approvalsWaiting: 0, needsWaiting: 3 }), {
      show: true,
      label: "Today, 3 things waiting on you",
    });
  });
  it("says what is held, and counts a held send once (it is a Today need too)", () => {
    assert.deepEqual(todayTabBadge({ unreadThoughts: 2, approvalsWaiting: 1, needsWaiting: 1 }), {
      show: true,
      label: "Today, 1 thing waiting for your approval",
    });
    assert.deepEqual(todayTabBadge({ unreadThoughts: 0, approvalsWaiting: 1, needsWaiting: 4 }), {
      show: true,
      label: "Today, 4 things waiting on you, 1 for your approval",
    });
  });
  it("reads approvals alone when Today's count is unknown", () => {
    assert.deepEqual(todayTabBadge({ unreadThoughts: 0, approvalsWaiting: 2, needsWaiting: null }), {
      show: true,
      label: "Today, 2 things waiting for your approval",
    });
  });
});

describe("edwardTabBreathes", () => {
  it("breathes while a wake runs, from any tab without its own live Edward", () => {
    assert.equal(edwardTabBreathes({ pathname: "/chat", waking: true, online: true }), true);
    assert.equal(edwardTabBreathes({ pathname: "/chat?c=x", waking: true, online: true }), true);
  });
  it("still when nothing runs, offline, or where the page already shows him live", () => {
    assert.equal(edwardTabBreathes({ pathname: "/chat", waking: false, online: true }), false);
    assert.equal(edwardTabBreathes({ pathname: "/chat", waking: true, online: false }), false);
    assert.equal(edwardTabBreathes({ pathname: "/today", waking: true, online: true }), false, "Today's hero is him");
    assert.equal(edwardTabBreathes({ pathname: "/settings", waking: true, online: true }), false, "the Edward tab's hero is him");
    assert.equal(edwardTabBreathes({ pathname: "/settings/room/mind", waking: true, online: true }), false);
  });
});

describe("dockChatLabel", () => {
  it("the tab is always called Chat; on /chat its tap still starts a new one, said to a screen reader", () => {
    assert.deepEqual(dockChatLabel("/today"), { label: "Chat", aria: "Chat" });
    assert.deepEqual(dockChatLabel("/chat"), { label: "Chat", aria: "New chat" });
  });
});
