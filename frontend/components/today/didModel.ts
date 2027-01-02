// "What I did" and "Your conversations" row helpers: split out of todayModel so
// they ride the below-the-fold chunk (the Duo's layouts) and not Today's first
// load — only DidSection uses them. __tests__/firstLoadBundle.test.ts pins it.

import { remindOwner, type TodayConversation, type TodayDid } from "./todayModel";
import { pushedAsHeadsUp } from "./actWords";

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

export interface DidRowModel {
  href: string | undefined;
  /** Tap toggles the detail (digest rows whose detail is the point). */
  expandable: boolean;
  /** "Edward did" on an action — his choice, not a count of what he saw. */
  badge: string | null;
  /** Show the detail under the title from the start. */
  inlineDetail: boolean;
}

/** How a "What I did" row behaves. An action (2026-09-25: a choice of his must be obvious) always opens its thought
 *  entry and shows what it did; other rows keep tap-to-expand. */
export function didRowModel(d: TodayDid): DidRowModel {
  const href = typeof d.href === "string" && d.href ? d.href : undefined;
  if (d.kind === "action") return { href, expandable: false, badge: "Edward did", inlineDetail: true };
  if (d.detail) return { href: undefined, expandable: true, badge: null, inlineDetail: false };
  return { href, expandable: false, badge: null, inlineDetail: false };
}

/** The opening verbs of a scheduled task, as done. */
const PAST_TENSE: Readonly<Record<string, string>> = {
  check: "Checked",
  look: "Looked",
  send: "Sent",
  text: "Texted",
  call: "Called",
  ask: "Asked",
  tell: "Told",
  email: "Emailed",
  message: "Messaged",
  ping: "Pinged",
  follow: "Followed",
  book: "Booked",
  review: "Reviewed",
  find: "Found",
  update: "Updated",
  research: "Researched",
  confirm: "Confirmed",
  order: "Ordered",
  draft: "Drafted",
  write: "Wrote",
  read: "Read",
  search: "Searched",
  summarize: "Summarized",
  summarise: "Summarised",
  prepare: "Prepared",
  prep: "Prepped",
  plan: "Planned",
  remember: "Remembered",
  note: "Noted",
  gather: "Gathered",
  compare: "Compared",
  track: "Tracked",
  watch: "Watched",
};

const TRIAGE_TITLE = /^Triaged (\d+) messages?, noted (\d+), escalated (\d+)(?:, you handled (\d+))?/;

/** A row's title without internal words: the message count ("Triaged 47
 *  messages, noted 6, escalated 4") reads as what it means to the owner. */
export function didTitle(d: TodayDid): string {
  const m = d.kind === "triage" ? TRIAGE_TITLE.exec(d.title) : null;
  if (!m) {
    // A reminder he fired was one he gave the owner; a reply in a chat named
    // after its one person says the name once.
    const reminded = d.kind === "event_fired" ? remindOwner().exec(d.title) : null;
    if (reminded) return `Reminded you ${reminded[1].toLowerCase()} ${reminded[2]}`;
    // A task he ran reads as done, not as a to-do.
    if (d.kind === "event_fired") {
      const verb = /^([A-Za-z]+)(\s.*)$/.exec(d.title);
      const past = verb ? PAST_TENSE[verb[1].toLowerCase()] : undefined;
      if (verb && past) return `${past}${verb[2]}`;
    }
    const sent = pushedAsHeadsUp(d.title);
    if (sent) return sent;
    const twice = /^(.* to )(.+?) in \2$/.exec(d.title);
    return twice ? `${twice[1]}${twice[2]}` : d.title;
  }
  const [, total, , escalated] = m.map((x) => (x == null ? 0 : Number(x))) as number[];
  return `Read ${plural(total, "message", "messages")} · ${escalated ? `${escalated} for you` : "nothing for you"}`;
}

/** An action's detail without the copy of its title the journal leads
 *  with ("Drafted a reply to Jordan: \"Sunday works\"" → the quote). */
export function didDetail(d: TodayDid): string {
  const detail = d.detail ?? "";
  const counts = d.kind === "triage" ? TRIAGE_TITLE.exec(d.title) : null;
  if (counts) {
    const parts: string[] = [];
    if (Number(counts[2])) parts.push(`noted ${counts[2]}`);
    if (counts[4] && Number(counts[4])) parts.push(`you handled ${counts[4]}`);
    const rest = detail.trim().replace(/[.]+$/, "");
    if (rest) parts.push(rest);
    const line = parts.join(" · ");
    return line ? line[0].toUpperCase() + line.slice(1) : "";
  }
  const cut = detail.indexOf(": ");
  if (cut < 4) return detail;
  const head = detail.slice(0, cut).toLowerCase();
  return d.title.toLowerCase().startsWith(head) ? detail.slice(cut + 2).trim() : detail;
}

const ERROR_TEXT = /\b\w*(Error|Exception)\b|Traceback|HTTP \d{3}|\bstatus \d{3}\b/;

/** The folded wakes row's line: his last closing words, never an error. */
export function wakesDetail(d: TodayDid): string | null {
  const text = (d.detail ?? "").trim();
  if (!text || ERROR_TEXT.test(text)) return null;
  return `Last: ${text}`;
}

interface LocalStamp {
  day: number; // days since epoch, local
  hour: number;
}

function localStamp(date: Date, tz: string | undefined): LocalStamp {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    hourCycle: "h23",
  }).formatToParts(date);
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value ?? 0);
  return { day: Math.round(Date.UTC(get("year"), get("month") - 1, get("day")) / 86_400_000), hour: get("hour") % 24 };
}

const NIGHT_ENDS = 5;
const EVENING_STARTS = 17;

function partLabel(hour: number): string {
  if (hour < 12) return "This morning";
  if (hour < EVENING_STARTS) return "This afternoon";
  return "This evening";
}

function part(hour: number): number {
  if (hour < NIGHT_ENDS) return 0;
  if (hour < 12) return 1;
  if (hour < EVENING_STARTS) return 2;
  return 3;
}

function bucketLabel(at: LocalStamp, now: LocalStamp): string {
  const ago = now.day - at.day;
  if (now.hour < NIGHT_ENDS) {
    // After midnight: the evening before and the night so far are tonight.
    if ((ago === 0) || (ago === 1 && at.hour >= EVENING_STARTS)) return "Tonight";
    if (ago === 1) return "Yesterday";
    return "Earlier";
  }
  if (ago === 0) {
    if (at.hour < NIGHT_ENDS) return "Last night";
    return part(at.hour) === part(now.hour) ? partLabel(now.hour) : "Earlier today";
  }
  if (ago === 1) return at.hour >= EVENING_STARTS ? "Last night" : "Yesterday";
  return "Earlier";
}

export interface DidBucket {
  label: string;
  items: TodayDid[];
}

/** "This evening / Earlier today / Last night / Yesterday", newest first
 *  within each (moving his actions to the front made the
 *  clock run backwards; his colour already marks them). */
export function bucketDid(rows: TodayDid[], now: Date, tz?: string): DidBucket[] {
  const nowStamp = localStamp(now, tz);
  const sorted = [...rows].sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
  const buckets: DidBucket[] = [];
  for (const d of sorted) {
    const t = new Date(d.at);
    const label = Number.isNaN(t.getTime()) ? "Earlier" : bucketLabel(localStamp(t, tz), nowStamp);
    let b = buckets.find((x) => x.label === label);
    if (!b) {
      b = { label, items: [] };
      buckets.push(b);
    }
    b.items.push(d);
  }
  return buckets;
}

/** The line under "Your conversations", in his voice; none when there are none. */
export function describeThoughts(n: number): string | null {
  if (!n) return null;
  return n === 1 ? "1 thought of my own today" : `${n} thoughts of my own today`;
}

/** A conversation that came from outside (a text to Edward's number) gets a dot. */
export function isInbound(c: Pick<TodayConversation, "source">): boolean {
  return c.source === "external_message";
}
