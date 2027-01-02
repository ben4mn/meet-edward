// the Now strip as drawn — his line, the tools as quiet chips, one
// tap target; nothing at all when nothing runs.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, fireEvent, render } from "@testing-library/react";

import { NowStripView } from "../components/today/NowStrip.tsx";

afterEach(cleanup);

describe("NowStripView", () => {
  it("draws nothing when nothing runs", () => {
    const { container } = render(<NowStripView view={null} />);
    assert.equal(container.innerHTML, "");
  });

  it("his line, the tools, and a tap that opens what he is doing", () => {
    let opened = 0;
    const { container } = render(
      <NowStripView
        view={{
          headline: "Reading your messages · 40s",
          line: "Checking both calendars before I answer.",
          tools: [
            { label: "searched memory", running: false, failed: false },
            { label: "checked your calendar", running: true, failed: false },
          ],
        }}
        onOpen={() => (opened += 1)}
      />,
    );
    const strip = container.querySelector("[data-now-strip]") as HTMLButtonElement;
    assert.ok(strip);
    assert.match(strip.textContent ?? "", /Reading your messages · 40s/);
    assert.equal(container.querySelector("[data-now-line]")?.textContent, "Checking both calendars before I answer.");
    assert.deepEqual(
      Array.from(container.querySelectorAll("[data-now-tool]")).map((n) => n.textContent),
      ["searched memory", "checked your calendar"],
    );
    assert.equal(container.querySelectorAll(".animate-spin").length, 0, "no spinners — his breath is the one loop");
    fireEvent.click(strip);
    assert.equal(opened, 1);
  });
});
