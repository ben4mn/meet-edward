// Pure helpers for the Today page. The backend (services/today_service.py)
// composes and ranks the feed; this file decides how the page lays it out,
// what each card says in plain words, and what the page does after the owner acts.
//
// UX pass 2026-09-26 (docs/design-system-2026-09-25.md): Today is a briefing
// that shows Edward has been working for the owner. Emerald means Edward;
// the owner's own primary buttons are neutral. No internal words ("triage",
// "escalated", tool names) reach a card. Pinned in __tests__/todayModel.test.ts.

import { getOwnerName, ownerNamePattern } from "@/lib/owner";
import { normaliseQuestion, type Question } from "@/lib/questions";
import { formatRelative } from "@/lib/time";
import { shortClock } from "./heroModel";

export type Tone = "warn" | "info" | "edward" | "ok" | "bad" | "neutral";

const TONES: ReadonlySet<string> = new Set(["warn", "info", "edward", "ok", "bad", "neutral"]);

export interface TodayAction {
  id: string;
  label: string;
  method: string; // GET means "navigate", anything else is a fetch
  url: string;
  body?: Record<string, unknown>;
  primary: boolean;
}

export type NeedKind = "dose" | "calendar" | "heartbeat" | "email" | "open_loop" | "event" | "worker" | "note" | "approval";

export interface TodayNeed {
  id: string;
  kind: NeedKind | string;
  tone: Tone;
  priority: number;
  title: string;
  detail: string;
  href: string;
  at?: string;
  /** Rows the card stands for (a thread's messages, notes sharing a title). */
  count?: number;
  /** Note cards: every note the card's Done clears. */
  note_ids?: string[];
  /** A held send's parts, when the backend sends them (`send`, review
   *  2026-09-26); `detail` keeps the one-line summary for older backends. */
  held?: { channel?: string; recipient?: string; text?: string; subject?: string };
  /** The question it asks, answered on the card (2026-12-21). */
  ask?: Question;
  actions: TodayAction[];
}

export interface TodayDid {
  id: string;
  /** "action" (2026-09-25) is a wake of his mind that acted; `href` is its
   *  thought entry (`/chat?c=<id>`). "wakes" is every wake folded into one
   *  row. Others: note, triage, event_fired, wish, … */
  kind: string;
  title: string;
  detail: string;
  at: string;
  href: string;
  count?: number;
}

export interface TodayConversation {
  id: string;
  title: string;
  source: string;
  updated_at: string;
  href: string;
}

export interface TodayMindPresence {
  last_wake_at: string | null;
  last_reason: string | null;
  last_outcome: string | null;
  last_line: string | null;
  next_wake_at: string | null;
  next_wake_reason: string | null;
}

/** What Edward is listening to and when his mind last woke / wakes next. */
export interface TodayPresence {
  /** imessage / calendar / email / gmail; [] = stopped; null = unknown. */
  listening: string[] | null;
  last_look_at: string | null;
  mind: TodayMindPresence;
  /** Coding sessions working now, his and the owner's; null before the first listing. */
  sessions?: { working: number } | null;
  /** Dollars since his midnight; null when it could not be read. */
  spent_today_usd?: number | null;
}

export interface TodayOverflow {
  note: number;
  heartbeat: number;
}

/** One thing Edward is working at over days (2026-11-08; backend
 *  `pursuit_logic.today_card`). Not a need: the owner does not have to do
 *  anything about it, which is the whole point of showing it apart. */
export interface TodayWorkingOn {
  id: string;
  title: string;
  goal: string;
  status: string;
  checks: number;
  /** His own last stamped line on the log, or null before the first look. */
  last_note: string | null;
  last_check_ago: string | null;
  /** Null unless the pursuit is active. */
  next_check_in: string | null;
  result: string | null;
  /** 2026-12-20 (pursuit-hunt): finds he logged that the owner has not seen yet, and the newest one. */
  finds_new?: number;
  top_find?: TodayFind | null;
  /** when the owner last had an update on it ("today", "yesterday", "Tue", "14 Dec"); null when never. */
  last_update?: string | null;
  /** what he does next; until when a pause holds; the question that waits on the owner. */
  next_step?: string | null;
  paused_until?: string | null;
  waiting_on_owner?: { question: string; since: string | null } | null;
}

/** A listing he found for a pursuit (backend `pursuit_logic` find), as Today shows it. */
export interface TodayFind {
  title: string;
  price: string | null;
  /** http(s) only, else null. */
  url: string | null;
  image: string | null;
}

/** One of the owner's tasks in Sunday's "This week, for you" (backend
 *  `today_service._this_week`): its last line, or how it ended. */
export interface TodayWeekItem {
  id: string;
  title: string;
  status: string;
  line: string;
  href: string;
}

/** Sunday's "This week, for you" section; null on every other day. A view
 *  of the data, never a push. */
export interface TodayThisWeek {
  title: string;
  items: TodayWeekItem[];
}

export interface TodayFeed {
  generated_at: string;
  needs: TodayNeed[];
  overflow: TodayOverflow;
  working_on: TodayWorkingOn[];
  /** Sundays only. */
  this_week: TodayThisWeek | null;
  did: TodayDid[];
  did_since: string | null;
  conversations: TodayConversation[];
  thoughts_today: number;
  status: Record<string, unknown>;
  presence: TodayPresence | null;
  // Goals and ideas left Today with unit G; an older feed's `goals` / `ideas`
  // are dropped by parseToday.
}

// ------------------------------------------------------------ normalise

type Obj = Record<string, unknown>;

function isObj(v: unknown): v is Obj {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

function strOrNull(v: unknown): string | null {
  return typeof v === "string" && v ? v : null;
}

function num(v: unknown, fallback = 0): number {
  return typeof v === "number" && Number.isFinite(v) ? v : fallback;
}

function arr<T>(v: unknown, each: (x: Obj) => T): T[] {
  return Array.isArray(v) ? v.filter(isObj).map(each) : [];
}

function action(a: Obj): TodayAction {
  return {
    id: str(a.id),
    label: str(a.label),
    method: str(a.method, "GET"),
    url: str(a.url),
    ...(isObj(a.body) ? { body: a.body } : {}),
    primary: a.primary === true,
  };
}

function need(n: Obj): TodayNeed {
  const tone = str(n.tone, "neutral");
  const out: TodayNeed = {
    id: str(n.id),
    kind: str(n.kind),
    tone: (TONES.has(tone) ? tone : "neutral") as Tone,
    priority: num(n.priority),
    title: str(n.title),
    detail: str(n.detail),
    href: str(n.href),
    actions: arr(n.actions, action),
  };
  if (typeof n.at === "string") out.at = n.at;
  if (typeof n.count === "number") out.count = n.count;
  if (Array.isArray(n.note_ids)) out.note_ids = n.note_ids.filter((x): x is string => typeof x === "string");
  const heldSrc = isObj(n.send) ? n.send : isObj(n.approval) ? n.approval : n;
  const held: NonNullable<TodayNeed["held"]> = {};
  for (const k of ["channel", "recipient", "text", "subject"] as const) {
    if (typeof heldSrc[k] === "string" && (heldSrc[k] as string).trim()) held[k] = heldSrc[k] as string;
  }
  if (held.recipient || held.text) out.held = held;
  const ask = normaliseQuestion(n.ask);
  if (ask) out.ask = ask;
  return out;
}

function presence(p: unknown): TodayPresence | null {
  if (!isObj(p)) return null;
  const m = isObj(p.mind) ? p.mind : {};
  return {
    listening: Array.isArray(p.listening) ? p.listening.filter((x): x is string => typeof x === "string") : null,
    last_look_at: strOrNull(p.last_look_at),
    mind: {
      last_wake_at: strOrNull(m.last_wake_at),
      last_reason: strOrNull(m.last_reason),
      last_outcome: strOrNull(m.last_outcome),
      last_line: strOrNull(m.last_line),
      next_wake_at: strOrNull(m.next_wake_at),
      next_wake_reason: strOrNull(m.next_wake_reason),
    },
    sessions: isObj(p.sessions) && typeof p.sessions.working === "number" ? { working: p.sessions.working } : null,
    spent_today_usd: typeof p.spent_today_usd === "number" ? p.spent_today_usd : null,
  };
}

/** Whatever /api/today (or a cached copy, or an older backend) sent, as a
 *  feed the page can render without optional chaining everywhere. */
const httpOrNull = (v: unknown): string | null => {
  const s = typeof v === "string" ? v.trim() : "";
  return /^https?:\/\/\S+$/i.test(s) ? s : null;
};

function todayFind(v: unknown): TodayFind | null {
  if (!isObj(v)) return null;
  const title = str(v.title).trim();
  if (!title) return null;
  return { title, price: strOrNull(v.price), url: httpOrNull(v.url), image: httpOrNull(v.image) };
}

function thisWeek(v: unknown): TodayThisWeek | null {
  if (!isObj(v)) return null;
  const items = arr(v.items, (i) => ({
    id: str(i.id),
    title: str(i.title),
    status: str(i.status, "active"),
    line: str(i.line),
    href: str(i.href) || `/settings/pursuits?p=${encodeURIComponent(str(i.id))}`,
  })).filter((i) => i.id && i.title);
  if (items.length === 0) return null;
  return { title: str(v.title, "This week, for you"), items };
}

export function normalizeTodayFeed(raw: unknown): TodayFeed {
  const r = isObj(raw) ? raw : {};
  const overflow = isObj(r.overflow) ? r.overflow : {};
  return {
    generated_at: str(r.generated_at),
    needs: arr(r.needs, need),
    overflow: { note: num(overflow.note), heartbeat: num(overflow.heartbeat) },
    did: arr(r.did, (d) => ({
      id: str(d.id),
      kind: str(d.kind),
      title: str(d.title),
      detail: str(d.detail),
      at: str(d.at),
      href: str(d.href),
      ...(typeof d.count === "number" ? { count: d.count } : {}),
    })),
    working_on: arr(r.working_on, (w) => ({
      id: str(w.id),
      title: str(w.title),
      goal: str(w.goal),
      status: str(w.status, "active"),
      checks: num(w.checks),
      last_note: strOrNull(w.last_note),
      last_check_ago: strOrNull(w.last_check_ago),
      next_check_in: strOrNull(w.next_check_in),
      result: strOrNull(w.result),
      finds_new: num(w.finds_new),
      top_find: todayFind(w.top_find),
      last_update: strOrNull(w.last_update),
      next_step: strOrNull(w.next_step),
      paused_until: strOrNull(w.paused_until),
      waiting_on_owner:
        isObj(w.waiting_on_owner) && str(w.waiting_on_owner.question).trim()
          ? { question: str(w.waiting_on_owner.question).trim(), since: strOrNull(w.waiting_on_owner.since) }
          : null,
    })),
    this_week: thisWeek(r.this_week),
    did_since: strOrNull(r.did_since),
    conversations: arr(r.conversations, (c) => ({
      id: str(c.id),
      title: str(c.title, "Untitled"),
      source: str(c.source, "user"),
      updated_at: str(c.updated_at),
      href: str(c.href) || `/chat?c=${encodeURIComponent(str(c.id))}`,
    })),
    thoughts_today: num(r.thoughts_today),
    status: isObj(r.status) ? r.status : {},
    presence: presence(r.presence),
  };
}

// ------------------------------------------------------------ actions

export function partitionActions(actions: TodayAction[]) {
  const links = actions.filter((a) => a.method === "GET");
  const mutating = actions.filter((a) => a.method !== "GET");
  const primary = mutating.find((a) => a.primary) ?? null;
  const secondary = mutating.filter((a) => a !== primary);
  return { primary, secondary, links };
}

/** After a mutating action succeeds the need is gone from the list; the
 *  next poll will say if the backend disagrees. */
export function afterAction(needs: TodayNeed[], needId: string): TodayNeed[] {
  return needs.filter((n) => n.id !== needId);
}

/** Where a need's title goes. Never undefined: Next's <Link> throws on an
 *  undefined href in a production build, and on 2026-09-22 a note need
 *  without one turned the PWA's start page into "Application error". */
export function needHref(need: Pick<TodayNeed, "href" | "actions">): string {
  if (typeof need.href === "string" && need.href) return need.href;
  const link = (need.actions ?? []).find((a) => a.method === "GET" && typeof a.url === "string" && a.url);
  return link ? link.url : "/today";
}

/** The buttons a card shows. The whole card already opens `needHref`, so a
 *  link to the same place is not repeated. */
export function cardActions(need: TodayNeed) {
  const href = needHref(need);
  const { primary, secondary, links } = partitionActions(need.actions ?? []);
  return { primary, secondary, links: links.filter((l) => l.url !== href) };
}

/** A button's words. The backend's labels, except where plain words say it
 *  better: an approval sends or does not. */
export function actionLabel(need: TodayNeed, a: TodayAction): string {
  if (need.kind === "approval") {
    if (a.id === "approve") return "Send";
    if (a.id === "deny") return "Don't send";
  }
  return a.label;
}

/** The action `x` runs: a Done that clears the card. Never a send, a deny
 *  or a dose (those are decisions, not dismissals). */
export function dismissAction(need: TodayNeed): TodayAction | null {
  return (need.actions ?? []).find((a) => a.method !== "GET" && (a.id === "done" || a.id === "dismiss")) ?? null;
}

const CARE_LOG = /^\/api\/hub\/care\/[^/]+\/log$/;

/** The request that takes an action back, where one exists. Only a logged
 *  dose has one (DELETE the same log); nothing else pretends to. */
export function undoFor(need: TodayNeed, a: TodayAction): TodayAction | null {
  if (need.kind === "dose" && a.method === "POST" && CARE_LOG.test(a.url)) {
    return { id: "undo", label: "Undo", method: "DELETE", url: a.url, primary: false };
  }
  return null;
}

// ------------------------------------------------------------ cards

/** "Remind <owner> to …" / "Remind me about …", the way a scheduled
 *  reminder's title names the owner: group 1 is to|about, group 2 the rest.
 *  Built at call time: the name arrives with /api/auth/status (lib/owner.ts). */
export function remindOwner(): RegExp {
  return new RegExp(`^Remind ${ownerNamePattern(getOwnerName())} (to|about) (.+)$`, "i");
}

/** A card's title in plain words: a held send asks the question itself;
 *  an email names who sent it, not their address. */
export function needTitle(need: TodayNeed): string {
  if (need.kind === "approval") {
    const preview = approvalFor(need);
    if (preview.recipient) return `Send this to ${preview.recipient}?`;
  }
  if (need.kind === "email") {
    const m = EMAIL_LEAD.exec(need.title ?? "");
    if (m) return `${senderName(m[1])}${m[2]}`;
  }
  if (need.kind === "event") {
    // "Remind Sam to call the vet" (or "Remind me to …") is Edward's note to
    // himself; to the owner it is a reminder.
    const r = remindOwner().exec(need.title ?? "");
    if (r) return `Reminder: ${r[2]}`;
  }
  return need.title;
}

/** The line under a card's title. An email whose title led with a bare
 *  address carries the address here instead. */
export function needDetail(need: TodayNeed): string {
  if (need.kind === "email") {
    const m = EMAIL_LEAD.exec(need.title ?? "");
    if (m) return need.detail ? `${m[1]} · ${need.detail}` : m[1];
  }
  return need.detail ?? "";
}

const EMAIL_LEAD = /^([^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]+)(\s+emailed you\b.*)$/i;

/** Mailbox providers: the person is the address's local part. */
const MAILBOX_HOSTS: ReadonlySet<string> = new Set(
  "gmail googlemail yahoo ymail icloud me mac outlook hotmail live msn aol proton protonmail pm fastmail hey comcast att".split(" "),
);
/** Domain labels that name a machine or a department, not who sent it. */
const GENERIC_LABELS: ReadonlySet<string> = new Set(
  ("mail email e em smtp mx www info news newsletter notify notifications notification alerts alert accounts " +
    "account noreply no-reply reply send bounce bounces mailer example co m app").split(" "),
);

function titleWords(s: string): string {
  return s
    .split(/[-_.+]+/)
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1).toLowerCase())
    .join(" ");
}

/** "frontdesk@patel-vet.example.com" → "Patel Vet"; "jane.doe@gmail.com" →
 *  "Jane Doe"; "no-reply@accounts.google.com" → "Google". */
export function senderName(address: string): string {
  const [local = "", domain = ""] = (address ?? "").split("@");
  const labels = domain.toLowerCase().split(".").filter(Boolean);
  const named = labels.slice(0, -1); // not the TLD
  if (named.some((l) => MAILBOX_HOSTS.has(l))) return titleWords(local.replace(/\d+$/, "")) || address;
  const pick = named.find((l) => !GENERIC_LABELS.has(l));
  return (pick ? titleWords(pick) : titleWords(local)) || address;
}

/** The quiet time on a card's right: when an upcoming thing is, or how
 *  long ago something arrived. A dose says its lateness in its detail. */
export function needMeta(need: TodayNeed, opts: { now?: Date; tz?: string } = {}): string | null {
  if (!need.at || need.kind === "dose" || need.kind === "calendar") return null;
  if (need.kind === "event") return shortClock(need.at, opts) || null;
  return formatRelative(need.at, { now: opts.now });
}

export type NeedIcon =
  | "paw"
  | "shield"
  | "calendar"
  | "message"
  | "loop"
  | "clock"
  | "worker"
  | "note"
  | "mail"
  | "activity";

const KIND_ICON: Record<string, NeedIcon> = {
  approval: "shield",
  dose: "paw",
  calendar: "calendar",
  heartbeat: "message",
  email: "mail",
  open_loop: "loop",
  event: "clock",
  worker: "worker",
  session: "worker", // a coding session that needs the owner or finished his ask
  note: "note",
};

export function needVisual(need: TodayNeed): { icon: NeedIcon; tone: Tone } {
  const tone = (TONES.has(need.tone) ? need.tone : "neutral") as Tone;
  return { icon: KIND_ICON[need.kind] ?? "activity", tone };
}

/** Past this many cards the rest wait behind "+N more". */
export const NEEDS_CAP = 5;

/** The cards to draw: needs being resolved are left out (so a refresh
 *  cannot bring one back mid-flight), then the cap, unless expanded. One
 *  past the cap just shows — "+1 more" costs as much as the card. The calm
 *  home asks for one at a time (cap 1), and there one is one. */
export function visibleNeeds(
  needs: TodayNeed[],
  resolving: ReadonlySet<string>,
  expanded: boolean,
  cap = NEEDS_CAP,
): { shown: TodayNeed[]; more: number } {
  const live = needs.filter((n) => !resolving.has(n.id));
  if (expanded || live.length <= (cap === 1 ? 1 : cap + 1)) return { shown: live, more: 0 };
  return { shown: live.slice(0, cap), more: live.length - cap };
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** What the backend held back past its own caps: "3 more notes and 2 more threads". */
export function overflowLabel(overflow: Partial<TodayOverflow> | null | undefined): string | null {
  const parts: string[] = [];
  if (overflow?.note) parts.push(plural(overflow.note, "more note", "more notes"));
  if (overflow?.heartbeat) parts.push(plural(overflow.heartbeat, "more thread", "more threads"));
  return parts.length ? parts.join(" and ") : null;
}

/** A collapsed note card says how many notes it stands for. (A thread's
 *  count is already in its detail: "3 messages · …".) */
export function needCountLabel(need: TodayNeed): string | null {
  if (need.kind === "note" && (need.count ?? 1) > 1) return `${need.count} notes`;
  return null;
}

export interface ApprovalPreview {
  channel: string | null;
  recipient: string | null;
  text: string | null;
  /** The backend cut the quote at 120 characters. */
  truncated: boolean;
  /** A held email's subject. */
  subject?: string;
}

/** The backend's `send.channel` values that are a message to someone. */
const MESSAGE_CHANNELS: ReadonlySet<string> = new Set(["imessage", "sms", "text", "whatsapp", "email", "mail", "message"]);

function channelFor(tool: string): string {
  const t = tool.trim().toLowerCase();
  if (t.includes("imessage")) return "iMessage";
  if (t.includes("whatsapp")) return "WhatsApp";
  if (t === "send_sms" || t === "sms" || t === "text") return "Text";
  if (t === "mail" || t.includes("email")) return "Email";
  return "Message";
}

const HELD_SEND = /^\s*([\w .-]+?) to (.+?):\s*["“]([\s\S]*)["”]\s*$/;

/** A held send's summary (`send_imessage to Parker: "On my way"`) as who and
 *  what, so the card can quote it. Anything else: all null. */
export function approvalPreview(detail: string): ApprovalPreview {
  const m = HELD_SEND.exec(detail ?? "");
  if (!m) return { channel: null, recipient: null, text: null, truncated: false };
  const text = m[3];
  return {
    channel: channelFor(m[1]),
    recipient: m[2].trim(),
    text,
    truncated: /(…|\.\.\.)$/.test(text),
  };
}

/** A held send's who and what: the backend's fields when it sends them
 *  (the full text, never cut), else the summary line. */
export function approvalFor(need: Pick<TodayNeed, "detail" | "held">): ApprovalPreview {
  const h = need.held;
  const isMessage = !h?.channel || MESSAGE_CHANNELS.has(h.channel.trim().toLowerCase());
  if (h && isMessage && (h.recipient || h.text)) {
    const parsed = approvalPreview(need.detail);
    return {
      channel: h.channel ? channelFor(h.channel) : parsed.channel,
      recipient: h.recipient?.trim() || parsed.recipient,
      text: h.text ?? parsed.text,
      truncated: h.text ? false : parsed.truncated,
      ...(h.subject ? { subject: h.subject } : {}),
    };
  }
  return approvalPreview(need.detail);
}

// The toast an action leaves (receiptFor) lives in ./todayReceipt: TodayView
// loads it when an action finishes, off Today's first load.

// ------------------------------------------------------------ what I did
// (Row helpers live in ./didModel — below the fold, off Today's first load.)

/** The folded row of every wake (it summarises the whole window, so it
 *  heads the section instead of sitting in one part of the day). */
export function splitDid(did: TodayDid[]): { wakes: TodayDid | null; rows: TodayDid[] } {
  const wakes = did.find((d) => d.kind === "wakes") ?? null;
  return { wakes, rows: did.filter((d) => d !== wakes) };
}

/** Done (or dismiss) clears a card and can wait out an Undo before it is
 *  sent (design §1.7 "undo instead of confirm"). A held
 *  send is never one: a send, a dose, an answer or a snooze goes at once. */
export function isDeferredDone(need: TodayNeed, a: TodayAction): boolean {
  return need.kind !== "approval" && a.method !== "GET" && (a.id === "done" || a.id === "dismiss");
}

/** A note from GET /api/notes. */
export interface LiveNote {
  id: string;
  kind?: string;
  title: string;
  body?: string;
  href?: string;
  needs_you?: boolean;
}

export interface HeldBackRow {
  id: string;
  title: string;
  body?: string;
  href: string;
  /** Notes sharing this title (one row, as one card). */
  count: number;
}

/** "And 3 more notes": the notes that need the owner and are not already a card
 *  above — no whispers, no ideas — folded by title the
 *  way the cards are, newest first (the order /api/notes sends). */
export function heldBackNotes(notes: LiveNote[], needs: Pick<TodayNeed, "note_ids" | "id">[]): HeldBackRow[] {
  const onCards = new Set<string>();
  for (const n of needs) {
    for (const id of n.note_ids ?? []) onCards.add(id);
    if (n.id.startsWith("note:")) onCards.add(n.id.slice(5));
  }
  const rows = new Map<string, HeldBackRow>();
  for (const n of notes ?? []) {
    if (!n || n.needs_you !== true || n.kind === "idea" || onCards.has(n.id)) continue;
    const key = (n.title ?? "").trim().toLowerCase();
    const row = rows.get(key);
    if (row) {
      row.count += 1;
      continue;
    }
    rows.set(key, { id: n.id, title: n.title, ...(n.body ? { body: n.body } : {}), href: n.href || "/today", count: 1 });
  }
  return Array.from(rows.values());
}
