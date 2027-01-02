// The Attention room's "Waiting on you", beyond held sends. The tab bar's pip
// and the landing's "1 waiting on you" count Today's needs (GET /api/mind/now's
// needs_waiting) — that day a reminder Edward had set — but the room the line
// opens listed only held sends and said "Nothing waiting on you". These rows are
// what the count refers to, each with its own Done. Pure, pinned in
// __tests__/waitingOnYou.test.tsx.

import { dismissAction, needDetail, needTitle, type TodayAction, type TodayNeed } from "@/components/today/todayModel";
import { formatRelative, type TimeOpts } from "@/lib/time";

export interface WaitingRow {
  id: string;
  title: string;
  detail: string;
  /** Where the card opens (its thread, the events list…); "" when none. */
  href: string;
  /** The Done that clears it on the server; null when it has none (it
   *  clears itself, like a dose once logged). */
  done: TodayAction | null;
}

/** Today's needs as rows. A held send is left out: HeldSends, right above,
 *  answers it in place (Send / Don't send), so it is never listed twice. */
export function waitingRows(needs: readonly TodayNeed[]): WaitingRow[] {
  return needs
    .filter((n) => n.kind !== "approval")
    .map((n) => ({
      id: n.id,
      title: needTitle(n),
      detail: needDetail(n),
      href: n.href && n.href.startsWith("/") ? n.href : "",
      done: dismissAction(n),
    }));
}

/** Cards past Today's caps ("and 3 more notes") — counted, not listed here. */
export function overflowCount(overflow: { [kind: string]: number } | { note: number; heartbeat: number } | null | undefined): number {
  if (!overflow) return 0;
  return Object.values(overflow).reduce((sum, v) => sum + (typeof v === "number" && v > 0 ? v : 0), 0);
}
