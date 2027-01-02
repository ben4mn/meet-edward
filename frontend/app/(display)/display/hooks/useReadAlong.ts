"use client";

// Paces his thinking for the lane (lib/readAlong.ts): one timer for the next
// line, re-armed after each; nothing loops. The first answer the page gets is
// shown whole; only what arrives while someone could be watching is paced.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { LINGER_MS, NOT_READING, openOn, readOn, type ReadState } from "../lib/readAlong";
import { readingOf, type ScreenLive } from "../lib/thinkingModel";

const useIsoLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

export interface ReadAlong {
  /** What the lane reads: the live answer, or without its new turn while the last one is still being read. */
  live: ScreenLive | null;
  waiting: ReadonlySet<string>;
  /** A finished turn whose last line only just came up. */
  linger: boolean;
}

export function useReadAlong(live: ScreenLive | null, nowMs: number): ReadAlong {
  const opened = useRef(!!live);
  const [state, setState] = useState<ReadState>(() => openOn(readingOf(live, nowMs)));
  const [tick, setTick] = useState(0);

  const reading = useMemo(() => readingOf(live, nowMs), [live, nowMs]);
  const without = useMemo(() => (live?.thinking ? { ...live, thinking: null } : live), [live]);
  const ending = useMemo(() => (live?.thinking ? readingOf(without, nowMs) : null), [live, without, nowMs]);

  useIsoLayoutEffect(() => {
    if (!live) return;
    if (!opened.current) {
      opened.current = true;
      setState(openOn(reading));
      return;
    }
    const step = readOn(state, reading, ending, Date.now());
    if (step.state !== state) setState(step.state);
    if (step.again === null) return;
    const id = window.setTimeout(() => setTick((n) => n + 1), step.again);
    return () => window.clearTimeout(id);
  }, [live, reading, ending, state, tick]);

  if (!live || !opened.current) return { live, waiting: NOT_READING.shown, linger: false };
  const holding = !!ending && state.handoverSince !== null && state.turn === ending.turn;
  const on = holding ? ending : reading;
  const shown = on && on.turn === state.turn ? state.shown : NOT_READING.shown;
  const waiting = new Set((on?.lines ?? []).filter((l) => !shown.has(l.key)).map((l) => l.key));
  const linger = !!on?.ended && (waiting.size > 0 || (state.lastAt > 0 && Date.now() - state.lastAt < LINGER_MS));
  return { live: holding ? without : live, waiting, linger };
}
