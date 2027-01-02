// The Fuel card's view of /api/settings/fuel: what today cost on the Claude
// API, the credit left, and who spent it (the backend's services/llm_spend.py).
// The credit is tracked by Edward, not read from Anthropic, and the card says
// where the real balance is. Pure; pinned in __tests__/fuel.test.ts.

export interface FuelPayload {
  claude?: ClaudeSpendBlock | null;
}

export interface ClaudeSpendBlock {
  provider?: string;
  active?: boolean;
  day?: string;
  timezone?: string;
  spent_today_usd?: number;
  /** The day's cap (EDWARD_DAILY_SPEND_CAP_USD); null or 0 when there is none. */
  cap_usd?: number | null;
  background_stop_usd?: number;
  interactive_reserve_usd?: number;
  credit_left_usd?: number | null;
  credit_out?: boolean;
  state?: string; // ok | background_paused | own_work_paused | stopped | credit_out
  background_allowed?: boolean;
  background_reason?: string;
  by_purpose?: Record<string, { calls?: number; cost_usd?: number }>;
  credits?: {
    start_usd?: number;
    grant_usd?: number | null;
    renews_on?: string | null;
    remaining_usd?: number | null;
    days_left?: number | null;
    burn_per_day_usd?: number | null;
    note?: string;
  } | null;
  error?: string;
}

export type UsageTone = "ok" | "warn" | "bad" | "neutral";

export interface FuelSpender {
  label: string;
  cost: number;
  text: string;
}

export interface FuelDescription {
  tone: UsageTone;
  headline: string;
  spenders: FuelSpender[];
}

// Spend-ledger purposes are module paths (the caller that built the model),
// a mind wake's reason (mind:<reason>), the pulse, or, for a turn nothing
// else labelled, turn:<source>. The card says them in Edward's voice, never
// as an internal name.
const TURN_LABELS: Record<string, string> = {
  chat: "our chats",
  voice: "talking with you",
  // The household hub's voice: whoever is at the panel, not necessarily the
  // owner.
  hub_voice: "talking at the hub",
  heartbeat: "reading your messages",
  scheduled_event: "my scheduled jobs",
  worker: "my helpers",
  mind: "my wakes",
  pulse: "my screens",
  briefing: "my briefings",
  twilio: "texts to my number",
  widget: "your widget",
  // First person like the rest: a bare "Alexa" read as if it spent the week,
  // and "background work" as nobody's.
  alexa: "talking through Alexa",
  background: "my background work",
};

const SPENDER_LABELS: [string, string][] = [
  ["mind:", "my wakes"],
  ["routers.chat._astream_fresh_greeting", "my greetings"],
  ["routers.chat.greeting", "my greetings"],
  ["routers.chat", "our chats"],
  ["graph.", "our chats"],
  ["memory_service", "remembering"],
  ["entity_service", "noting names"],
  ["expression_service", "my screens"],
  ["reflection_service", "reflecting after chats"],
  ["deep_retrieval", "recalling"],
  ["dream.", "recalling"],
  ["search_tag_service", "tagging conversations"],
  ["heartbeat.", "reading your messages"],
  ["attachment_vision", "looking at photos"],
];

const words = (s: string) => s.replace(/_/g, " ").trim();

export function spenderLabel(purpose: string): string {
  const p = (purpose || "").trim();
  if (!p || p === "unknown") return "unlabelled";
  if (p === "pulse") return "my screens";
  if (p.startsWith("turn:")) {
    const source = p.slice("turn:".length);
    return TURN_LABELS[source] ?? words(source);
  }
  for (const [prefix, label] of SPENDER_LABELS) {
    if (p.startsWith(prefix)) return label;
  }
  return p.length > 40 ? `${p.slice(0, 39)}…` : p;
}

/** Today's dollars by label, largest first: purposes that read the same
 *  (every mind:<reason> is "my wakes") are one row with their costs added. */
function spendersByLabel(costs: ClaudeSpendBlock["by_purpose"]): FuelSpender[] {
  const rows = new Map<string, number>();
  for (const [purpose, g] of Object.entries(costs ?? {})) {
    const label = spenderLabel(purpose);
    rows.set(label, (rows.get(label) ?? 0) + (g.cost_usd ?? 0));
  }
  return Array.from(rows, ([label, cost]) => ({ label, cost, text: usd(cost) })).sort((a, b) => b.cost - a.cost);
}

/** "$10", "$12.50", "$3.40": a cap reads whole when it is. */
function capUsd(v: number): string {
  return Number.isInteger(v) ? `$${v}` : `$${v.toFixed(2)}`;
}

function usd(v: number): string {
  return `$${v.toFixed(2)}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-12-11" → "Dec 11" (a calendar date, no time zone involved). */
function shortDate(iso: string): string | null {
  const parts = iso.split("-");
  if (parts.length !== 3) return null;
  const month = MONTHS[Number(parts[1]) - 1];
  const day = Number(parts[2]);
  return month && Number.isFinite(day) ? `${month} ${day}` : null;
}

function creditsText(c: ClaudeSpendBlock["credits"]): string | null {
  if (!c || typeof c.remaining_usd !== "number") return null;
  if (c.remaining_usd <= 0) return "credits used up — check console.anthropic.com";
  const left = c.remaining_usd >= 10 ? `~$${Math.round(c.remaining_usd)}` : `~${usd(c.remaining_usd)}`;
  // A monthly grant, when one is set: what is left of it and when it renews.
  const renews = typeof c.renews_on === "string" ? shortDate(c.renews_on) : null;
  if (renews && typeof c.grant_usd === "number") {
    return `${left} of this month's ${capUsd(c.grant_usd)} left · renews ${renews}`;
  }
  const d = c.days_left;
  if (typeof d !== "number" || !Number.isFinite(d)) return `credits left ${left}`;
  if (d < 1) return `credits left ${left} (under a day)`;
  const n = Math.round(d);
  return `credits left ${left} (~${n} day${n === 1 ? "" : "s"})`;
}

/** How the money works, in his words: with the day's cap when there is one. */
export function howFuelWorks(c: ClaudeSpendBlock | null | undefined): string {
  const cap = typeof c?.cap_usd === "number" && c.cap_usd > 0 ? c.cap_usd : null;
  const reserve = typeof c?.interactive_reserve_usd === "number" && c.interactive_reserve_usd > 0 ? c.interactive_reserve_usd : null;
  const limit = cap
    ? `I can spend up to ${capUsd(cap)} a day. My background work stops first, then what I do on my own` +
      `${reserve ? `, and I keep ${capUsd(reserve)} past that for your own messages` : ""}. `
    : "There is no limit on what I spend in a day. ";
  return (
    "I run on the Claude API, paid per token. " +
    limit +
    "If the credit runs out I tell you, and the work I do on my own waits until it's back. " +
    "I track this from what each answer cost; console.anthropic.com has the real balance."
  );
}

export function describeFuel({ claude: c }: FuelPayload): FuelDescription {
  if (!c || c.error || typeof c.spent_today_usd !== "number") {
    return { tone: "neutral", headline: "I can't read today's spend right now", spenders: [] };
  }
  const credits = creditsText(c.credits);
  const left = c.credits?.remaining_usd;
  const out = c.state === "credit_out" || c.credit_out === true || (typeof left === "number" && left <= 0);
  const low = (typeof left === "number" && left < 20) || (!!c.state && c.state !== "ok" && !out);
  const cap = typeof c.cap_usd === "number" && c.cap_usd > 0 ? ` of ${capUsd(c.cap_usd)}` : "";
  return {
    tone: out ? "bad" : low ? "warn" : "ok",
    headline: `Spent today ${usd(c.spent_today_usd)}${cap}${credits ? ` · ${credits}` : ""}`,
    spenders: spendersByLabel(c.by_purpose).slice(0, 5),
  };
}
