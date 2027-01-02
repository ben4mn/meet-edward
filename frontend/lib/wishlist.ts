// Pure logic for "Improving myself" (Settings → Work, slug `wishlist`).
//
// Edward's own backlog of changes to himself. He files, builds and ships
// them (backend/services/agents/), so the statuses move by themselves and
// nothing waits for the owner: he can ask for a change, put one first, or drop
// one. The panel only draws what this module decides: which section an
// item sits in, the order inside it, and the one-line meta under each
// title. Pinned in __tests__/wishlist.test.ts.

import { formatRelative } from "./time";

/** `planned` is from when the owner built them; it reads as next up. */
export type WishStatus = "open" | "planned" | "building" | "done" | "declined";
/** 1 is first in line. */
export type WishPriority = 1 | 2 | 3;
export type WishSource = "edward" | "owner";

export interface WishItem {
  id: string;
  title: string;
  why: string;
  detail: string | null;
  status: WishStatus;
  priority: WishPriority;
  source: WishSource;
  conversation_id: string | null;
  times_wanted: number;
  /** The newest pull request on it, once he built one. */
  pr_url?: string | null;
  created_at: string;
  updated_at: string;
}

/** A detail this long is folded behind a disclosure rather than pushing
 *  the next wish off the screen. */
export const DETAIL_FOLD_CHARS = 200;

export function foldsDetail(detail: string | null): boolean {
  if (!detail) return false;
  return detail.length > DETAIL_FOLD_CHARS || detail.split("\n").length > 3;
}

export type WishSectionId = "building" | "next" | "done" | "dropped";

export interface WishSection {
  id: WishSectionId;
  label: string;
  items: WishItem[];
  /** Folded sections start collapsed — the finished and the dropped. */
  folded: boolean;
}

const SECTIONS: { id: WishSectionId; label: string; statuses: WishStatus[]; folded: boolean }[] = [
  { id: "building", label: "Building now", statuses: ["building"], folded: false },
  { id: "next", label: "Next up", statuses: ["open", "planned"], folded: false },
  { id: "done", label: "Done", statuses: ["done"], folded: true },
  { id: "dropped", label: "Dropped", statuses: ["declined"], folded: true },
];

function updatedMs(i: WishItem): number {
  const t = Date.parse(i.updated_at);
  return Number.isFinite(t) ? t : 0;
}

/** What the owner put first, then the one he came back to most, then freshest. */
function byRank(a: WishItem, b: WishItem): number {
  return a.priority - b.priority || b.times_wanted - a.times_wanted || updatedMs(b) - updatedMs(a);
}

function byFreshness(a: WishItem, b: WishItem): number {
  return updatedMs(b) - updatedMs(a);
}

/** Sections as the work goes; empty ones are left out so the panel can
 *  show one empty state instead of four empty headings. */
export function groupWishes(items: readonly WishItem[]): WishSection[] {
  return SECTIONS.map((s) => ({
    id: s.id,
    label: s.label,
    folded: s.folded,
    items: items.filter((i) => s.statuses.includes(i.status)).sort(s.folded ? byFreshness : byRank),
  })).filter((s) => s.items.length > 0);
}

/** "wanted 3× · from a chat · 2d ago" */
export function describeWish(item: WishItem, now: Date = new Date()): string {
  const parts: string[] = [];
  if (item.source === "owner") parts.push("you asked");
  else parts.push(item.times_wanted > 1 ? `wanted ${item.times_wanted}×` : "wanted once");
  if (item.conversation_id) parts.push("from a chat");
  parts.push(formatRelative(item.updated_at, { now }));
  return parts.join(" · ");
}
