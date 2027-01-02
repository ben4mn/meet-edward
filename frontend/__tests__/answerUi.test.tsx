// An answer that is an interface: a ```ui block is drawn in a sandboxed frame
// instead of shown as code. What the frame is allowed, when a block counts as
// whole, what it may ask of the app, and what Copy takes. The page itself
// (public/edward-ui.html) runs in a real browser only.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import React from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime.js";

import { MarkdownContent } from "../components/chat/MarkdownContent.tsx";
import { AnswerUiSend } from "../components/chat/AnswerUi.tsx";
import { MAX_HEIGHT, readUiMessage, withoutUi } from "../lib/answerUi.ts";

afterEach(cleanup);

const TITLE = "An interface Edward made";
const OPEN = "Here:\n\n```ui\n<p>hi</p>";
const WHOLE = `${OPEN}\n\`\`\`\n\nDone.`;
const router = { push: () => {} } as never;

function show(content: string, send: ((t: string) => void) | null = null) {
  return (
    <AppRouterContext.Provider value={router}>
      <AnswerUiSend.Provider value={send}>
        <MarkdownContent content={content} />
      </AnswerUiSend.Provider>
    </AppRouterContext.Provider>
  );
}

/** Stands in for the frame's page: hears the app, speaks back as the frame. */
function wire() {
  const frame = screen.getByTitle(TITLE) as HTMLIFrameElement;
  const heard: Array<Record<string, unknown>> = [];
  const win = { postMessage: (m: Record<string, unknown>) => heard.push(m) };
  Object.defineProperty(frame, "contentWindow", { value: win, configurable: true });
  const say = (data: unknown, source: unknown = win) =>
    act(() => {
      const e = new window.MessageEvent("message", { data });
      Object.defineProperty(e, "source", { value: source });
      window.dispatchEvent(e);
    });
  return { frame, heard, say };
}

function tapped(isActive: boolean) {
  Object.defineProperty(navigator, "userActivation", { value: { isActive }, configurable: true });
}

describe("a ui block in an answer", () => {
  it("is a sandboxed frame without the app's origin, not code", () => {
    render(show(WHOLE));
    const { frame } = wire();
    assert.equal(frame.getAttribute("sandbox"), "allow-scripts allow-forms");
    assert.equal(screen.queryByRole("button", { name: "Copy code" }) === null, true);
    assert.equal(screen.queryByText("Done.") !== null, true);
  });

  it("is one frame from the first line to the last, whole only once its fence closes", () => {
    const view = render(show(OPEN));
    const { frame, heard, say } = wire();
    say({ type: "ready" });
    assert.deepEqual(heard.at(-1), { type: "ui", html: "<p>hi</p>", done: false });
    view.rerender(show(WHOLE));
    assert.equal(screen.getByTitle(TITLE) === frame, true);
    assert.deepEqual(heard.at(-1), { type: "ui", html: "<p>hi</p>", done: true });
  });

  it("speaks for Ellis only just after his tap, and only from its own frame", () => {
    const said: string[] = [];
    render(show(WHOLE, (t) => said.push(t)));
    const { say } = wire();
    tapped(false);
    say({ type: "send", text: "Pay it" });
    tapped(true);
    say({ type: "send", text: "Pay it" }, {});
    assert.deepEqual(said, []);
    say({ type: "send", text: " Book the 9:40 " });
    assert.deepEqual(said, ["Book the 9:40"]);
  });

  it("says when a script of his failed, and offers to tell him", () => {
    const said: string[] = [];
    render(show(WHOLE, (t) => said.push(t)));
    const { say } = wire();
    say({ type: "error", message: "x is not defined" });
    act(() => screen.getByRole("button", { name: "Ask me to fix it" }).click());
    assert.equal(said.length, 1);
    assert.match(said[0], /x is not defined/);
  });
});

describe("lib/answerUi", () => {
  it("checks and bounds what a frame says", () => {
    assert.deepEqual(readUiMessage({ type: "height", h: 1e9 }), { type: "height", h: MAX_HEIGHT });
    assert.equal(readUiMessage({ type: "height", h: "9" }), null);
    assert.equal(readUiMessage({ type: "send", text: "  " }), null);
    assert.equal(readUiMessage({ type: "navigate" }), null);
    assert.equal(readUiMessage("ready"), null);
  });

  it("Copy takes his words, or the source when that is all there is", () => {
    assert.equal(withoutUi(WHOLE), "Here:\n\nDone.");
    assert.equal(withoutUi(OPEN), "Here:");
    assert.equal(withoutUi("```ui\n<p>hi</p>\n```"), "```ui\n<p>hi</p>\n```");
    assert.equal(withoutUi("```js\nui\n```"), "```js\nui\n```");
  });

  it("the page wears the app's own colours, light and dark", () => {
    const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
    const page = readFileSync(new URL("../public/edward-ui.html", import.meta.url), "utf8");
    const twins: Record<string, string> = {
      bg: "primary-bg", surface: "surface", "surface-3": "surface-3", border: "border", text: "text-primary",
      secondary: "text-secondary", muted: "text-muted", accent: "terminal", "accent-ink": "terminal-ink",
      "accent-soft": "terminal-soft", ok: "ok", warn: "warn", bad: "bad", info: "info",
    };
    const value = (text: string, from: string, name: string) =>
      text.slice(text.indexOf(from)).match(new RegExp(`--${name}: ([^;]+);`))?.[1];
    for (const [mine, theirs] of Object.entries(twins)) {
      assert.equal(value(page, ":root {", mine), value(css, "\n:root {", theirs), `light ${mine}`);
      assert.equal(value(page, ":root.dark {", mine), value(css, "\n.dark {", theirs), `dark ${mine}`);
    }
  });
});
