// The geometry of looking closely at a photo (components/album/PhotoStage.tsx):
// where a pinch, a double tap or a drag leaves it. Pure, pinned in
// __tests__/photoZoom.test.ts.
//
// A view is a scale about the stage's centre, then a shift in screen
// pixels. Points are measured from the stage's centre too.

export interface Size {
  w: number;
  h: number;
}
export interface Point {
  x: number;
  y: number;
}
export interface View extends Point {
  scale: number;
}

export const REST: View = { scale: 1, x: 0, y: 0 };
export const MIN_ZOOM = 2.5;
export const MAX_ZOOM = 8;

/** The photo as drawn at scale 1: whole, inside the stage. */
export function fitSize(photo: Size, stage: Size): Size {
  if (photo.w <= 0 || photo.h <= 0) return stage;
  const k = Math.min(stage.w / photo.w, stage.h / photo.h);
  return { w: photo.w * k, h: photo.h * k };
}

/** As far as it is worth going: about two screen pixels per photo pixel. */
export function maxScale(photo: Size, stage: Size): number {
  const fit = fitSize(photo, stage);
  if (photo.w <= 0 || fit.w <= 0) return 4;
  return Math.min(MAX_ZOOM, Math.max(4, (photo.w / fit.w) * 2));
}

/** Where a double tap goes: far enough to fill the stage, at least 2.5×. */
export function closeUpScale(photo: Size, stage: Size): number {
  const fit = fitSize(photo, stage);
  const fill = Math.max(stage.w / fit.w, stage.h / fit.h);
  return Math.min(maxScale(photo, stage), Math.max(MIN_ZOOM, fill));
}

/** Change the scale and keep what is under `at` under it. */
export function zoomAt(view: View, scale: number, at: Point): View {
  const k = scale / view.scale;
  return { scale, x: at.x - (at.x - view.x) * k, y: at.y - (at.y - view.y) * k };
}

function reach(fit: number, stage: number, scale: number): number {
  return Math.max(0, (fit * scale - stage) / 2);
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** The nearest view that is allowed to rest: between whole and `max`, with
 *  no black showing beside a photo that is bigger than the stage. */
export function settle(view: View, fit: Size, stage: Size, max: number): View {
  if (view.scale <= 1.02) return REST;
  const v = view.scale > max ? { ...zoomAt(view, max, { x: 0, y: 0 }) } : view;
  const rx = reach(fit.w, stage.w, v.scale);
  const ry = reach(fit.h, stage.h, v.scale);
  return { scale: v.scale, x: clamp(v.x, -rx, rx), y: clamp(v.y, -ry, ry) };
}

/** Past its edge a photo gives, less and less. */
export function resist(value: number, limit: number): number {
  const over = Math.abs(value) - limit;
  if (over <= 0) return value;
  return Math.sign(value) * (limit + over * 0.35);
}

/** `settle` while the finger is still down: the edges give instead of stopping. */
export function stretch(view: View, fit: Size, stage: Size): View {
  return {
    scale: view.scale,
    x: resist(view.x, reach(fit.w, stage.w, view.scale)),
    y: resist(view.y, reach(fit.h, stage.h, view.scale)),
  };
}
