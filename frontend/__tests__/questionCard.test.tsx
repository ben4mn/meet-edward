// The card a question of Edward's arrives as: one tap answers it, "Something
// else…" opens the box, and what he picked stands in its place.
//
// DOM nodes are never handed to node:assert; compare strings and booleans.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import { QuestionCard, type QuestionCardProps } from "../components/questions/QuestionCard.tsx";
import { type Reply } from "../lib/answerQuestion.ts";
import { keepAnswer, normaliseQuestion, type Question } from "../lib/questions.ts";

afterEach(cleanup);

let n = 0;
function ask(over: Record<string, unknown> = {}): Question {
  n += 1;
  return normaliseQuestion({
    id: `card-${n}`,
    question: "Which flight home?",
    choices: [{ label: "Southwest 7:10 pm", fact: "$214, one stop" }, { label: "United 9:05 pm", fact: "$268, direct" }],
    pick: 1,
    why: "it leaves after your last meeting",
    ...over,
  })!;
}

/** A server that answers when told to. */
function desk() {
  const sent: Reply[] = [];
  let finish: (ok: boolean) => void = () => {};
  const answer = (async (q: Question, reply: Reply) => {
    sent.push(reply);
    const ok = await new Promise<boolean>((r) => (finish = r));
    if (!ok) throw new Error("Edward is restarting.");
    const said = "choice" in reply ? { text: q.choices[reply.choice].label, choice: reply.choice } : { text: reply.words.trim(), choice: null };
    const kept = { ...said, thread: "t-1" };
    keepAnswer(q, kept);
    return { already: false, thread: "t-1", answer: kept };
  }) as NonNullable<QuestionCardProps["answer"]>;
  return { sent, answer, finish: (ok = true) => act(async () => finish(ok)) };
}

const button = (name: RegExp | string) => screen.queryByRole("button", { name });
const words = () => document.body.textContent ?? "";

describe("QuestionCard", () => {
  it("draws each choice as a button a thumb can hit, with its fact, and marks his pick with why", () => {
    render(<QuestionCard question={ask()} answer={desk().answer} />);
    const [first, second] = screen.getAllByRole("button");
    assert.equal(first.textContent, "Southwest 7:10 pm$214, one stop");
    assert.equal(second.textContent, "United 9:05 pm$268, directMy pick: it leaves after your last meeting");
    for (const b of [first, second]) assert.match(b.className, /min-h-\[44px\]/);
    assert.match(second.className, /border-terminal/);
    assert.doesNotMatch(first.className, /border-terminal/);
    assert.equal(button("Something else…") !== null, true);
    assert.equal(document.querySelector("textarea"), null, "the box waits until he asks for it");
  });

  it("one tap answers it; while it goes nothing else can be tapped, and then it says what he picked", async () => {
    const d = desk();
    const heard: string[] = [];
    render(<QuestionCard question={ask()} answer={d.answer} onAnswered={(a) => heard.push(String(a.answer.text))} />);
    fireEvent.click(button(/^United/)!);
    fireEvent.click(button(/^United/)!);
    fireEvent.click(button(/^Southwest/)!);
    assert.deepEqual(d.sent, [{ choice: 1 }], "one tap, one answer");
    assert.equal(screen.getAllByRole("button").every((b) => (b as HTMLButtonElement).disabled), true);
    await d.finish();
    assert.equal(screen.getByRole("status").textContent, "You picked United 9:05 pm.");
    assert.equal(screen.queryAllByRole("button").length, 0);
    assert.deepEqual(heard, ["United 9:05 pm"]);
  });

  it("a tap that did not go through says so and can go again", async () => {
    const d = desk();
    render(<QuestionCard question={ask()} answer={d.answer} />);
    fireEvent.click(button(/^Southwest/)!);
    await d.finish(false);
    assert.equal(screen.getByRole("alert").textContent, "That didn't go through. Edward is restarting. Try again?");
    fireEvent.click(button(/^Southwest/)!);
    assert.equal(screen.queryByRole("alert"), null);
    await d.finish();
    assert.match(words(), /You picked Southwest 7:10 pm\./);
  });

  it("Something else… opens the box with the keyboard in it, and Enter sends his words", async () => {
    const d = desk();
    render(<QuestionCard question={ask()} answer={d.answer} />);
    fireEvent.click(button("Something else…")!);
    const box = screen.getByLabelText("Your answer") as HTMLTextAreaElement;
    assert.equal(document.activeElement === box, true);
    assert.equal(button("Something else…"), null);
    assert.equal(button(/^United/) !== null, true, "the choices stay");
    assert.equal((button("Send answer") as HTMLButtonElement).disabled, true);
    fireEvent.change(box, { target: { value: "I'll drive" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    assert.equal(d.sent.length, 0, "a new line is not a send");
    fireEvent.keyDown(box, { key: "Enter" });
    assert.deepEqual(d.sent, [{ words: "I'll drive" }]);
    await d.finish();
    assert.match(words(), /You said “I'll drive”\./);
  });

  it("the box grows with his words, by what they take at this width, up to six lines", () => {
    render(<QuestionCard question={ask({ choices: [], pick: null, why: null })} answer={desk().answer} />);
    const box = document.querySelector("textarea")!;
    const type = (value: string, tall: number) => {
      Object.defineProperty(box, "scrollHeight", { configurable: true, value: tall });
      fireEvent.change(box, { target: { value } });
      return box.style.height;
    };
    // Two lines on the folding phone's cover: "match 6,800" had lost its top.
    assert.equal(type("Ask them both to match 6,800", 64), "66px");
    assert.equal(type("a long answer", 900), "160px");
    assert.equal(type("no", 42), "44px");
  });

  it("without choices the box is there at once, and does not take the keyboard", () => {
    render(<QuestionCard question={ask({ choices: [], pick: null, why: null })} answer={desk().answer} />);
    assert.equal(document.querySelector("textarea") !== null, true);
    assert.equal(document.activeElement?.tagName === "TEXTAREA", false);
    assert.equal(button("Something else…"), null);
  });

  it("answered somewhere else on the page, it closes here too", () => {
    const q = ask();
    render(<QuestionCard question={{ ...q }} answer={desk().answer} />);
    act(() => keepAnswer(q, { text: "United 9:05 pm", choice: 1, thread: "t-1" }));
    assert.equal(screen.getByRole("status").textContent, "You picked United 9:05 pm.");
  });
});
