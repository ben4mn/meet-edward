// Pure helpers for the counter rewrite: the calendar's grid, the grocery list's
// aisles, the night rule, kitchen timers. No React, no fetch — tested in
// __tests__/hubCounter.test.ts.

import type { ListItem } from "./types";

// ---- dates (local, never through toISOString: that is UTC) ----

export function isoDay(d: Date): string {
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

/** "2026-11-09" → a local Date at noon (noon keeps DST shifts off the date). */
export function fromIsoDay(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1, 12);
}

export function addDays(iso: string, n: number): string {
  const d = fromIsoDay(iso);
  d.setDate(d.getDate() + n);
  return isoDay(d);
}

/** The Sunday on or before this day. */
export function weekStart(iso: string): string {
  return addDays(iso, -fromIsoDay(iso).getDay());
}

/** Six Sunday-first weeks covering the month this day is in. */
export function monthGrid(iso: string): { first: string; days: string[]; month: number } {
  const d = fromIsoDay(iso);
  const month = d.getMonth();
  const first = weekStart(isoDay(new Date(d.getFullYear(), month, 1, 12)));
  return { first, days: Array.from({ length: 42 }, (_, i) => addDays(first, i)), month };
}

export function addMonths(iso: string, n: number): string {
  const d = fromIsoDay(iso);
  return isoDay(new Date(d.getFullYear(), d.getMonth() + n, 1, 12));
}

export function dayLabel(iso: string, today: string): string {
  if (iso === today) return "Today";
  if (iso === addDays(today, 1)) return "Tomorrow";
  return fromIsoDay(iso).toLocaleDateString([], { weekday: "long" });
}

// ---- groceries ----

export interface AisleGroup {
  aisle: string;
  items: ListItem[];
}

/** Open items by aisle, in the shop's walking order; ticked ones last, together. */
export function groupByAisle(items: ListItem[], aisles: string[]): { open: AisleGroup[]; done: ListItem[] } {
  const order = new Map(aisles.map((a, i) => [a, i]));
  const groups = new Map<string, ListItem[]>();
  const done: ListItem[] = [];
  for (const item of items) {
    if (item.done) {
      done.push(item);
      continue;
    }
    const aisle = item.aisle || "Other";
    groups.set(aisle, [...(groups.get(aisle) ?? []), item]);
  }
  const open = Array.from(groups.entries())
    .sort((a, b) => (order.get(a[0]) ?? 999) - (order.get(b[0]) ?? 999))
    .map(([aisle, list]) => ({ aisle, items: list }));
  return { open, done };
}

// ---- night ----

/** True inside [start, end) on a 24 h clock; a window may cross midnight. */
export function isNight(hour: number, start: number, end: number): boolean {
  if (start === end) return false;
  return start < end ? hour >= start && hour < end : hour >= start || hour < end;
}

// ---- timers (absolute end times, so a reload never loses the pasta) ----

export interface KitchenTimer {
  id: string;
  label: string;
  endsAt: number;
  /** How long it was set for, seconds: the ring's whole. */
  total?: number;
}

export const TIMER_STORE_KEY = "hub.timers";

export function fmtLeft(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function readTimers(raw: string | null): KitchenTimer[] {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (t): t is KitchenTimer => !!t && typeof t.id === "string" && typeof t.endsAt === "number",
    );
  } catch {
    return [];
  }
}

/** The timer that ends first and has not ended, if any. */
export function nextTimer(timers: KitchenTimer[], now: number): KitchenTimer | null {
  const running = timers.filter((t) => t.endsAt > now).sort((a, b) => a.endsAt - b.endsAt);
  return running[0] ?? null;
}

export function doneTimers(timers: KitchenTimer[], now: number): KitchenTimer[] {
  return timers.filter((t) => t.endsAt <= now);
}
