// A thought entry: the short conversation a wake of Edward's mind leaves
// when it takes an action. Pure; pinned in __tests__/thoughtEntry.test.ts.
//
// Why (2026-09-25, design decision): the thoughts that led to an action
// read like chats Edward had with himself. Edward shouldn't need approval,
// but it must be obvious when he is choosing to take action. Every wake
// used to land in one long `edward-mind` thread of raw packs. Now a wake that acts also writes one conversation (source
// `edward_thought`) whose `thought` says so; the chat opens it as an entry —
// "I acted · reading your messages · 2h ago" — and the owner can reply to ask "why?".

import { formatRelative } from "./time";
import { wakeSourceLabel } from "./mindLog";
import { reasonPhrase } from "./edwardMood";

/** `thought` on a conversation (GET /api/conversations and the single one). */
export interface ThoughtMeta {
  kind: "mind_action";
  /** The mind's `ledger_events` row. */
  ledger_id: number;
  /** The wake's reason: morning, messages, mention, self, … */
  reason: string;
  acted_at: string;
  /** An outward-tier action: a send, a push, but also a Today note or a
   *  send held for the owner's approval. Never what the "reached out" chip reads. */
  outward: boolean;
  /** A message went out to a person or a push reached the owner
   *  (thought_journal.reached_someone, 2026-09-27). null or absent: an
   *  entry written before the field — unknown, never guessed from outward. */
  reached?: boolean | null;
  /** A wake that left it alone; the thread exists because the owner asked about
   *  it (2026-12-26). */
  rested?: boolean | null;
}

export type Opts = { now?: Date; timeZone?: string };

export function isMindAction(c: { thought?: ThoughtMeta | null } | null | undefined): boolean {
  return !!c && !!c.thought && c.thought.kind === "mind_action";
}

/** "I acted · reading your messages · 2h ago" — his entry in his voice
 *  (it said "Edward acted · messages wake"). A turn that was no
 *  wake keeps the Mind panel's words ("a message that came in"). */
export function describeThought(t: ThoughtMeta, o: Opts = {}): string {
  const parts = [t.rested ? "I looked and left it" : "I acted", reasonPhrase(t.reason) ?? wakeSourceLabel(t.reason)];
  if (t.acted_at) parts.push(formatRelative(t.acted_at, { now: o.now, tz: o.timeZone }));
  return parts.join(" · ");
}

// ---- Which conversation the header describes -----------------------------

type WithThought = { id: string; thought?: ThoughtMeta | null };

/** The sidebar list is paged per group, so a thought opened from Today or
 *  the Mind panel is often not in it. The header takes the list's row (its
 *  title follows retitles) and the thought from the conversation that was
 *  loaded, which is fresher; with no row, the loaded one alone. */
export function withThought<T extends WithThought>(
  listed: T | null | undefined,
  loaded: T | null | undefined,
  conversationId: string | undefined,
): T | null {
  if (!conversationId) return null;
  const fresh = loaded && loaded.id === conversationId ? loaded : null;
  const row = listed && listed.id === conversationId ? listed : null;
  if (row && fresh) return { ...row, thought: fresh.thought ?? row.thought ?? null };
  return row ?? fresh ?? null;
}
