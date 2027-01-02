// Pure rules for the rows of the conversation list (the flow, lib/flow.ts):
// what may be deleted, the compact time, the swipe, the drag.

import type { Conversation } from "@/lib/api";
import { formatClock, parseIso } from "@/lib/time";
import { isMindAction, type ThoughtMeta } from "@/lib/thoughtEntry";

/**
 * Did this action reach someone? (2026-09-27 follow-ups.) `outward` is
 * true for any outward-tier action, and that tier includes leave_note and a
 * send held for the owner's approval — neither reached anyone, and "reached
 * out" on them blurs the one thing the journal is for: that it is obvious
 * when Edward chose to act on someone. Only `thought.reached`
 * (thought_journal.reached_someone) says it; an entry written before the
 * field comes back null — unknown, so no chip, never a guess from
 * `outward` (integration review, 2026-09-27).
 */
export function reachedOut(t: Pick<ThoughtMeta, "reached"> | null | undefined): boolean {
  return t?.reached === true;
}

// ---- rows (2026-09-26 chat chrome) ----------------------------------------

/** Edward's long-lived threads (the mind, the surfaces pulse, research):
 *  never offered for deletion. */
export const PROTECTED_IDS: ReadonlySet<string> = new Set([
  "edward-mind",
  "edward-surfaces",
  "edward-research",
  "edward-free-time",
]);

const PINNED_TITLE = /^edward[’']?s (surfaces|mind|research|free time)$/i;

/** Deleting loses nothing of Edward's: not his long-lived threads, not a
 *  journal entry (a wake that acted — the record of what he chose to do). */
export function canDelete(c: Conversation): boolean {
  if (PROTECTED_IDS.has(c.id)) return false;
  if (PINNED_TITLE.test((c.title || "").trim())) return false;
  return !isMindAction(c);
}

/** "«biscuit» meds" → the hits and the text between them, for a highlighted snippet. */
export function matchParts(s: string): { text: string; hit: boolean }[] {
  const out: { text: string; hit: boolean }[] = [];
  const re = /«([^»]*)»/g;
  let last = 0;
  for (let m = re.exec(s); m; m = re.exec(s)) {
    if (m.index > last) out.push({ text: s.slice(last, m.index), hit: false });
    if (m[1]) out.push({ text: m[1], hit: true });
    last = m.index + m[0].length;
  }
  if (last < s.length) out.push({ text: s.slice(last), hit: false });
  return out;
}

function resolveTz(tz?: string): string {
  if (tz) return tz;
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return "UTC";
  }
}

/** Days between two instants' calendar dates in `tz` (0 = same day). */
function dayDiff(d: Date, now: Date, tz: string): number {
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" });
  const day = (x: Date) => Date.parse(`${fmt.format(x)}T00:00:00Z`);
  return Math.round((day(now) - day(d)) / 86_400_000);
}

/** The row's compact time: "9:05 AM" · "Yesterday" · "Tue" · "Sep 3" · "Dec 24, 2025". */
export function rowTime(iso: string, now: Date = new Date(), tz?: string): string {
  const d = parseIso(iso);
  if (Number.isNaN(d.getTime())) return "";
  const zone = resolveTz(tz);
  const diff = dayDiff(d, now, zone);
  if (diff <= 0) return formatClock(iso, { tz: zone, now });
  if (diff === 1) return "Yesterday";
  if (diff < 7) return new Intl.DateTimeFormat("en-US", { timeZone: zone, weekday: "short" }).format(d);
  const year = new Intl.DateTimeFormat("en-US", { timeZone: zone, year: "numeric" });
  const sameYear = year.format(d) === year.format(now);
  return new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    month: "short",
    day: "numeric",
    year: sameYear ? undefined : "numeric",
  }).format(d);
}

// ---- gestures -------------------------------------------------------------

/** A full swipe runs at least this far past the open buttons… */
export const FULL_SWIPE_PAST_OPEN_PX = 24;
/** …and across this much of the row. */
export const FULL_SWIPE_ROW_FRACTION = 0.65;

/** Where a swiped row comes to rest (offset < 0 is left). The row opens to
 *  `actions` buttons of `actionWidth` each (on the phone: Rename and Delete
 *  since 2026-09-27 — rename used to be desktop-only). A long drag past
 *  them all is a full swipe: delete straight away.
 *
 *  How long: one action past the buttons, unless the row is measured
 *  (`rowWidth`). With two 88 px buttons that was 264 px, and a phone's
 *  drawer row is about 306 px with the screen's edge just left of it, so
 *  only a finger starting in the row's last ~50 px could reach it
 *  (2026-09-27 review). Measured, it is 65 % of the row but never within
 *  24 px of open (a swipe that overshoots opening is not a delete) and
 *  never further than before. */
export function swipeSettle(
  offsetX: number,
  velocityX: number,
  actionWidth: number,
  actions = 1,
  rowWidth?: number,
): "open" | "closed" | "delete" {
  const open = actionWidth * actions;
  const furthest = open + actionWidth;
  const full =
    rowWidth && rowWidth > 0
      ? Math.min(furthest, Math.max(open + FULL_SWIPE_PAST_OPEN_PX, FULL_SWIPE_ROW_FRACTION * rowWidth))
      : furthest;
  if (offsetX <= -full) return "delete";
  if (velocityX > 400) return "closed";
  if (velocityX < -400 || offsetX <= -open / 2) return "open";
  return "closed";
}

/** The history drawer closes on a drag left of a third of its width, or a flick. */
export function drawerDragCloses(offsetX: number, velocityX: number, width: number): boolean {
  if (offsetX >= 0 && velocityX >= 0) return false;
  return offsetX <= -width / 3 || velocityX < -500;
}
