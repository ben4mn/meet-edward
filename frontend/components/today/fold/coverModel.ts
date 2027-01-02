// The Duo's cover (closed, ~466×678): every need the owner can act on with one
// thumb (— "12 more when you open up" hid a late dose or a held send behind the
// hinge). Pure, pinned in __tests__/todayFoldCover.test.ts.

import type { TodayNeed } from "../todayModel";

/** How many needs show as whole cards before the rest fold to one line. */
export const COVER_EXPANDED = 2;

export interface CoverNeed {
  need: TodayNeed;
  /** One line: the title, its time, the primary action. */
  compact: boolean;
}

/** Every live need, most urgent first (the feed's order): the first
 *  COVER_EXPANDED whole, the rest compact — except a held send, whose words
 *  are what the owner approves, and a question, whose choices are the card
 *  (2026-12-21): those are never folded. */
export function coverNeeds(live: readonly TodayNeed[]): CoverNeed[] {
  return live.map((need, i) => ({
    need,
    compact: i >= COVER_EXPANDED && !need.ask && need.kind !== "approval",
  }));
}

export type FoldSection = "needs" | "voice" | "working" | "did";

/** Which sections each Duo screen shows, in order (round 2: the cover
 *  showed only needs, and both screens dropped what he is working on). The
 *  cover is one column; the inner screen is what needs the owner on the left, what
 *  he is after and what he did on the right. An empty
 *  section is left out. Pure. */
export function foldSections(
  fold: "closed" | "open",
  has: { working: boolean; did: boolean },
): { main: FoldSection[]; left: FoldSection[]; right: FoldSection[] } {
  const mine: FoldSection[] = [...(has.working ? (["working"] as const) : []), ...(has.did ? (["did"] as const) : [])];
  if (fold === "closed") return { main: ["needs", "voice", ...mine], left: [], right: [] };
  return { main: [], left: ["needs"], right: mine };
}
