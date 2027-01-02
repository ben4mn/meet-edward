// One way back, in the same place on every screen of the kitchen.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { createRequire } from "node:module";

const req = createRequire(__filename);
(req.extensions as Record<string, (m: { exports: unknown }) => void>)[".css"] = (m) => {
  m.exports = {};
};
const { HubOS } = req("../app/(display)/hub/os/HubOS.tsx") as { HubOS: React.ComponentType<{ initialApp?: string | null }> };
const { CanvasView } = req("../app/(display)/hub/components/CanvasView.tsx") as {
  CanvasView: React.ComponentType<{ content: unknown; onDismiss: () => void }>;
};

(globalThis as unknown as { React: typeof React }).React = React;
const originalFetch = globalThis.fetch;
let went: string[] = [];
const router = { push: (p: string) => went.push(p), replace: (p: string) => went.push(p), back() {}, forward() {}, refresh() {}, prefetch() {} };
const APPS = ["calendar", "clock", "timers", "youtube", "weather", "photos", "groceries", "draw", "edward", "settings"];

let commands: unknown[] = [];
function hub(initialApp: string | null) {
  went = [];
  globalThis.fetch = (async (url: string) => {
    const body = String(url).includes("/hub/live") ? { canvas: { content: null, commands } } : String(url).includes("/photos") ? { photos: ["a.jpg", "b.jpg"], items: {} } : {};
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  return render(
    <AppRouterContext.Provider value={router as never}>
      <HubOS initialApp={initialApp} />
    </AppRouterContext.Provider>,
  );
}
const way = () => screen.getByRole("navigation", { name: "Go back" }).querySelector("button")!;

afterEach(() => {
  cleanup();
  commands = [];
  window.sessionStorage.clear();
  globalThis.fetch = originalFetch;
});

describe("the way back", () => {
  for (const app of APPS) {
    it(`${app} says Home, and goes there`, async () => {
      hub(app);
      assert.equal(way().textContent, "Home");
      fireEvent.click(way());
      await waitFor(() => assert.equal(way().textContent, "Photos"), { timeout: 3000 });
      assert.equal(screen.queryByRole("dialog"), null);
    });
  }

  it("home says Photos, and goes to the frame", async () => {
    hub(null);
    assert.equal(way().textContent, "Photos");
    fireEvent.click(way());
    await waitFor(() => assert.deepEqual(went, ["/hub/idle"]), { timeout: 3000 });
  });

  it("one level deeper it comes back out first, with Home beside it", async () => {
    hub("photos");
    fireEvent.click(await screen.findByRole("button", { name: "Photo 1" }, { timeout: 20_000 }));
    assert.equal(way().textContent, "Photos");
    assert.ok(screen.getByRole("button", { name: "Home" }));
    fireEvent.click(way());
    assert.equal(way().textContent, "Home");
    assert.equal(screen.queryByRole("button", { name: "Photo after" }), null);
  });

  it("over a video it is the same button", () => {
    let closed = 0;
    render(<CanvasView content={{ kind: "video", title: "Carbonara", source: "https://www.youtube.com/watch?v=x", embed_url: "about:blank", body: null, expires_at: null }} onDismiss={() => (closed += 1)} />);
    assert.equal(way().textContent, "Back");
    fireEvent.click(way());
    assert.equal(closed, 1);
  });

  it("Edward turning the screen opens the app in place", async () => {
    commands = [{ id: 1, type: "go", path: "/hub?app=timers" }];
    hub(null);
    await waitFor(() => assert.ok(screen.getByRole("dialog", { name: "Timers" })), { timeout: 3000 });
    assert.deepEqual(went, [], "no page load");
  });

  it("its size is a fingertip on this panel (8.5 px to the millimetre)", () => {
    const css = readFileSync(new URL("../app/(display)/hub/os/os.css", import.meta.url), "utf8");
    assert.match(css, /\.os-nav \{[^}]*left: 24px; top: 20px/);
    assert.match(css, /\.os-nav button \{ height: 72px/);
  });
});
