// The antenna tip is his trust light (design system §4): amber while his
// hands in Ellis's Chrome are down, whatever he is doing — never a calm
// emerald while the browser link is dead (
// hands-down-invisible, screen-hands-down-trust-light). /screen marks it
// through its own anchor; every other Edward reads the presence provider.

import { describe, it } from "node:test";
import { lightFor } from "../lib/edwardBody.ts";
import assert from "node:assert/strict";
import React from "react";
import { render } from "@testing-library/react";

import { EdwardAvatar } from "../components/EdwardAvatar.tsx";
import { EdwardFigure } from "../components/pane/EdwardFigure.tsx";
import { PresenceContext } from "../lib/presenceContext.ts";
import type { EdwardPresence } from "../lib/presence.tsx";


function presenceWith(handsDown: boolean): EdwardPresence {
  return {
    signals: {
      online: true,
      approvalsWaiting: 0,
      unreadThoughts: 0,
      quotaExhausted: false,
      handsDown,
      hour: 12,
    },
    mood: "work",
    status: "Working",
    label: "Edward · Working",
    beat: null,
    mindNow: null,
    online: true,
    available: true,
    refresh: () => {},
  };
}

const pane = (c: HTMLElement) => c.querySelector(".pane-avatar") as HTMLElement;

describe("the trust light when his hands are down", () => {
  it("EdwardFigure marks data-hands='down' only when told", () => {
    assert.equal(pane(render(<EdwardFigure size={40} handsDown />).container).getAttribute("data-hands"), "down");
    assert.equal(pane(render(<EdwardFigure size={40} />).container).getAttribute("data-hands"), null);
  });

  it("an Edward under the presence provider follows its hands signal", () => {
    const down = render(
      <PresenceContext.Provider value={presenceWith(true)}>
        <EdwardAvatar size={40} mood="work" />
      </PresenceContext.Provider>,
    );
    assert.equal(pane(down.container).getAttribute("data-hands"), "down");
    const up = render(
      <PresenceContext.Provider value={presenceWith(false)}>
        <EdwardAvatar size={40} mood="work" />
      </PresenceContext.Provider>,
    );
    assert.equal(pane(up.container).getAttribute("data-hands"), null);
  });

  it("an explicit prop wins, and outside the provider he makes no claim", () => {
    assert.equal(pane(render(<EdwardAvatar size={40} handsDown />).container).getAttribute("data-hands"), "down");
    assert.equal(pane(render(<EdwardAvatar size={40} />).container).getAttribute("data-hands"), null);
  });

  it("his still turns the bead amber for it, and leave offline grey", () => {
    const tip = (el: React.ReactElement) => render(el).container.querySelector(".pane-still")!.getAttribute("style")!;
    assert.match(tip(<EdwardFigure size={40} mood="work" handsDown />), /--pose: url\(\/edward\/pose\/work-down-/);
    assert.match(tip(<EdwardFigure size={40} mood="offline" handsDown />), /--pose: url\(\/edward\/pose\/offline-[0-9a-f]/);
    assert.equal(lightFor("work", true), "amber");
    assert.equal(lightFor("offline", true), "grey");
  });
});
