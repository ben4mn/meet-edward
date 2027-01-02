// "Now" on Today: what he is thinking and doing as it happens. The richest live
// signal Edward makes — the /screen lane's scrubbed reasoning lines and tool
// names (GET /api/screen/live, services/screen_thoughts.py) — used to reach
// only the monitor on the Mac; on the phone a wake was one grey clause.
//
// Pure. The strip exists only while GET /api/mind/now says a wake runs: the
// animation is a claim, so it must be true — no strip, and no "Thinking"
// anywhere, when nothing runs. Everything shown is what screen_thoughts
// already scrubs: lines fail-closed, tools by name only (never args or
// results); a speak wake (about something in the owner's messages) shows its tools
// and one fixed line, never its words.

import type { MindWaking } from "./mindNowApi";

/** The parts of GET /api/screen/live the strip reads (app/(display)'s
 *  thinkingModel.ScreenLive, kept apart so Today never imports /screen). */
export interface NowLiveLine {
  text: string;
  at: string;
}
export interface NowLiveReceipt {
  tool: string;
  state: "running" | "ok" | "error" | string;
  at: string;
}
export interface NowLive {
  thinking: {
    about: string | null;
    since?: string;
    lines: NowLiveLine[];
    receipts: NowLiveReceipt[];
  } | null;
}

export interface NowTool {
  label: string;
  running: boolean;
  failed: boolean;
}

export interface NowStripView {
  /** "Reading your messages · 40s". */
  headline: string;
  /** His latest scrubbed reasoning line, or the speak wake's fixed line; null before one comes. */
  line: string | null;
  /** The tools so far, oldest first, one per kind (the newest few). */
  tools: NowTool[];
}

/** A speak wake's only line on the owner's phone (its words are about his messages). */
export const SPEAK_NOW_LINE = "Looking into something I noticed.";
export const NOW_LINE_MAX = 140;
export const NOW_MAX_TOOLS = 4;
/** Poll GET /api/screen/live this often, only while a wake runs and the page is visible. */
export const NOW_POLL_MS = 3000;

const PRIVATE = new Set(["speak"]);

/** What he is doing, in his words, by the wake's reason. Raw reasons never show. */
const HEADLINES: Readonly<Record<string, string>> = {
  messages: "Reading your messages",
  mention: "Answering a mention",
  speak: "Looking into something",
  self: "Following up on something",
  surfaces: "Tidying my screens",
  nightly: "Thinking over the day",
  free: "On my own time",
  pursuit: "Working on something I'm after",
  research: "Researching",
  prep: "Getting ready for what's next",
  manual: "You woke me",
  morning: "Morning look",
  evening: "Evening look",
};

/** "now" · "40s" · "1 min" · "12 min". */
export function elapsedLabel(ms: number): string {
  if (!Number.isFinite(ms) || ms < 1000) return "now";
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s}s`;
  return `${Math.floor(s / 60)} min`;
}

function clip(text: string): string {
  const t = text.replace(/\s+/g, " ").trim();
  if (t.length <= NOW_LINE_MAX) return t;
  const cut = t.slice(0, NOW_LINE_MAX);
  const space = cut.lastIndexOf(" ");
  return `${(space > NOW_LINE_MAX * 0.5 ? cut.slice(0, space) : cut).replace(/[\s,;:.—-]+$/, "")}…`;
}

function words(tool: string): string {
  return tool.replace(/^mcp__\w+__/, "").replace(/_/g, " ").trim() || "a tool";
}

export function nowStrip(input: {
  waking: MindWaking | null | undefined;
  live: NowLive | null | undefined;
  nowMs: number;
  /** lib/toolLabels.receiptPhrase, handed in so this module stays light. */
  phrase?: (tool: string, args: (string | null)[]) => string;
}): NowStripView | null {
  const { waking, live, nowMs, phrase } = input;
  if (!waking) return null;
  const reason = waking.reason;
  const started = waking.started_at ? Date.parse(waking.started_at) : NaN;
  const head = Object.prototype.hasOwnProperty.call(HEADLINES, reason) ? HEADLINES[reason] : "Thinking";
  const headline = Number.isNaN(started) ? head : `${head} · ${elapsedLabel(nowMs - started)}`;

  const thinking = live?.thinking ?? null;
  // The lane's newest turn must be this wake's (a pulse can run beside it).
  const ours = thinking && (thinking.about == null || thinking.about === reason) ? thinking : null;
  const isPrivate = PRIVATE.has(reason);

  let line: string | null = null;
  if (isPrivate) line = SPEAK_NOW_LINE;
  else if (ours?.lines?.length) {
    const last = ours.lines[ours.lines.length - 1]?.text;
    line = typeof last === "string" && last.trim() ? clip(last) : null;
  }

  const byLabel = new Map<string, NowTool>();
  for (const r of ours?.receipts ?? []) {
    if (!r || typeof r.tool !== "string") continue;
    const label = phrase ? phrase(r.tool, [null]) : words(r.tool);
    byLabel.delete(label); // re-inserted: the newest call decides its place and state
    byLabel.set(label, { label, running: r.state === "running", failed: r.state === "error" });
  }
  const tools = Array.from(byLabel.values()).slice(-NOW_MAX_TOOLS);
  return { headline, line, tools };
}

// When the wake the owner watched ends: lib/nowEnded.ts, apart so the
// Edward tab can read it without the strip's headlines.
export { nowEnded, NOW_ENDED_MS, type NowEndedView } from "./nowEnded";
