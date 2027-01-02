"use client";

// When the wake the owner watched ends the Now strip settles into one quiet
// receipt of what came of it — "Done · 7:41 pm / Replied to Parker: the flight
// lands at 4:40." — on Today's hero and the Edward tab's. Only for a wake the
// strip showed on this screen; the words come from mind/now's `last`
// (lib/nowEnded.ts nowEnded, pure). Fades in once, never loops.

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { nowEnded, type NowEndedView } from "@/lib/nowEnded";
import { formatClock } from "@/lib/edwardMood";
import type { MindWakeRow, MindWaking } from "@/lib/mindNowApi";
import { cn } from "@/lib/utils";

/** "7:41 pm" in his zone ("" for a bad stamp) — not heroModel's clockOnly,
 *  which would bring Today's hero model onto the Edward tab. */
function clockAt(iso: string, tz: string | undefined): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: tz, hour: "numeric", minute: "numeric", hourCycle: "h23" }).formatToParts(at);
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value ?? 0);
  return formatClock(get("hour") % 24, get("minute"));
}

/** The receipt of the wake this screen showed running, or null. `last` is
 *  null when he cannot be heard (offline: nothing about now is claimed). */
export function useNowEnded(
  waking: MindWaking | null,
  stripShown: boolean,
  last: MindWakeRow | null,
  nowMs: number,
): NowEndedView | null {
  const [watched, setWatched] = useState<MindWaking | null>(null);
  const key = waking ? `${waking.reason}|${waking.started_at}` : "";
  useEffect(() => {
    if (waking && stripShown) setWatched(waking);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed by the wake
  }, [key, stripShown]);
  return nowEnded({ watched, waking, last, nowMs });
}

/** The wake the owner watched has ended: the strip settles into what came
 *  of it — "Done · 7:41 pm / Replied to Parker: the flight lands at 4:40." —
 *  once, with a fade, never a loop. An act links to its entry. */
export function NowEnded({ view, tz, onOpen }: { view: NowEndedView; tz: string | undefined; onOpen: () => void }) {
  const acted = view.kind === "acted";
  const when = clockAt(view.at, tz);
  const body = (
    <>
      <span className={cn("block text-caption font-medium", acted ? "text-terminal-strong" : "text-text-muted")}>
        {acted ? "Done" : "Done looking"}
        {when ? ` · ${when}` : ""}
      </span>
      <span className="mt-0.5 block text-body text-text-primary text-pretty">{view.line}</span>
    </>
  );
  const cls =
    "relative mt-2.5 block min-h-[44px] w-full animate-fade-in rounded-lg border border-border bg-surface px-3 py-2.5 text-left " +
    "transition-transform duration-press ease-out active:scale-[.985] motion-reduce:active:scale-100 " +
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60";
  return view.href ? (
    <Link href={view.href} data-now-ended="" className={cls}>
      {body}
    </Link>
  ) : (
    <button type="button" data-now-ended="" onClick={onOpen} className={cls}>
      {body}
    </button>
  );
}

