// A question of Edward's as a card: the same dict on Today, on the task's page
// and in the chat; one request answers it, whichever Ellis touched, and the
// answer closes all three before any of them is read again.

import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";

import { answeredLine, answerQuestion, pickLine, replyId, replyWords } from "../lib/answerQuestion.ts";
import { ANSWERED_EVENT, isSaidIn, normaliseQuestion, shownQuestion, type AnsweredDetail, type Question } from "../lib/questions.ts";
import type { TodayAction } from "../components/today/todayModel.ts";

let n = 0;
/** Each test asks its own: what is answered on the page stays answered. */
function ask(over: Record<string, unknown> = {}): Question {
  n += 1;
  return normaliseQuestion({
    id: `note-${n}`,
    question: "Which flight home?",
    choices: [
      { label: "Southwest 7:10 pm", fact: "$214, one stop" },
      { label: "United 9:05 pm", fact: "$268, direct" },
    ],
    pick: 1,
    why: "it leaves after your last meeting",
    asked_at: "2026-12-21T18:00:00Z",
    answer: null,
    ...over,
  })!;
}

describe("a question", () => {
  it("keeps its choices, his pick and why", () => {
    const q = ask();
    assert.deepEqual(q.choices[1], { label: "United 9:05 pm", fact: "$268, direct" });
    assert.equal(q.pick, 1);
    assert.equal(q.why, "it leaves after your last meeting");
    assert.equal(q.answer, null);
  });

  it("is nothing without words or an id, and never points at a choice it does not have", () => {
    assert.equal(normaliseQuestion(null), null);
    assert.equal(normaliseQuestion({ id: "a", question: " " }), null);
    assert.equal(normaliseQuestion({ question: "Which one?" }), null);
    assert.equal(ask({ pick: 7 }).pick, null);
    assert.deepEqual(ask({ choices: undefined, pick: 0 }).choices, []);
    assert.equal(ask({ choices: undefined, pick: 0 }).pick, null);
  });

  it("knows when the words above it already ask it", () => {
    const q = ask();
    assert.equal(isSaidIn(q, "Two are left. Which\n flight home?"), true);
    assert.equal(isSaidIn(q, "Which flight?"), false);
  });

  it("marks only the choice he would take, with why when he said", () => {
    assert.equal(pickLine(ask(), 0), null);
    assert.equal(pickLine(ask(), 1), "My pick: it leaves after your last meeting");
    assert.equal(pickLine(ask({ why: null }), 1), "My pick");
  });
});

describe("an answer", () => {
  it("says the choice, or his own words; nothing at all is not one", () => {
    const q = ask();
    assert.equal(replyWords(q, { choice: 0 }), "Southwest 7:10 pm");
    assert.equal(replyWords(q, { choice: 5 }), null);
    assert.equal(replyWords(q, { words: "  neither, I'll drive " }), "neither, I'll drive");
    assert.equal(replyWords(q, { words: "   " }), null);
  });

  it("has the same id when it is sent again, and another for another answer or another question", () => {
    const q = ask();
    const id = replyId(q, { choice: 1 });
    assert.equal(replyId(q, { choice: 1 }), id);
    assert.match(id, /^[A-Za-z0-9:_.-]{1,120}$/);
    assert.notEqual(replyId(q, { choice: 0 }), id);
    assert.notEqual(replyId(q, { words: "United 9:05 pm" }), id);
    // A task that asks again keeps its id: the words tell the two apart.
    assert.notEqual(replyId({ ...q, question: "And a bag?" }, { choice: 1 }), id);
    assert.match(replyId({ ...q, id: `task:${"é".repeat(200)}x` }, { words: "ça va?" }), /^[A-Za-z0-9:_.-]{1,120}$/);
  });

  it("reads back what he picked, what he wrote, or that he answered in the chat", () => {
    const said = (answer: Record<string, unknown>) => answeredLine(ask({ answer }));
    assert.equal(said({ text: "United 9:05 pm", choice: 1 }), "You picked United 9:05 pm.");
    assert.equal(said({ text: "I'll drive", choice: null }), "You said “I'll drive”.");
    assert.equal(said({ text: null, choice: null }), "You answered it in the chat.");
    assert.equal(answeredLine(ask()), null);
  });
});

describe("sending it", () => {
  const heard: AnsweredDetail[] = [];
  const hear = (e: Event) => heard.push((e as CustomEvent<AnsweredDetail>).detail);
  beforeEach(() => {
    heard.length = 0;
    window.addEventListener(ANSWERED_EVENT, hear);
  });
  afterEach(() => window.removeEventListener(ANSWERED_EVENT, hear));

  function server(answer: Record<string, unknown> | null, over: Record<string, unknown> = {}) {
    const sent: TodayAction[] = [];
    const post = async (a: TodayAction) => {
      sent.push(a);
      const back = answer && { id: "x", question: "Which flight home?", choices: ask().choices, answer };
      return { status: "running", conversation_id: "t-flight", turn_id: "r1", new_thread: false, ask: back, ...over };
    };
    return { sent, post: post as never };
  }

  it("posts the choice's place, closes it everywhere on the page and tells the chat", async () => {
    const q = ask();
    const { sent, post } = server({ text: "United 9:05 pm", choice: 1, thread: "t-flight" });
    const done = await answerQuestion(q, { choice: 1 }, post);
    assert.equal(sent[0].method, "POST");
    assert.equal(sent[0].url, `/api/questions/${q.id}/answer`);
    assert.deepEqual(sent[0].body, { choice: 1, client_id: replyId(q, { choice: 1 }) });
    assert.deepEqual(done, { already: false, thread: "t-flight", answer: { text: "United 9:05 pm", choice: 1, thread: "t-flight" } });
    // The same question somewhere else on the page, read before the tap.
    assert.equal(answeredLine(shownQuestion({ ...q })), "You picked United 9:05 pm.");
    assert.deepEqual(heard, [{ thread: "t-flight", words: "United 9:05 pm", newThread: false, beat: "shimmy" }]);
    // And a second tap sends nothing.
    assert.equal(await answerQuestion(q, { choice: 0 }, post), null);
    assert.equal(sent.length, 1);
  });

  it("posts his own words; a new chat of its own is said to be new", async () => {
    const q = ask();
    const { sent, post } = server(null, { new_thread: true });
    const done = await answerQuestion(q, { words: " I'll drive " }, post);
    assert.deepEqual(sent[0].body, { text: "I'll drive", client_id: replyId(q, { words: "I'll drive" }) });
    assert.deepEqual(done?.answer, { text: "I'll drive", choice: null, thread: "t-flight" }, "an old backend sends no ask back");
    assert.deepEqual(heard, [{ thread: "t-flight", words: "I'll drive", newThread: true, beat: "nod" }]);
  });

  it("a failure keeps the question open, and the same answer can go again under the same id", async () => {
    const q = ask();
    const ids: unknown[] = [];
    let up = false;
    const post = (async (a: TodayAction) => {
      ids.push((a.body as { client_id: string }).client_id);
      if (!up) throw new Error("Edward is restarting");
      return { status: "running", conversation_id: "t-flight" };
    }) as never;
    await assert.rejects(() => answerQuestion(q, { choice: 0 }, post), /restarting/);
    assert.equal(shownQuestion(q).answer, null);
    assert.equal(heard.length, 0);
    up = true;
    assert.ok(await answerQuestion(q, { choice: 0 }, post));
    assert.equal(ids[0], ids[1]);
  });

  it("answered on the phone already: his first answer stands, and nothing celebrates twice", async () => {
    const q = ask();
    const { post } = server({ text: "Southwest 7:10 pm", choice: 0, thread: "t-flight" }, { status: "already_answered" });
    const done = await answerQuestion(q, { choice: 1 }, post);
    assert.equal(done?.already, true);
    assert.equal(answeredLine(shownQuestion(q)), "You picked Southwest 7:10 pm.");
    assert.deepEqual(heard, [{ thread: "t-flight", words: "Southwest 7:10 pm", newThread: false, beat: null }]);
  });

  it("answered in the chat itself: there is nothing to follow", async () => {
    const q = ask();
    const { post } = server({ text: null, choice: null, thread: null }, { status: "already_answered", conversation_id: null });
    await answerQuestion(q, { choice: 1 }, post);
    assert.equal(answeredLine(shownQuestion(q)), "You answered it in the chat.");
    assert.equal(heard.length, 0);
  });
});
