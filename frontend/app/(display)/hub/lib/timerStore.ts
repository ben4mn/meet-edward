"use client";

// Kitchen timers, shared by every hub page.
//
// They used to live in the Timers page's own state, so a timer that ended
// while someone was looking at the grocery list ended in silence. Now one
// store backs the rail's chip, the dock that rings on any page, the video
// overlay's buttons and the Timers page itself. Still localStorage and
// absolute end times: a reload or the screensaver never loses the pasta.

import { useEffect, useSyncExternalStore } from "react";

import { TIMER_STORE_KEY, readTimers, type KitchenTimer } from "./counter";

let timers: KitchenTimer[] = [];
let hydrated = false;
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

function persist() {
  try {
    window.localStorage.setItem(TIMER_STORE_KEY, JSON.stringify(timers));
  } catch {
    /* private mode or a full store: the timer still runs until reload */
  }
}

function hydrate() {
  if (hydrated || typeof window === "undefined") return;
  hydrated = true;
  try {
    timers = readTimers(window.localStorage.getItem(TIMER_STORE_KEY));
  } catch {
    timers = [];
  }
  emit();
}

export function addTimer(label: string, seconds: number): void {
  hydrate();
  timers = [
    ...timers,
    { id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, label, endsAt: Date.now() + seconds * 1000, total: seconds },
  ];
  persist();
  emit();
}

/** More time on a running timer, or on one that is ringing (from now). */
export function extendTimer(id: string, seconds: number): void {
  const now = Date.now();
  timers = timers.map((t) =>
    t.id === id
      ? { ...t, endsAt: Math.max(t.endsAt, now) + seconds * 1000, total: (t.total ?? 0) + seconds }
      : t,
  );
  persist();
  emit();
}

export function removeTimer(id: string): void {
  timers = timers.filter((t) => t.id !== id);
  persist();
  emit();
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};
const EMPTY: KitchenTimer[] = [];

export function useTimers(): KitchenTimer[] {
  const value = useSyncExternalStore(subscribe, () => timers, () => EMPTY);
  useEffect(hydrate, []);
  return value;
}

/** Re-render twice a second while `active`, so countdowns move. */
export function useTick(active: boolean, ms = 500): number {
  const value = useSyncExternalStore(
    (l) => {
      if (!active) return () => {};
      const id = window.setInterval(l, ms);
      return () => window.clearInterval(id);
    },
    () => (active ? Math.floor(Date.now() / ms) : 0),
    () => 0,
  );
  return value;
}

let audio: AudioContext | null = null;

/** Three soft notes. Silent if the browser has had no gesture yet. */
export function chime(): void {
  try {
    const Ctx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    audio = audio ?? new Ctx();
    const ctx = audio;
    [880, 1108, 1318].forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.frequency.value = freq;
      const t = ctx.currentTime + i * 0.28;
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.exponentialRampToValueAtTime(0.3, t + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.9);
      osc.start(t);
      osc.stop(t + 1);
    });
  } catch {
    /* audio blocked: the dock still shows it */
  }
}
