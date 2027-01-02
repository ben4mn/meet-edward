// A question of Edward's as a card: the choices, his pick, one tap
// (2026-12-21; docs/architecture/push-and-notes.md "A question is a card").
//
// The same dict on every route (backend `question_card.public`): `ask` on a
// Today need, `waiting_on_owner` on a task, `asks` on a message in a chat. It
// is one question in all three, so the answer the owner gives on this page is kept
// here, once, and closes all three before any of them is read again.
// Small on purpose: Today's first load carries this file. What only the card
// needs (the words, the request) is lib/answerQuestion.ts, in its chunk.

import { useSyncExternalStore } from "react";

export interface Choice {
  label: string;
  /** One line of what matters about it: the price, the time, the place. */
  fact: string | null;
}

/** What the owner said, once he did. No words and no choice: he typed it in the
 *  chat, where it stands. */
export interface Answer {
  text: string | null;
  choice: number | null;
  /** The chat Edward is at work on it in. */
  thread: string | null;
}

export interface Question {
  id: string;
  question: string;
  choices: Choice[];
  /** The one Edward would take, by its place, and one line why. */
  pick: number | null;
  why: string | null;
  answer: Answer | null;
}

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const words = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);

/** Null for one that cannot be shown or answered: no words, no id. */
export function normaliseQuestion(raw: unknown): Question | null {
  if (!isObj(raw)) return null;
  const id = words(raw.id);
  const question = words(raw.question);
  if (!id || !question) return null;
  const choices = (Array.isArray(raw.choices) ? raw.choices : []).flatMap((c): Choice[] => {
    const label = isObj(c) ? words(c.label) : null;
    return label ? [{ label, fact: words((c as Obj).fact) }] : [];
  });
  const place = (v: unknown) => (typeof v === "number" && choices[v] ? v : null);
  const said = isObj(raw.answer) ? raw.answer : null;
  return {
    id,
    question,
    choices,
    pick: place(raw.pick),
    why: words(raw.why),
    answer: said && { text: words(said.text), choice: place(said.choice), thread: words(said.thread) },
  };
}

const flat = (s: string) => s.split(/\s+/).filter(Boolean).join(" ");

/** Do these words already ask it — a card's title, the message above it? */
export function isSaidIn(q: Question, text: string): boolean {
  return flat(text).includes(flat(q.question));
}

// ------------------------------------------------------- answered on this page

let answers: ReadonlyMap<string, Answer> = new Map();
const watching = new Set<() => void>();
const NONE: ReadonlyMap<string, Answer> = new Map();

// A task that could not leave a note asks its next question under the same
// id, so its words are part of which question it is.
export const questionKey = (q: Question) => `${q.id}\n${q.question}`;

export function keepAnswer(q: Question, answer: Answer): void {
  answers = new Map(answers).set(questionKey(q), answer);
  watching.forEach((f) => f());
}

/** The question with what he said to it on this page, if he did. */
export function shownQuestion(q: Question): Question {
  const answer = q.answer ?? answers.get(questionKey(q));
  return answer && !q.answer ? { ...q, answer } : q;
}

/** Draw again when an answer is given anywhere on this page. */
export function useAnswers(): ReadonlyMap<string, Answer> {
  return useSyncExternalStore(
    (f) => {
      watching.add(f);
      return () => watching.delete(f);
    },
    () => answers,
    () => NONE,
  );
}

/** Said on `window` once an answer is in: the chat it is a turn in follows
 *  it live (ChatContext), and Edward is glad of it (presence). */
export const ANSWERED_EVENT = "edward:answered";

export interface AnsweredDetail {
  thread: string;
  words: string;
  /** The chat it was asked in could not take it, so it has one of its own. */
  newThread: boolean;
  /** What it does to him: his one shimmy when the owner took the choice he would
   *  have, a nod for any other answer, nothing for a second tap. */
  beat: "shimmy" | "nod" | null;
}
