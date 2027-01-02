"use client";

// Set type that fits its box (the stage, 2026-09-28). Edward writes words of
// any length into a box of any size; the stylesheet gives the size he asked
// for, and this steps the text down (8 % at a time, at most 14 steps) until
// its box no longer overflows — once per text and per resize, never a loop.
// With `clamp` (the stage's words, 2026-12-20: "A thought" at a 1280×800
// tab was cut mid-line at the floor), words that still overflow are clamped
// to the lines that fit whole and end in an ellipsis (display.css).

import { useLayoutEffect, type RefObject } from "react";

const STEP = 0.92;
const MAX_STEPS = 14;
const MIN_PX = 12;

function overflows(box: HTMLElement): boolean {
  // Content pushed out at the top (a bottom-aligned lane) is not in
  // scrollHeight; the first child's own height is.
  const inner = box.firstElementChild as HTMLElement | null;
  return (
    box.scrollHeight > box.clientHeight + 1 ||
    box.scrollWidth > box.clientWidth + 1 ||
    (!!inner && inner.offsetHeight > box.clientHeight + 1)
  );
}

/** How many lines of `lineHeight` px fit whole in `room` px: at least one, none when not laid out. */
export function wholeLines(room: number, lineHeight: number): number {
  if (!(room > 0) || !(lineHeight > 0)) return 0;
  return Math.max(1, Math.floor((room + 1) / lineHeight));
}

function lineHeightPx(text: HTMLElement, px: number): number {
  const raw = (text.style.lineHeight || getComputedStyle(text).lineHeight || "").trim();
  const n = parseFloat(raw);
  if (!Number.isFinite(n) || n <= 0) return px * 1.2; // "normal"
  return raw.endsWith("px") ? n : raw.endsWith("%") ? (px * n) / 100 : px * n;
}

function unclamp(text: HTMLElement): void {
  delete text.dataset.clamped;
  text.style.removeProperty("--clamp-lines");
}

export function fitText(box: HTMLElement, text: HTMLElement, opts: { clamp?: boolean } = {}): void {
  text.style.fontSize = "";
  unclamp(text);
  if (!(box.clientHeight > 0)) return; // not laid out (tests, hidden tab)
  let px = parseFloat(getComputedStyle(text).fontSize);
  for (let i = 0; i < MAX_STEPS && overflows(box) && px > MIN_PX; i++) {
    px = Math.max(MIN_PX, px * STEP);
    text.style.fontSize = `${px.toFixed(1)}px`;
  }
  if (!opts.clamp || !overflows(box)) return;
  const top = text.getBoundingClientRect().top - box.getBoundingClientRect().top;
  const pad = parseFloat(getComputedStyle(box).paddingBottom) || 0;
  const lines = wholeLines(box.clientHeight - pad - top, lineHeightPx(text, px));
  if (!lines) return;
  text.style.setProperty("--clamp-lines", String(lines));
  text.dataset.clamped = "true";
}

export function useFitText(
  boxRef: RefObject<HTMLElement | null>,
  textRef: RefObject<HTMLElement | null>,
  key: string,
  opts: { clamp?: boolean } = {},
): void {
  useLayoutEffect(() => {
    const box = boxRef.current;
    const text = textRef.current;
    if (!box || !text) return;
    const clamp = !!opts.clamp;
    fitText(box, text, { clamp });
    // Inter arriving after the first fit changes the text's size, not its box's (a note's last line was cut).
    let live = true;
    document.fonts?.ready?.then(() => live && fitText(box, text, { clamp })).catch(() => {});
    if (typeof ResizeObserver === "undefined") return () => { live = false; };
    let last = `${box.clientWidth}x${box.clientHeight}`;
    const ro = new ResizeObserver(() => {
      const now = `${box.clientWidth}x${box.clientHeight}`;
      if (now === last) return;
      last = now;
      fitText(box, text, { clamp });
    });
    ro.observe(box);
    return () => {
      live = false;
      ro.disconnect();
    };
  }, [boxRef, textRef, key, opts.clamp]);
}
