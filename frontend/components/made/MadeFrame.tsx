"use client";

// One page Edward made (~/edward-home/widgets/<name>.html), live in a
// SANDBOXED iframe (sandbox="allow-scripts", NO allow-same-origin) pointed at
// /api/made/{name}. The HTML never touches the app's DOM — the backend serves
// it under a restrictive CSP into an isolated, opaque-origin frame.

import React, { type ReactNode } from "react";
import { Card } from "@/components/ui/primitives";
import { formatRelative } from "@/lib/time";
import { madeSrc, type MadeWidget } from "@/lib/made";

/** One widget in a sandboxed frame. The frame is the only thing that ever
 *  renders the widget's HTML. `frameClassName` sizes the iframe. */
export function MadeFrame({
  widget,
  now,
  frameClassName = "h-48",
  children,
}: {
  widget: MadeWidget;
  now?: number;
  frameClassName?: string;
  children?: ReactNode;
}) {
  return (
    <Card className="overflow-hidden p-0">
      <div className="flex items-center justify-between gap-3 border-b border-border px-3.5 py-2.5">
        <p className="min-w-0 truncate text-footnote font-medium text-text-primary" title={widget.title}>
          {widget.title}
        </p>
        <div className="flex flex-none items-center gap-2">
          <span className="text-caption tabular-nums text-text-muted" suppressHydrationWarning>
            {formatRelative(widget.modified_at, now ? { now: new Date(now) } : {})}
          </span>
          {children}
        </div>
      </div>
      <iframe
        src={madeSrc(widget.name)}
        title={widget.title}
        loading="lazy"
        // The isolation that matters: scripts may run, but the frame has no
        // access to this origin (no cookies, no storage, no DOM reach-in).
        sandbox="allow-scripts"
        referrerPolicy="no-referrer"
        className={`w-full border-0 bg-surface ${frameClassName}`}
      />
    </Card>
  );
}
