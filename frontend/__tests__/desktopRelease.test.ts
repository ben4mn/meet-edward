// Settings → House → Edward for Mac: what the panel says about the latest DMG.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { describeRelease } from "../lib/desktopRelease.ts";

describe("describeRelease", () => {
  it("says nothing is out yet when no build was published", () => {
    const d = describeRelease({ available: false });
    assert.equal(d.canDownload, false);
    assert.match(d.headline, /no build/i);
  });

  it("gives the version, size and a plain first-open step for an ad hoc build", () => {
    const d = describeRelease({
      available: true, file: "Edward-0.2.0.dmg", version: "0.2.0", built_at: "2026-10-26T15:04:33Z",
      notarized: false, signing: "adhoc", size: 5351967,
    });
    assert.equal(d.canDownload, true);
    assert.equal(d.headline, "Edward for Mac 0.2.0");
    assert.equal(d.size, "5.1 MB");
    assert.match(d.firstOpen, /Open Anyway/);
  });

  it("needs no extra step for a notarized build", () => {
    const d = describeRelease({
      available: true, file: "Edward-0.3.0.dmg", version: "0.3.0", built_at: "2026-11-01T10:00:00Z",
      notarized: true, signing: "signed", size: 6_000_000,
    });
    assert.equal(d.firstOpen, "");
  });
});
