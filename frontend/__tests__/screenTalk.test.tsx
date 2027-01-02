// type to him and click him to talk on /screen.
//
// - clicking Edward is "talk to me": it starts the one voice client
//   (useVoiceSession, the same WS /api/voice/ws path /chat?voice=1 uses),
//   in the screen's own thread; clicking him again ends it;
// - a "Type to Edward" field is on the stage without a key press; any
//   printable key starts it, Enter sends to POST /api/screen/ask (Ellis's own
//   turn there; he says the answer on the stage), Esc lets go;
// - the stage stays the stage: the old compose bar, its reply card and the
//   key hints are gone, and both new parts load lazily (the route's budget).

import { afterEach, beforeEach, describe, it, mock } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import React from "react";
import { act, cleanup, fireEvent, render, waitFor } from "@testing-library/react";

import { StageEdward } from "../app/(display)/display/components/StageEdward.tsx";
import type { ScreenPresence } from "../app/(display)/display/lib/screenPresence.ts";
import type { StageMe } from "../app/(display)/display/lib/stageModel.ts";
import { SCREEN_SITTING_KEY, SCREEN_THREAD_KEY, SITTING_MS, keepScreenThread, screenThread } from "../app/(display)/display/lib/screenThread.ts";
import { ScreenTalk } from "../app/(display)/display/components/ScreenTalk.tsx";
import type { UseVoiceSessionReturn } from "../hooks/useVoiceSession.ts";
import type { VoiceViewState } from "../lib/voice/voiceMachine.ts";

const DIR = "app/(display)/display";
const realFetch = globalThis.fetch;

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  globalThis.fetch = realFetch;
});

const presence = (over: Partial<ScreenPresence> = {}): ScreenPresence => ({
  known: true, mood: "idle", line: "Resting", label: "Edward · Resting",
  tone: "ok", active: false, handsDown: false, poke: { beat: "nod", say: null }, ...over,
});
const floor: StageMe = { at: "floor", rect: { x: 10, y: 7, w: 4, h: 5 }, on: null, side: "left", look: null };
const edward = (over: Partial<React.ComponentProps<typeof StageEdward>> = {}) => (
  <StageEdward
    me={floor} stage={{ cols: 24, rows: 12 }} pieces={[]} presence={presence()} statusLine="Resting" mode="stage"
    laneSide="right" busy={false} accent="#3ecf9e" avatarPx={340} lifeEnabled={false} {...over}
  />
);
const pane = (root: HTMLElement) => root.querySelector(".pane-avatar") as HTMLElement;

function fakeSession(over: Partial<VoiceViewState> = {}) {
  const calls = { connect: [] as unknown[][], disconnect: 0 };
  const state = { phase: "listening", conversationId: null, liveCaption: "", subtitles: [], exchanges: [], errorMessage: null, ...over } as unknown as VoiceViewState;
  const hook = (): UseVoiceSessionReturn => ({
    state,
    connect: (...args: unknown[]) => void calls.connect.push(args),
    disconnect: () => void (calls.disconnect += 1),
    interrupt: () => {}, pttPress: () => {}, pttRelease: () => {},
    getMicLevel: () => 0, getOutputLevel: () => 0, unlock: async () => true,
  });
  return { hook, calls };
}

describe("click him to talk", () => {
  it("a click on Edward asks to talk (and still nods), no greeting bubble", () => {
    const onTalk = mock.fn();
    const { container, queryByTestId } = render(edward({ onTalk }));
    fireEvent.click(pane(container));
    assert.equal(onTalk.mock.callCount(), 1);
    assert.equal(pane(container).dataset.beat, "nod");
    assert.equal(queryByTestId("buddy-speech-bubble"), null);
  });

  it("offline, a click is the truth, not a call that cannot connect", () => {
    const onTalk = mock.fn();
    const off = presence({ mood: "offline", line: "Offline", tone: "mute", poke: { beat: "wince", say: "I can't reach the server right now." } });
    const { container, getByTestId } = render(edward({ onTalk, presence: off }));
    fireEvent.click(pane(container));
    assert.equal(onTalk.mock.callCount(), 0);
    assert.match(getByTestId("buddy-speech-bubble").textContent ?? "", /can't reach/);
  });

  it("talking starts the voice session hook in the screen's thread, and ending stops it", async () => {
    keepScreenThread("conv-screen");
    const { hook, calls } = fakeSession();
    const onTalkChange = mock.fn();
    const { rerender, findByRole } = render(<ScreenTalk talking onTalkChange={onTalkChange} useSession={hook} />);
    await waitFor(() => assert.equal(calls.connect.length, 1));
    assert.equal(calls.connect[0][0], "conv-screen");
    const end = await findByRole("button", { name: /stop talking/i });
    fireEvent.click(end);
    assert.deepEqual(onTalkChange.mock.calls.at(-1)?.arguments, [false]);
    rerender(<ScreenTalk talking={false} onTalkChange={onTalkChange} useSession={hook} />);
    await waitFor(() => assert.ok(calls.disconnect >= 1));
  });

  it("what he says in the call is reported as a line for the stage (not said aloud twice)", async () => {
    const { hook } = fakeSession({ phase: "speaking", subtitles: ["It's dry Saturday,", "41 degrees."], conversationId: "conv-v" });
    const onVoice = mock.fn();
    render(<ScreenTalk talking onTalkChange={() => {}} onVoice={onVoice} useSession={hook} />);
    await waitFor(() => assert.ok(onVoice.mock.callCount() > 0));
    const last = onVoice.mock.calls.at(-1)?.arguments[0];
    assert.equal(last.phase, "speaking");
    assert.equal(last.line.text, "It's dry Saturday, 41 degrees.");
    assert.equal(last.line.aloud, false);
    assert.equal(window.localStorage.getItem(SCREEN_THREAD_KEY), "conv-v", "the call's thread is the screen's thread from now on");
  });
});

describe("type to him", () => {
  it("the field is on the stage without a key press", async () => {
    const { findByRole } = render(<ScreenTalk talking={false} onTalkChange={() => {}} />);
    const field = await findByRole("textbox", { name: /type to edward/i });
    assert.ok(field);
  });

  it("a printable key starts it; Enter sends Ellis's words to /api/screen/ask in the screen's thread; Esc lets go", async () => {
    keepScreenThread("conv-screen");
    const posts: { url: string; body: Record<string, unknown> }[] = [];
    globalThis.fetch = (async (url: string, init?: RequestInit) => {
      posts.push({ url: String(url), body: JSON.parse(String(init?.body ?? "{}")) });
      return new Response(JSON.stringify({ status: "started", conversation_id: "conv-screen-2", turn_id: "t1" }), { status: 202 });
    }) as typeof fetch;
    const onTyping = mock.fn();
    const { findByRole } = render(<ScreenTalk talking={false} onTalkChange={() => {}} onTyping={onTyping} />);
    const field = (await findByRole("textbox", { name: /type to edward/i })) as HTMLInputElement;

    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "W", bubbles: true }));
    });
    assert.equal(document.activeElement, field);
    assert.equal(field.value, "W");
    fireEvent.change(field, { target: { value: "Will it rain Saturday?" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => assert.equal(posts.length, 1));
    assert.equal(posts[0].url, "/api/screen/ask");
    assert.equal(posts[0].body.text, "Will it rain Saturday?");
    assert.equal(posts[0].body.conversation_id, "conv-screen");
    await waitFor(() => assert.equal(window.localStorage.getItem(SCREEN_THREAD_KEY), "conv-screen-2"));
    assert.equal(field.value, "");
    assert.ok(onTyping.mock.calls.some((c) => c.arguments[0] === true));

    fireEvent.change(field, { target: { value: "never mind" } });
    fireEvent.keyDown(field, { key: "Escape" });
    assert.equal(field.value, "");
    assert.notEqual(document.activeElement, field);
  });

  /** Answers each ask with the chat it named, or a new one; `hold` keeps the first waiting. */
  function server(opts: { fail?: boolean; hold?: Promise<void> } = {}) {
    const bodies: Record<string, unknown>[] = [];
    globalThis.fetch = (async (_url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body ?? "{}"));
      bodies.push(body);
      if (opts.hold) await opts.hold;
      if (opts.fail && bodies.length === 1) throw new TypeError("network");
      return new Response(JSON.stringify({ conversation_id: body.conversation_id ?? `new-${bodies.length}` }), { status: 202 });
    }) as typeof fetch;
    return bodies;
  }
  const ask = (field: HTMLInputElement, value: string) => {
    fireEvent.change(field, { target: { value } });
    fireEvent.keyDown(field, { key: "Enter" });
  };

  it("an old sitting's chat is left alone: the ask opens its own, and a follow-up stays in it", async () => {
    window.localStorage.setItem(SCREEN_THREAD_KEY, "conv-september"); // from before sittings: no stamp
    const bodies = server();
    const view = render(<ScreenTalk talking={false} onTalkChange={() => {}} />);
    const field = (await view.findByRole("textbox", { name: /type to edward/i })) as HTMLInputElement;
    assert.equal(field.placeholder, "Type to Edward");
    ask(field, "Compare two tents");
    await view.findByText(/new chat in the app/);
    assert.equal(bodies[0].conversation_id, null);
    assert.equal(field.placeholder, "Follow up");
    ask(field, "Under $300");
    await view.findByText(/Same chat/);
    assert.equal(bodies[1].conversation_id, "new-1");
    assert.notEqual(bodies[1].client_message_id, bodies[0].client_message_id);
  });

  it("New chat lets the last one go", async () => {
    keepScreenThread("conv-tents", "Compare two tents");
    const bodies = server();
    const view = render(<ScreenTalk talking={false} onTalkChange={() => {}} />);
    await view.findByText("Compare two tents");
    fireEvent.click(view.getByRole("button", { name: "New chat" }));
    ask((await view.findByRole("textbox", { name: /type to edward/i })) as HTMLInputElement, "Will it rain?");
    await waitFor(() => assert.equal(bodies.length, 1));
    assert.equal(bodies[0].conversation_id, null);
  });

  it("the words stand above the box at once while the server is slow", async () => {
    let release = () => {};
    server({ hold: new Promise<void>((r) => (release = r)) });
    const view = render(<ScreenTalk talking={false} onTalkChange={() => {}} />);
    const field = (await view.findByRole("textbox", { name: /type to edward/i })) as HTMLInputElement;
    ask(field, "Compare two tents");
    assert.equal(field.value, "");
    assert.ok(view.getByText("Compare two tents"));
    assert.ok(view.getByText("Sending…"));
    await act(async () => release());
    await view.findByText(/Got it/);
  });

  it("words that did not arrive go back in the box, and sending them again is the same ask", async () => {
    const bodies = server({ fail: true });
    const view = render(<ScreenTalk talking={false} onTalkChange={() => {}} />);
    const field = (await view.findByRole("textbox", { name: /type to edward/i })) as HTMLInputElement;
    ask(field, "Compare two tents");
    await view.findByText(/didn't reach me/);
    assert.equal(field.value, "Compare two tents");
    fireEvent.keyDown(field, { key: "Enter" });
    await view.findByText(/Got it/);
    assert.equal(bodies[1].client_message_id, bodies[0].client_message_id);
  });

  it("a sitting ends SITTING_MS after its last words", () => {
    keepScreenThread("conv-tents", "Compare two tents");
    assert.equal(screenThread(), "conv-tents");
    window.localStorage.setItem(SCREEN_SITTING_KEY, JSON.stringify({ at: Date.now() - SITTING_MS, about: null }));
    assert.equal(screenThread(), null);
  });

  it("a shortcut or a key in another field is not typing to him", async () => {
    const { findByRole } = render(<ScreenTalk talking={false} onTalkChange={() => {}} />);
    const field = (await findByRole("textbox", { name: /type to edward/i })) as HTMLInputElement;
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "r", metaKey: true, bubbles: true }));
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Shift", bubbles: true }));
    });
    assert.equal(field.value, "");
    assert.notEqual(document.activeElement, field);
  });
});

describe("the stage stays the stage", () => {
  it("the compose bar, its reply card and the key hints are gone", () => {
    for (const f of ["components/ComposeBar.tsx", "components/ComposeReply.tsx", "components/KeyboardHints.tsx", "lib/composeBarController.ts"]) {
      assert.equal(existsSync(`${DIR}/${f}`), false, f);
    }
    const layout = readFileSync(`${DIR}/components/ScreenLayout.tsx`, "utf8");
    assert.doesNotMatch(layout, /ComposeBar|KeyboardHints/);
    assert.match(layout, /<ScreenTalk/);
  });

  it("the voice client and the field load lazily, by leaf path", () => {
    const talk = readFileSync(`${DIR}/components/ScreenTalk.tsx`, "utf8");
    assert.match(talk, /import\("\.\/StageVoice"\)/);
    assert.match(talk, /import\("\.\/TypeField"\)/);
    // Types only (erased); a value import would put the voice client in the route's first load.
    assert.doesNotMatch(talk, /^import (?!type )[^;]*from "(@\/hooks\/useVoiceSession|\.\/StageVoice|\.\/TypeField)"/m);
    for (const f of ["ScreenTalk", "StageVoice", "TypeField"]) {
      assert.doesNotMatch(readFileSync(`${DIR}/components/${f}.tsx`, "utf8"), /from "@\/components\/ui"/, f);
    }
  });
});
