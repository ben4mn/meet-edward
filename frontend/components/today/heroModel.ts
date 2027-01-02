// The presence hero on Today. Pure: the glance line under Edward's greeting,
// how a time reads, and which beat the hero Edward may play. Every word
// comes from a real signal: /api/today's `presence` and GET /api/mind/now.
// Pinned in __tests__/todayHero.test.ts.

import { formatClock, type Beat, type Mood } from "@/lib/edwardMood";
import type { MindNow } from "@/lib/mindNowApi";
import { getOwnerName } from "@/lib/owner";
import type { TodayPresence } from "./todayModel";

export interface ClockOpts {
  now?: Date;
  tz?: string;
}

interface Local {
  day: number;
  hour: number;
  minute: number;
}

function local(date: Date, tz: string | undefined): Local {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
    hourCycle: "h23",
  }).formatToParts(date);
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value ?? 0);
  return {
    day: Math.round(Date.UTC(get("year"), get("month") - 1, get("day")) / 86_400_000),
    hour: get("hour") % 24,
    minute: get("minute"),
  };
}

/** The app's one clock format ("7:34 pm"), shared with edwardMood. */
function clock(l: Local): string {
  return formatClock(l.hour, l.minute);
}

/** "in 38 min" · "8:00 pm" · "8:30 pm" · "tomorrow 7:00 am" · "Tue 6:00 pm" · "Oct 9". */
export function shortClock(iso: string, opts: ClockOpts = {}): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  const now = opts.now ?? new Date();
  const mins = Math.round((at.getTime() - now.getTime()) / 60_000);
  if (mins > 0 && mins < 60) return `in ${mins} min`;
  const a = local(at, opts.tz);
  const n = local(now, opts.tz);
  const days = a.day - n.day;
  if (days === 0) return clock(a);
  if (days === 1) return `tomorrow ${clock(a)}`;
  if (days > 1 && days < 7) {
    const wd = new Intl.DateTimeFormat("en-US", { timeZone: opts.tz, weekday: "short" }).format(at);
    return `${wd} ${clock(a)}`;
  }
  return new Intl.DateTimeFormat("en-US", { timeZone: opts.tz, month: "short", day: "numeric" }).format(at);
}

/** A subline part's words, joined with non-breaking spaces: the line
 *  breaks between parts, never inside one ("$1.84" / "spent today"). */
export function keepTogether(part: string): string {
  return part.replace(/ /g, "\u00a0");
}

export interface GlanceInput {
  presence: TodayPresence | null;
  mindNow: MindNow | null;
  mood: Mood;
  /** The presence status line ("Offline"). */
  status: string;
}

const LISTENS_TO: Readonly<Record<string, string>> = { imessage: "messages", email: "mail", gmail: "mail" };

/** The home's one glance line (2026-12-26): what is wrong, else what he is
 *  listening to, then today's cost. His last and next looks are in the flow
 *  and the presence sheet. */
export function glanceLine(input: GlanceInput): string[] {
  const { presence, mindNow, mood, status } = input;
  if (mood === "offline") return status ? [status] : [];
  const parts: string[] = [];
  if (mindNow?.hands?.connected === false) parts.push("My hands in your Chrome are down");
  if (mindNow?.quota?.exhausted === true) parts.push("Resting, my credit is out");
  if (presence?.listening) {
    const to = Array.from(new Set(presence.listening.map((t) => LISTENS_TO[t]).filter(Boolean)));
    parts.push(to.length ? `Listening to ${to.join(" and ")}` : "Not reading messages");
  }
  if (typeof presence?.spent_today_usd === "number") parts.push(`$${presence.spent_today_usd.toFixed(2)} spent today`);
  return parts;
}

/** The beat the hero Edward plays: anything from the moment the page
 *  opened on (the day's wave) or later — never an old nod from another
 *  screen replayed on mount. */
export function heroBeat(
  beat: { beat: Beat; key: number; at: number } | null,
  mountedAt: number,
  windowMs = 2000,
): Beat | null {
  if (!beat) return null;
  return beat.at >= mountedAt - windowMs ? beat.beat : null;
}

/** "5:10 pm" / "9:00 am" in his zone, for list rows; "" for a bad stamp. */
export function clockOnly(iso: string, tz?: string): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  return clock(local(at, tz));
}

/** Does a streamed greeting grow the line on screen (keep its words), or
 *  replace it (start the fade over)? */
export function isContinuation(prev: string, next: string): boolean {
  return next.startsWith(prev);
}

// ---------------------------------------------------------------------------
// The greeting after the owner acts
// ---------------------------------------------------------------------------

/** Capitalised words that are not a name or a thing the owner could have
 *  done. The owner's own name is one too, read at call time (lib/owner.ts). */
const NOT_NAMES: ReadonlySet<string> = new Set(
  (
    "Edward I I'm I've I'll I'd The This That These Those Your You My Our A An And But Or So If It Its " +
    "Send Sent Remind Reminder Done Open Check Call Tell Ask Reply Approve Which What When Where Who Why How " +
    "Is Are Was Were Due Today Tonight Tomorrow Yesterday Morning Afternoon Evening Night Needs Note Notes " +
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday Mon Tue Wed Thu Fri Sat Sun " +
    "January February March April May June July August September October November December " +
    "Jan Feb Mar Apr Jun Jul Aug Sep Sept Oct Nov Dec Hey Hi Hello Good"
  ).split(" "),
);

/** The words of the owner's name, lowercased ("" names nobody). */
function ownerWords(): Set<string> {
  return new Set(getOwnerName().toLowerCase().split(/\s+/).filter(Boolean));
}

function namesIn(text: string): Set<string> {
  const out = new Set<string>();
  const owner = ownerWords();
  for (const raw of (text ?? "").split(/[^A-Za-z'’-]+/)) {
    const w = raw.replace(/['’]s$/i, "").replace(/^['’-]+|['’-]+$/g, "");
    if (w.length >= 3 && /^[A-Z]/.test(w) && !NOT_NAMES.has(w) && !owner.has(w.toLowerCase())) out.add(w);
  }
  return out;
}

type NeedText = { kind?: string; title: string; detail?: string };

const CLAUSE_SEP = /(,\s+(?:and|but|so|while)\s+|;\s+)/;

/** Does the sentence name the owner ("Evening, Sam.")? Never, when no name is set. */
function namesOwner(sentence: string): boolean {
  const name = getOwnerName().trim();
  if (!name) return false;
  return new RegExp(`\\b${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i").test(sentence);
}

function isSalutation(sentence: string): boolean {
  const words = sentence.trim().split(/\s+/).length;
  return words <= 3 || (words <= 5 && namesOwner(sentence));
}

/** The greeting without the clauses about needs the owner has since resolved:
 *  a clause naming someone or something (Biscuit, Jordan) from a need that
 *  has gone is dropped — unless a need of the same kind still waiting
 *  names it too (one of Biscuit's two doses given: her meds still wait; an
 *  email about Biscuit does not keep "her meds are waiting" true). The
 *  salutation stays; a line that names nothing gone comes back unchanged. */
export function greetingWithout(text: string, gone: NeedText[], live: NeedText[]): string {
  const goneKinds = new Map<string, Set<string>>();
  for (const n of gone) {
    namesIn(`${n.title} ${n.detail ?? ""}`).forEach((w) => {
      if (!goneKinds.has(w)) goneKinds.set(w, new Set());
      goneKinds.get(w)!.add(n.kind ?? "");
    });
  }
  for (const n of live) {
    namesIn(`${n.title} ${n.detail ?? ""}`).forEach((w) => {
      if (goneKinds.get(w)?.has(n.kind ?? "")) goneKinds.delete(w);
    });
  }
  const goneNames = new Set(Array.from(goneKinds.keys()));
  if (!text || goneNames.size === 0) return text;

  // (No lookbehind: older iOS WebKit cannot parse it.)
  const sentences = (text.trim().match(/[^.!?…]+(?:[.!?…]+|$)/g) ?? [text]).map((x) => x.trim()).filter(Boolean);
  let changed = false;
  const kept: string[] = [];
  sentences.forEach((sentence, i) => {
    if (i === 0 && isSalutation(sentence)) {
      kept.push(sentence);
      return;
    }
    const end = /[.!?…]+$/.exec(sentence)?.[0] ?? "";
    const body = end ? sentence.slice(0, -end.length) : sentence;
    const pieces = body.split(CLAUSE_SEP);
    const out: string[] = [];
    for (let k = 0; k < pieces.length; k += 2) {
      const clause = pieces[k];
      const names = namesIn(clause);
      if (Array.from(names).some((w) => goneNames.has(w))) {
        changed = true;
        continue;
      }
      if (out.length) out.push(pieces[k - 1] ?? ", ");
      out.push(out.length ? clause : clause.charAt(0).toUpperCase() + clause.slice(1));
    }
    if (out.length) kept.push(`${out.join("")}${end || "."}`);
  });
  return changed ? kept.join(" ") : text;
}
