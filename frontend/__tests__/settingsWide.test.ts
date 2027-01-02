// the Edward tab between a phone and the md rail — the
// iPhone Duo's open screen, whatever width it reports, and a portrait iPad
// mini — gets two panes instead of a stretched phone column: a room's
// settings beside its live view, the A–Z index and the Calls panel in two
// columns, the landing's sections side by side. A phone and desktop are
// unchanged (the md rail takes over at 768).

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = join(__dirname, "..");
const read = (p: string) => readFileSync(join(root, p), "utf8");
const css = read("app/globals.css");

function band(): (w: number) => boolean {
  const m = /@media \(min-width: (\d+)px\) and \(max-width: ([\d.]+)px\) \{\s*\.settings-wide-grid/.exec(css);
  assert.ok(m, "globals.css has the .settings-wide-* media query");
  const [lo, hi] = [Number(m![1]), Number(m![2])];
  return (w) => w >= lo && w <= hi;
}

describe("the Edward tab's wide band", () => {
  it("covers every open-Duo width up to the md rail, and no phone", () => {
    const wide = band();
    for (const w of [560, 626, 669, 700, 734, 760, 767]) assert.equal(wide(w), true, `${w}`);
    for (const w of [360, 375, 390, 430, 466, 520, 768, 1024, 1440]) assert.equal(wide(w), false, `${w}`);
  });

  it("splits with the crease-aware gutter", () => {
    for (const p of [
      "app/(app)/settings/room/[room]/page.tsx",
      "app/(app)/settings/all/page.tsx",
      "components/settings/CallsPanel.tsx",
      "components/settings/SettingsDashboard.tsx",
    ]) {
      const src = read(p);
      assert.match(src, /settings-wide-(split|list|grid) fold-open-split/, p);
    }
  });

  it("a room puts its settings beside its live view", () => {
    const room = read("app/(app)/settings/room/[room]/page.tsx");
    assert.match(room, /className="settings-wide-main"/);
    assert.match(room, /label="Settings" className="settings-wide-aside"/);
  });
});

// One call's page ran a single column across
// the hinge.
describe("the open Duo and a call's page", () => {
  it("a call's page puts what happened beside the transcript", () => {
    const calls = read("components/settings/CallsPanel.tsx");
    const detail = calls.slice(calls.indexOf("export function CallDetailView"));
    const aside = detail.indexOf('className="settings-wide-aside');
    const main = detail.indexOf('className="settings-wide-main');
    assert.ok(detail.includes("settings-wide-split fold-open-split"), "the split");
    assert.ok(aside > 0 && main > aside, "aside, then main");
    assert.ok(detail.indexOf("COPY.wanted") > aside && detail.indexOf("COPY.wanted") < main, "what I wanted on the left");
    assert.ok(detail.indexOf("<Transcript") > main, "the transcript on the right");
  });
});
