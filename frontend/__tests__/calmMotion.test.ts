// Edward moves calmly.
//
// The targets: slower
// durations and easings, and each clip wired only to a
// real signal — the animation is a claim. Nothing he does with a limb takes
// under 400 ms except blinks and the antenna's own spring.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  BEAT_MIN_GAP_MS,
  BEAT_MS,
  blinkPattern,
  nextBlinkMs,
  pickGlance,
} from "../lib/edwardMood.ts";
import {
  BEAT_CLIP_MS,
  BEAT_INPUT,
  PROP_INPUT,
  RUN_CYCLE_S,
  WALK_CYCLE_S,
  pickFidget,
} from "../lib/edwardBody.ts";
import { propFor } from "../lib/edwardProp.ts";
import {
  ANTICIPATE_MS,
  ARRIVE_SETTLE_MS,
  MIN_WALK_MS,
  WALK_MS_PER_PX,
} from "../app/(display)/hub/lib/walkEngine.ts";
import { walkMs } from "../app/(display)/display/lib/stageLife.ts";

describe("beats are slower, never under 400 ms (brief §5)", () => {
  it("nod 900, wince 1100, wave 1600, acted 1400, perk 1100; shimmy 3000 (Ellis took his pick)", () => {
    assert.deepEqual({ ...BEAT_MS }, { nod: 900, wince: 1100, wave: 1600, acted: 1400, perk: 1100, shimmy: 3000 });
  });

  it("at least 2 s between beats", () => {
    assert.equal(BEAT_MIN_GAP_MS, 2000);
  });

  it("every beat and fidget clip runs at least 400 ms", () => {
    for (const [k, ms] of Object.entries(BEAT_CLIP_MS)) assert.ok(ms >= 400, `${k}: ${ms}`);
  });

  it("idle fidgets are 1.5× longer than before; the landing stays physical", () => {
    assert.deepEqual(
      { stretch: BEAT_CLIP_MS.stretch, flick: BEAT_CLIP_MS.flick, tap: BEAT_CLIP_MS.tap, yawn: BEAT_CLIP_MS.yawn,
        nodoff: BEAT_CLIP_MS.nodoff, tilt: BEAT_CLIP_MS.tilt, wiggle: BEAT_CLIP_MS.wiggle, joyhop: BEAT_CLIP_MS.joyhop, land: BEAT_CLIP_MS.land },
      { stretch: 2250, flick: 1350, tap: 1950, yawn: 2850, nodoff: 3900, tilt: 2700, wiggle: 1950, joyhop: 1350, land: 420 },
    );
  });
});

describe("blinks and glances", () => {
  it("an ordinary blink comes every 3–7 s", () => {
    // rand: first draw > 0.12 (no stare), second the spread
    assert.equal(nextBlinkMs(((s) => () => s.shift()!)([0.5, 0])), 3000);
    assert.equal(nextBlinkMs(((s) => () => s.shift()!)([0.5, 0.999999])), 7000);
  });

  it("shuts in 160 ms and opens in 200 (a double: shut, open, shut)", () => {
    assert.deepEqual(blinkPattern(() => 0.9), [160]);
    assert.deepEqual(blinkPattern(() => 0.1), [160, 200, 160]);
  });

  it("a glance holds 1.8–2.6 s", () => {
    for (const r of [0, 0.5, 0.999999]) {
      const g = pickGlance(((s) => () => s.shift()!)([0.1, r]));
      assert.ok(g.holdMs >= 1800 && g.holdMs <= 2600, `${g.holdMs}`);
    }
  });
});

describe("walking: slower, with an anticipation and a settle", () => {
  it("a stride pair takes 1.1 s, a run 0.7 s", () => {
    assert.equal(WALK_CYCLE_S, 1.1);
    assert.equal(RUN_CYCLE_S, 0.7);
  });

  it("the hub companion travels 70 ms a pixel (≈14 px/s), at least 2.5 s a walk", () => {
    assert.equal(WALK_MS_PER_PX, 70);
    assert.equal(MIN_WALK_MS, 2500);
  });

  it("he crouches 200 ms before a walk and settles 350 ms after", () => {
    assert.equal(ANTICIPATE_MS, 200);
    assert.equal(ARRIVE_SETTLE_MS, 350);
  });

  it("the /screen stage walk is calm too: under a cell a second, 2.5–10 s", () => {
    assert.ok(walkMs(4, 5) >= 2500);
    assert.ok(walkMs(0, 3) >= 2400);
    assert.ok(walkMs(0, 30) <= 10_000);
  });
});

describe("Each clip on a real signal", () => {

  it("shimmy takes 3 s and never an idle fidget: it is Ellis taking his pick", () => {
    assert.ok(BEAT_INPUT.includes("shimmy"));
    assert.equal(BEAT_CLIP_MS.shimmy, 3000);
    for (const r of [0, 0.2, 0.4, 0.6, 0.8, 0.999]) {
      assert.notEqual(pickFidget("idle", () => r).fidget, "shimmy");
      assert.notEqual(pickFidget("sleepy", () => r).fidget, "shimmy");
    }
  });

  it("the broom sweeps only while the 03:00 nightly runs; a running tool's prop wins", () => {
    assert.ok(PROP_INPUT.includes("broom"));
    assert.equal(propFor(null, "nightly"), "broom");
    assert.equal(propFor("bash", "nightly"), "wrench");
    assert.equal(propFor(null, "free"), "none");
    assert.equal(propFor(null, "surfaces"), "none");
    assert.equal(propFor(null, null), "none");
    assert.equal(propFor("web_search", null), "magnifier");
  });
});
