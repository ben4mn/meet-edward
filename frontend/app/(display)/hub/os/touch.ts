"use client";

// A finger moving things sideways: weeks, months, days, photos. The page goes
// with the finger, and lets go into the next one or back where it was.
//
// Up and down is the browser's own scrolling (`touch-action: pan-y`); only a
// sideways drag comes here. It needs the panel to send real touches: labwc's
// mouseEmulation must be off (docs/architecture/hub.md).

import { useCallback, useEffect, useMemo, useRef } from "react";
import { flushSync } from "react-dom";

/** How far a finger wanders before it is a drag and not a tap. */
const SLOP = 12;
const GLIDE_MS = 280;

/** Which way a drag is going, once it has gone far enough to tell. */
export function axisOf(dx: number, dy: number): "x" | "y" | null {
  if (Math.max(Math.abs(dx), Math.abs(dy)) < SLOP) return null;
  return Math.abs(dx) > Math.abs(dy) ? "x" : "y";
}

/** Where a sideways drag lands: 1 is onward, -1 is back, 0 is a change of mind. `speed` is px per ms at the end. */
export function landsOn(dx: number, speed: number, width: number): -1 | 0 | 1 {
  const far = Math.abs(dx) > Math.min(160, Math.max(70, width * 0.2));
  const flick = Math.abs(speed) > 0.4 && Math.abs(dx) > 30 && Math.sign(speed) === Math.sign(dx);
  // Pulled out and pushed back again: they thought better of it.
  const back = Math.abs(speed) > 0.4 && Math.sign(speed) !== Math.sign(dx);
  if (back || !(far || flick)) return 0;
  return dx < 0 ? 1 : -1;
}

interface Drag { id: number; x: number; y: number; taken: boolean; trail: [number, number][] }

/**
 * Handlers for the box a finger drags in, and a ref for what moves in it.
 * `pages`: the ones either side are already drawn, so it glides a full width
 * over and only then turns. Without, it turns at once and the new page brings
 * its own way in. `can` says whether there is anything that way.
 */
export function useSwipe<T extends HTMLElement>(onTurn: (n: 1 | -1) => void, { pages = false, can }: { pages?: boolean; can?: (n: 1 | -1) => boolean } = {}) {
  const track = useRef<T>(null);
  const drag = useRef<Drag | null>(null);
  const landing = useRef<{ n: 1 | -1; timer: number } | null>(null);
  const latest = useRef({ onTurn, can });
  latest.current = { onTurn, can };

  const put = useCallback((dx: number, glide: boolean) => {
    const el = track.current;
    if (!el) return;
    el.style.transition = glide ? `transform ${GLIDE_MS}ms cubic-bezier(0.2, 0.85, 0.3, 1)` : "none";
    el.style.transform = dx ? `translate3d(${dx}px, 0, 0)` : "";
  }, []);

  const land = useCallback(() => {
    const l = landing.current;
    if (!l) return;
    landing.current = null;
    window.clearTimeout(l.timer);
    // The new middle page and the track's return are one paint.
    flushSync(() => latest.current.onTurn(l.n));
    put(0, false);
  }, [put]);

  const turn = useCallback((n: 1 | -1) => {
    land();
    if (latest.current.can && !latest.current.can(n)) return put(0, true);
    if (!pages) {
      put(0, false);
      latest.current.onTurn(n);
      return;
    }
    // A page is as wide as the box it moves in, the gap between two included.
    put(-n * (track.current?.parentElement?.clientWidth ?? 0), true);
    landing.current = { n, timer: window.setTimeout(land, GLIDE_MS) };
  }, [land, pages, put]);

  useEffect(() => () => {
    if (landing.current) window.clearTimeout(landing.current.timer);
  }, []);

  // A sideways drag is ours, and the browser has to be told: left alone it
  // takes a quick one for a fling, keeps that running with nothing to scroll,
  // and the next tap only stops it (seen 2026-12-31: every tap in the second
  // after a swipe was lost). React's own touch listeners are passive.
  const box = useRef<HTMLElement | null>(null);
  const claim = useCallback((e: TouchEvent) => {
    if (drag.current?.taken && e.cancelable) e.preventDefault();
  }, []);
  const ref = useCallback((el: HTMLElement | null) => {
    box.current?.removeEventListener("touchmove", claim);
    box.current = el;
    el?.addEventListener("touchmove", claim, { passive: false });
  }, [claim]);

  const handlers = useMemo(() => {
    const drop = (e: React.PointerEvent) => {
      const d = drag.current;
      if (!d || d.id !== e.pointerId) return null;
      drag.current = null;
      return d.taken ? d : null;
    };
    return {
      ref,
      onPointerDown: (e: React.PointerEvent) => {
        if (drag.current && !e.isPrimary) return; // a second finger, or a palm
        land();
        drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, taken: false, trail: [] };
      },
      onPointerMove: (e: React.PointerEvent) => {
        const d = drag.current;
        if (!d || d.id !== e.pointerId) return;
        const dx = e.clientX - d.x;
        if (!d.taken) {
          const way = axisOf(dx, e.clientY - d.y);
          if (way === "y") drag.current = null;
          if (way !== "x") return;
          d.taken = true;
          d.x += Math.sign(dx) * SLOP; // it starts from the finger, without a jump
          e.currentTarget.setPointerCapture?.(e.pointerId);
        }
        d.trail.push([e.timeStamp, e.clientX]);
        while (d.trail.length > 2 && e.timeStamp - d.trail[0][0] > 90) d.trail.shift();
        const at = e.clientX - d.x;
        const n = at < 0 ? 1 : -1;
        // Nothing that way: it gives a little, and no more.
        put(latest.current.can && !latest.current.can(n) ? at * 0.25 : at, false);
      },
      onPointerUp: (e: React.PointerEvent) => {
        const d = drop(e);
        if (!d) return;
        const [t0, x0] = d.trail[0] ?? [e.timeStamp, e.clientX];
        const n = landsOn(e.clientX - d.x, (e.clientX - x0) / Math.max(1, e.timeStamp - t0), track.current?.offsetWidth ?? 0);
        if (n) turn(n);
        else put(0, true);
      },
      onPointerCancel: (e: React.PointerEvent) => {
        if (drop(e)) put(0, true);
      },
    };
  }, [land, put, ref, turn]);

  return { track, turn, handlers };
}

/**
 * The tap that brought the next screen up is spent. Its click comes after the
 * screen has changed, and would land on whatever is under the finger there.
 */
export function spendTap(): void {
  const eat = (e: Event) => {
    e.preventDefault();
    e.stopPropagation();
    done();
  };
  const done = () => {
    window.removeEventListener("click", eat, true);
    window.removeEventListener("pointerdown", done, true);
    window.clearTimeout(id);
  };
  const id = window.setTimeout(done, 500);
  window.addEventListener("click", eat, true);
  window.addEventListener("pointerdown", done, true);
}

/** `data-more` on a scroller while there is more below: the CSS fades its last lines. */
export function useMore<T extends HTMLElement>(): React.RefObject<T> {
  const ref = useRef<T>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const look = () => {
      el.toggleAttribute("data-more", el.scrollHeight - el.scrollTop - el.clientHeight > 6);
    };
    look();
    el.addEventListener("scroll", look, { passive: true });
    const grown = typeof MutationObserver === "undefined" ? null : new MutationObserver(look);
    grown?.observe(el, { childList: true, subtree: true });
    return () => {
      el.removeEventListener("scroll", look);
      grown?.disconnect();
    };
  }, []);
  return ref;
}
