/** Reading along (2026-12-22) — pure, tested in __tests__/readAlong.test.ts.
 *
 * One model response can bring five thoughts at once, and the next wake can
 * start seconds after one ends. The lane brings his lines up one at a time,
 * each up long enough to read before the next takes its place, and a turn
 * that just ended finishes being read before a new one takes the lane. What
 * is paced is only when a real line appears: nothing is made up, the order is
 * his, and a page opened mid-turn shows everything so far at once.
 */

import type { Reading } from "./thinkingModel";

/** About 230 words a minute, plus a moment to find the line. */
export const READ_BASE_MS = 1_200;
export const READ_WORD_MS = 260;
export const READ_MIN_MS = 2_500;
export const READ_MAX_MS = 9_000;
/** More than this many waiting: each is up for less, so the lane catches up with him. */
export const BACKLOG = 3;
/** A finished turn keeps the lane from a new one at most this long. */
export const HANDOVER_MAX_MS = 15_000;
/** After the last line of a finished turn came up, it stays at least this long. */
export const LINGER_MS = 30_000;

export interface ReadState {
  turn: string | null;
  /** Lines (by key) already up. */
  shown: ReadonlySet<string>;
  /** When the newest line up has had its reading. */
  until: number;
  /** When it came up (0: the page opened on it). */
  lastAt: number;
  /** A newer turn has waited for this one since then. */
  handoverSince: number | null;
}

export const NOT_READING: ReadState = { turn: null, shown: new Set(), until: 0, lastAt: 0, handoverSince: null };

export function readMs(text: string, waiting: number): number {
  const words = text.trim().split(/\s+/).filter(Boolean).length;
  const full = Math.min(READ_MAX_MS, Math.max(READ_MIN_MS, READ_BASE_MS + words * READ_WORD_MS));
  return waiting > BACKLOG ? Math.max(READ_MIN_MS, Math.round(full / (waiting - BACKLOG + 1))) : full;
}

/** The page opened on this: all of it is up. */
export function openOn(reading: Reading | null): ReadState {
  return reading ? { ...NOT_READING, turn: reading.turn, shown: new Set(reading.lines.map((l) => l.key)) } : NOT_READING;
}

/**
 * One step: what is up now, and when to look again (null: when something new
 * arrives). `ending`: the turn being read, if it has ended and a newer one runs.
 */
export function readOn(
  state: ReadState,
  reading: Reading | null,
  ending: Reading | null,
  now: number,
): { state: ReadState; again: number | null } {
  if (!reading) return { state, again: null };
  let s = state;
  let r = reading;
  if (s.turn !== reading.turn) {
    const since = s.handoverSince ?? now;
    const unread = ending && ending.turn === s.turn ? ending.lines.some((l) => !s.shown.has(l.key)) || now < s.until : false;
    if (ending && unread && now - since < HANDOVER_MAX_MS) {
      r = ending;
      if (s.handoverSince === null) s = { ...s, handoverSince: since };
    } else {
      s = { ...NOT_READING, turn: reading.turn };
    }
  }
  const waiting = r.lines.filter((l) => !s.shown.has(l.key));
  if (waiting.length && now >= s.until) {
    const next = waiting.shift()!;
    s = { ...s, shown: new Set([...Array.from(s.shown), next.key]), lastAt: now, until: now + readMs(next.text, waiting.length) };
  }
  const handing = s.turn !== reading.turn;
  return { state: s, again: waiting.length || handing ? Math.max(50, s.until - now) : null };
}
