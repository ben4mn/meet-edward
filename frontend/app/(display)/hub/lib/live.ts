// The kiosk's one poll and its clock. Pure; tested in __tests__/hubLive.test.ts.
//
// Before: the canvas asked /api/hub/canvas every 4 s on every page (21,600
// a day for a page almost never changed), home asked the board and the
// lists every 15 s and the messages every 10 s, the slideshow the messages
// and the calendar every minute. Now each beat is one GET /api/hub/live
// carrying what the page on screen shows, on a clock that slows when
// nobody is at the counter, slows again at night on the slideshow, and
// backs off while the backend does not answer.

export type HubView = "home" | "page" | "idle";

export type HubCommand =
  | { id: number; type: "go"; path: string }
  | { id: number; type: "timer"; label: string; seconds: number };

// ---- the screensaver ----

/** Photos whenever nobody is using it (design decision, 2026-12-30); home gives way after this long untouched. */
export const DEFAULT_SCREENSAVER_MINUTES = 2;
export const MAX_SCREENSAVER_MINUTES = 120;

/** ms until the slideshow takes over, or null for never (0 or less). */
export function screensaverAfterMs(minutes: unknown): number | null {
  const n = typeof minutes === "number" ? minutes : typeof minutes === "string" ? Number(minutes) : NaN;
  if (minutes === null || minutes === undefined || (typeof minutes === "string" && minutes.trim() === "") || !Number.isFinite(n)) {
    return DEFAULT_SCREENSAVER_MINUTES * 60_000;
  }
  if (n <= 0) return null;
  return Math.min(MAX_SCREENSAVER_MINUTES, Math.round(n)) * 60_000;
}

// ---- the clock ----

/** Someone touched the screen this recently: they are at the counter. */
export const AT_THE_COUNTER_MS = 120_000;
const NEAR_MS = 10_000;
const AWAY_MS = 30_000;
const NIGHT_MS = 60_000;
const BACKOFF_CAP_MS = 300_000;

export function liveIntervalMs(o: { view: HubView; sinceTouchMs: number; night: boolean; failures: number }): number {
  let base: number;
  if (o.view === "idle") base = o.night ? NIGHT_MS : AWAY_MS;
  else base = o.sinceTouchMs < AT_THE_COUNTER_MS ? NEAR_MS : AWAY_MS;
  if (o.failures > 0) base = Math.min(BACKOFF_CAP_MS, base * 2 ** Math.min(o.failures, 6));
  return base;
}

/** Polls in a day nobody touches the screen (the acceptance line: under 3,000). */
export function pollsPerDay(o: { view: HubView; nightHours: number }): number {
  const dayS = (24 - o.nightHours) * 3600;
  const nightS = o.nightHours * 3600;
  const iv = (night: boolean) => liveIntervalMs({ view: o.view, sinceTouchMs: Infinity, night, failures: 0 }) / 1000;
  return Math.round(dayS / iv(false) + nightS / iv(true));
}

// ---- the request ----

export function liveUrl(o: { view: HubView; after: number; start?: string; days?: number }): string {
  const q = new URLSearchParams({ after: String(o.after) });
  if (o.view === "home") q.set("parts", "home");
  else if (o.view === "idle") q.set("parts", "glance");
  if (o.view !== "page" && o.start) q.set("start", o.start);
  if (o.view === "home" && o.days) q.set("days", String(o.days));
  return `/api/hub/live?${q.toString()}`;
}

/** The commands not yet acted on, oldest first, and where the cursor ends. */
export function takeCommands(commands: HubCommand[] | undefined, cursor: number): { todo: HubCommand[]; cursor: number } {
  const todo = (commands ?? []).filter((c) => c.id > cursor).sort((a, b) => a.id - b.id);
  return { todo, cursor: todo.length ? todo[todo.length - 1].id : cursor };
}
