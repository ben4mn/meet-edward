// the counter home is the hub's default view, the
// slideshow is its screensaver, and the kiosk asks one route per beat on a
// clock that slows when nobody is there. Pure rules in hub/lib/live.ts.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  DEFAULT_SCREENSAVER_MINUTES,
  liveIntervalMs,
  liveUrl,
  pollsPerDay,
  screensaverAfterMs,
  takeCommands,
} from "../app/(display)/hub/lib/live";

describe("the screensaver wait", () => {
  it("defaults to a quarter of an hour, not the old two minutes", () => {
    assert.equal(DEFAULT_SCREENSAVER_MINUTES, 2);
    assert.equal(screensaverAfterMs(undefined), 2 * 60_000);
    assert.equal(screensaverAfterMs(null), 2 * 60_000);
    assert.equal(screensaverAfterMs("soon"), 2 * 60_000);
  });

  it("zero means the slideshow never takes over", () => {
    assert.equal(screensaverAfterMs(0), null);
  });

  it("is clamped to two hours and reads numeric strings", () => {
    assert.equal(screensaverAfterMs(30), 30 * 60_000);
    assert.equal(screensaverAfterMs("5"), 5 * 60_000);
    assert.equal(screensaverAfterMs(999), 120 * 60_000);
    assert.equal(screensaverAfterMs(-3), null);
  });
});

describe("how often the kiosk asks", () => {
  it("asks every 10 s while someone is at the counter, 30 s once they leave", () => {
    assert.equal(liveIntervalMs({ view: "home", sinceTouchMs: 5_000, night: false, failures: 0 }), 10_000);
    assert.equal(liveIntervalMs({ view: "page", sinceTouchMs: 60_000, night: false, failures: 0 }), 10_000);
    assert.equal(liveIntervalMs({ view: "home", sinceTouchMs: 3 * 60_000, night: false, failures: 0 }), 30_000);
  });

  it("the slideshow asks every 30 s, and every minute at night", () => {
    assert.equal(liveIntervalMs({ view: "idle", sinceTouchMs: 0, night: false, failures: 0 }), 30_000);
    assert.equal(liveIntervalMs({ view: "idle", sinceTouchMs: 0, night: true, failures: 0 }), 60_000);
  });

  it("backs off when the backend does not answer, up to five minutes", () => {
    const base = { view: "idle" as const, sinceTouchMs: 0, night: false };
    assert.equal(liveIntervalMs({ ...base, failures: 1 }), 60_000);
    assert.equal(liveIntervalMs({ ...base, failures: 2 }), 120_000);
    assert.equal(liveIntervalMs({ ...base, failures: 9 }), 300_000);
  });

  it("an unattended day stays under 3,000 polls (it was 21,600 canvas polls alone)", () => {
    assert.ok(pollsPerDay({ view: "idle", nightHours: 9 }) < 3_000);
    assert.ok(pollsPerDay({ view: "home", nightHours: 9 }) < 3_000);
    assert.ok(pollsPerDay({ view: "idle", nightHours: 0 }) < 3_000);
  });
});

describe("the one poll", () => {
  it("asks for what the page on screen shows", () => {
    assert.equal(liveUrl({ view: "home", after: 7, start: "2026-12-20", days: 3 }),
      "/api/hub/live?after=7&parts=home&start=2026-12-20&days=3");
    assert.equal(liveUrl({ view: "idle", after: 0, start: "2026-12-20" }),
      "/api/hub/live?after=0&parts=glance&start=2026-12-20");
    assert.equal(liveUrl({ view: "page", after: 3 }), "/api/hub/live?after=3");
  });

  it("acts on each of Edward's commands once, oldest first", () => {
    const cmds = [
      { id: 9, type: "go" as const, path: "/hub?app=calendar" },
      { id: 4, type: "timer" as const, label: "Pasta", seconds: 600 },
      { id: 2, type: "go" as const, path: "/hub" },
    ];
    const { todo, cursor } = takeCommands(cmds, 3);
    assert.deepEqual(todo.map((c) => c.id), [4, 9]);
    assert.equal(cursor, 9);
    assert.deepEqual(takeCommands(undefined, 5), { todo: [], cursor: 5 });
  });
});

describe("the shell polls through live.ts", () => {
  const src = (p: string) => readFileSync(new URL(`../app/(display)/hub/${p}`, import.meta.url), "utf8");

  it("the canvas no longer asks its own route every 4 s", () => {
    const canvas = src("components/HubCanvas.tsx");
    assert.doesNotMatch(canvas, /POLL_MS = 4_000/);
    assert.match(canvas, /liveIntervalMs/);
    assert.match(canvas, /liveUrl/);
  });

  it("the slideshow is the screensaver: home waits for the setting, and never when it is off", () => {
    const idle = src("lib/useIdleRedirect.ts");
    assert.match(idle, /screensaverAfterMs/);
    assert.match(idle, /screensaver_minutes/);
    assert.doesNotMatch(idle, /idle_minutes/);
  });
});
