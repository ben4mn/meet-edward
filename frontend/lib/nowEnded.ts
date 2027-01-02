// When the wake the owner watched ends . Pure. Its own module so the Edward tab
// reads it without the Now strip's headlines (/settings' budget).

import type { MindWakeRow, MindWaking } from "./mindNowApi";

const LINE_MAX = 140;

function clip(text: string): string {
  const t = text.replace(/\s+/g, " ").trim();
  if (t.length <= LINE_MAX) return t;
  const cut = t.slice(0, LINE_MAX);
  const space = cut.lastIndexOf(" ");
  return `${(space > LINE_MAX * 0.5 ? cut.slice(0, space) : cut).replace(/[\s,;:.—-]+$/, "")}…`;
}

export const NOW_ENDED_MS = 10 * 60_000;
/** How much earlier than the watched wake's start a row may be stamped (clock skew). */
const ENDED_SKEW_MS = 5_000;

export interface NowEndedView {
  kind: "acted" | "quiet";
  line: string;
  /** The wake's end, for "Done · 7:41 pm". */
  at: string;
  /** His journal entry, when the wake acted and wrote one. */
  href: string | null;
}

export function nowEnded(input: {
  watched: MindWaking | null | undefined;
  waking: MindWaking | null | undefined;
  last: MindWakeRow | null | undefined;
  nowMs: number;
}): NowEndedView | null {
  const { watched, waking, last, nowMs } = input;
  if (waking || !watched || !last) return null;
  const at = Date.parse(last.at);
  const started = watched.started_at ? Date.parse(watched.started_at) : NaN;
  if (!Number.isFinite(at) || nowMs - at > NOW_ENDED_MS) return null;
  if (Number.isFinite(started) && at < started - ENDED_SKEW_MS) return null;
  const line = last.line ? clip(last.line) : "";
  if (last.outcome === "acted") {
    return {
      kind: "acted",
      line: line || "Done.",
      at: last.at,
      href: last.thought_id ? `/chat?c=${encodeURIComponent(last.thought_id)}` : null,
    };
  }
  if (last.outcome === "left_alone") return { kind: "quiet", line: line || "Nothing needed you.", at: last.at, href: null };
  return null;
}
