// The iPhone Duo (foldable) fold detection. classifyFold is a
// pure function of the viewport {width, height, segments}, so the hook's
// decision is testable without a DOM. The layout itself (the cover and open
// Today) can only be checked visually in the harness / on device.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { classifyFold } from "../lib/useFoldState.ts";

describe("classifyFold", () => {
  it("reads the Duo's two screens from their size", () => {
    // Cover (closed) ≈ 466×678, inner (open) ≈ 626×890.
    assert.equal(classifyFold({ width: 466, height: 678 }), "closed");
    assert.equal(classifyFold({ width: 626, height: 890 }), "open");
  });

  it("leaves ordinary phones as normal (they are far taller than a Duo)", () => {
    for (const [width, height] of [
      [390, 844], // iPhone 15/16
      [393, 852],
      [430, 932], // iPhone Pro Max — width is in the closed band, aspect saves it
      [428, 926],
      [360, 800], // common Android
      [320, 568], // iPhone SE (the squattest common phone, ~0.56)
      [375, 667],
    ]) {
      assert.equal(classifyFold({ width, height }), "normal", `${width}×${height}`);
    }
  });

  it("leaves tablets and desktops as normal", () => {
    for (const [width, height] of [
      [768, 1024], // iPad portrait
      [744, 1133], // iPad mini portrait (just above the open band)
      [820, 1180],
      [1024, 1366], // iPad Pro portrait
      [1440, 900], // laptop
      [1920, 1080],
      [1280, 800],
    ]) {
      assert.equal(classifyFold({ width, height }), "normal", `${width}×${height}`);
    }
  });

  it("is orientation-aware: a landscape phone is not a Duo", () => {
    assert.equal(classifyFold({ width: 844, height: 390 }), "normal");
    assert.equal(classifyFold({ width: 932, height: 430 }), "normal");
  });

  it("treats two horizontal viewport segments as the open screen (the enhancement)", () => {
    // Segments ≥ 2 = a hinge splits the viewport side by side.
    assert.equal(classifyFold({ width: 626, height: 890, segments: 2 }), "open");
    // A single segment reported (supported browser, folded) changes nothing:
    // the size heuristic still decides.
    assert.equal(classifyFold({ width: 466, height: 678, segments: 1 }), "closed");
    assert.equal(classifyFold({ width: 626, height: 890, segments: 1 }), "open");
    // Held open in LANDSCAPE (~890×626, wide, past the near-square band): the
    // segments signal still gives the two-pane layout, where the size
    // heuristic alone would have said "normal" (desktop).
    assert.equal(classifyFold({ width: 890, height: 626 }), "normal");
    assert.equal(classifyFold({ width: 890, height: 626, segments: 2 }), "open");
  });

  it("does not let a stray segment report force the two-pane layout on a small screen", () => {
    // Segments=2 but a cover-sized width: width gate keeps it from forcing open.
    assert.equal(classifyFold({ width: 466, height: 678, segments: 2 }), "closed");
    assert.equal(classifyFold({ width: 390, height: 844, segments: 2 }), "normal");
  });

  it("falls back to normal on unknown or degenerate inputs", () => {
    assert.equal(classifyFold({ width: 0, height: 0 }), "normal");
    assert.equal(classifyFold({ width: Number.NaN, height: 700 }), "normal");
    assert.equal(classifyFold({ width: 466, height: 0 }), "normal");
    assert.equal(classifyFold({ width: -466, height: 678 }), "normal");
  });

  it("keeps the two Duo bands apart (cover width vs inner width)", () => {
    // A near-square viewport in the gap between the bands is no one's layout.
    assert.equal(classifyFold({ width: 540, height: 760 }), "normal"); // 540 ∈ (520, 560)
    // Edges of each band hold.
    assert.equal(classifyFold({ width: 520, height: 740 }), "closed");
    assert.equal(classifyFold({ width: 560, height: 800 }), "open");
  });
});
