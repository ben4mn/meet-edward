// Edward keeps his feet on the floor on the hub screensaver.
//
// Measured frame by frame at 1280×720: every walk step lifted both feet
// 2.5 px (the bob animated .robot-body, which holds the legs); arriving
// popped him 5 px up and then 2.8 px into the floor (a 2-unit settle, and
// pivots at `center bottom` = y 38, not the soles at y 34); the shove's lean
// sank him and its 40 px slide had no step; and the body moved at 91 px/s on
// average (182 px/s at the ease's peak) while the legs' swing covers about
// 30 px/s — he skated.
//
// Then the bob moved only the upper body and every pivot was the soles.
// The walk, the shove and the settle are his body's own (lib/clay/pebble.js,
// __tests__/edwardBody.test.ts), so what stays here is the pace: he walks at a steady, slower speed with short ramps.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { WALK_CYCLE_S } from "../lib/edwardBody.ts";
import {
  PANE_FOOT_Y,
  WALK_MS_PER_PX,
  positionAt,
} from "../app/(display)/hub/lib/walkEngine.ts";

const hubCss = readFileSync(new URL("../app/(display)/hub/hub.css", import.meta.url), "utf8").replace(
  /\/\*[\s\S]*?\*\//g,
  "",
);

/** Every [selector, declarations] pair (nested @media included). */
function rules(css: string): Array<[string, string]> {
  const out: Array<[string, string]> = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(css)) !== null) out.push([m[1].trim(), m[2]]);
  return out;
}

function keyframes(name: string): string {
  const m = new RegExp(`@keyframes\\s+${name}\\s*\\{`).exec(hubCss);
  assert.ok(m, `missing @keyframes ${name}`);
  let depth = 1;
  let i = m!.index + m![0].length;
  for (; i < hubCss.length && depth > 0; i++) {
    if (hubCss[i] === "{") depth++;
    else if (hubCss[i] === "}") depth--;
  }
  return hubCss.slice(m!.index, i);
}

/** The rules that run `animation: <name>` (not the reduced-motion nulls). */
function animated(name: string): Array<[string, string]> {
  return rules(hubCss).filter(([, body]) => new RegExp(`animation:\\s*${name}\\b`).test(body));
}

describe("the walk's pace", () => {
  const SIZE = 96;
  // Each half of the leg cycle (1.1 s now) swings a foot 3 viewBox units.
  const legPxPerS = (3 * (SIZE / 38)) / (WALK_CYCLE_S / 2);

  it("on average he walks no faster than about twice his legs carry him", () => {
    const avg = 1000 / WALK_MS_PER_PX;
    assert.ok(avg <= 2.2 * legPxPerS, `body ${avg.toFixed(0)} px/s vs legs ${legPxPerS.toFixed(0)} px/s`);
  });

  it("steady in the middle: the peak speed is within 1.25× the average (short ramps, no sprint)", () => {
    const from = 0;
    const to = 1000;
    let peak = 0;
    const steps = 1000;
    for (let i = 0; i < steps; i++) {
      const v = (positionAt(from, to, (i + 1) / steps) - positionAt(from, to, i / steps)) * steps;
      peak = Math.max(peak, v);
    }
    const avg = to - from;
    assert.ok(peak <= 1.25 * avg, `peak ${peak.toFixed(0)} vs average ${avg}`);
  });

  it("still starts and stops gently", () => {
    assert.ok(positionAt(0, 1000, 0.02) < 20, "no jump off the mark");
    assert.ok(positionAt(0, 1000, 0.98) > 980, "no lurch at the end");
    assert.equal(positionAt(0, 1000, 1), 1000);
  });
});
