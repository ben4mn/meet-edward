// What the Edward tab says, decided from real signals only
// (docs/design-system-2026-09-25.md §1: "the animation is a claim, so it
// must be true" — so is every line). Pure; pinned in __tests__/edwardHome.test.ts.
//
//   * his own words: the first sentences of the "Edward: state" document;
//   * one live line and a health tone per room, shared by the landing's
//     rooms list and the desktop rail.

import { formatRelative } from "../../lib/time";
import { formatResetTime, reasonPhrase } from "../../lib/edwardMood";
import type { MindNow } from "../../lib/mindNowApi";
import type { RoomId } from "./settingsRooms";

/** The one document he carries in his head (backend mind_service.STATE_DOC_TITLE). */
export const STATE_DOC_TITLE = "Edward: state";

export type LineTone = "neutral" | "ok" | "warn" | "bad" | "info";

export interface TimeOptions {
  now?: Date;
  /** IANA zone for clock times (the reset time); the browser's by default. */
  tz?: string;
}

// ---------------------------------------------------------------- his words

export function pickStateDocument<T extends { title: string }>(docs: readonly T[]): T | null {
  const want = STATE_DOC_TITLE.toLowerCase();
  return docs.find((d) => (d.title ?? "").trim().toLowerCase() === want) ?? null;
}

const ABBREVIATIONS = /\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|etc|e\.g|i\.e|approx)\.$/i;

function plainInline(text: string): string {
  return text
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/(\*\*|__)(.+?)\1/g, "$2")
    .replace(/(^|[^\w*])[*_]([^*_]+)[*_](?=[^\w*]|$)/g, "$1$2")
    .replace(/\s+/g, " ")
    .trim();
}

function sentences(text: string): string[] {
  const out: string[] = [];
  let current = "";
  const parts = text.split(/(?<=[.!?])\s+/);
  for (const part of parts) {
    current = current ? `${current} ${part}` : part;
    if (ABBREVIATIONS.test(current)) continue;
    out.push(current);
    current = "";
  }
  if (current) out.push(current);
  return out.map((s) => s.trim()).filter(Boolean);
}

function clip(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  const cut = text.slice(0, maxChars);
  const space = cut.lastIndexOf(" ");
  return `${(space > maxChars * 0.5 ? cut.slice(0, space) : cut).replace(/[\s,;:.—-]+$/, "")}…`;
}

/** The opening of his state page in his own voice: the first prose
 *  paragraph's first sentences (headings skipped), else the first list
 *  items as sentences. */
/** The page's own header — "Rewritten Sat Dec 19, after the 3 AM wake. A
 *  page, not a log." — is about the page, not him: never the excerpt
 *  (F6; the owner's phone showed it as the Edward tab's lead line). */
export function isStateHeader(paragraph: string): boolean {
  const p = paragraph.trim();
  return /^(?:rewritten|updated|last updated|written|as of)\b/i.test(p) || /\bnot a log\b/i.test(p);
}

export function stateExcerpt(content: string, opts: { sentences?: number; maxChars?: number } = {}): string {
  const count = opts.sentences ?? 2;
  const maxChars = opts.maxChars ?? 240;
  const lines = (content ?? "").split(/\r?\n/);

  const paragraphs: string[] = [];
  let buf: string[] = [];
  const bullets: string[] = [];
  const flush = () => {
    if (buf.length) paragraphs.push(buf.join(" "));
    buf = [];
  };
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      flush();
      continue;
    }
    if (/^#{1,6}\s/.test(line) || /^(-{3,}|\*{3,})$/.test(line)) {
      flush();
      continue;
    }
    const bullet = line.match(/^(?:[-*+]|\d+[.)])\s+(.*)$/);
    if (bullet) {
      flush();
      bullets.push(plainInline(bullet[1]));
      continue;
    }
    buf.push(line);
  }
  flush();

  const prose = paragraphs.map(plainInline).find((p) => p.length > 0 && !isStateHeader(p));
  if (prose) return clip(sentences(prose).slice(0, count).join(" "), maxChars);
  if (bullets.length) {
    const items = bullets
      .filter(Boolean)
      .slice(0, count)
      .map((b) => (/[.!?]$/.test(b) ? b : `${b}.`));
    return clip(items.join(" "), maxChars);
  }
  return "";
}

function plural(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** What he knows, one number everywhere: live memories (not retired or
 *  expired) when the stats carry them — the count the Memories panel shows
 *  (lib/memoryView.statsLine) — else every row. */
export interface MemoryCount {
  total: number;
  live?: number | null;
  created_last_24h?: number | null;
}

export function memoryCount(stats: MemoryCount): number {
  return stats.live ?? stats.total;
}

/** `waiting` null: his mind could not be read, so nothing is claimed
 *  (design principle 2 — never "fine" when he can't see). */
function waitingPhrase(waiting: number | null): string {
  if (waiting == null) return "can't check what's waiting";
  return waiting > 0 ? `${waiting} waiting on you` : "nothing waiting on you";
}

function rel(iso: string | null, o: TimeOptions): string | null {
  if (!iso) return null;
  return formatRelative(iso, { now: o.now, tz: o.tz });
}

// ---------------------------------------------------------------- the rooms

export interface RoomLine {
  tone: LineTone;
  text: string;
}

export interface RoomLineInput {
  mindNow: MindNow | null;
  intentions: number | null;
  memory: MemoryCount | null;
  heartbeat: { running: boolean; enabled: boolean } | null;
  wishesOpen: number | null;
  house: { overall: string; problems: string[]; repairs: string[] } | null;
}

function mindLine(inp: RoomLineInput, o: TimeOptions): RoomLine {
  const intentions = inp.intentions != null ? plural(inp.intentions, "intention", "intentions") : null;
  const tail = intentions ? ` · ${intentions}` : "";
  const m = inp.mindNow;
  if (!m) {
    return { tone: "neutral", text: intentions ? `${intentions.charAt(0).toUpperCase()}${intentions.slice(1)} open` : "Can't reach his mind right now" };
  }
  if (m.waking) {
    const phrase = m.waking.reason === "surfaces" ? "his screens" : reasonPhrase(m.waking.reason);
    return { tone: "ok", text: `Thinking now${phrase ? ` · ${phrase}` : ""}` };
  }
  const last = m.last ?? m.recent[0] ?? null;
  if (!last) return { tone: "neutral", text: `No wakes yet${tail}` };
  const when = rel(last.at, o);
  const head = when ? `Woke ${when}` : "Woke";
  if (last.outcome === "failed") return { tone: "warn", text: `${head} · didn't finish${tail}` };
  if (last.outcome === "skipped") return { tone: "warn", text: `Skipped a wake · out of fuel${tail}` };
  const word = last.outcome === "acted" ? " · acted" : "";
  return { tone: "ok", text: `${head}${word}${tail}` };
}

function memoryLine(inp: RoomLineInput): RoomLine {
  const s = inp.memory;
  if (!s) return { tone: "neutral", text: "Can't count memories right now" };
  const base = plural(memoryCount(s), "memory", "memories");
  const today = s.created_last_24h;
  return { tone: "ok", text: today != null && today > 0 ? `${base} · ${today.toLocaleString("en-US")} new today` : base };
}

/** What truly waits on the owner: approvals and Today's needs — a held
 *  send is both, so counted once. Never unread thoughts. null: his mind
 *  could not be read. */
export function waitingOnOwner(mindNow: MindNow | null): number | null {
  if (!mindNow) return null;
  return Math.max(mindNow.approvals_waiting ?? 0, mindNow.needs_waiting ?? 0);
}

function attentionLine(inp: RoomLineInput): RoomLine {
  const hb = inp.heartbeat;
  const waiting = waitingOnOwner(inp.mindNow);
  if (!hb) {
    return waiting != null && waiting > 0
      ? { tone: "warn", text: `${waiting} waiting on you` }
      : { tone: "neutral", text: "Can't see what he's watching" };
  }
  if (!hb.enabled) return { tone: "warn", text: "Not watching messages — switched off" };
  if (!hb.running) return { tone: "warn", text: "Not watching messages — paused" };
  const tone: LineTone = waiting == null ? "neutral" : waiting > 0 ? "warn" : "ok";
  return { tone, text: `Watching · ${waitingPhrase(waiting)}` };
}

function workLine(inp: RoomLineInput, o: TimeOptions): RoomLine {
  const q = inp.mindNow?.quota;
  if (q?.exhausted) {
    const when = q.resets_at ? formatResetTime(q.resets_at, { now: o.now, tz: o.tz }) : null;
    return { tone: "warn", text: when ? `Out of fuel · back ${when}` : "Out of fuel" };
  }
  if (inp.wishesOpen == null) return { tone: "neutral", text: "Can't see his work right now" };
  return { tone: "ok", text: inp.wishesOpen ? `${plural(inp.wishesOpen, "change", "changes")} to myself next up` : "Nothing to change about myself" };
}

/** A watchdog line for the owner: no exit codes or pids. */
export function plainHealthNote(note: string): string {
  return note
    .replace(/\s*\((?:exit|pid|code)\b[^)]*\)/gi, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function houseLine(inp: RoomLineInput): RoomLine {
  const h = inp.house;
  if (!h) return { tone: "neutral", text: "Can't reach the health check" };
  switch (h.overall) {
    case "healthy":
      return { tone: "ok", text: "Everything healthy" };
    case "repaired":
      return { tone: "info", text: h.repairs[0] ? `Fixed itself · ${plainHealthNote(h.repairs[0])}` : "Fixed itself" };
    case "problem":
      return { tone: "bad", text: h.problems[0] ? `Needs you · ${plainHealthNote(h.problems[0])}` : "Needs you" };
    case "stale":
      return {
        tone: "warn",
        text: h.problems[0] ? `Health check is stale · ${plainHealthNote(h.problems[0])}` : "Health check is stale",
      };
    default:
      return { tone: "neutral", text: "Health unknown" };
  }
}

export function roomLines(inp: RoomLineInput, o: TimeOptions = {}): Record<RoomId, RoomLine> {
  return {
    mind: mindLine(inp, o),
    memory: memoryLine(inp),
    attention: attentionLine(inp),
    work: workLine(inp, o),
    house: houseLine(inp),
  };
}
