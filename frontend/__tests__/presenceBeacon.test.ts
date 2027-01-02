import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { beaconState, detectKind, IDLE_AFTER_MS, stableDeviceId } from "../lib/presenceBeacon.ts";

describe("beaconState", () => {
  it("is active with recent input on a visible tab", () => {
    assert.deepEqual(beaconState({ hidden: false, msSinceInput: 5_000, alwaysActive: false }), {
      state: "active",
      idle_seconds: 5,
    });
  });

  it("goes idle after the threshold", () => {
    assert.equal(beaconState({ hidden: false, msSinceInput: IDLE_AFTER_MS, alwaysActive: false }).state, "idle");
  });

  it("reports hidden tabs as hidden regardless of input", () => {
    assert.equal(beaconState({ hidden: true, msSinceInput: 0, alwaysActive: false }).state, "hidden");
  });

  it("kiosk screens are always active with zero idle", () => {
    assert.deepEqual(beaconState({ hidden: true, msSinceInput: 999_999, alwaysActive: true }), {
      state: "active",
      idle_seconds: 0,
    });
  });
});

describe("detectKind", () => {
  it("sees an iPhone", () => {
    assert.equal(detectKind("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X)"), "iphone-pwa");
  });
  it("defaults to a Mac browser", () => {
    assert.equal(detectKind("Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0)"), "mac-web");
  });
});

describe("stableDeviceId", () => {
  it("returns the same id on repeat calls", () => {
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
    const a = stableDeviceId("mac-web", storage);
    assert.equal(stableDeviceId("mac-web", storage), a);
    assert.match(a, /^mac-web-/);
  });
});

// Where Ellis is working: surfaces name themselves, and the page inside Edward
// for Mac leaves its Mac's presence to the app.
import { deviceLabel, reportsPresence } from "../lib/presenceBeacon.ts";

describe("deviceLabel", () => {
  it("names a phone, an iPad, and a Mac browser the way Ellis would", () => {
    assert.equal(deviceLabel("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", "iphone-pwa"), "iPhone");
    assert.equal(deviceLabel("Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X)", "iphone-pwa"), "iPad");
    assert.equal(deviceLabel("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/130", "mac-web"), "Mac browser");
    assert.equal(deviceLabel("anything", "pi-hub"), "Household hub");
  });
});

describe("reportsPresence", () => {
  it("is off inside Edward for Mac (the app reports its Mac itself)", () => {
    assert.equal(reportsPresence("Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 EdwardForMac/0.2.5", "mac-web"), false);
    assert.equal(reportsPresence("Mozilla/5.0 (Macintosh) Chrome/130", "mac-web"), true);
    assert.equal(reportsPresence("Mozilla/5.0 (Macintosh) EdwardForMac/0.2.5", "display"), true, "an explicit kind still reports");
  });
});
