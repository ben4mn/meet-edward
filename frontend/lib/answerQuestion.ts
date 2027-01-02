// The owner's answer to a question's card: what it says, and the one request that
// makes it his turn (`POST /api/questions/{id}/answer`, 2026-12-21).
// In the card's own chunk.

import { runTodayAction } from "@/lib/api";
import {
  ANSWERED_EVENT,
  keepAnswer,
  normaliseQuestion,
  shownQuestion,
  type Answer,
  type AnsweredDetail,
  type Question,
} from "@/lib/questions";

/** What the owner touched: a choice, by its place, or words of his own. */
export type Reply = { choice: number } | { words: string };

/** What the answer says, as his own line in the chat has it; null for one
 *  with nothing in it, or a choice the card does not have. */
export function replyWords(q: Question, reply: Reply): string | null {
  const said = "choice" in reply ? q.choices[reply.choice]?.label : reply.words.trim();
  return said || null;
}

/** FNV-1a, 32 bits: enough to tell one answer from another. */
function hash(s: string): string {
  let h = 0x811c9dc5;
  for (const byte of Array.from(new TextEncoder().encode(s))) h = Math.imul(h ^ byte, 0x01000193) >>> 0;
  return h.toString(16);
}

/** The same answer to the same question has the same id, so a retry starts
 *  nothing new (letters, digits and `: _ . -`, at most 120). */
export function replyId(q: Question, reply: Reply): string {
  const said = "choice" in reply ? `choice ${reply.choice}` : `words ${replyWords(q, reply) ?? ""}`;
  return `ask-${q.id.replace(/[^A-Za-z0-9:_.-]/g, "").slice(0, 80)}-${hash(`${q.question}\n${said}`)}`;
}

/** What stands in the card's place once he answered. */
export function answeredLine(q: Question): string | null {
  if (!q.answer) return null;
  if (q.answer.choice !== null) return `You picked ${q.choices[q.answer.choice].label}.`;
  return q.answer.text ? `You said “${q.answer.text}”.` : "You answered it in the chat.";
}

/** Under the choice Edward would take: "My pick: it leaves after …". */
export function pickLine(q: Question, i: number): string | null {
  if (i !== q.pick) return null;
  return q.why ? `My pick: ${q.why}` : "My pick";
}

export interface Answered {
  /** It was answered before this tap, and nothing changed. */
  already: boolean;
  /** The chat his answer is a turn in. */
  thread: string | null;
  answer: Answer;
}

/** Send it. A failure throws, and the same answer can be sent again. */
export async function answerQuestion(q: Question, reply: Reply, post = runTodayAction): Promise<Answered | null> {
  const words = replyWords(q, reply);
  if (!words || shownQuestion(q).answer) return null;
  const said = "choice" in reply ? { choice: reply.choice } : { text: words };
  const out = ((await post({
    id: "answer",
    label: "Your answer",
    method: "POST",
    url: `/api/questions/${encodeURIComponent(q.id)}/answer`,
    body: { ...said, client_id: replyId(q, reply) },
    primary: true,
  })) ?? {}) as { status?: string; conversation_id?: string; new_thread?: boolean; ask?: unknown };
  const thread = out.conversation_id || null;
  const answer = normaliseQuestion(out.ask)?.answer ?? { text: words, choice: "choice" in reply ? reply.choice : null, thread };
  keepAnswer(q, answer);
  // His first answer stands: a tap here after one on the phone shows that one.
  const already = out.status === "already_answered";
  if (thread && answer.text) {
    const beat = already ? null : q.pick !== null && answer.choice === q.pick ? "shimmy" : "nod";
    const detail: AnsweredDetail = { thread, words: answer.text, newThread: out.new_thread === true, beat };
    window.dispatchEvent(new window.CustomEvent(ANSWERED_EVENT, { detail }));
  }
  return { already, thread, answer };
}
