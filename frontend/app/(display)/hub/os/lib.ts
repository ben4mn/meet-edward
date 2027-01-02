// Small shared pieces of the kitchen OS: the photo behind home, the drawing
// left on the frame, the weather's shape and its words. The pure parts are
// tested in __tests__/hubOs.test.ts.

import { useEffect, useSyncExternalStore } from "react";

import type { AppId } from "./HubOS";
import { addDays, fromIsoDay, monthGrid, weekStart } from "../lib/counter";

const PHOTO_KEY = "hub.lastPhoto";
const DOODLE_KEY = "hub.doodle";

/** The photo on the frame, so home opens over the picture you just touched. */
export function rememberPhoto(url: string): void {
  try {
    window.sessionStorage.setItem(PHOTO_KEY, url);
  } catch {
    /* home falls back to a plain ground */
  }
}

export function lastPhoto(): string | null {
  try {
    return window.sessionStorage.getItem(PHOTO_KEY);
  } catch {
    return null;
  }
}

/**
 * A blurred copy made once at 32 px and stretched. A CSS blur over a full
 * screen costs the Pi a filter on every frame; this costs one drawImage.
 */
export function softened(url: string): Promise<string | null> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onerror = () => resolve(null);
    img.onload = () => {
      try {
        const c = document.createElement("canvas");
        c.width = 32;
        c.height = 18;
        const k = Math.max(32 / img.width, 18 / img.height);
        c.getContext("2d")?.drawImage(img, (32 - img.width * k) / 2, (18 - img.height * k) / 2, img.width * k, img.height * k);
        resolve(c.toDataURL("image/png"));
      } catch {
        resolve(null);
      }
    };
    img.src = url;
  });
}

// ---- the drawing on the frame ----

let doodle: string | null = null;
let read = false;
const listeners = new Set<() => void>();

export function setDoodle(next: string | null): void {
  read = true;
  doodle = next;
  try {
    if (next) window.localStorage.setItem(DOODLE_KEY, next);
    else window.localStorage.removeItem(DOODLE_KEY);
  } catch {
    /* it stays up until the next reload */
  }
  listeners.forEach((l) => l());
}

export function useDoodle(): string | null {
  const value = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => doodle,
    () => null,
  );
  useEffect(() => {
    if (read) return;
    read = true;
    try {
      doodle = window.localStorage.getItem(DOODLE_KEY);
    } catch {
      doodle = null;
    }
    listeners.forEach((l) => l());
  }, []);
  return value;
}

// ---- home's calendar ----

/**
 * This month opens on this week and looks five weeks ahead: on the 30th, a
 * plain month is four rows of days that are over. Another month is itself,
 * with a sixth week only when it reaches one.
 */
export function homeGrid(anchor: string, today: string): { first: string; days: string[]; month: number; rolling: boolean } {
  const grid = monthGrid(anchor);
  if (anchor.slice(0, 7) === today.slice(0, 7)) {
    const first = weekStart(today);
    return { first, days: Array.from({ length: 35 }, (_, i) => addDays(first, i)), month: grid.month, rolling: true };
  }
  const weeks = fromIsoDay(grid.days[35]).getMonth() === grid.month ? 42 : 35;
  return { ...grid, days: grid.days.slice(0, weeks), rolling: false };
}

// ---- which app an address or a command means ----

/** The apps `?app=` can name (services/hub_command_service.py sends these). */
const APP_WORDS: Record<string, AppId> = {
  calendar: "calendar", clock: "clock", timers: "timers", youtube: "youtube", weather: "weather", photos: "photos",
  groceries: "groceries", draw: "draw", edward: "edward", settings: "settings",
};

export function appFrom(word: string | null | undefined): AppId | null {
  return (word && Object.hasOwn(APP_WORDS, word) && APP_WORDS[word]) || null;
}

// ---- timers ----

/** A timer's name beside its countdown; "5 min 4:59" says it twice. */
export function timerName(label: string): string {
  return /^\d+ min$/.test(label) ? "" : `${label} `;
}

/** Minutes for a point on the dial: 12 o'clock is 0, clockwise to 60. */
export function dialMinutes(dx: number, dy: number, last: number): number {
  const turn = (Math.atan2(dx, -dy) / (2 * Math.PI) + 1) % 1;
  const m = Math.round(turn * 60);
  // Crossing the top stops at the end it came from; it never wraps an hour to nothing.
  if (last >= 45 && m <= 15) return 60;
  if (last <= 15 && m >= 45) return 1;
  return Math.max(1, m);
}

// ---- weather (GET /api/hub/weather; WMO codes, as Open-Meteo gives them) ----

export type Sky = "sun" | "part" | "cloud" | "fog" | "rain" | "snow" | "storm";

export interface HubWeather {
  place: string;
  now: { temp: number; feels: number; code: number; day: boolean };
  hours: { at: string; temp: number; code: number; day: boolean }[];
  days: { date: string; high: number; low: number; code: number; wet: number }[];
}

export function skyFor(code: number): Sky {
  if (code <= 1) return "sun";
  if (code === 2) return "part";
  if (code === 3) return "cloud";
  if (code === 45 || code === 48) return "fog";
  if (code >= 95) return "storm";
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return "snow";
  return "rain";
}

export const SKY_WORD: Record<Sky, string> = {
  sun: "Clear", part: "Some clouds", cloud: "Cloudy", fog: "Foggy", rain: "Rain", snow: "Snow", storm: "Storms",
};
