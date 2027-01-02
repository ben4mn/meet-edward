"use client";

// Cold start only (UX pass 2026-09-26): shapes that match what will land,
// so nothing jumps when it does. Hidden from assistive tech; the page says
// "Loading" once.

import React from "react";

function Bar({ className }: { className: string }) {
  return <span className={`block rounded-full bg-surface-3 motion-safe:animate-pulse ${className}`} />;
}

export function NeedsSkeleton() {
  return (
    <section aria-hidden>
      <div className="space-y-2">
        {[0].map((i) => (
          <div key={i} className="rounded-lg border border-border bg-surface p-3.5 shadow-e1">
            <div className="flex items-start gap-3">
              <span className="h-9 w-9 flex-none rounded-md bg-surface-3 motion-safe:animate-pulse" />
              <div className="min-w-0 flex-1 space-y-2 pt-1">
                <Bar className="h-3.5 w-3/5" />
                <Bar className="h-3 w-4/5" />
                <div className="flex gap-2 pt-2">
                  <span className="h-11 w-24 rounded-md bg-surface-3 motion-safe:animate-pulse md:h-9" />
                  <span className="h-11 w-20 rounded-md bg-surface-3/60 motion-safe:animate-pulse md:h-9" />
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

/** The flow while its chunk is on its way (TodayView, lib/lazyComponent). */
export function FlowSkeleton() {
  return (
    <div aria-hidden className="space-y-5 pt-2">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="flex items-start gap-3">
          <span className="h-7 w-7 flex-none rounded-full bg-surface-3 motion-safe:animate-pulse" />
          <div className="min-w-0 flex-1 space-y-2 pt-1">
            <Bar className="h-3 w-2/3" />
            <Bar className="h-2.5 w-2/5" />
          </div>
        </div>
      ))}
    </div>
  );
}

/** The composer's height, so nothing moves when it lands. */
export function ComposerSpace() {
  return <div aria-hidden className="h-[68px] flex-none" />;
}
