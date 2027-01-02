"use client";

// Draw only the rows that fit whole (lib/fitRows.ts): once per content key
// and per resize of the piece, never a loop. The piece's own box is
// observed, not the card — the card shrinks when a row goes, and watching it
// would refit on its own change.

import { useLayoutEffect, type RefObject } from "react";

import { fitRows } from "../lib/fitRows";

export function useFitRows(boxRef: RefObject<HTMLElement | null>, selector: string, key: string): void {
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const fit = () => fitRows(box, selector);
    fit();
    let live = true;
    // Inter arriving late changes the rows' heights, not the piece's.
    document.fonts?.ready?.then(() => live && fit()).catch(() => {});
    const piece = (box.closest(".st-piece") as HTMLElement | null) ?? box.parentElement;
    if (!piece || typeof ResizeObserver === "undefined") return () => { live = false; };
    let last = `${piece.clientWidth}x${piece.clientHeight}`;
    const ro = new ResizeObserver(() => {
      const now = `${piece.clientWidth}x${piece.clientHeight}`;
      if (now === last) return;
      last = now;
      fit();
    });
    ro.observe(piece);
    return () => {
      live = false;
      ro.disconnect();
    };
  }, [boxRef, selector, key]);
}
