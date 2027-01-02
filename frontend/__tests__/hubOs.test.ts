import assert from "node:assert/strict";
import { test } from "node:test";

import { appFrom, dialMinutes, homeGrid, skyFor, timerName } from "../app/(display)/hub/os/lib";

test("home opens on this week and looks ahead, so the 30th is not a page of days gone by", () => {
  const g = homeGrid("2026-12-30", "2026-12-30");
  assert.equal(g.first, "2026-12-27");
  assert.equal(g.days.length, 35);
  assert.equal(g.days[34], "2027-01-30");
  assert.equal(g.rolling, true);
});

test("another month is the whole month, with a sixth week only when it reaches one", () => {
  const feb = homeGrid("2027-02-01", "2026-12-30");
  assert.equal(feb.first, "2027-01-31");
  assert.equal(feb.days.length, 35);
  const jan = homeGrid("2027-01-01", "2026-12-30");
  assert.equal(jan.days.length, 42);
  assert.ok(jan.days.includes("2027-01-31"));
  assert.equal(homeGrid("2027-12-01", "2026-12-30").rolling, false);
});

test("the timer dial reads clockwise from the top and never wraps an hour to nothing", () => {
  assert.equal(dialMinutes(1, 0, 30), 15);
  assert.equal(dialMinutes(0, 1, 30), 30);
  assert.equal(dialMinutes(-1, 0, 30), 45);
  assert.equal(dialMinutes(0.3, -1, 58), 60);
  assert.equal(dialMinutes(-0.3, -1, 2), 1);
  assert.equal(dialMinutes(0, -1, 30), 1);
});

test("weather codes and timer names read as words", () => {
  assert.deepEqual([0, 2, 3, 45, 61, 75, 86, 95].map(skyFor), ["sun", "part", "cloud", "fog", "rain", "snow", "snow", "storm"]);
  assert.equal(timerName("5 min"), "");
  assert.equal(timerName("Pasta"), "Pasta ");
});

test("only the names of real apps open one", () => {
  assert.equal(appFrom("timers"), "timers");
  assert.equal(appFrom("constructor"), null);
  assert.equal(appFrom("pets"), null);
  assert.equal(appFrom(null), null);
});
