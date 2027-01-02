"use client";

// "Now" on Today ): while a wake runs, what Edward is doing — "Reading your
// messages · 40s", his latest scrubbed reasoning line (a new one fades in once)
// and the tools so far as quiet chips — under his greeting, beside the one live
// Edward (the hero avatar is the only thing that loops). Loaded only while a
// wake runs (TodayHero's dynamic import), so the tool labels never weigh on
// /today's first load. Tapping it opens the presence sheet: Now / Next / Recent.

import React, { useEffect, useState } from "react";
import { receiptPhrase } from "@/lib/toolLabels";
import { nowStrip } from "@/lib/nowStrip";
import { useNowLive } from "@/lib/useNowLive";
import type { MindWaking } from "@/lib/mindNowApi";
import { cn } from "@/lib/utils";

function useSecondClock(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  return now;
}

export function NowStripView({
  view,
  onOpen,
}: {
  view: ReturnType<typeof nowStrip>;
  onOpen?: () => void;
}) {
  if (!view) return null;
  return (
    <button
      type="button"
      data-now-strip=""
      onClick={onOpen}
      aria-label={`Now: ${view.headline}${view.line ? `. ${view.line}` : ""}. What I did and am doing`}
      className={cn(
        "relative mt-2.5 block min-h-[44px] w-full rounded-lg border border-terminal/25 bg-terminal/[0.06] px-3 py-2.5 text-left",
        "transition-transform duration-press ease-out active:scale-[.985] motion-reduce:active:scale-100",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60",
      )}
    >
      <span className="block text-caption font-medium tabular-nums text-terminal-strong">{view.headline}</span>
      {view.line ? (
        <span key={view.line} data-now-line="" className="mt-0.5 block animate-fade-in text-body text-text-primary text-pretty">
          {view.line}
        </span>
      ) : null}
      {view.tools.length ? (
        <span className="mt-2 flex flex-wrap gap-1.5" aria-label="Tools so far">
          {view.tools.map((t) => (
            <span
              key={t.label}
              data-now-tool=""
              className={cn(
                "rounded-full bg-surface-3 px-2 py-0.5 text-caption",
                t.running ? "text-terminal-strong" : t.failed ? "text-text-muted line-through" : "text-text-secondary",
              )}
            >
              {t.label}
            </span>
          ))}
        </span>
      ) : null}
    </button>
  );
}

export default function NowStrip({ waking, onOpen }: { waking: MindWaking; onOpen?: () => void }) {
  const live = useNowLive(true);
  const nowMs = useSecondClock();
  return <NowStripView view={nowStrip({ waking, live, nowMs, phrase: receiptPhrase })} onOpen={onOpen} />;
}
