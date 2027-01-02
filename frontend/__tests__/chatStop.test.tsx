//. : Stop was a small outlined ring that read as decoration. It is a solid
// chip now — Ellis's own action, so the neutral high-contrast fill, never
// emerald — on a 44 pt target.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";

import { InputBar } from "../components/chat/InputBar.tsx";

afterEach(cleanup);

describe("Stop", () => {
  it("is a solid neutral chip on a 44 pt target", () => {
    render(<InputBar onSend={() => {}} isLoading canStop />);
    const stop = screen.getByRole("button", { name: "Stop Edward" });
    assert.match(stop.className, /\bh-11\b/);
    assert.match(stop.className, /\bw-11\b/);
    const face = stop.querySelector("[data-stop-face]")!;
    assert.ok(face, "a face");
    assert.match(face.className, /bg-text-primary/);
    assert.doesNotMatch(face.className, /terminal/);
    assert.equal(face.querySelector("circle"), null, "no outline ring");
  });
});
