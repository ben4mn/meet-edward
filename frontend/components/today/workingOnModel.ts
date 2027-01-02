// "Working on" cards . Pure, pinned in __tests__/duoRound2Today.test.tsx.

/** pursuit_logic.OWN_GOAL_PREFIX: a goal of his own. */
export const OWN_GOAL_PREFIX = "For myself: ";

/** His last log line without the log's "[2026-12-20 00:12] " stamp (the card
 *  already says when he looked); null when nothing is left. */
export function noteText(note: string | null | undefined): string | null {
  if (!note) return null;
  const text = note.replace(/^\s*\[\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?Z?\]\s*/, "").trim();
  return text || null;
}

/** "For myself: a chime…" → his own goal, shown with a mark, not the prefix. */
export function splitOwnGoal(goal: string): { mine: boolean; text: string } {
  return goal.startsWith(OWN_GOAL_PREFIX)
    ? { mine: true, text: goal.slice(OWN_GOAL_PREFIX.length).trim() }
    : { mine: false, text: goal };
}

/** Where a card goes: the thing he is working on, opened (the Work room's
 *  "Working on" panel). 2026-12-20 (pursuit-hunt). */
export function workingOnHref(id: string): string {
  return `/settings/pursuits?p=${encodeURIComponent(id)}`;
}

/** "Found: <title> · <price>" when there is something new he found, else null. */
export function foundText(w: {
  finds_new?: number;
  top_find?: { title: string; price: string | null } | null;
}): string | null {
  const top = w.top_find;
  if (!top || !top.title || !((w.finds_new ?? 0) > 0)) return null;
  return top.price ? `Found: ${top.title} · ${top.price}` : `Found: ${top.title}`;
}

/** "Last told you: Tue" when the owner has had an update on it (a
 *  tell_owner(pursuit=…); 's words), else null. */
export function lastUpdateText(w: { last_update?: string | null }): string | null {
  const when = (w.last_update ?? "").trim();
  return when ? `Last told you: ${when}` : null;
}

/** Today's one line for a task, the board's in short: what waits on
 *  the owner leads, then a pause, else what is next (or how the looking goes) and
 *  when the owner last heard. */
export function boardLine(w: {
  status: string;
  checks: number;
  next_check_in: string | null;
  last_update?: string | null;
  next_step?: string | null;
  paused_until?: string | null;
  waiting_on_owner?: { question: string; since: string | null } | null;
}): string {
  if (w.waiting_on_owner?.question) {
    return w.waiting_on_owner.since
      ? `Waiting on you since ${w.waiting_on_owner.since}: ${w.waiting_on_owner.question}`
      : `Waiting on you: ${w.waiting_on_owner.question}`;
  }
  if (w.status === "paused") return w.paused_until ? `Paused until ${w.paused_until}` : "Paused";
  const looked = `Looked ${w.checks === 1 ? "once" : `${w.checks} times`}`;
  const first = w.next_step ? `Next: ${w.next_step}` : w.next_check_in ? `${looked}, next ${w.next_check_in}` : looked;
  const told = lastUpdateText(w);
  return told ? `${first} · ${told}` : first;
}
