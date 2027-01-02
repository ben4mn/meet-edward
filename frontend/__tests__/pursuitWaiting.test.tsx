// Waiting on Ellis: one clear question, the rest
// keeps moving. The task's page shows what he is waiting on Ellis for and since
// when, on the card Today and the chat draw too (__tests__/questionCard); once
// answered, the task is read again. A row on the list says it waits on Ellis.
// Today's card is the backend's `pursuit_wait` need, titled by the task.
//
// DOM nodes are never handed to node:assert; compare strings and booleans.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { act, cleanup, fireEvent, render } from "@testing-library/react";

import { PursuitDetailView, PursuitsList } from "../components/settings/PursuitsPanel.tsx";
import type { Reply } from "../lib/answerQuestion.ts";
import { normalisePursuit, waitingWords, type Pursuit } from "../lib/pursuits.ts";
import { keepAnswer, type Question } from "../lib/questions.ts";
import { normalizeTodayFeed } from "../components/today/todayModel.ts";

afterEach(cleanup);

const QUESTION = "Do you want the side-yard gate replaced too, or just the back run?";

function fence(over: Record<string, unknown> = {}): Pursuit {
  return normalisePursuit({
    id: "p-fence",
    title: "Three quotes for the back fence",
    goal: "three written quotes, Ellis picks one",
    status: "active",
    checks: 6,
    spent_usd: 4.1,
    budget_usd: 10,
    cadence_seconds: 24 * 3600,
    notes: ["[2026-12-25 17:00] (asked Ellis) " + QUESTION],
    waiting_on_owner: { id: "note-fence", question: QUESTION, asked_at: "2026-12-25T17:00:00Z", since: "Fri" },
    ...over,
  });
}

describe("what waits on Ellis", () => {
  it("normalises the wait and says it in words", () => {
    const p = fence();
    assert.equal(p.waiting_on_owner?.question, QUESTION);
    assert.equal(p.waiting_on_owner?.id, "note-fence");
    // Asked before a question had an id: its task names it.
    assert.equal(fence({ waiting_on_owner: { question: QUESTION, since: "Fri" } }).waiting_on_owner?.id, "task:p-fence");
    assert.equal(waitingWords(p), "Waiting on you since Fri");
    assert.equal(normalisePursuit({ id: "x", title: "x" }).waiting_on_owner, null);
    assert.equal(waitingWords(normalisePursuit({ id: "x", title: "x" })), null);
  });

  it("a row on the list says it waits on Ellis", () => {
    render(<PursuitsList pursuits={[fence()]} />);
    const row = document.querySelector('a[href="/settings/pursuits?p=p-fence"]');
    assert.match(row?.textContent ?? "", /Waiting on you since Fri/);
  });

  it("the page asks it on the card, and once answered reads the task again", async () => {
    const sent: [string, Reply][] = [];
    const answer = async (q: Question, reply: Reply) => {
      sent.push([q.id, reply]);
      const said = { text: "just the back run", choice: null, thread: "t-fence" };
      keepAnswer(q, said);
      return { already: false, thread: "t-fence", answer: said };
    };
    const read = async (id: string) => fence({ id, waiting_on_owner: null, notes: ["[2026-12-28 11:00] Ellis: just the back run"] });
    render(<PursuitDetailView pursuit={fence()} now={new Date("2026-12-28T17:00:00Z")} tz="America/Chicago" answer={answer} read={read} />);
    const box = document.querySelector("[data-waiting-on-owner]");
    assert.ok(box !== null, "the wait is on the page");
    assert.match(box!.textContent ?? "", /Do you want the side-yard gate/);
    assert.match(box!.textContent ?? "", /Waiting on you since Fri/);
    fireEvent.change(box!.querySelector("textarea")!, { target: { value: "just the back run" } });
    await act(async () => {
      fireEvent.click(box!.querySelector("button[type=submit]")!);
    });
    assert.deepEqual(sent, [["note-fence", { words: "just the back run" }]]);
    assert.equal(document.querySelector("[data-waiting-on-owner]") === null, true, "answered: nothing waits");
    assert.match(document.body.textContent ?? "", /Ellis: just the back run/);
    assert.match(document.body.textContent ?? "", /You said “just the back run”\. I'm on it\./, "and what he said stands where the card was");
  });

  it("read again without luck, the card says what he answered", async () => {
    const q = { id: "note-fence-2", question: "Cedar or pine?", choices: [{ label: "Cedar", fact: "$3,900" }, { label: "Pine", fact: "$2,700" }], since: "today" };
    const answer = async (asked: Question) => {
      const said = { text: "Cedar", choice: 0, thread: "t-fence" };
      keepAnswer(asked, said);
      return { already: false, thread: "t-fence", answer: said };
    };
    render(<PursuitDetailView pursuit={fence({ waiting_on_owner: q })} answer={answer} read={async () => Promise.reject(new Error("offline"))} />);
    const cedar = [...document.querySelectorAll("[data-waiting-on-owner] button")].find((b) => b.textContent?.startsWith("Cedar"));
    await act(async () => {
      fireEvent.click(cedar!);
    });
    assert.match(document.querySelector("[data-waiting-on-owner]")?.textContent ?? "", /You picked Cedar\./);
  });

  it("a closed task asks nothing", () => {
    render(<PursuitDetailView pursuit={fence({ status: "done", result: "picked Fence One" })} />);
    assert.equal(document.querySelector("[data-waiting-on-owner]") === null, true);
  });

  it("Today's card for it is a need titled by the task that opens its page", () => {
    const feed = normalizeTodayFeed({
      needs: [{
        id: "pursuit_wait:p-fence", kind: "pursuit_wait", tone: "edward", title: "Three quotes for the back fence",
        detail: QUESTION, href: "/settings/pursuits?p=p-fence", priority: 0.65, ask: { id: "note-fence", question: QUESTION },
        actions: [{ id: "open", label: "Open", method: "GET", url: "/settings/pursuits?p=p-fence", primary: false }],
      }],
    });
    const [need] = feed.needs;
    assert.equal(need.kind, "pursuit_wait");
    assert.equal(need.title, "Three quotes for the back fence");
    assert.equal(need.ask?.question, QUESTION);
  });
});
