// Reactions both ways: the pure list edits, what a bubble shows, and the picker.
// The whole path through a turn is in chatTurn.test.tsx.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

import { MessageBubble } from "../components/chat/MessageBubble.tsx";
import type { Message } from "../lib/ChatContext.tsx";
import { mapHistoryMessages } from "../lib/chatHistory.ts";
import { applyReactionEvent, emojiIn, hasReaction, setReaction } from "../lib/reactions.ts";
import { endAnnouncement } from "../lib/turnAnnouncer.ts";
import { endTurn, startTurn } from "../lib/turnModel.ts";

afterEach(cleanup);

const ANSWER: Message = { id: "a1", serverId: "s1", role: "assistant", content: "Booked." };

describe("the list", () => {
  it("puts one on once, and takes only that one off", () => {
    const owner = { emoji: "👍", by: "owner" as const };
    const one = setReaction([ANSWER], "s1", owner, true);
    assert.equal(setReaction(one, "s1", owner, true), one);
    const two = setReaction(one, "s1", { emoji: "👍", by: "edward" }, true);
    const left = setReaction(two, "s1", owner, false);
    assert.equal(hasReaction(left[0], "edward", "👍"), true);
    assert.equal(hasReaction(left[0], "owner", "👍"), false);
    assert.equal(setReaction(one, "elsewhere", owner, true), one);
    assert.equal(applyReactionEvent(one, { type: "reaction", conversation_id: "c" }), one);
  });

  it("finds the emoji in what the field got", () => {
    for (const e of ["👍", "❤️", "👍🏽", "👨‍👩‍👧‍👦", "🇺🇸", "❤️‍🔥", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"]) assert.equal(emojiIn(` ${e}`), e);
    assert.equal(emojiIn("ok"), null);
  });

  it("comes with the thread", () => {
    const data = { messages: [{ role: "assistant", content: "Hi", message_id: "s9", reactions: [{ emoji: "❤️", by: "owner" }] }, { role: "user", content: "old" }] };
    const [m, old] = mapHistoryMessages("c", data as never);
    assert.equal(m.serverId, "s9");
    assert.deepEqual(m.reactions, [{ emoji: "❤️", by: "owner" }]);
    assert.equal(old.serverId, undefined);
  });
});

describe("a message", () => {
  it("shows Edward's on Ellis's bubble, which is not Ellis's to take off", () => {
    render(<MessageBubble message={{ id: "u", serverId: "q", role: "user", content: "Got it!", reactions: [{ emoji: "🎉", by: "edward" }] }} onReact={() => {}} />);
    assert.notEqual(screen.queryByRole("img", { name: "Edward reacted 🎉" }), null);
    assert.equal(screen.queryByRole("button"), null);
  });

  it("takes one from the picker, any other from its field, and a tap on the chip takes it off", () => {
    const got: string[] = [];
    const onReact = (m: Message, e: string) => void got.push(`${m.serverId} ${e}`);
    const { rerender } = render(<MessageBubble message={ANSWER} onReact={onReact} />);
    const open = () => fireEvent.click(screen.getByRole("button", { name: "React" }));
    open();
    fireEvent.click(screen.getByRole("button", { name: "React ❤️" }));
    assert.equal(screen.queryByRole("group", { name: "Reactions" }), null, "closed once picked");
    open();
    const field = screen.getByRole("textbox", { name: "Any other emoji" });
    fireEvent.change(field, { target: { value: "x" } });
    fireEvent.change(field, { target: { value: "🦖" } });
    rerender(<MessageBubble message={{ ...ANSWER, reactions: [{ emoji: "❤️", by: "owner" }] }} onReact={onReact} />);
    fireEvent.click(screen.getByRole("button", { name: "Take off your ❤️" }));
    assert.deepEqual(got, ["s1 ❤️", "s1 🦖", "s1 ❤️"]);
  });

  it("closes on Escape and on a tap elsewhere", () => {
    render(<MessageBubble message={ANSWER} onReact={() => {}} />);
    const button = screen.getByRole("button", { name: "React" });
    fireEvent.click(button);
    fireEvent.keyDown(screen.getByRole("group", { name: "Reactions" }), { key: "Escape" });
    assert.equal(button.getAttribute("aria-expanded"), "false");
    fireEvent.click(button);
    fireEvent.pointerDown(document.body);
    assert.equal(button.getAttribute("aria-expanded"), "false");
  });

  it("offers none on an answer the server has not saved", () => {
    render(<MessageBubble message={{ ...ANSWER, serverId: undefined }} onReact={() => {}} />);
    assert.equal(screen.queryByRole("button", { name: "React" }), null);
  });
});

it("a screen reader hears an answer that was only an emoji", () => {
  const turn = endTurn(startTurn("a", "c", 0), "done", 1);
  assert.equal(endAnnouncement(turn, "", "🎉"), "Edward reacted 🎉");
  assert.equal(endAnnouncement(turn, "Lovely.", "🎉"), "Edward replied: Lovely.");
});
