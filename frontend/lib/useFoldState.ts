"use client";

// Fold state for the iPhone Duo (Apple's foldable).
//
// Returns "closed" | "open" | "normal". Every ordinary phone, tablet and
// desktop reads "normal" so nothing changes for them; only the Duo's cover
// and inner screens get their own Today layout (components/today/fold/*).
//
// Primary signal is the viewport size (width + aspect), which every browser
// reports; it is enhanced — never gated — by the CSS Viewport Segments API
// (`horizontal-viewport-segments`) where the browser exposes it (Safari
// support is unconfirmed, so it is strictly optional). classifyFold() is a
// pure function of {width, height, segments} so it is testable without a DOM
// (__tests__/useFoldState.test.ts); the hook only reads those from the
// window and recomputes on resize / orientation / visibility / fold.
//
// This module is the only fold code on /today's first load (it has to decide
// whether to load the rest); it is deliberately tiny, and the layouts
// themselves are an import() in TodayView. Device facts (docs
// iphone-duo-spec.md, ÷~3 dpr → CSS px):
//   cover  (closed) ≈ 466 × 678  → aspect 0.69   narrow, near-square
//   inner  (open)   ≈ 626 × 890  → aspect 0.70    wider,  near-square
//   a normal phone  ≈ 390 × 844  → aspect 0.46    far taller (rules it out)

import { useEffect, useState } from "react";

export type FoldState = "closed" | "open" | "normal";

export interface FoldInputs {
  /** CSS px of the (visual) viewport. */
  width: number;
  height: number;
  /** Horizontal viewport-segment count, when the browser reports it (≥2 = a
   *  hinge divides the viewport side by side: the open book posture). */
  segments?: number;
}

// Breakpoints in CSS px. Both Duo screens are near-square (~0.69–0.70 w/h),
// which is what separates them from an ordinary phone (far taller, ~0.46):
// the squarish band alone rules out every common phone (the widest, the
// iPhone Pro Max, is still ~0.46; the squattest, an old SE, ~0.56). Width
// then tells the cover (~466) from the inner (~626), and the upper open
// bound (720) keeps portrait tablets (iPad mini 744+) out.
const CLOSED_MIN_W = 430;
const CLOSED_MAX_W = 520;
const OPEN_MIN_W = 560;
const OPEN_MAX_W = 720;
const SQUARISH_MIN = 0.6;
const SQUARISH_MAX = 0.85;

/** Pure classification. Unknown / degenerate inputs fall back to "normal". */
export function classifyFold({ width, height, segments }: FoldInputs): FoldState {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    return "normal";
  }
  const aspect = width / height; // w / h

  // Enhancement: two or more segments means a hinge splits the viewport — an
  // OPEN foldable (the cover screen reports 1). A real desktop reports 1, so
  // this is a reliable foldable signal. We drop the UPPER width bound so the
  // Duo held open in landscape (~890px, past the near-square band) still gets
  // the two-pane layout; the lower bound stays, so a stray segment report on a
  // genuinely small screen can't force two panes.
  if (typeof segments === "number" && segments >= 2 && width >= OPEN_MIN_W) {
    return "open";
  }

  if (aspect < SQUARISH_MIN || aspect > SQUARISH_MAX) return "normal";
  if (width >= OPEN_MIN_W && width <= OPEN_MAX_W) return "open";
  if (width >= CLOSED_MIN_W && width <= CLOSED_MAX_W) return "closed";
  return "normal";
}

const SEGMENTS_QUERY = "(horizontal-viewport-segments: 2)";

const DUO_PREF_KEY = "edward_duo";
const DUO_FORCE_COVER_MAX_W = 520;

/** The owner's manual override — "Optimize for iPhone Duo" in Settings → House →
 *  Version. When on, the fold layout and the corner clearance are forced even
 *  if the browser never reports a fold crease (Safari's Viewport Segments
 *  support is unconfirmed on the Duo). Stored per device. */
export function duoForced(): boolean {
  try {
    return window.localStorage.getItem(DUO_PREF_KEY) === "on";
  } catch {
    return false;
  }
}

/** Set the override and tell every live hook to re-read at once. */
export function setDuoMode(on: boolean): void {
  try {
    window.localStorage.setItem(DUO_PREF_KEY, on ? "on" : "off");
  } catch {
    /* private mode */
  }
  try {
    window.dispatchEvent(new Event("edward-duo-change"));
  } catch {
    /* no window */
  }
}

/** Read the live viewport (visualViewport first, per the device notes;
 *  innerWidth/innerHeight as the fallback) plus the segment count, if known. */
function readFoldInputs(): FoldInputs {
  if (typeof window === "undefined") return { width: 0, height: 0 };
  const vv = window.visualViewport;
  const width = (vv && vv.width) || window.innerWidth || 0;
  const height = (vv && vv.height) || window.innerHeight || 0;
  let segments: number | undefined;
  try {
    if (typeof window.matchMedia === "function") {
      if (window.matchMedia(SEGMENTS_QUERY).matches) segments = 2;
      else if (window.matchMedia("(horizontal-viewport-segments: 1)").matches) segments = 1;
    }
  } catch {
    segments = undefined;
  }
  return { width, height, segments };
}

/**
 * The live fold state. SSR-safe: "normal" on the server and on the first
 * client render (so hydration matches and ordinary devices never change),
 * then the real value after mount. A Duo therefore shows the normal layout
 * for one frame before the fold layout swaps in.
 */
export function useFoldState(): FoldState {
  const [state, setState] = useState<FoldState>("normal");

  useEffect(() => {
    if (typeof window === "undefined") return;
    let frame = 0;
    const read = () => {
      let next = classifyFold(readFoldInputs());
      // Manual override: force the fold layout, picking the cover from the
      // inner screen by width alone.
      if (next === "normal" && duoForced()) {
        next = window.innerWidth < DUO_FORCE_COVER_MAX_W ? "closed" : "open";
      }
      setState(next);
    };
    const onChange = () => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        read();
      });
    };
    read(); // first read, synchronously, so the swap happens at once

    const vv = window.visualViewport;
    vv?.addEventListener("resize", onChange);
    window.addEventListener("resize", onChange);
    window.addEventListener("orientationchange", onChange);
    document.addEventListener("visibilitychange", onChange);
    window.addEventListener("edward-duo-change", onChange);
    window.addEventListener("storage", onChange);
    let mql: MediaQueryList | null = null;
    try {
      mql = window.matchMedia?.(SEGMENTS_QUERY) ?? null;
      mql?.addEventListener?.("change", onChange);
    } catch {
      mql = null;
    }

    return () => {
      if (frame) window.cancelAnimationFrame(frame);
      vv?.removeEventListener("resize", onChange);
      window.removeEventListener("resize", onChange);
      window.removeEventListener("orientationchange", onChange);
      document.removeEventListener("visibilitychange", onChange);
      window.removeEventListener("edward-duo-change", onChange);
      window.removeEventListener("storage", onChange);
      mql?.removeEventListener?.("change", onChange);
    };
  }, []);

  return state;
}
