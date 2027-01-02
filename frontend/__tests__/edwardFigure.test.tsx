// EdwardFigure: the element every surface draws him with. Its attributes are what the live Edward reads, and his still
// is a picture for the mood they claim.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render } from "@testing-library/react";

import { EdwardFigure } from "../components/pane/EdwardFigure.tsx";
import { POSES } from "../lib/clay/poses.ts";

describe("EdwardFigure", () => {
  it("renders with the pane-avatar class and the activity class", () => {
    const { container } = render(<EdwardFigure size={64} activity="act-think" />);
    const root = container.firstElementChild as HTMLElement;
    assert.ok(root.classList.contains("pane-avatar"));
    assert.ok(root.classList.contains("act-think"));
  });

  it("respects the size prop", () => {
    const { container } = render(<EdwardFigure size={128} activity="act-stand" />);
    const root = container.firstElementChild as HTMLElement;
    assert.equal(root.style.width, "128px");
    assert.equal(root.style.height, "128px");
  });

  it("face-left flips horizontally via class, not transform inline", () => {
    const { container } = render(
      <EdwardFigure size={64} activity="act-stand" facingLeft />,
    );
    const root = container.firstElementChild as HTMLElement;
    assert.ok(root.classList.contains("face-left"));
  });
});

// ---------------------------------------------------------------------------
// The character system: moods, gaze, variants, life
// ---------------------------------------------------------------------------

function root(container: HTMLElement): HTMLElement {
  return container.querySelector(".pane-avatar") as HTMLElement;
}

describe("EdwardFigure moods", () => {
  it("carries the mood as data-mood", () => {
    const { container } = render(<EdwardFigure size={64} mood="work" />);
    assert.equal(root(container).dataset.mood, "work");
  });

  it("reads a legacy activity as a mood so /screen and the hub keep working", () => {
    for (const [activity, mood] of [
      ["act-stand", "idle"],
      ["act-think", "think"],
      ["act-speak", "speak"],
      ["act-listen", "listen"],
      ["act-look", "idle"],
    ] as const) {
      const { container } = render(<EdwardFigure size={64} activity={activity} />);
      assert.equal(root(container).dataset.mood, mood, activity);
      assert.ok(root(container).classList.contains(activity));
    }
  });

  it("keeps an act-* class for a mood given directly", () => {
    const { container } = render(<EdwardFigure size={64} mood="listen" />);
    assert.ok(root(container).classList.contains("act-listen"));
  });

  it("defaults to idle", () => {
    const { container } = render(<EdwardFigure size={64} />);
    assert.equal(root(container).dataset.mood, "idle");
    assert.ok(root(container).classList.contains("act-stand"));
  });

  it("sets data-gaze only when asked", () => {
    const a = render(<EdwardFigure size={64} gaze="left" />);
    assert.equal(root(a.container).dataset.gaze, "left");
    const b = render(<EdwardFigure size={64} />);
    assert.equal(root(b.container).dataset.gaze, undefined);
  });

  it("marks lip-sync so the CSS talk loop steps aside", () => {
    const { container } = render(<EdwardFigure size={64} mood="speak" lipsync />);
    assert.equal(root(container).dataset.lipsync, "");
  });
});

describe("EdwardFigure liveness", () => {
  it("only a live Edward gets .is-live", () => {
    const live = render(<EdwardFigure size={64} live />);
    assert.ok(root(live.container).classList.contains("is-live"));
    const still = render(<EdwardFigure size={64} />);
    assert.ok(!root(still.container).classList.contains("is-live"));
  });

  it("the hub's legacy pane-animated opt-in still means live", () => {
    const { container } = render(<EdwardFigure size={64} activity="act-stand" className="pane-animated" />);
    assert.ok(root(container).classList.contains("is-live"));
  });

  it("animated={false} is fully still", () => {
    const { container } = render(<EdwardFigure size={64} animated={false} />);
    assert.ok(root(container).classList.contains("pane-static"));
  });
});

const still = (el: React.ReactElement) => render(el).container.querySelector(".pane-still") as HTMLElement;
const picture = (el: React.ReactElement) => /--pose: url\(([^)]+)\)/.exec(still(el).getAttribute("style")!)![1];

describe("EdwardFigure's still", () => {
  it("is the picture of his mood", () => {
    for (const mood of ["idle", "think", "resting", "offline"] as const) assert.equal(picture(<EdwardFigure size={96} mood={mood} />), POSES[mood]);
    assert.equal(picture(<EdwardFigure size={96} mood="work" handsDown />), POSES["work-down"]);
  });

  it("full: the picture covers twice the 36 × 38 box, so nothing he does is clipped", () => {
    const s = still(<EdwardFigure size={96} />).style;
    assert.equal(s.height, "200%");
    assert.equal(s.top, "-50%");
  });

  it("bust: antenna, head and shoulders, cropped square", () => {
    const { container } = render(<EdwardFigure size={20} variant="bust" />);
    assert.equal(root(container).dataset.variant, "bust");
    const s = (container.querySelector(".pane-still") as HTMLElement).style;
    assert.ok(parseFloat(s.width) > 270 && parseFloat(s.width) < 285, s.width);
  });

  it("never draws a prop: props come only from the running tool, on the live one", () => {
    const { container } = render(<EdwardFigure size={96} prop="magnifier" />);
    assert.equal(root(container).dataset.prop, "magnifier");
    assert.equal(root(render(<EdwardFigure size={96} prop="none" />).container).dataset.prop, undefined);
  });

  it("carries locomotion for his body", () => {
    const { container } = render(<EdwardFigure size={96} locomotion="walk" />);
    assert.equal(root(container).dataset.locomotion, "walk");
  });
});

describe("EdwardFigure accessibility", () => {
  it("is decorative without a label", () => {
    const { container } = render(<EdwardFigure size={64} />);
    assert.equal(root(container).getAttribute("aria-hidden"), "true");
  });

  it("speaks its label as an image", () => {
    const { container } = render(<EdwardFigure size={64} ariaLabel="Edward · Resting" />);
    assert.equal(root(container).getAttribute("role"), "img");
    assert.equal(root(container).getAttribute("aria-label"), "Edward · Resting");
  });

  it("a clickable Edward is a button named Edward by default", () => {
    const { container } = render(<EdwardFigure size={64} onClick={() => {}} />);
    assert.equal(root(container).getAttribute("role"), "button");
    assert.equal(root(container).getAttribute("aria-label"), "Edward");
  });
});

describe("EdwardFigure beats", () => {
  it("fires a beat prop onto the root as data-beat", () => {
    const { container } = render(<EdwardFigure size={64} beat="nod" />);
    assert.equal(root(container).dataset.beat, "nod");
  });

  it("a still Edward never plays beats", () => {
    const { container } = render(<EdwardFigure size={64} beat="nod" animated={false} />);
    assert.equal(root(container).dataset.beat, undefined);
  });
});
