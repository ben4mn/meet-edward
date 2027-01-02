// "While you were away" ): after a few hours away, one sentence of what he did
// meanwhile, from What I did's acted rows (kind "action", each a journal entry),
// every clause a link to its thread. Shown on the first open after the gap, then
// gone — the last visit is stamped as Today opens. Nothing when he did nothing:
// never "I did nothing".

import { useEffect, useState } from "react";
import type { TodayDid } from "./todayModel";
import { pushedAsHeadsUp } from "./actWords";

export const AWAY_MIN_MS = 3 * 3_600_000;
export const AWAY_MAX_CLAUSES = 3;
export const lastVisitKey = "edward.today.lastVisit";

export interface AwayClause {
  text: string;
  href: string;
}
export interface AwayLineView {
  lead: string;
  clauses: AwayClause[];
  more: number;
}

function lowerFirst(s: string): string {
  // "Drafted a reply" → "drafted a reply", but keep "I", "Jordan", "iMessage".
  if (/^[A-Z][a-z]/.test(s) && !/^I\b/.test(s)) return s[0].toLowerCase() + s.slice(1);
  return s;
}

export function awayLine(input: { did: readonly TodayDid[]; lastVisitMs: number | null; nowMs: number }): AwayLineView | null {
  const { did, lastVisitMs, nowMs } = input;
  if (lastVisitMs == null || !Number.isFinite(lastVisitMs) || nowMs - lastVisitMs < AWAY_MIN_MS) return null;
  const acts = did
    .filter((d) => d.kind === "action" && d.title.trim())
    .map((d) => ({ d, at: Date.parse(d.at) }))
    .filter(({ at }) => Number.isFinite(at) && at > lastVisitMs && at <= nowMs + 60_000)
    .sort((a, b) => b.at - a.at);
  if (!acts.length) return null;
  const clauses = acts.slice(0, AWAY_MAX_CLAUSES).map(({ d }) => ({
    text: lowerFirst((pushedAsHeadsUp(d.title) ?? d.title).trim().replace(/[.!]+$/, "")),
    href: d.href,
  }));
  return { lead: "While you were away I", clauses, more: Math.max(0, acts.length - AWAY_MAX_CLAUSES) };
}

function readLastVisit(): number | null {
  try {
    const v = Number(window.localStorage.getItem(lastVisitKey));
    return Number.isFinite(v) && v > 0 ? v : null;
  } catch {
    return null;
  }
}

function stampVisit(): void {
  try {
    window.localStorage.setItem(lastVisitKey, String(Date.now()));
  } catch {
    // private mode: no sentence next time, nothing else lost
  }
}

// Read once per page load: the Duo's fold swap remounts the hero, and a
// second mount must not read the stamp the first one just wrote.
let pageLoadLastVisit: number | null | undefined;

/** Tests only. */
export function _resetLastVisit(): void {
  pageLoadLastVisit = undefined;
}

/** The last visit as Today first opened in this page load, stamped now and
 *  whenever the page is hidden, so the sentence shows only on the first open
 *  after a gap. */
export function useLastVisit(): number | null {
  const [last, setLast] = useState<number | null>(null);
  useEffect(() => {
    if (pageLoadLastVisit === undefined) pageLoadLastVisit = readLastVisit();
    setLast(pageLoadLastVisit);
    stampVisit();
    // The installed app is often resumed, not reloaded: coming back to the
    // page is a new visit too — the stamp written when it was hidden is the last.
    const onHide = () => {
      if (document.visibilityState === "hidden") stampVisit();
      else if (document.visibilityState === "visible") {
        pageLoadLastVisit = readLastVisit();
        setLast(pageLoadLastVisit);
        stampVisit();
      }
    };
    document.addEventListener("visibilitychange", onHide);
    return () => document.removeEventListener("visibilitychange", onHide);
  }, []);
  return last;
}
