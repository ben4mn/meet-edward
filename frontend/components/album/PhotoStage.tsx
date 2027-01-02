"use client";

// The photo itself, under the fingers: pinch, double tap or scroll to look
// closely, drag to move about, swipe to the next one, pull down to put it away.
// The geometry is lib/photoZoom.ts; this file turns pointers into it.
//
// Rules that hold:
// - A finger moves pixels, not React state: every move writes a transform
//   to the element, so a 12-megapixel photo keeps up with a thumb.
// - The neighbours are already there, each keyed by its name, so a swipe
//   ends on the very <img> seen sliding in.
// - No will-change on the zoomed photo: Safari would keep the small
//   texture and a close look would be a blur.

import React, { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { cn } from "@/components/ui/cn";
import { spokenName, type AlbumPhoto } from "@/lib/album";
import { REST, closeUpScale, fitSize, maxScale, settle, stretch, zoomAt, type Point, type View } from "@/lib/photoZoom";
import type { AlbumApi } from "./albumApi";

const GAP = 24;
const SLOP = 8;
const DOUBLE_TAP_MS = 320;
const GLIDE_MS = 240;
const EASE = "cubic-bezier(.22,1,.36,1)";

export interface StageHandle {
  /** Slide to a neighbour, then say so. */
  glide: (delta: 1 | -1) => void;
  zoomBy: (factor: number) => void;
  reset: () => void;
  /** Shrink back into the album at `to` (its cell, when it is on screen). */
  leave: (to: DOMRect | null, done: () => void) => void;
}

export interface PhotoStageProps {
  photo: AlbumPhoto;
  before?: AlbumPhoto;
  after?: AlbumPhoto;
  api: AlbumApi;
  busy: boolean;
  /** The cell it was opened from; it grows out of there once. */
  from: DOMRect | null;
  onStep: (delta: 1 | -1) => void;
  onTap: () => void;
  onDismiss: () => void;
  onPullUp: () => void;
  /** 0 = in place, 1 = nearly gone. */
  onPull: (amount: number) => void;
  onZoom: (scale: number) => void;
}

const still = () =>
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
    : false;
/** jsdom and reduced motion: go straight to the end. */
const canMove = (el: Element | null) => Boolean(el && typeof el.animate === "function" && !still());

type Mode = "none" | "undecided" | "swipe" | "pull" | "pan" | "pinch";

export const PhotoStage = forwardRef<StageHandle, PhotoStageProps>(function PhotoStage(props, ref) {
  const { photo, before, after, api, busy, from } = props;
  const stage = useRef<HTMLDivElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const cb = useRef(props);
  cb.current = props;

  const view = useRef<View>(REST);
  const pointers = useRef(new Map<number, Point>());
  const mode = useRef<Mode>("none");
  /** Two fingers were down in this touch: what is left of it is no tap. */
  const pinched = useRef(false);
  const start = useRef({ at: { x: 0, y: 0 }, view: REST, dist: 1, time: 0 });
  const last = useRef({ x: 0, y: 0, t: 0, vx: 0, vy: 0 });
  const tap = useRef<{ t: number; at: Point; timer: ReturnType<typeof setTimeout> } | null>(null);
  const pending = useRef<{ timer: ReturnType<typeof setTimeout>; run: () => void } | null>(null);

  const current = () => stage.current?.querySelector<HTMLElement>("[data-current] [data-zoom]") ?? null;
  const sizes = useCallback(() => {
    const el = stage.current;
    const box = { w: el?.clientWidth || 1, h: el?.clientHeight || 1 };
    const img = el?.querySelector<HTMLImageElement>("[data-current] img");
    const natural = { w: img?.naturalWidth || 0, h: img?.naturalHeight || 0 };
    return { box, fit: fitSize(natural, box), max: maxScale(natural, box), closeUp: closeUpScale(natural, box) };
  }, []);

  const draw = useCallback((v: View, ms = 0) => {
    const el = current();
    const was = view.current.scale;
    view.current = v;
    if (el) {
      el.style.transition = ms && !still() ? `transform ${ms}ms ${EASE}` : "none";
      el.style.transform = v.scale === 1 && !v.x && !v.y ? "" : `translate3d(${v.x}px, ${v.y}px, 0) scale(${v.scale})`;
    }
    if (stage.current) stage.current.style.cursor = v.scale > 1 ? "grab" : "";
    if (was !== v.scale) cb.current.onZoom(v.scale);
  }, []);

  const slide = useCallback((x: number, ms = 0) => {
    const el = track.current;
    if (!el) return;
    el.style.transition = ms ? `transform ${ms}ms ${EASE}` : "none";
    el.style.transform = x ? `translate3d(${x}px, 0, 0)` : "";
  }, []);

  const flush = useCallback(() => {
    const p = pending.current;
    if (!p) return;
    clearTimeout(p.timer);
    pending.current = null;
    p.run();
  }, []);

  const glide = useCallback(
    (delta: 1 | -1) => {
      flush();
      const there = delta > 0 ? cb.current.after : cb.current.before;
      if (!there || !canMove(track.current)) return cb.current.onStep(delta);
      slide(-delta * ((stage.current?.clientWidth ?? 0) + GAP), GLIDE_MS);
      const run = () => cb.current.onStep(delta);
      pending.current = {
        run,
        timer: setTimeout(() => {
          pending.current = null;
          run();
        }, GLIDE_MS),
      };
    },
    [flush, slide],
  );

  // Another photo is in the middle now: it starts whole, and the track is home.
  useLayoutEffect(() => {
    slide(0);
    stage.current?.querySelectorAll<HTMLElement>("[data-zoom]").forEach((el) => {
      el.style.transition = "none";
      el.style.transform = "";
    });
    draw(REST);
  }, [photo.name, slide, draw]);

  // The stage changed size (turned phone, details open): keep the photo inside it.
  useEffect(() => {
    if (typeof ResizeObserver === "undefined" || !stage.current) return;
    const ro = new ResizeObserver(() => {
      const { box, fit, max } = sizes();
      draw(settle(view.current, fit, box, max));
    });
    ro.observe(stage.current);
    return () => ro.disconnect();
  }, [draw, sizes]);

  useEffect(
    () => () => {
      if (tap.current) clearTimeout(tap.current.timer);
      if (pending.current) clearTimeout(pending.current.timer);
    },
    [],
  );

  // It grows out of the tapped cell.
  const opened = useRef(false);
  useLayoutEffect(() => {
    if (opened.current) return;
    opened.current = true;
    const el = track.current;
    if (!el || !from || !canMove(el)) return;
    el.animate([{ transform: towards(from, el), opacity: 0.4 }, { transform: "none", opacity: 1 }], { duration: 280, easing: EASE });
  }, [from]);

  const zoomTo = useCallback(
    (scale: number, at: Point, ms: number) => {
      const { box, fit, max } = sizes();
      draw(settle(zoomAt(view.current, Math.min(max, Math.max(1, scale)), at), fit, box, max), ms);
    },
    [draw, sizes],
  );

  useImperativeHandle(
    ref,
    () => ({
      glide,
      zoomBy: (factor) => zoomTo(view.current.scale * factor, { x: 0, y: 0 }, GLIDE_MS),
      reset: () => draw(REST, GLIDE_MS),
      leave: (to, done) => {
        const el = track.current;
        if (!el || !canMove(el)) return done();
        const now = el.style.transform || "none";
        const end = to ? towards(to, el) : `${now === "none" ? "" : now} scale(.9)`;
        const a = el.animate([{ transform: now, opacity: 1 }, { transform: end, opacity: to ? 0.3 : 0 }], {
          duration: 190,
          easing: "cubic-bezier(.4,0,1,1)",
          fill: "forwards",
        });
        a.onfinish = done;
        a.oncancel = done;
      },
    }),
    [draw, glide, zoomTo],
  );

  const point = (e: { clientX: number; clientY: number }): Point => {
    const r = stage.current?.getBoundingClientRect();
    return r ? { x: e.clientX - r.left - r.width / 2, y: e.clientY - r.top - r.height / 2 } : { x: 0, y: 0 };
  };

  // The wheel (and a trackpad's pinch) zooms where the pointer is. React's
  // own onWheel is passive and could not keep the page still.
  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      zoomTo(view.current.scale * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0025)), point(e), 0);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoomTo]);

  const begin = () => {
    const [a, b] = Array.from(pointers.current.values());
    start.current = {
      at: b ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : a,
      view: view.current,
      dist: b ? Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)) : 1,
      time: Date.now(),
    };
    last.current = { x: start.current.at.x, y: start.current.at.y, t: Date.now(), vx: 0, vy: 0 };
  };

  const onDown = (e: React.PointerEvent) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    flush();
    if (pointers.current.size >= 2) return;
    try {
      stage.current?.setPointerCapture(e.pointerId);
    } catch {
      /* a synthetic pointer has nothing to capture */
    }
    pointers.current.set(e.pointerId, point(e));
    if (pointers.current.size === 2) {
      // A second finger takes over from whatever the first had begun.
      slide(0);
      cb.current.onPull(0);
      mode.current = "pinch";
      pinched.current = true;
    } else {
      pinched.current = false;
      mode.current = view.current.scale > 1 ? "pan" : "undecided";
    }
    begin();
  };

  const onMove = (e: React.PointerEvent) => {
    if (!pointers.current.has(e.pointerId)) return;
    pointers.current.set(e.pointerId, point(e));
    const s = start.current;
    const [a, b] = Array.from(pointers.current.values());
    const at = b ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : a;
    const dx = at.x - s.at.x;
    const dy = at.y - s.at.y;

    const now = Date.now();
    const dt = Math.max(1, now - last.current.t);
    last.current = {
      x: at.x,
      y: at.y,
      t: now,
      vx: 0.6 * ((at.x - last.current.x) / dt) + 0.4 * last.current.vx,
      vy: 0.6 * ((at.y - last.current.y) / dt) + 0.4 * last.current.vy,
    };

    if (mode.current === "undecided") {
      if (Math.hypot(dx, dy) < SLOP) return;
      mode.current = Math.abs(dx) > Math.abs(dy) ? "swipe" : "pull";
    }
    const { box, fit, max } = sizes();
    if (mode.current === "pinch" && b) {
      const raw = s.view.scale * (Math.hypot(a.x - b.x, a.y - b.y) / s.dist);
      const scale = raw < 1 ? 1 - (1 - raw) * 0.4 : raw > max ? max + (raw - max) * 0.2 : raw;
      const v = zoomAt(s.view, scale, s.at);
      draw(stretch({ scale, x: v.x + dx, y: v.y + dy }, fit, box));
    } else if (mode.current === "pan") {
      draw(stretch({ ...s.view, x: s.view.x + dx, y: s.view.y + dy }, fit, box));
    } else if (mode.current === "swipe") {
      const there = dx < 0 ? cb.current.after : cb.current.before;
      slide(there ? dx : dx * 0.3);
    } else if (mode.current === "pull") {
      if (dy <= 0) {
        cb.current.onPull(0);
        draw(REST);
        return;
      }
      const amount = Math.min(1, dy / 320);
      cb.current.onPull(amount);
      const el = track.current;
      if (el) {
        el.style.transition = "none";
        el.style.transform = `translate3d(${dx}px, ${dy}px, 0) scale(${1 - amount * 0.25})`;
      }
    }
  };

  const onUp = (e: React.PointerEvent, cancelled = false) => {
    if (!pointers.current.delete(e.pointerId)) return;
    const m = mode.current;
    const s = start.current;
    const l = last.current;
    const { box, fit, max } = sizes();
    if (pointers.current.size > 0) {
      // One finger left of a pinch: the photo rests, and it drags from there.
      draw(settle(view.current, fit, box, max), GLIDE_MS);
      mode.current = view.current.scale > 1 ? "pan" : "none";
      begin();
      return;
    }
    mode.current = "none";
    const at = { x: l.x, y: l.y };
    const dx = at.x - s.at.x;
    const dy = at.y - s.at.y;

    if (m === "swipe") {
      const far = Math.abs(dx) > box.w * 0.28 || (Math.abs(l.vx) > 0.35 && Math.abs(dx) > 24 && Math.sign(l.vx) === Math.sign(dx));
      if (!cancelled && far) {
        const delta = dx < 0 ? 1 : -1;
        if (delta > 0 ? cb.current.after : cb.current.before) return glide(delta);
      }
      return slide(0, GLIDE_MS);
    }
    if (m === "pull") {
      if (!cancelled && dy > 0 && (dy > 120 || (l.vy > 0.5 && dy > 30))) return cb.current.onDismiss();
      cb.current.onPull(0);
      slide(0, GLIDE_MS);
      if (!cancelled && dy < -48) cb.current.onPullUp();
      return;
    }
    const moved = Math.hypot(dx, dy) >= SLOP;
    if (m === "pan" && moved && !cancelled && !pinched.current && Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy) * 1.5) {
      // Already at this edge and pushed on: the next one, as Photos does.
      const edge = Math.max(0, (fit.w * s.view.scale - box.w) / 2);
      const delta = dx < 0 ? 1 : -1;
      if (Math.sign(dx) * s.view.x >= edge - 1 && (delta > 0 ? cb.current.after : cb.current.before)) return glide(delta);
    }
    if (m === "pinch" || (m === "pan" && moved)) {
      // Let go moving, and it carries on a little.
      const carry = m === "pan" && !cancelled && Date.now() - l.t < 60 ? 160 : 0;
      const v = view.current;
      return draw(settle({ scale: v.scale, x: v.x + l.vx * carry, y: v.y + l.vy * carry }, fit, box, max), carry ? 420 : GLIDE_MS);
    }
    if (cancelled || moved || pinched.current || Date.now() - s.time > 450) return;

    const first = tap.current;
    if (first && Date.now() - first.t < DOUBLE_TAP_MS && Math.hypot(at.x - first.at.x, at.y - first.at.y) < 40) {
      clearTimeout(first.timer);
      tap.current = null;
      if (view.current.scale > 1.05) draw(REST, 300);
      else zoomTo(sizes().closeUp, at, 300);
      return;
    }
    if (first) clearTimeout(first.timer);
    tap.current = {
      t: Date.now(),
      at,
      timer: setTimeout(() => {
        tap.current = null;
        cb.current.onTap();
      }, DOUBLE_TAP_MS),
    };
  };

  const slides: { p: AlbumPhoto; place: -1 | 0 | 1 }[] = [{ p: photo, place: 0 }];
  if (before) slides.push({ p: before, place: -1 });
  if (after) slides.push({ p: after, place: 1 });

  return (
    <div
      ref={stage}
      data-stage=""
      className="absolute inset-0 cursor-zoom-in touch-none select-none overflow-hidden [-webkit-touch-callout:none]"
      onPointerDown={onDown}
      onPointerMove={onMove}
      onPointerUp={(e) => onUp(e)}
      onPointerCancel={(e) => onUp(e, true)}
    >
      <div ref={track} className="absolute inset-0">
        {slides.map(({ p, place }) => (
          <Slide key={p.name} photo={p} place={place} api={api} busy={busy && place === 0} />
        ))}
      </div>
    </div>
  );
});

/** The transform that lays the stage's middle over `to`. */
function towards(to: DOMRect, el: Element): string {
  const r = (el.parentElement ?? el).getBoundingClientRect();
  const k = Math.max(0.05, Math.min(1, Math.max(to.width / r.width, to.height / r.height)));
  return `translate(${to.left + to.width / 2 - r.left - r.width / 2}px, ${to.top + to.height / 2 - r.top - r.height / 2}px) scale(${k})`;
}

function Slide({ photo, place, api, busy }: { photo: AlbumPhoto; place: -1 | 0 | 1; api: AlbumApi; busy: boolean }) {
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  return (
    <div
      data-current={place === 0 ? "" : undefined}
      aria-hidden={place === 0 ? undefined : true}
      className="absolute inset-0"
      style={place === 0 ? undefined : { transform: `translateX(calc(${place * 100}% + ${place * GAP}px))` }}
    >
      <div data-zoom="" className={cn("absolute inset-0 transition-opacity duration-fast", busy && "opacity-40")}>
        {/* The thumbnail is already on the phone: it holds the place while the whole photo arrives. */}
        <div
          aria-hidden
          className="absolute inset-0 bg-contain bg-center bg-no-repeat"
          style={{ backgroundImage: `url("${api.thumb(photo.name)}")` }}
        />
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={api.full(photo.name)}
          alt={place === 0 ? spokenName(photo) : ""}
          draggable={false}
          decoding="async"
          onLoad={() => setState("ready")}
          onError={() => setState("failed")}
          className={cn("absolute inset-0 h-full w-full object-contain", state === "failed" && "invisible")}
        />
      </div>
    </div>
  );
}
