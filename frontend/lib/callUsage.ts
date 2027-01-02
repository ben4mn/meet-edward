// Edward's calling credits in plain words. The Calls panel leads with it and the
// Work room's Calls row carries `oneLine`. Reads `GET /api/calls/usage`; every
// field may be null. Pure — no React — so it runs under node --test
// (__tests__/callUsage.test.ts).

import { parseIso, type TimeOpts } from "./time";

export interface CallUsage {
  credits_used: number | null;
  credits_limit: number | null;
  credits_left: number | null;
  resets_at: string | null;
  calls_this_month: number;
  minutes_this_month: number;
  spent_usd_this_month: number;
  avg_cost_per_min_usd: number | null;
  est_minutes_left: number | null;
  twilio_balance_usd: number | null;
  error: string | null;
}

export type UsageState = "ok" | "low" | "unknown";

export interface UsageView {
  state: UsageState;
  headline: string;
  /** How much is left, 0..1; null when there is no limit to measure against. */
  meter: { fraction: number } | null;
  renews: string | null;
  month: string;
  phoneLine: string | null;
  /** The Work room's Calls row. */
  oneLine: string;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

export function normaliseUsage(raw: Partial<CallUsage> | null | undefined): CallUsage {
  const r = (raw ?? {}) as Record<string, unknown>;
  const used = num(r.credits_used);
  const limit = num(r.credits_limit);
  let left = num(r.credits_left);
  if (left === null && used !== null && limit !== null) left = Math.max(0, limit - used);
  const err = r.error;
  return {
    credits_used: used,
    credits_limit: limit,
    credits_left: left,
    resets_at: typeof r.resets_at === "string" && r.resets_at ? r.resets_at : null,
    calls_this_month: num(r.calls_this_month) ?? 0,
    minutes_this_month: num(r.minutes_this_month) ?? 0,
    spent_usd_this_month: num(r.spent_usd_this_month) ?? 0,
    avg_cost_per_min_usd: num(r.avg_cost_per_min_usd),
    est_minutes_left: num(r.est_minutes_left),
    twilio_balance_usd: num(r.twilio_balance_usd),
    error: err == null || err === "" ? null : String(err),
  };
}

/** "7 minutes", "45 minutes", "140 minutes", "under a minute". */
export function minutesWords(m: number): string {
  if (m < 1) return "under a minute";
  const n = m < 10 ? Math.round(m) : m < 100 ? Math.round(m / 5) * 5 : Math.round(m / 10) * 10;
  return n === 1 ? "1 minute" : `${n} minutes`;
}

const LOW_FRACTION = 0.15;
const LOW_MINUTES = 10;
const count = (n: number) => Math.round(n).toLocaleString("en-US");
const usd = (n: number) => `$${n.toFixed(2)}`;

function resolveTz(tz?: string): string {
  if (tz) return tz;
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** "Jan 11" in the owner's zone; null for a missing or bad stamp. */
function dayWords(iso: string | null, opts: TimeOpts): string | null {
  if (!iso) return null;
  const d = parseIso(iso);
  if (Number.isNaN(d.getTime())) return null;
  return new Intl.DateTimeFormat("en-US", { timeZone: resolveTz(opts.tz), month: "short", day: "numeric" }).format(d);
}

function monthWords(u: CallUsage): string {
  if (u.calls_this_month <= 0) return "No calls yet this month";
  const parts = [
    u.calls_this_month === 1 ? "1 call" : `${count(u.calls_this_month)} calls`,
    `${Math.max(u.minutes_this_month > 0 ? 1 : 0, Math.round(u.minutes_this_month))} min`,
    usd(u.spent_usd_this_month),
  ];
  if (u.avg_cost_per_min_usd !== null) parts.push(`about ${usd(u.avg_cost_per_min_usd)} a minute`);
  return parts.join(" · ");
}

export function usageView(u: CallUsage, opts: TimeOpts = {}): UsageView {
  const fraction =
    u.credits_left !== null && u.credits_limit !== null && u.credits_limit > 0
      ? Math.min(1, Math.max(0, u.credits_left / u.credits_limit))
      : null;
  const minutes = u.est_minutes_left;
  const day = dayWords(u.resets_at, opts);
  const renews = day ? `Renews ${day}` : null;
  const month = monthWords(u);
  const phoneLine = u.twilio_balance_usd !== null ? `${usd(u.twilio_balance_usd)} on the phone line` : null;
  const meter = fraction !== null ? { fraction } : null;
  const withDay = (s: string) => (day ? `${s} · renews ${day}` : s);

  const known = minutes !== null || u.credits_left !== null;
  if (!known) {
    const cant = "I can't see my calling credits right now";
    return { state: "unknown", headline: cant, meter: null, renews: null, month, phoneLine, oneLine: cant };
  }

  const out = (minutes !== null && minutes <= 0) || (minutes === null && u.credits_left !== null && u.credits_left <= 0);
  const low = out || (minutes !== null && minutes < LOW_MINUTES) || (fraction !== null && fraction < LOW_FRACTION);
  const state: UsageState = low ? "low" : "ok";

  if (out) {
    const headline = "I'm out of calling for this month";
    return { state, headline, meter, renews, month, phoneLine, oneLine: withDay("Out of calling") };
  }
  if (minutes !== null) {
    const words = minutesWords(minutes);
    return {
      state,
      headline: `About ${words} of calling left this month`,
      meter,
      renews,
      month,
      phoneLine,
      oneLine: withDay(`About ${words} left`),
    };
  }
  const left = count(u.credits_left as number);
  const of = u.credits_limit !== null ? `${left} of ${count(u.credits_limit)}` : left;
  return {
    state,
    headline: `${of} calling credits left`,
    meter,
    renews,
    month,
    phoneLine,
    oneLine: withDay(`${of} credits left`),
  };
}
