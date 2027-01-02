// Edward's box: the views of him, his foot point, and the picture that covers them. Its own small module so the lazy
// live layer (components/pane/ClayEdward.tsx) can place its canvas without pulling anything else in.

export const FULL_VIEWBOX = "0 0 36 38";
/** The bust: antenna, head and shoulders, square. */
export const BUST_VIEWBOX = "5 0 26 26";
export type PaneVariant = "full" | "bust";

/** viewBox numbers for a variant. */
export function viewBoxOf(variant: PaneVariant): [number, number, number, number] {
  return (variant === "bust" ? BUST_VIEWBOX : FULL_VIEWBOX).split(/\s+/).map(Number) as [number, number, number, number];
}

export const POSTER_FOOT = { x: 18, y: 34 } as const;

/** His picture covers twice the box (72 × 76 units starting at (-18, -19)), so raised arms, props and dangling legs are
 *  never clipped. lib/clay/figure.js frames him to it. */
export const ARTBOARD = { width: 72, height: 76, viewBoxX: -18, viewBoxY: -19 } as const;
