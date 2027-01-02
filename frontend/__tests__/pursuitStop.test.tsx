// "Stop" really stops him. A Stop ends what hangs off the task too — his planned
// wakes, reminders, calls' follow-ups, coding sessions, promises — and the page
// says what ended, what could not be taken back, and what only looks related
// (left alone: Ellis's call). And the task list has one name everywhere:
// "Working on".

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import React from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import { PursuitDetailView } from "../components/settings/PursuitsPanel.tsx";
import { WorkingOnSection } from "../components/today/WorkingOnSection.tsx";
import { endedLine, normaliseEnded, normalisePursuit } from "../lib/pursuits.ts";
import { setPursuitStatus } from "../lib/pursuitsApi.ts";
import { receiptPhrase } from "../lib/toolLabels.ts";

afterEach(cleanup);

const tz = "America/Chicago";
const now = new Date("2026-12-21T20:00:00Z");
const OPEN = { id: "p-sam", title: "The fence quote from Sam", goal: "a price from Sam", status: "active", checks: 2 };
const STOPPED = {
  ...OPEN,
  status: "given_up",
  result: "Ellis stopped it.",
  stopped: [
    { kind: "wake", id: "e-1", what: "ring Sam again", when: "2026-12-21T22:00:00Z", why: null },
    { kind: "promise", id: "c-1", what: "Call Sam back about the fence", when: null, why: null },
  ],
  still: [{ kind: "call", id: "k-1", what: "to Sam, ringing: ask the price", when: "2026-12-21T19:58:00Z", why: "on the line now and can't be hung up; nothing follows from it" }],
  related: [{ kind: "reminder", id: "e-9", what: "Sam's gate code", when: "2026-12-22T15:00:00Z", why: "same words" }],
};

async function stopIt(answer: unknown) {
  render(<PursuitDetailView pursuit={normalisePursuit(OPEN)} now={now} tz={tz} setStatus={async () => normalisePursuit(answer)} />);
  for (const name of ["Stop", "Tap again to stop"]) {
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name }));
    });
  }
}

describe("what a Stop ended", () => {
  it("reads the three lists, and nothing from an answer that has none", () => {
    const ended = normaliseEnded(STOPPED);
    assert.deepEqual([ended?.stopped.length, ended?.still.length, ended?.related.length], [2, 1, 1]);
    assert.equal(normaliseEnded(OPEN), null);
    assert.equal(normalisePursuit(OPEN).ended, null);
  });
  it("one line each, in plain words and Ellis's clock", () => {
    const ended = normaliseEnded(STOPPED);
    assert.ok(ended);
    assert.equal(endedLine(ended.stopped[0], { now, tz }), "Planned look, 4:00 pm: ring Sam again");
    assert.equal(endedLine(ended.stopped[1], { now, tz }), "Promise: Call Sam back about the fence");
    assert.match(endedLine(ended.still[0], { now, tz }), /^Call, 1:58 pm: to Sam, ringing: ask the price \(on the line now/);
    const own = { kind: "promise", id: "c-2", what: "Pay Sam", when: null, why: "same words; Ellis's own" };
    assert.equal(endedLine(own, { now, tz }), "Promise: Pay Sam (same words; yours)");
  });
  it("shows on the page after the two taps: ended, not stopped, looks related", async () => {
    await stopIt(STOPPED);
    const page = document.body.textContent ?? "";
    assert.match(page, /Ended with it/);
    assert.match(page, /ring Sam again/);
    assert.match(page, /Call Sam back about the fence/);
    assert.match(page, /Couldn't stop/);
    assert.match(page, /Looks related/);
    assert.match(page, /Sam's gate code/);
    assert.doesNotMatch(page, /pursuit/i);
    assert.equal(document.querySelectorAll("[data-ended]").length, 1);
  });
  it("says so when nothing hung off it", async () => {
    await stopIt({ ...STOPPED, stopped: [], still: [], related: [] });
    assert.match(document.body.textContent ?? "", /Nothing else hung off it\./);
  });
  it("stays when the page re-reads the task", async () => {
    const { rerender } = render(
      <PursuitDetailView pursuit={normalisePursuit(OPEN)} now={now} tz={tz} setStatus={async () => normalisePursuit(STOPPED)} />,
    );
    for (const name of ["Stop", "Tap again to stop"]) {
      await act(async () => {
        fireEvent.click(screen.getByRole("button", { name }));
      });
    }
    rerender(<PursuitDetailView pursuit={normalisePursuit({ ...OPEN, status: "given_up" })} now={now} tz={tz} />);
    assert.match(document.body.textContent ?? "", /ring Sam again/);
  });
  it("the call the page makes keeps the answer's lists", async () => {
    const real = globalThis.fetch;
    globalThis.fetch = (async () => new Response(JSON.stringify(STOPPED), { status: 200 })) as typeof fetch;
    try {
      const p = await setPursuitStatus("p-sam", "given_up");
      assert.equal(p.ended?.stopped.length, 2);
    } finally {
      globalThis.fetch = real;
    }
  });
});

describe("one name: Working on", () => {
  it("Today's section", () => {
    render(<WorkingOnSection items={[{ id: "a", title: "A", goal: "g", status: "active", checks: 0, last_note: null, last_check_ago: null, next_check_in: null, result: null }]} />);
    assert.equal(document.getElementById("working-on")?.textContent, "Working on");
  });
  it("the Work room", () => {
    const room = fs.readFileSync(path.resolve(__dirname, "../app/(app)/settings/room/[room]/page.tsx"), "utf8");
    assert.doesNotMatch(room, /label="Over days"|hunting for over days/);
    assert.match(room, /label="Working on"/);
  });
});

it("his stop has its own words in the work rail (by words it only lists what matches, so it claims nothing)", () => {
  assert.equal(receiptPhrase("pursue", ["stop"]), "went to stop something he'd started");
});
