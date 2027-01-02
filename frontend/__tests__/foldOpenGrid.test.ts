// The Edward tab on the open inner screen was one column stretched to 640 pt —
// half-empty cards, the Rooms below the fold. `.fold-open-grid` puts two panes
// side by side exactly where useFoldState says "open" — a CSS media query (no JS
// on the settings first load), pinned here to classifyFold's band so the two
// never drift.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { classifyFold } from "../lib/useFoldState.ts";

const css = readFileSync(join(__dirname, "..", "app", "globals.css"), "utf8");
const dashboard = readFileSync(join(__dirname, "..", "components", "settings", "SettingsDashboard.tsx"), "utf8");

function band() {
  const m =
    /@media \(min-width: (\d+)px\) and \(max-width: (\d+)px\) and \(min-aspect-ratio: (\d+)\/(\d+)\) and \(max-aspect-ratio: (\d+)\/(\d+)\) \{\s*\.fold-open-grid/.exec(
      css,
    );
  assert.ok(m, "globals.css has the .fold-open-grid media query");
  const [, minW, maxW, a, b, c, d] = m!.map(Number);
  return (w: number, h: number) => w >= minW && w <= maxW && w / h >= a / b && w / h <= c / d;
}

describe(".fold-open-grid", () => {
  it("matches exactly where the Duo is open, and nowhere else", () => {
    const inBand = band();
    const sizes: [number, number][] = [
      [669, 951], [626, 890], [560, 800], [720, 1000], // open Duo screens
      [466, 678], [390, 844], [430, 932], [375, 667], // the cover, ordinary phones
      [744, 1133], [1024, 1366], [1440, 900], [844, 390], // tablets, desktop, landscape
    ];
    for (const [w, h] of sizes) {
      assert.equal(inBand(w, h), classifyFold({ width: w, height: h }) === "open", `${w}×${h}`);
    }
  });
  it("the Edward tab lays its sections out in it", () => {
    assert.equal((dashboard.match(/className="fold-open-grid /g) ?? []).length, 1);
  });
});
