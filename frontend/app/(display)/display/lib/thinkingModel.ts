/** His thinking on /screen (2026-09-28) — pure, tested in __tests__/thinkingModel.test.ts.
 *
 * GET /api/screen/live (services/screen_thoughts.py) carries a mind or
 * surfaces turn while it really runs: its reasoning summaries as short lines
 * and its tool receipts (names only, never arguments or results). When the
 * turn ends it folds into one line. This turns that into the thought lane:
 * what it is about in his words (never a raw reason), lines that fade with
 * age, receipts labelled the way Chat labels them, and the last fold.
 *
 * Read-along (2026-12-22): steps share a row so they never push a thought off, the tool
 * running now has its own line, and a finished turn stays up — its lines and
 * what he concluded — before it folds. lib/readAlong.ts paces the lines.
 *
 * Round 2 (2026-09-28): when no turn runs and nothing folded in the last ten minutes,
 * the lane drifts through his own recent thoughts (`recent`, from durable
 * rows: wakes' closing notes, free time's notes) — one at a time, chosen at
 * random, each labelled with its own time so a past thought never reads as
 * live. Randomness is injected (`rand`); nothing here calls Math.random.
 */

import { reasonPhrase } from "@/lib/edwardMood";
import { formatClock, parseIso } from "@/lib/time";

/** lib/toolLabels.ts::describeTool — loaded lazily by the page (it is Chat's
 *  whole label table, too heavy for /screen's first load), handed in here. */
export type DescribeTool = (name: string) => { title: string; live: string; failed: string };

export interface LiveLine {
  text: string;
  at: string;
  /** Per-turn sequence number, when the backend stamps one: the item's identity. */
  n?: number;
}

export type ReceiptState = "running" | "ok" | "error";

export interface LiveReceipt {
  tool: string;
  state: ReceiptState;
  at: string;
  n?: number;
}

export interface LiveThinking {
  turn: string;
  source: string;
  /** The wake's reason ("messages", "surfaces"…), or null. */
  about: string | null;
  since: string;
  lines: LiveLine[];
  receipts: LiveReceipt[];
}

export interface ThoughtFold {
  text: string;
  about: string | null;
  at: string;
  tools: number;
  /** The turn, and what it thought: on the newest fold only (an older backend has neither). */
  turn?: string;
  lines?: LiveLine[];
}

/** One of his own recent thoughts (services/screen_thoughts.py `recent`). */
export interface RecentThought {
  text: string;
  at: string;
  /** The wake's reason, or the surplus job ("free_time"…), or null. */
  about: string | null;
  kind?: string | null;
}

export interface ScreenLive {
  thinking: LiveThinking | null;
  folded: ThoughtFold[];
  /** His thoughts from the last twelve hours, newest last (an old backend has none). */
  recent?: RecentThought[];
  now: string;
}

export const EMPTY_LIVE: ScreenLive = { thinking: null, folded: [], recent: [], now: "" };

/** A `speak` wake is about something he noticed in the owner's messages; the stage
 *  is a screen anyone in the room can read. The backend never sends its
 *  words (services/screen_thoughts.py::SPEAK_LINE); this holds the line on
 *  this side too: no lines while it runs, a fixed line after (2026-10-11). */
export const PRIVATE_ABOUTS: ReadonlySet<string> = new Set(["speak"]);
export const SPEAK_LINE = "Something came up — I looked into it";
export const SPEAK_QUIET_LINE = "Something came up — I looked, and it can wait";

/** One of the two fixed lines (services/wake_state.py::speak_line), whatever was sent. */
function privateLine(text: string): string {
  return text === SPEAK_QUIET_LINE ? SPEAK_QUIET_LINE : SPEAK_LINE;
}

function isPrivate(about: string | null | undefined): boolean {
  return !!about && PRIVATE_ABOUTS.has(about);
}

/** services/screen_thoughts.py::STALE_AFTER: a live turn older than this is
 *  a crashed one, and a crashed turn must not look like thinking. The backend
 *  drops it too, but only a poll that gets through can say so. */
export const LIVE_STALE_AFTER_MS = 20 * 60_000;
/** screenPresence.SCREEN_OFFLINE_AFTER: two failed reads in a row. */
export const LIVE_FAILED_AFTER = 2;

/** What the stage may believe about his thinking. The shared poll keeps the
 *  last good answer through a failure; past two failed reads in a row (or
 *  while he is offline) that answer is stale, and stale thinking is not
 *  thinking — the lane must not say "Thinking" beside an "Offline" line. */
export function liveOnStage<T extends ScreenLive>(
  poll: { data: T | null | undefined; failures: number },
  { offline }: { offline: boolean },
): T | null {
  if (offline || poll.failures >= LIVE_FAILED_AFTER) return null;
  return poll.data ?? null;
}

/** A stable identity for each item: the backend keeps a rolling window (8
 *  lines, 12 receipts), so a position shifts for every survivor when the
 *  oldest drops — and a changed key replays every fade. Its own sequence
 *  number when stamped, else what it is and when, counted among twins. */
function stableKeys<T>(items: T[], base: (x: T) => string): string[] {
  const seen = new Map<string, number>();
  return items.map((x) => {
    const b = base(x);
    const k = seen.get(b) ?? 0;
    seen.set(b, k + 1);
    return k ? `${b}|${k}` : b;
  });
}

/** A finished turn's fold is kept for ten minutes: the one line on the lane's floor when nothing else of his mind shows. */
export const FOLD_WITHIN_MS = 10 * 60_000;

/**
 * A mind turn that just finished surfaces large, "Just thought", for its moment
 * (then his mind drifts on). With 10–20 turns an hour a ten-minute "just thought"
 * footnote was nearly always what the lane showed. The pulse's own notes about his
 * screens (about "surfaces") are not thoughts to put up large.
 */
export const JUST_THOUGHT_MS = 4 * 60_000;

export function justThoughtOf(fold: ThoughtView["fold"], nowMs: number): RecentThought | null {
  if (!fold || fold.about === "surfaces") return null;
  const at = timeOf(fold.at);
  if (!at || nowMs - at > JUST_THOUGHT_MS) return null;
  return { text: fold.text, at: fold.at, about: fold.about };
}
/** A finished turn keeps the lane this long, its thoughts and what he concluded still up to read. */
export const SETTLED_MS = 2 * 60_000;
/** The pulse tidied his screens: a moment to finish reading, no more. */
export const SETTLED_SURFACES_MS = 20_000;
/** screen_thoughts.FOLD_FALLBACK / FOLD_UNFINISHED: how a turn with nothing to say, or cut off, folds. */
const FOLD_FALLBACK = "I looked things over.";
const FOLD_UNFINISHED = "I didn't get to finish that.";

/** No line on screen is fainter than this: an earlier thought can still be read. */
export const OLDEST_OPACITY = 0.6;

export interface ThoughtLine {
  key: string;
  text: string;
  opacity: number;
  newest: boolean;
}

export interface ThoughtReceipt {
  key: string;
  label: string;
  state: ReceiptState;
}

export interface ThoughtStep extends ThoughtReceipt {
  /** The same step this many times in a row. */
  count: number;
}

/** Lines, and the finished steps between them, in the order they happened: what the lane draws. */
export type StreamItem =
  | { type: "line"; key: string; text: string; opacity: number; newest: boolean }
  | { type: "steps"; key: string; steps: ThoughtStep[]; more: number; opacity: number };

/** The lane keeps the last few thoughts; older ones have scrolled away. */
export const MAX_STREAM_LINES = 8;
/** Steps shown between two thoughts: the last few, and how many came before them. */
export const MAX_STEPS = 3;

export interface ThoughtView {
  active: boolean;
  /** "reading your messages" — his words for the reason, or null. */
  about: string | null;
  /** "5:30 pm" */
  since: string | null;
  lines: ThoughtLine[];
  receipts: ThoughtReceipt[];
  stream: StreamItem[];
  /** The tool running right now, and for how long once that is worth saying ("40 s"). */
  now: { label: string; elapsed: string | null } | null;
  /** Before his first thought: what he is starting on ("Reading your messages…"). */
  opening: string | null;
  /** The turn is over and its thoughts are still up (`since` is when it ended). */
  settled: boolean;
  /** The last finished turn, "Earlier · 2:10 pm — …" (`at`: when it ended). */
  fold: { text: string; line: string; at: string; about: string | null } | null;
}

/** The newest is fully there; each one before it a step fainter, never past reading. */
function fade(i: number, n: number): number {
  const back = n - 1 - i;
  return back <= 0 ? 1 : Number(Math.max(OLDEST_OPACITY, 0.92 - 0.08 * back).toFixed(2));
}

function timeOf(iso: string): number {
  const t = parseIso(iso).getTime();
  return Number.isFinite(t) ? t : 0;
}

/** Until the labels load: the tool's name as words, never snake_case. */
function plainName(tool: string): string {
  const words = tool.replace(/^mcp_[a-z0-9]+_/, "").split(/[_\s]+/).filter(Boolean).join(" ");
  return words ? words[0].toUpperCase() + words.slice(1) : "A step";
}

function receiptLabel(r: LiveReceipt, describe?: DescribeTool): string {
  if (!describe) {
    const name = plainName(r.tool);
    if (r.state === "running") return `${name}…`;
    return r.state === "error" ? `Couldn't finish: ${name}` : name;
  }
  const d = describe(r.tool);
  if (r.state === "running") return d.live;
  if (r.state === "error") return d.failed;
  return d.title;
}

const flat = (text: string) => text.replace(/\s+/g, " ").trim().toLowerCase();

function readable(lines: LiveLine[] | undefined): LiveLine[] {
  return (lines ?? []).filter((l) => l && typeof l.text === "string" && !!l.text.trim());
}

/** The newest finished turn, within the ten minutes a fold is kept. */
function newestFold(live: ScreenLive | null | undefined, nowMs: number): ThoughtFold | null {
  const newest = (live?.folded ?? [])
    .map((f) => ({ f, at: parseIso(f.at).getTime() }))
    .filter((x) => Number.isFinite(x.at) && x.f.text)
    .sort((a, b) => b.at - a.at)[0];
  return newest && nowMs - newest.at <= FOLD_WITHIN_MS ? newest.f : null;
}

/** His closing note for that turn, once it is written (`recent`, seconds after the end); else null. */
function conclusionOf(fold: ThoughtFold, live: ScreenLive | null | undefined): string | null {
  if (isPrivate(fold.about) || fold.text === FOLD_UNFINISHED || !fold.about) return null;
  const end = timeOf(fold.at);
  const note = [...(live?.recent ?? [])]
    .reverse()
    .find((r) => r && typeof r.text === "string" && !!r.text.trim() && r.about === fold.about && timeOf(r.at) >= end - 5_000 && timeOf(r.at) <= end + 60_000);
  return note ? note.text.replace(/\s+/g, " ").trim() : null;
}

/** What there is to read of a turn, oldest first: a running one, else the last one that ended with its lines. */
export interface Reading {
  turn: string;
  ended: boolean;
  lines: { key: string; text: string; at: string }[];
}

export function readingOf(live: ScreenLive | null | undefined, nowMs: number): Reading | null {
  const keyed = (lines: LiveLine[]) => {
    const keys = stableKeys(lines, (l) => (typeof l.n === "number" ? `#${l.n}` : `${l.at}|${l.text}`));
    return lines.map((l, i) => ({ key: keys[i], text: l.text, at: l.at }));
  };
  const t = live?.thinking ?? null;
  if (t && !(timeOf(t.since) > 0 && nowMs - timeOf(t.since) > LIVE_STALE_AFTER_MS)) {
    return { turn: t.turn, ended: false, lines: keyed(isPrivate(t.about) ? [] : readable(t.lines)) };
  }
  const fold = newestFold(live, nowMs);
  if (!fold?.turn || !Array.isArray(fold.lines)) return null;
  const priv = isPrivate(fold.about);
  const lines = keyed(priv ? [] : readable(fold.lines));
  const last = priv ? privateLine(fold.text) : conclusionOf(fold, live) ?? fold.text;
  const said = lines.length > 0 && (flat(last) === flat(lines[lines.length - 1].text) || last === FOLD_FALLBACK);
  if (!said) lines.push({ key: `end|${last}`, text: last, at: fold.at });
  return { turn: fold.turn, ended: true, lines };
}

/** How long the running step has taken, once a glance would wonder: "20 s", "2 min". */
function elapsedOf(at: string, nowMs: number): string | null {
  const s = timeOf(at) ? Math.floor((nowMs - timeOf(at)) / 1000) : 0;
  if (s < 10) return null;
  return s < 60 ? `${Math.floor(s / 10) * 10} s` : `${Math.floor(s / 60)} min`;
}

/** Finished steps in a row, twins counted once, the last few of them. */
function stepsOf(receipts: { r: LiveReceipt; key: string }[], describe?: DescribeTool): { steps: ThoughtStep[]; more: number } {
  const all: ThoughtStep[] = [];
  for (const { r, key } of receipts) {
    const label = receiptLabel(r, describe);
    const last = all[all.length - 1];
    if (last && last.label === label && last.state === r.state) last.count += 1;
    else all.push({ key, label, state: r.state, count: 1 });
  }
  const steps = all.slice(-MAX_STEPS);
  return { steps, more: all.slice(0, all.length - steps.length).reduce((n, x) => n + x.count, 0) };
}

const sentence = (words: string) => `${words[0].toUpperCase()}${words.slice(1)}…`;

/** `waiting`: lines (by key) not come to yet (lib/readAlong.ts); they and the steps after them hold back. */
export function thoughtView(
  live: ScreenLive | null | undefined,
  nowMs: number,
  { tz, describe, waiting, linger = false }: { tz?: string; describe?: DescribeTool; waiting?: ReadonlySet<string>; linger?: boolean } = {},
): ThoughtView {
  const raw = live?.thinking ?? null;
  const reading = readingOf(live, nowMs);
  const t = raw && reading && !reading.ended ? raw : null;
  const last = t ? null : newestFold(live, nowMs);
  const settledFor = last?.about === "surfaces" ? SETTLED_SURFACES_MS : SETTLED_MS;
  const settled = !!last && !!reading?.ended && (linger || nowMs - timeOf(last.at) <= settledFor);

  const shown = t || settled ? reading!.lines.filter((l) => !waiting?.has(l.key)) : [];
  const n = shown.length;
  const lines: ThoughtLine[] = shown.map((l, i) => ({ key: l.key, text: l.text, opacity: fade(i, n), newest: i === n - 1 }));

  const valid = (t?.receipts ?? []).filter((r) => r && typeof r.tool === "string" && r.tool);
  const receiptKeys = stableKeys(valid, (r) => (typeof r.n === "number" ? `#${r.n}` : `${r.tool}|${r.at}`));
  const receipts: ThoughtReceipt[] = valid.map((r, i) => ({ key: receiptKeys[i], label: receiptLabel(r, describe), state: r.state }));

  // The steps finished after each thought (index 0: before the first one shown).
  const from = Math.max(0, n - MAX_STREAM_LINES);
  const held = t ? reading!.lines.find((l) => waiting?.has(l.key)) : undefined;
  const after: { r: LiveReceipt; key: string }[][] = Array.from({ length: n + 1 }, () => []);
  valid.forEach((r, i) => {
    const at = timeOf(r.at);
    if (r.state === "running" || (held && at >= timeOf(held.at))) return;
    let slot = 0;
    while (slot < n && timeOf(shown[slot].at) <= at) slot += 1;
    after[slot].push({ r, key: receiptKeys[i] });
  });
  const stream: StreamItem[] = [];
  const addSteps = (slot: number, opacity: number) => {
    if (after[slot].length) stream.push({ type: "steps", key: `s|${slot ? lines[slot - 1].key : "start"}`, ...stepsOf(after[slot], describe), opacity });
  };
  if (from === 0) addSteps(0, n ? lines[0].opacity : 1);
  lines.slice(from).forEach((l, i) => {
    stream.push({ type: "line", key: `l|${l.key}`, text: l.text, opacity: l.opacity, newest: l.newest });
    addSteps(from + i + 1, l.opacity);
  });

  const running = [...valid].reverse().find((r) => r.state === "running");
  const about = t ? reasonPhrase(t.about) : null;
  const text = last ? (isPrivate(last.about) ? privateLine(last.text) : conclusionOf(last, live) ?? last.text) : "";
  return {
    active: !!t,
    about,
    since: t?.since ? formatClock(t.since, { tz }) : settled ? formatClock(last!.at, { tz }) : null,
    lines,
    receipts,
    stream,
    now: running ? { label: receiptLabel(running, describe), elapsed: elapsedOf(running.at, nowMs) } : null,
    opening: t && !n && !running ? sentence(about ?? "gathering my thoughts") : null,
    settled,
    fold: last ? { text, line: `Earlier · ${formatClock(last.at, { tz })} — ${text}`, at: last.at, about: last.about ?? null } : null,
  };
}

// ---------------------------------------------------------------------------
// On his mind: the drift through his recent thoughts
// ---------------------------------------------------------------------------

export type Rand = () => number;

/** The backend sends twelve hours; a thought older than that has had its turn. */
export const MIND_WITHIN_MS = 12 * 3600_000;
/** A thought stays up a random 25–70 s before another takes its place. */
export const MIND_MIN_MS = 25_000;
export const MIND_MAX_MS = 70_000;
/** He never shows either of the last two again straight away. */
export const MIND_AVOID_LAST = 2;

/** A thought is who it is by its words (the pool has no twins): a restamped time is the same thought. */
export function mindKey(t: RecentThought): string {
  return t.text.replace(/\s+/g, " ").trim().toLowerCase();
}

/** His recent thoughts worth drifting through: readable, within twelve hours, no twins; oldest first. */
export function mindPool(live: ScreenLive | null | undefined, nowMs: number): RecentThought[] {
  const seen = new Set<string>();
  const out: { t: RecentThought; at: number }[] = [];
  for (const r of live?.recent ?? []) {
    if (!r || typeof r.text !== "string" || typeof r.at !== "string") continue;
    const text = isPrivate(r.about) ? privateLine(r.text) : r.text.replace(/\s+/g, " ").trim();
    const at = timeOf(r.at);
    if (!text || !at || nowMs - at > MIND_WITHIN_MS) continue;
    const twin = text.toLowerCase();
    if (seen.has(twin)) continue;
    seen.add(twin);
    out.push({ t: { ...r, text }, at });
  }
  return out.sort((a, b) => a.at - b.at).map((x) => x.t);
}

/** One thought at random, never one of the last two shown (unless nothing else is left). */
export function pickMindThought(pool: RecentThought[], avoid: readonly string[], rand: Rand): RecentThought | null {
  if (!pool.length) return null;
  const recent = new Set(avoid.slice(-MIND_AVOID_LAST));
  let choices = pool.filter((t) => !recent.has(mindKey(t)));
  if (!choices.length) {
    const last = avoid[avoid.length - 1];
    choices = pool.filter((t) => mindKey(t) !== last);
  }
  if (!choices.length) choices = pool;
  return choices[Math.min(choices.length - 1, Math.floor(rand() * choices.length))];
}

export function nextMindDelayMs(rand: Rand): number {
  return Math.floor(MIND_MIN_MS + rand() * (MIND_MAX_MS - MIND_MIN_MS));
}

// The backend's `about` for free time was "free" (the surplus queue's free_time
// job mapped to it, and a free wake's own reason is "free"); "free_time" is kept
// for older payloads. The queue is retired, so these only label thoughts from
// before it.
const FREE_TIME = new Set(["free", "free_time", "free time"]);

/** "On my mind · 3:10 pm", "Daydreaming · …" for his free time, "Dreaming · …" at night. */
export function mindOverline(
  t: RecentThought,
  { tz, dreaming }: { tz?: string; dreaming: boolean },
): { label: string; time: string } {
  const time = formatClock(t.at, { tz });
  if (dreaming) return { label: "Dreaming", time };
  const free = FREE_TIME.has((t.about ?? "").toLowerCase()) || FREE_TIME.has((t.kind ?? "").toLowerCase());
  return { label: free ? "Daydreaming" : "On my mind", time };
}
