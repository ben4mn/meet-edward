// What Edward is working on over days, in plain words. The Work room's "Working
// on" panel reads `GET /api/pursuits` and `GET /api/pursuits/{id}` (backend
// `pursuit_service.public`): how often he looks, when he looked and looks next,
// what it has cost, what he found (a listing, its price against the market, why
// it is good) and his own stamped log. The owner-facing words never say
// "pursuit", "cadence" or "check". Pure — no React — so it runs under node
// --test (__tests__/pursuits.test.ts).

import { getOwnerName } from "./owner";
import { normaliseQuestion, type Question } from "./questions";
import { formatClock, formatDateTime, parseIso, type TimeOpts } from "./time";
import type { Tone } from "@/components/ui/primitives";

export type FindState = "new" | "told" | "dismissed" | "gone";

export interface Find {
  /** Stable id; passed back in `PATCH {find: {key, state}}`. */
  key: string;
  title: string;
  price: string | null;
  price_usd: number | null;
  market: string | null;
  market_usd: number | null;
  /** http(s) only, else null. */
  url: string | null;
  image: string | null;
  source: string | null;
  /** His words: why it is good. */
  why: string | null;
  state: FindState;
  first_seen: string | null;
  updated: string | null;
}

export interface Counterparty {
  name: string;
  channel: string | null;
  state: string;
  offer: string | null;
  note: string | null;
  updated: string | null;
}

export interface Pursuit {
  id: string;
  title: string;
  goal: string;
  mine: boolean;
  status: string;
  checks: number;
  last_note: string | null;
  last_check_ago: string | null;
  next_check_in: string | null;
  spent_usd: number;
  budget_usd: number;
  result: string | null;
  created_by: string;
  cadence_seconds: number;
  notes: string[];
  deadline: string | null;
  next_check_at: string | null;
  last_check_at: string | null;
  created_at: string | null;
  closed_at: string | null;
  watch: Record<string, unknown> | null;
  sources: string[];
  counterparties: Counterparty[];
  ceiling_usd: number | null;
  terms: string | null;
  jobs: string[];
  finds: Find[];
  finds_new: number;
  top_find: Find | null;
  /** The one question that waits on the owner, or null. */
  waiting_on_owner: WaitingOnOwner | null;
  /** When the owner last had an update ("Tue") and what it said. */
  last_update: string | null;
  last_told: string | null;
  /** what he does next, one line he sets with a note. */
  next_step: string | null;
  /** "Mon 4 Jan" while paused with an end. */
  paused_until: string | null;
  /** where the owner asked — a link only for one of his chats. */
  asked_in: AskedIn | null;
  /** What a Stop ended with it (2026-12-21); only on the answer to one. */
  ended: Ended | null;
}

/** One thing that hung off a task: his planned look, a reminder, a call… */
export interface EndedItem {
  kind: string;
  id: string;
  what: string;
  when: string | null;
  why: string | null;
}

export interface Ended {
  stopped: EndedItem[];
  /** What could not be taken back (a call on the line). */
  still: EndedItem[];
  /** Looks like it belongs, nothing ties it: left alone. */
  related: EndedItem[];
}

export interface AskedIn {
  label: string;
  link: string | null;
}

/** The question as its card has it (lib/questions.ts), and since when. */
export interface WaitingOnOwner extends Question {
  /** "today", "yesterday", "Tue", "14 Dec" — in the owner's zone (the server's). */
  since: string | null;
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown): string => (typeof v === "string" ? v : v == null ? "" : String(v));
const strOrNull = (v: unknown): string | null => {
  const s = typeof v === "string" ? v.trim() : "";
  return s ? s : null;
};
const num = (v: unknown, fallback = 0): number => (typeof v === "number" && Number.isFinite(v) ? v : fallback);
const numOrNull = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const FIND_STATES: ReadonlySet<string> = new Set(["new", "told", "dismissed", "gone"]);

/** A link the owner may open: http(s) only. */
export function safeHttp(v: unknown): string | null {
  const s = typeof v === "string" ? v.trim() : "";
  return /^https?:\/\/\S+$/i.test(s) ? s : null;
}

export function normaliseFind(raw: unknown): Find {
  const r = isObj(raw) ? raw : {};
  const state = str(r.state);
  const title = str(r.title).trim();
  return {
    key: str(r.key) || safeHttp(r.url) || title,
    title,
    price: strOrNull(r.price),
    price_usd: numOrNull(r.price_usd),
    market: strOrNull(r.market),
    market_usd: numOrNull(r.market_usd),
    url: safeHttp(r.url),
    image: safeHttp(r.image),
    source: strOrNull(r.source),
    why: strOrNull(r.why),
    state: (FIND_STATES.has(state) ? state : "new") as FindState,
    first_seen: strOrNull(r.first_seen),
    updated: strOrNull(r.updated),
  };
}

function normaliseCounterparty(raw: Record<string, unknown>): Counterparty {
  return {
    name: str(raw.name).trim(),
    channel: strOrNull(raw.channel),
    state: str(raw.state) || "contacted",
    offer: strOrNull(raw.offer),
    note: strOrNull(raw.note),
    updated: strOrNull(raw.updated),
  };
}

/** A pursuit from the API with every field present, so the view never reads undefined. */
export function normalisePursuit(raw: unknown): Pursuit {
  const r = isObj(raw) ? raw : {};
  const finds = Array.isArray(r.finds) ? r.finds.filter(isObj).map(normaliseFind) : [];
  return {
    id: str(r.id),
    title: str(r.title).trim(),
    goal: str(r.goal).trim(),
    mine: r.mine === true || r.owner === "edward",
    status: str(r.status) || "active",
    checks: num(r.checks),
    last_note: strOrNull(r.last_note),
    last_check_ago: strOrNull(r.last_check_ago),
    next_check_in: strOrNull(r.next_check_in),
    spent_usd: num(r.spent_usd),
    budget_usd: num(r.budget_usd),
    result: strOrNull(r.result),
    created_by: str(r.created_by) || "owner",
    cadence_seconds: num(r.cadence_seconds),
    notes: Array.isArray(r.notes) ? r.notes.map(str).filter(Boolean) : [],
    deadline: strOrNull(r.deadline),
    next_check_at: strOrNull(r.next_check_at),
    last_check_at: strOrNull(r.last_check_at),
    created_at: strOrNull(r.created_at),
    closed_at: strOrNull(r.closed_at),
    watch: isObj(r.watch) ? r.watch : null,
    sources: Array.isArray(r.sources) ? r.sources.map(str).filter(Boolean) : [],
    counterparties: Array.isArray(r.counterparties)
      ? r.counterparties.filter(isObj).map(normaliseCounterparty).filter((c) => c.name)
      : [],
    ceiling_usd: numOrNull(r.ceiling_usd),
    terms: strOrNull(r.terms),
    jobs: Array.isArray(r.jobs) ? r.jobs.map(str).filter(Boolean) : [],
    finds,
    finds_new: num(r.finds_new),
    top_find: isObj(r.top_find) ? normaliseFind(r.top_find) : null,
    waiting_on_owner: normaliseWaiting(r.waiting_on_owner, str(r.id)),
    last_update: strOrNull(r.last_update),
    last_told: strOrNull(r.last_told),
    next_step: strOrNull(r.next_step),
    paused_until: strOrNull(r.paused_until),
    asked_in: normaliseAskedIn(r.asked_in),
    ended: normaliseEnded(r),
  };
}

/** What the answer to a Stop says ended, or null when it is not one. */
export function normaliseEnded(raw: unknown): Ended | null {
  if (!isObj(raw) || !Array.isArray(raw.stopped)) return null;
  const items = (v: unknown): EndedItem[] =>
    (Array.isArray(v) ? v.filter(isObj) : [])
      .map((i) => ({ kind: str(i.kind), id: str(i.id), what: str(i.what).trim(), when: strOrNull(i.when), why: strOrNull(i.why) }))
      .filter((i) => i.what || i.id);
  return { stopped: items(raw.stopped), still: items(raw.still), related: items(raw.related) };
}

const ENDED_KIND: Record<string, string> = {
  task: "Task",
  wake: "Planned look",
  reminder: "Reminder",
  event: "Planned task",
  job: "Script",
  call: "Call",
  session: "Coding session",
  long_job: "Long job",
  promise: "Promise",
  intention: "Something I meant to do",
  question: "My question to you",
};

/** "Planned look, 4:00 pm: ring Sam again (…)". */
export function endedLine(i: EndedItem, opts: TimeOpts = {}): string {
  const at = i.when ? stampWords(i.when.replace("T", " "), opts) : null;
  const owner = getOwnerName();
  const words = owner ? i.why?.replace(`${owner}'s own`, "yours") : i.why;
  const why = words ? ` (${words})` : "";
  return `${ENDED_KIND[i.kind] ?? "Something"}${at ? `, ${at}` : ""}: ${i.what}${why}`;
}

function normaliseAskedIn(raw: unknown): AskedIn | null {
  if (!isObj(raw)) return null;
  const label = str(raw.label).trim();
  if (!label) return null;
  const link = strOrNull(raw.link);
  // Only a thread of the app's own (`/chat?c=…`) is linked.
  return { label, link: link && link.startsWith("/chat?") ? link : null };
}

/** "Last told you: Tue — <what it said>", or null when the owner never had an update. */
export function lastToldWords(p: Pick<Pursuit, "last_update" | "last_told">): string | null {
  if (!p.last_update) return null;
  return p.last_told ? `Last told you: ${p.last_update} — ${p.last_told}` : `Last told you: ${p.last_update}`;
}

/** "Next: …" while it runs, else null. */
export function nextWords(p: Pick<Pursuit, "next_step" | "status">): string | null {
  return p.next_step && OPEN_STATUSES.has(p.status) ? `Next: ${p.next_step}` : null;
}

/** "Paused until Mon 4 Jan", "Paused" with no end, else null. */
export function pausedWords(p: Pick<Pursuit, "paused_until" | "status">): string | null {
  if (p.status !== "paused") return null;
  return p.paused_until ? `Paused until ${p.paused_until}` : "Paused";
}

/** "You asked in chat “Fence”" — the backend's label is the pack's ("his self-chat"). */
export function askedInWords(p: Pick<Pursuit, "asked_in">): string | null {
  if (!p.asked_in) return null;
  return `You asked in ${p.asked_in.label.replace(/^his /, "your ")}`;
}

/** "Waiting on you since Wed: <question>" — a row's one line for what waits on the owner. */
export function waitingLine(p: Pick<Pursuit, "waiting_on_owner" | "status">): string | null {
  const words = waitingWords(p);
  return words && p.waiting_on_owner ? `${words}: ${p.waiting_on_owner.question}` : null;
}

function closedTime(p: Pick<Pursuit, "closed_at">): number {
  const t = p.closed_at ? parseIso(p.closed_at).getTime() : NaN;
  return Number.isNaN(t) ? 0 : t;
}

/** The board's groups: the owner's open tasks, Edward's own, and what is finished, newest first. */
export function groupPursuits(list: Pursuit[]): { forYou: Pursuit[]; forMe: Pursuit[]; finished: Pursuit[] } {
  const open = list.filter(isOpen);
  return {
    forYou: open.filter((p) => !p.mine),
    forMe: open.filter((p) => p.mine),
    finished: list.filter((p) => !isOpen(p)).sort((a, b) => closedTime(b) - closedTime(a)),
  };
}

function normaliseWaiting(raw: unknown, taskId: string): WaitingOnOwner | null {
  if (!isObj(raw)) return null;
  // A question from before it had an id is named by its task.
  const asked = normaliseQuestion({ ...raw, id: raw.id || `task:${taskId}` });
  return asked && { ...asked, since: strOrNull(raw.since) };
}

/** "Waiting on you since Fri", or null when nothing waits on the owner. */
export function waitingWords(p: Pick<Pursuit, "waiting_on_owner" | "status">): string | null {
  if (!p.waiting_on_owner || !OPEN_STATUSES.has(p.status)) return null;
  return p.waiting_on_owner.since ? `Waiting on you since ${p.waiting_on_owner.since}` : "Waiting on you";
}

export const OPEN_STATUSES: ReadonlySet<string> = new Set(["active", "paused"]);

export function isOpen(p: Pick<Pursuit, "status">): boolean {
  return OPEN_STATUSES.has(p.status);
}

/** How often he looks. `cadence_seconds` 0 = only when what it watches arrives. */
export function cadenceWords(seconds: number, watch: unknown): string {
  if (!(seconds > 0)) return isObj(watch) ? "When something it watches arrives" : "When I choose to look again";
  if (seconds < 3600) {
    const m = Math.max(1, Math.round(seconds / 60));
    return `Every ${m} minutes`;
  }
  if (seconds < 86400) {
    const h = Math.round(seconds / 3600);
    return h === 1 ? "Every hour" : `Every ${h} hours`;
  }
  const d = Math.round(seconds / 86400);
  return d === 1 ? "Every day" : `Every ${d} days`;
}

/** "Looked 3 times · last 5h ago · next in 3h" (the next look only while looking). */
export function lookedWords(p: Pick<Pursuit, "checks" | "last_check_ago" | "next_check_in" | "status">): string {
  const next = p.status === "active" && p.next_check_in ? p.next_check_in : null;
  if (p.checks <= 0) return next ? `First look ${next}` : "Not looked yet";
  const parts = [p.checks === 1 ? "Looked once" : `Looked ${p.checks} times`];
  if (p.last_check_ago) parts.push(`last ${p.last_check_ago}`);
  if (next) parts.push(`next ${next}`);
  return parts.join(" · ");
}

function money(v: number): string {
  return Number.isInteger(v) ? `$${v}` : `$${v.toFixed(2)}`;
}

/** "$0.40 of $10": what it has cost against what it may. */
export function spendWords(spent: number, budget: number): string {
  if (!(spent > 0)) return `Nothing spent yet of ${money(budget)}`;
  return `$${spent.toFixed(2)} of ${money(budget)}`;
}

export function statusWords(status: string): string {
  switch (status) {
    case "active":
      return "Looking";
    case "paused":
      return "Paused";
    case "done":
      return "Done";
    case "given_up":
      return "Stopped";
    default:
      return status ? status[0].toUpperCase() + status.slice(1) : "";
  }
}

/** Status chips use status tones only, never Edward's emerald. */
export function statusTone(status: string): Tone {
  switch (status) {
    case "active":
      return "info";
    case "done":
      return "ok";
    default:
      return "neutral";
  }
}

/** The market comparison in his words, with how far under when both are known. */
export function marketWords(f: Pick<Find, "market" | "market_usd" | "price_usd">): string | null {
  if (!f.market) return null;
  const m = f.market.trim();
  const sold = /^(~?\$?[\d.,]+k?)\s+sold\s+(.*)$/i.exec(m);
  const base = sold ? `Sold for ${sold[1].startsWith("$") || sold[1].startsWith("~") ? sold[1] : `$${sold[1]}`} ${sold[2]}` : `Market: ${m}`;
  if (f.market_usd && f.price_usd != null && f.market_usd > 0 && f.price_usd < f.market_usd) {
    const pct = Math.round((1 - f.price_usd / f.market_usd) * 100);
    if (pct > 0) return `${base} · ${pct}% under`;
  }
  return base;
}

export function findsView(finds: Find[]): { shown: Find[]; passed: Find[] } {
  const newest = [...finds].reverse();
  return { shown: newest.filter((f) => f.state !== "dismissed"), passed: newest.filter((f) => f.state === "dismissed") };
}

export interface LogLine {
  when: string | null;
  text: string;
}

const STAMP = /^\s*\[(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(?::\d{2})?Z?\]\s*/;

function sameDay(a: Date, b: Date, tz?: string): boolean {
  const fmt = new Intl.DateTimeFormat("en-US", { timeZone: tz, year: "numeric", month: "numeric", day: "numeric" });
  return fmt.format(a) === fmt.format(b);
}

/** A "YYYY-MM-DD HH:MM" UTC stamp in his one clock format: "7:34 pm" today, else "Dec 18, 7:34 pm". */
export function stampWords(stamp: string | null, opts: TimeOpts = {}): string | null {
  if (!stamp) return null;
  const m = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/.exec(stamp);
  if (!m) return null;
  const iso = `${m[1]}T${m[2]}:00Z`;
  const d = parseIso(iso);
  if (Number.isNaN(d.getTime())) return null;
  const now = opts.now ?? new Date();
  return sameDay(d, now, opts.tz) ? formatClock(iso, opts) : formatDateTime(iso, opts);
}

/** His log, newest first, each stamp read in the owner's zone. */
export function logLines(notes: string[], opts: TimeOpts = {}): LogLine[] {
  return [...notes].reverse().map((raw) => {
    const m = STAMP.exec(raw);
    if (!m) return { when: null, text: raw.trim() };
    return { when: stampWords(`${m[1]} ${m[2]}`, opts), text: raw.slice(m[0].length).trim() };
  });
}

export function pursuitHref(id: string): string {
  return `/settings/pursuits?p=${encodeURIComponent(id)}`;
}

/** "Kai · text · negotiating · offer $80". */
export function counterpartyWords(c: Counterparty): string {
  return [c.name, c.channel, c.state, c.offer ? `offer ${c.offer}` : null].filter(Boolean).join(" · ");
}

/** "Found: Corsair 32GB DDR5 · $55" — Today's one line when there is something new. */
export function foundLine(top: Pick<Find, "title" | "price"> | null, fresh: number): string | null {
  if (!top || !(fresh > 0) || !top.title) return null;
  return top.price ? `Found: ${top.title} · ${top.price}` : `Found: ${top.title}`;
}
