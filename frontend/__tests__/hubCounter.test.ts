import assert from "node:assert/strict";
import { test } from "node:test";

import {
  addDays,
  addMonths,
  dayLabel,
  doneTimers,
  fmtLeft,
  groupByAisle,
  isNight,
  isoDay,
  monthGrid,
  nextTimer,
  readTimers,
  weekStart,
} from "../app/(display)/hub/lib/counter";
import {
  advance,
  initSlideshow,
  queueUpcoming,
  retreat,
  startAt,
  transitionFor,
  visiblePhoto,
} from "../app/(display)/hub/lib/slideshow";
import type { ListItem } from "../app/(display)/hub/lib/types";

test("days are local dates and step across months", () => {
  assert.equal(isoDay(new Date(2026, 10, 9, 23, 30)), "2026-11-09");
  assert.equal(addDays("2026-11-30", 1), "2026-12-01");
  assert.equal(addDays("2026-03-08", 1), "2026-03-09"); // the DST night
  assert.equal(weekStart("2026-11-11"), "2026-11-08");
  assert.equal(addMonths("2026-12-15", 1), "2027-01-01");
});

test("a month is six Sunday-first weeks", () => {
  const grid = monthGrid("2026-11-09");
  assert.equal(grid.first, "2026-11-01");
  assert.equal(grid.days.length, 42);
  assert.equal(grid.days[41], "2026-12-12");
  assert.equal(monthGrid("2026-08-20").first, "2026-07-26");
});

test("days are named the way people say them", () => {
  assert.equal(dayLabel("2026-11-09", "2026-11-09"), "Today");
  assert.equal(dayLabel("2026-11-10", "2026-11-09"), "Tomorrow");
  assert.equal(dayLabel("2026-11-12", "2026-11-09"), "Thursday");
});

function item(id: string, text: string, aisle: string, done = false): ListItem {
  return { id, list_name: "Groceries", text, aisle, done, created_by: "owner", done_by: null };
}

test("groceries read in the order the shop is walked", () => {
  const aisles = ["Produce", "Dairy", "Pantry", "Other"];
  const { open, done } = groupByAisle(
    [item("1", "coffee", "Pantry"), item("2", "lemons", "Produce"), item("3", "milk", "Dairy", true),
     item("4", "limes", "Produce"), item("5", "thing", "Mystery")],
    aisles,
  );
  assert.deepEqual(open.map((g) => g.aisle), ["Produce", "Pantry", "Mystery"]);
  assert.deepEqual(open[0].items.map((i) => i.text), ["lemons", "limes"]);
  assert.deepEqual(done.map((i) => i.text), ["milk"]);
});

test("night crosses midnight", () => {
  assert.equal(isNight(23, 22, 7), true);
  assert.equal(isNight(3, 22, 7), true);
  assert.equal(isNight(7, 22, 7), false);
  assert.equal(isNight(12, 22, 7), false);
  assert.equal(isNight(2, 1, 5), true);
  assert.equal(isNight(2, 5, 5), false);
});

test("timers survive a bad store and know which is next", () => {
  assert.deepEqual(readTimers("{nope"), []);
  assert.deepEqual(readTimers('[{"id":"a","label":"x","endsAt":5},{"bad":1}]'), [{ id: "a", label: "x", endsAt: 5 }]);
  const timers = [{ id: "a", label: "pasta", endsAt: 500 }, { id: "b", label: "eggs", endsAt: 200 }, { id: "c", label: "old", endsAt: 50 }];
  assert.equal(nextTimer(timers, 100)?.id, "b");
  assert.deepEqual(doneTimers(timers, 100).map((t) => t.id), ["c"]);
  assert.equal(fmtLeft(65_000), "1:05");
  assert.equal(fmtLeft(3_725_000), "1:02:05");
});

test("the slideshow can step back without touching the visible photo", () => {
  const album = ["a", "b", "c", "d"];
  let s = queueUpcoming(advance(initSlideshow(album), album), album); // showing b, c parked
  assert.equal(visiblePhoto(s), "b");
  const visibleSlot = s.active;
  s = retreat(s, album);
  // the photo that was on screen stays in its slot while it leaves
  assert.equal(s.slots[visibleSlot], "b");
  assert.equal(visiblePhoto(s), "a");
  assert.equal(s.index, 0);
  s = retreat(queueUpcoming(s, album), album);
  assert.equal(visiblePhoto(s), "d");
});

test("a re-listed album keeps the photo on screen", () => {
  const s = startAt(["x", "b", "c"], "b");
  assert.equal(visiblePhoto(s), "b");
  assert.equal(s.index, 1);
  assert.equal(s.slots[1], "c");
  assert.equal(visiblePhoto(startAt(["x", "y"], "gone")), "x");
});

test("mix picks a real transition for each photo and never repeats a pick back to back", () => {
  assert.equal(transitionFor("slide", "a.jpg", null), "slide");
  const seen = new Set<string>();
  let last: string | null = null;
  for (const name of ["a", "b", "c", "d", "e", "f", "g", "h"]) {
    const t = transitionFor("mix", name, last);
    assert.notEqual(t, "mix");
    assert.notEqual(t, last);
    seen.add(t);
    last = t;
  }
  assert.ok(seen.size >= 2);
});
