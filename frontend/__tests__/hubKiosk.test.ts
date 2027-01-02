// The hub's why the panel cannot hear, the commands Edward sends it, and a
// website over the counter.
import assert from "node:assert/strict";
import { test } from "node:test";

import { rendererFor, type CanvasContent } from "../app/(display)/hub/lib/canvas";
import { micProblem, takeCommands, type HubCommand } from "../app/(display)/hub/lib/kiosk";

const base = { secure: true, media: true, mics: 1, mic_permission: "granted" as const };

test("a hub that can hear has no problem to report", () => {
  assert.equal(micProblem(base), null);
  assert.equal(micProblem({ ...base, mic_permission: "prompt" }), null);
});

test("each way the panel cannot hear is said plainly", () => {
  assert.match(micProblem({ ...base, secure: false, media: false }) ?? "", /can.t use the microphone on this address/);
  assert.match(micProblem({ ...base, mics: 0 }) ?? "", /no microphone/i);
  assert.match(micProblem({ ...base, mic_permission: "denied" }) ?? "", /not allowed/i);
  // The real Pi, 2026-11-09: Chromium never answered when asked for its audio devices.
  assert.match(micProblem({ secure: true, media: true, mic_permission: "prompt", note: "listing audio devices: no answer" }) ?? "", /can.t reach a microphone/);
});

test("a command is acted on once, in order, and the cursor moves", () => {
  const cmds: HubCommand[] = [
    { id: 5, type: "timer", label: "Pasta", seconds: 600 },
    { id: 3, type: "go", path: "/hub?app=calendar" },
  ];
  const first = takeCommands(cmds, 0);
  assert.deepEqual(first.todo.map((c) => c.id), [3, 5]);
  assert.equal(first.cursor, 5);
  assert.deepEqual(takeCommands(cmds, 5).todo, []);
  assert.equal(takeCommands(undefined, 7).cursor, 7);
});

test("a website is drawn in its own frame", () => {
  const c = { kind: "web", title: null, source: "https://example.com", body: null, embed_url: null, shown_at: "x", expires_at: null, shown_by: "edward" } as CanvasContent;
  assert.equal(rendererFor(c), "iframe-web");
});
