// The kitchen screen under a finger (design decision, 2026-12-31).

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import React from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { CalendarApp } from "../app/(display)/hub/os/apps/CalendarApp";
import { inLine, whenOf } from "../app/(display)/hub/os/EventSheet";
import { HubKeyboard } from "../app/(display)/hub/components/HubKeyboard";
import { axisOf, landsOn, spendTap } from "../app/(display)/hub/os/touch";
import { addDays } from "../app/(display)/hub/lib/counter";
import type { HubCalEvent } from "../app/(display)/hub/lib/types";

(globalThis as unknown as { React: typeof React }).React = React;
const TODAY = "2026-12-31";
const event = (id: string, date: string, title: string, over: Partial<HubCalEvent> = {}): HubCalEvent =>
  ({ id, title, start: `${date}T19:00:00`, end: `${date}T21:00:00`, all_day: false, where: "", calendar: "Ours", shared: true, ...over });
const EVENTS: Record<string, HubCalEvent[]> = {
  [TODAY]: [event("a", TODAY, "Dinner")],
  "2027-01-02": [event("b", "2027-01-02", "Long walk", { where: "Lakefront" })],
  "2027-01-09": [event("c", "2027-01-09", "Concert")],
};
const originalFetch = globalThis.fetch;
let asked: string[] = [];
function calendar() {
  asked = [];
  globalThis.fetch = (async (url: string) => {
    const q = new URL(String(url), "http://x").searchParams;
    asked.push(`${q.get("start")} ${q.get("days")}`);
    const days = Array.from({ length: Number(q.get("days")) }, (_, i) => addDays(q.get("start")!, i)).map((date) => ({ date, events: EVENTS[date] ?? [] }));
    return new Response(JSON.stringify({ start: q.get("start"), today: TODAY, available: true, days }), { status: 200, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  return render(<CalendarApp today={TODAY} />);
}
/** Pointer events with positions, which jsdom's own do not carry. */
function point(el: Element, type: string, x: number, y: number, id = 1) {
  const e = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });
  Object.defineProperties(e, { pointerId: { value: id }, isPrimary: { value: id === 1 }, pointerType: { value: "touch" } });
  act(() => void el.dispatchEvent(e));
}
function drag(el: Element, from: [number, number], to: [number, number], end = "pointerup") {
  point(el, "pointerdown", ...from);
  for (let i = 1; i <= 5; i++) point(el, "pointermove", from[0] + ((to[0] - from[0]) * i) / 5, from[1] + ((to[1] - from[1]) * i) / 5);
  point(el, end, ...to);
}
const title = () => document.querySelector(".os-head h1")!.textContent;

afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
});

describe("which way a finger is going", () => {
  it("is a tap until it has gone somewhere, then the longer way", () => {
    assert.equal(axisOf(8, -9), null);
    assert.equal(axisOf(-30, 12), "x");
    assert.equal(axisOf(12, 30), "y");
  });
  it("turns when it went far or was flicked, and not when it was pushed back", () => {
    assert.equal(landsOn(-300, 0, 1220), 1);
    assert.equal(landsOn(300, 0, 1220), -1);
    assert.equal(landsOn(-60, -0.9, 1220), 1);
    assert.equal(landsOn(-60, 0, 1220), 0);
    assert.equal(landsOn(-300, 0.8, 1220), 0);
  });
});

describe("the week", () => {
  it("reads the weeks either side, so a pull shows days and not blanks", async () => {
    calendar();
    await screen.findByText("Dinner");
    assert.equal(asked[0], "2026-12-24 21");
    assert.ok(screen.getByText("Concert").closest(".os-week")!.hasAttribute("data-side"));
  });

  it("goes on and back with a finger", async () => {
    calendar();
    drag((await screen.findByText("Dinner")).closest("section")!, [900, 400], [500, 405]);
    await waitFor(() => assert.equal(title(), "Jan 7 to Jan 13"));
    drag(screen.getByText("Concert").closest("section")!, [400, 400], [800, 405]);
    await waitFor(() => assert.equal(title(), "This week"));
  });

  it("stays when the drag is up and down, or the browser takes it", async () => {
    calendar();
    const day = (await screen.findByText("Dinner")).closest("section")!;
    drag(day, [100, 500], [130, 200]);
    drag(day, [900, 400], [500, 405], "pointercancel");
    await new Promise((r) => setTimeout(r, 350));
    assert.equal(title(), "This week");
  });

  it("opens an event whole, and goes on through the ones after it", async () => {
    calendar();
    fireEvent.click(await screen.findByText("Dinner"));
    assert.match(screen.getByRole("dialog").textContent!, /Today, Thursday.*Dinner.*7:00 pm to 9:00 pm/);
    fireEvent.click(screen.getByRole("button", { name: "Event after" }));
    assert.match(screen.getByRole("dialog").textContent!, /Long walk.*Lakefront/);
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    assert.equal(screen.queryByRole("dialog"), null);
  });
});

it("an event over several days is one stop in the line", () => {
  const trip = event("t", TODAY, "Cabin", { all_day: true });
  const line = inLine([{ date: TODAY, events: [trip] }, { date: "2027-01-01", events: [trip, event("z", "2027-01-01", "Yoga")] }]);
  assert.deepEqual(line.map((l) => l.e.title), ["Cabin", "Yoga"]);
  assert.equal(whenOf(trip), "All day");
});

it("two thumbs overlapping type both letters, once each", () => {
  let said = "";
  const view = () => <HubKeyboard title="t" value={said} onChange={(v) => { said = v; }} onSubmit={() => {}} onClose={() => {}} />;
  const { rerender } = render(view());
  const key = (k: string) => screen.getByRole("button", { name: k });
  point(key("c"), "pointerdown", 0, 0, 1);
  rerender(view());
  point(key("a"), "pointerdown", 0, 0, 2);
  rerender(view());
  // The one click a finger does make afterwards adds nothing.
  fireEvent.click(key("c"), { detail: 1 });
  assert.equal(said, "ca");
});

it("the tap that woke the screen does not press what comes up under it", () => {
  let pressed = 0;
  render(<button onClick={() => (pressed += 1)}>day</button>);
  spendTap();
  fireEvent.click(screen.getByText("day"));
  fireEvent.click(screen.getByText("day"));
  assert.equal(pressed, 1);
});

it("every list that can be longer than the screen scrolls under a finger", () => {
  const css = readFileSync("app/(display)/hub/os/os.css", "utf8").replace(/@media \(max-width[\s\S]*/, "");
  const lists = css.split("\n").filter((l) => l.includes("overflow-y: auto"));
  assert.ok(lists.length >= 8);
  for (const l of lists) assert.match(l, /touch-action: pan-y/, l.slice(0, 60));
});
