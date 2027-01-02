// Money. What's left of the month's Claude credit and when it renews, today, how
// long it lasts at this pace, a bar a day this grant period, and where it went
// in plain words. Pinned in __tests__/money.test.ts.
//
// Read from `GET /api/health/spend?days=30` → `claude` (llm_spend.claude_block
// plus routers/spend.py's `period`). Every
// field is optional: with no monthly grant set, the day's cap is what is left.

export type MoneyTone = "ok" | "warn" | "bad" | "neutral";

export interface MoneySpender {
  label: string;
  cost: number;
  share: number;
  text: string;
}

export interface MoneyBar {
  day: string;
  label: string;
  cost: number;
  isToday: boolean;
}

export interface MoneySummary {
  headline: string;
  renews: string | null;
  today: string | null;
  pace: string | null;
  warning: string | null;
  tone: MoneyTone;
  leftFraction: number | null;
  /** What `headline` and `leftFraction` measure: the month's credit, or today's cap. */
  scope: "credit" | "today";
  bars: MoneyBar[];
  periodTotal: string | null;
  today_spenders: MoneySpender[];
  period_spenders: MoneySpender[];
  /** The landing's line: "$159 left · $6.13 today · about 29 days". */
  glance: string;
}

type Obj = Record<string, unknown>;

const obj = (v: unknown): Obj => (v && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : {});
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);

export const usd = (v: number): string => `$${v.toFixed(2)}`;

/** "$159" from ten dollars up (rounded down: what is surely left), "$6.50" under. */
export function dollars(v: number): string {
  return v >= 10 ? `$${Math.floor(v).toLocaleString("en-US")}` : usd(v);
}

/** The ledger's spend labels as the owner would say them; unknown is background work. */
export function spenderLabel(purpose: string): string {
  const p = (purpose || "").trim().toLowerCase();
  if (p.includes("call") && !p.includes("recall")) return "Calls";
  if (p === "pulse" || p === "mind:surfaces" || p.startsWith("expression_service") || p.startsWith("widget") || p === "turn:pulse")
    return "The widget and screen";
  if (p.startsWith("ping:") || p === "turn:ping" || p === "turn:ping_owner") return "Pings";
  if (p === "turn:scheduled_event") return "Scheduled jobs";
  if (p.startsWith("mind:")) {
    const reason = p.slice(5);
    if (reason === "pursuit") return "Working on goals";
    if (reason === "nightly") return "Overnight thinking";
    if (["notice", "speak", "reply", "mention", "messages", "prep"].includes(reason)) return "Reading your messages";
    return "Thinking on my own";
  }
  if (p.startsWith("heartbeat") || p.startsWith("noticing") || p === "turn:heartbeat") return "Reading your messages";
  if (p.startsWith("turn:")) {
    const source = p.slice(5);
    if (source === "mind") return "Thinking on my own";
    if (["chat", "voice", "hub_voice", "twilio", "widget", "alexa", "push_reply", "chat_detached"].includes(source))
      return "Answering you";
    return "Background work";
  }
  if (p.startsWith("routers.chat") || p.startsWith("graph.")) return "Answering you";
  const remembering = ["memory_service", "entity_service", "recall_cache", "deep_retrieval", "reflection_service",
    "search_tag_service", "sleep", "commitment_service"];
  if (remembering.some((r) => p.startsWith(r))) return "Remembering";
  return "Background work";
}

/** Grouped by phrase, dearest first; past `limit`, one "Everything else". */
export function spenders(byPurpose: Record<string, number>, limit = 5): MoneySpender[] {
  const grouped = new Map<string, number>();
  for (const [purpose, cost] of Object.entries(byPurpose)) {
    if (!Number.isFinite(cost) || cost <= 0) continue;
    const label = spenderLabel(purpose);
    grouped.set(label, (grouped.get(label) ?? 0) + cost);
  }
  const sorted = Array.from(grouped.entries()).filter(([, c]) => c > 0.005).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (!sorted.length) return [];
  const total = sorted.reduce((s, [, c]) => s + c, 0);
  const rows = sorted.slice(0, limit).map(([label, cost]) => ({ label, cost, share: cost / total, text: usd(cost) }));
  const rest = sorted.slice(limit).reduce((s, [, c]) => s + c, 0);
  if (rest > 0.005) rows.push({ label: "Everything else", cost: rest, share: rest / total, text: usd(rest) });
  return rows;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-12-21" → "Dec 21" (a calendar day, no zone involved). */
export function shortDay(day: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  return m ? `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}` : day;
}

function dayToUTC(day: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  return m ? Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
}

function utcToDay(t: number): string {
  return new Date(t).toISOString().slice(0, 10);
}

/** The server's warning thresholds ($50, $20, $5) as a line. */
export function thresholdWarning(left: number | null): string | null {
  if (left === null || left <= 0) return null;
  if (left < 5) return "Under $5 left: when it runs out, I answer you on my backup model if I have one, and my other thinking waits";
  if (left < 20) return "Under $20 left this month";
  if (left < 50) return "Under $50 left this month";
  return null;
}

export function renewsLine(renewsOn: string | null, daysTo: number | null): string | null {
  if (!renewsOn) return null;
  const day = shortDay(renewsOn);
  if (daysTo === null) return `Renews ${day}`;
  if (daysTo <= 0) return "Renews today";
  if (daysTo === 1) return `Renews tomorrow · ${day}`;
  return `Renews ${day} · in ${daysTo} days`;
}

function costs(raw: unknown): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(obj(raw))) {
    const c = num(obj(v).cost_usd);
    if (c !== null) out[k] = c;
  }
  return out;
}

/** The `claude` block of the spend report → the screen; null when
 *  Claude is not what runs, on a read error, or no dollar figure at all. */
export function moneySummary(raw: unknown): MoneySummary | null {
  const c = obj(raw);
  const credits = obj(c.credits);
  const creditOut = credits.credit_out === true || c.credit_out === true || c.state === "credit_out";
  const spentToday = num(c.spent_today_usd);
  const remaining = creditOut ? 0 : (num(credits.remaining_usd) ?? num(c.credit_left_usd));
  const active = typeof c.active === "boolean" ? c.active
    : typeof c.provider === "string" ? c.provider === "anthropic"
    : spentToday !== null || remaining !== null;
  if (!active || str(c.error) || (remaining === null && spentToday === null)) return null;

  const grant = num(credits.grant_usd) ?? num(c.grant_usd);
  const total = grant === null ? null : grant + (num(credits.extra_usd) ?? 0);
  const daysTo = num(credits.days_to_renewal) ?? num(c.days_to_renewal);
  const daysLeft = creditOut ? 0 : num(credits.days_left);
  const burn = num(credits.burn_per_day_usd);

  let tone: MoneyTone = "neutral";
  let headline: string;
  const cap = num(c.cap_usd);
  const capLeft = remaining === null && cap !== null && cap > 0 && spentToday !== null ? Math.max(0, cap - spentToday) : null;
  if (remaining === null) {
    headline = capLeft !== null && cap !== null ? `${usd(capLeft)} of today's ${usd(cap)} left` : `${usd(spentToday ?? 0)} spent today`;
    if (capLeft !== null) tone = capLeft <= 0 ? "warn" : "ok";
  } else if (remaining <= 0 || creditOut) {
    headline = "I'm out of credit";
    tone = "bad";
  } else {
    headline = total !== null ? `${dollars(remaining)} of ${dollars(total)} left` : `${dollars(remaining)} left`;
    // No money limits, only warnings: amber under $20, red only when out.
    if (remaining < 20) tone = "warn";
  }
  const leftFraction =
    capLeft !== null && cap
      ? Math.min(1, capLeft / cap)
      : remaining !== null && total && total > 0
        ? Math.min(1, Math.max(0, remaining / total))
        : null;

  let pace: string | null = null;
  let paceDays: number | null = null;
  if (tone !== "bad" && daysLeft !== null && daysLeft > 0) {
    const n = Math.floor(daysLeft);
    paceDays = n;
    pace = n < 1 ? "Under a day at this pace" : `About ${n} day${n === 1 ? "" : "s"} at this pace`;
    if (burn !== null && burn > 0) pace += ` (${usd(burn)} a day)`;
    if (daysTo !== null) {
      if (daysLeft >= daysTo) {
        pace += " — past the renewal";
        if (tone === "neutral") tone = "ok";
      } else {
        // A fact, not an alarm: the colour follows only what's left.
        const short = Math.max(1, daysTo - n);
        pace += ` — ${short} day${short === 1 ? "" : "s"} short of the renewal`;
      }
    }
  }

  // A bar a day from the grant day (else two weeks back) to today.
  const byDay = new Map<string, number>();
  for (const d of Array.isArray(c.by_day) ? c.by_day : []) {
    const day = str(obj(d).day);
    if (day) byDay.set(day, (byDay.get(day) ?? 0) + (num(obj(d).cost_usd) ?? 0));
  }
  const lastDay = str(c.day) ?? (Array.from(byDay.keys()).sort().pop() ?? null);
  const periodStart = str(credits.period_start) ?? str(obj(c.period).start);
  const bars: MoneyBar[] = [];
  const end = lastDay ? dayToUTC(lastDay) : null;
  if (end !== null) {
    const ps = periodStart ? dayToUTC(periodStart) : null;
    const start = ps !== null && ps <= end ? ps : end - 13 * 86_400_000;
    for (let t = start; t <= end && bars.length < 62; t += 86_400_000) {
      const day = utcToDay(t);
      bars.push({ day, label: shortDay(day), cost: byDay.get(day) ?? 0, isToday: day === lastDay });
    }
  }
  const spentPeriod = num(credits.spent_usd);

  const renews = renewsLine(str(credits.renews_on) ?? str(c.renews_on), daysTo);
  const first: string[] = [];
  if (tone === "bad") first.push("I'm out of credit");
  else if (remaining !== null) first.push(`${dollars(remaining)} left`);
  if (spentToday !== null && tone !== "bad") first.push(remaining === null ? `${usd(spentToday)} spent today` : `${usd(spentToday)} today`);
  if (paceDays !== null) first.push(paceDays < 1 ? "under a day" : `about ${paceDays} day${paceDays === 1 ? "" : "s"}`);

  return {
    headline,
    renews,
    today: spentToday === null ? null : `${usd(spentToday)} today`,
    pace,
    warning: str(credits.warning) ?? str(c.warning) ?? thresholdWarning(remaining),
    tone,
    leftFraction,
    scope: remaining === null ? "today" : "credit",
    bars,
    periodTotal: spentPeriod !== null && periodStart ? `${usd(spentPeriod)} since ${shortDay(periodStart)}` : null,
    today_spenders: spenders(costs(c.by_purpose)),
    period_spenders: c.period ? spenders(costs(obj(c.period).by_purpose)) : [],
    glance: first.join(" · "),
  };
}
