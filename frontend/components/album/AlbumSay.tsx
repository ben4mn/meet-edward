"use client";

// The one line the album says back: what a tap did, what did not save, and Undo.
// Over an open photo it stands under the counter, clear of the caption and the
// buttons; over the album, at the bottom.

import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/components/ui/cn";

export interface Said {
  id: number;
  text: string;
  undo?: () => void;
}

export const SAY_MS = 2800;
export const UNDO_MS = 6000;

const PILL =
  "flex min-h-[44px] items-center gap-1 rounded-full bg-[#2a2e35] px-4 text-footnote text-white shadow-e2 motion-safe:animate-fade-rise";

export function AlbumSay({
  said,
  undo,
  over,
  atTop,
  onUndone,
}: {
  said: Said | null;
  /** The delete that can still be taken back. It keeps its place whatever
   *  else is said meanwhile: losing Undo early would be losing the photo. */
  undo: Said | null;
  /** A photo is open. */
  over: boolean;
  /** The bottom is taken (a photo's buttons, the Select or Arrange bar). */
  atTop: boolean;
  onUndone: () => void;
}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  if (!mounted) return null;
  return createPortal(
    <div
      role="status"
      data-album-say=""
      className={cn(
        "pointer-events-none fixed inset-x-0 z-[210] flex flex-col items-center gap-2 px-4",
        atTop
          ? "top-[calc(env(safe-area-inset-top)+54px)]"
          : "bottom-[calc(max(env(safe-area-inset-bottom),8px)+var(--dock-h,0px)+12px)] md:bottom-6",
      )}
    >
      {undo ? (
        <div key={undo.id} className={PILL}>
          <span className="py-2">{undo.text}</span>
          <button
            type="button"
            onClick={() => {
              undo.undo?.();
              onUndone();
              if (over) document.querySelector<HTMLElement>("[role=dialog] button")?.focus();
            }}
            className="pointer-events-auto -mr-3 h-11 rounded-full px-4 text-callout text-white underline underline-offset-4 active:bg-white/10"
          >
            Undo
          </button>
        </div>
      ) : null}
      {said ? (
        <div key={said.id} className={PILL}>
          <span className="py-2">{said.text}</span>
        </div>
      ) : null}
    </div>,
    document.body,
  );
}
