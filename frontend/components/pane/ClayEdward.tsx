"use client";

// The live Edward: Pebble in clay (lib/clay), on a WebGL canvas over his still.
//
// Loaded lazily (EdwardFigure imports this with React.lazy after first paint), so the engine is in no page's first load.
//
// It reads the figure's attributes, which are already the truth about him: data-mood, data-gaze / data-glance,
// data-hands, data-locomotion and the hub's walking classes, data-prop, .is-live, and the one-shots data-beat and
// data-blink that useEdwardLife writes. A MutationObserver turns each change into inputs (lib/edwardBody.ts
// bodyStateFor), so nothing here decides what he does. The one other thing it asks is what shape he has on
// (lib/clay/worn.ts) and what he asked his body to do (lib/clay/moves.ts): Edward's own choices, and only the live Edward
// takes them up.
//
// Only the live Edward runs continuously. Any other animated Edward moves while something changes (a beat, a blink, a
// mood) and then stops. Everything stops while the tab is hidden or he is off screen.

import React, { useContext, useEffect, useRef, type CSSProperties, type RefObject } from "react";

import { propFor } from "@/lib/edwardProp";
import { PresenceContext } from "@/lib/presenceContext";

import type { ClayFigure, Skin } from "@/lib/clay/figure";
import { MoveRunner, getMoving, onMoving, walkTo } from "@/lib/clay/moves";
import { getWorn, onWorn } from "@/lib/clay/worn";
import type { Mood } from "@/lib/edwardMood";
import {
  BEAT_CLIP_MS,
  bodyStateFor,
  fidgetsAllowed,
  locomotionFromClass,
  pickFidget,
  type BeatInput,
  type BodyState,
  type Locomotion,
} from "@/lib/edwardBody";
import { prefersReducedMotion } from "@/lib/useEdwardLife";

function readAttrs(el: HTMLElement, presenceProp: string) {
  const live = el.classList.contains("is-live");
  return {
    mood: el.getAttribute("data-mood"),
    gaze: el.getAttribute("data-gaze"),
    glance: el.getAttribute("data-glance"),
    hands: el.getAttribute("data-hands"),
    live,
    className: el.className,
    locomotion: el.getAttribute("data-locomotion"),
    // An explicit prop wins; else the live Edward holds the running tool's.
    prop: el.getAttribute("data-prop") ?? (live ? presenceProp : null),
  };
}

const COARSE = 56;
let away: Promise<void> | null = null;
/** His skin, pressed once in a worker for every Edward here. Without workers he is pressed on the page, as ever. */
function pressedAway(give: (detail: number, skin: Skin) => void): Promise<void> {
  return (away ??= new Promise<void>((done) => {
    try {
      const worker = new Worker(new URL("../../lib/clay/press.worker.js", import.meta.url));
      const end = () => {
        worker.terminate();
        done();
      };
      worker.onmessage = ({ data }: MessageEvent<Skin>) => {
        give(COARSE, data);
        end();
      };
      worker.onerror = end;
      worker.postMessage(COARSE);
    } catch {
      done();
    }
  }));
}

export default function ClayEdward({
  rootRef,
  box,
}: {
  rootRef: RefObject<HTMLSpanElement | null>;
  box: CSSProperties;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  // Props tell the truth: only a tool running in the owner's turn, or the broom
  // while the nightly tidy runs, from presence.
  const presenceSignals = useContext(PresenceContext)?.signals;
  const presenceProp = propFor(presenceSignals?.turn?.runningTool ?? null, presenceSignals?.mindWaking?.reason ?? null);
  const presencePropRef = useRef(presenceProp);
  presencePropRef.current = presenceProp;
  const syncRef = useRef<() => void>(() => {});
  useEffect(() => syncRef.current(), [presenceProp]);

  useEffect(() => {
    const root = rootRef.current;
    const canvas = canvasRef.current;
    if (!root || !canvas) return;
    let disposed = false;
    let r: ClayFigure | null = null;
    let last: BodyState | null = null;
    let lastLoco: Locomotion = "idle";
    let settleTimer: ReturnType<typeof setTimeout> | null = null;
    let fidgetTimer: ReturnType<typeof setTimeout> | null = null;
    let mouthFrame = 0;
    let visible = !document.hidden;
    let onScreen = true;

    const isLive = () => root.classList.contains("is-live");
    const running = () => visible && onScreen;

    /** Play now; a non-live Edward pauses again once things settle. */
    const wake = (ms = 700) => {
      if (!r || !running()) return;
      r.play();
      if (isLive()) return;
      if (settleTimer) clearTimeout(settleTimer);
      settleTimer = setTimeout(() => r?.pause(), ms);
    };

    const fireBeat = (b: BeatInput) => {
      if (!r || b === "none") return;
      r.fire(b);
      wake(BEAT_CLIP_MS[b] + 400);
    };

    const scheduleFidget = () => {
      if (fidgetTimer) clearTimeout(fidgetTimer);
      const s = last;
      const mood = root.getAttribute("data-mood") as Mood | null;
      const loco = (root.getAttribute("data-locomotion") ?? locomotionFromClass(root.className)) as Locomotion;
      if (!s || !fidgetsAllowed(mood, loco, s.live)) return;
      const { fidget, inMs } = pickFidget(mood);
      fidgetTimer = setTimeout(() => {
        if (running() && (r?.shape || root.getAttribute("data-mood") !== "idle") && !root.getAttribute("data-beat") && !r?.state.doing && !getMoving()?.moves.length) fireBeat(fidget);
        scheduleFidget();
      }, inMs);
    };

    const sync = () => {
      if (!r) return;
      const next = bodyStateFor(readAttrs(root, presencePropRef.current));
      const changed = !last || (Object.keys(next) as (keyof BodyState)[]).some((k) => next[k] !== last![k]);
      if (!changed) return;
      for (const [k, v] of Object.entries(next)) r.setInput(k, v);
      const loco = (root.getAttribute("data-locomotion") ?? locomotionFromClass(root.className)) as Locomotion;
      if (lastLoco === "fall" && loco !== "fall") fireBeat("land");
      lastLoco = loco;
      const wasLive = last?.live;
      last = next;
      if (next.live && running()) r.play();
      else if (wasLive && !next.live) wake();
      else wake();
      scheduleFidget();
      // Back from under something (a kitchen app): what he put on or asked for meanwhile is his now.
      if (next.live && wasLive === false) {
        dress();
        face();
        moves();
      }
    };

    /** The voice view feeds --mouth (TTS level, lip-sync) and --level (the
     *  mic, while listening) as inline CSS variables, 0…1. */
    const meters = () => {
      cancelAnimationFrame(mouthFrame);
      const lip = root.hasAttribute("data-lipsync");
      const listening = root.getAttribute("data-mood") === "listen";
      if (!lip) r?.setInput("mouth", 0);
      if (!listening) r?.setInput("level", 0);
      if (!lip && !listening) return;
      const read = (name: string) => {
        const v = parseFloat(root.style.getPropertyValue(name) || "0");
        return Math.max(0, Math.min(100, (Number.isFinite(v) ? v : 0) * 100));
      };
      const tick = () => {
        if (lip) r?.setInput("mouth", read("--mouth"));
        if (listening) r?.setInput("level", read("--level"));
        mouthFrame = requestAnimationFrame(tick);
      };
      tick();
    };

    syncRef.current = () => sync();

    const observer = new MutationObserver((records) => {
      for (const rec of records) {
        const name = rec.attributeName;
        if (name === "data-beat") {
          const b = root.getAttribute("data-beat");
          if (b && b !== rec.oldValue) fireBeat(b as BeatInput);
        } else if (name === "data-blink") {
          if (root.hasAttribute("data-blink") && rec.oldValue === null) {
            r?.fire("blink");
            wake(400);
          }
        } else if (name === "data-lipsync" || name === "data-mood") meters();
      }
      sync();
    });

    const onVisibility = () => {
      visible = !document.hidden;
      if (!r) return;
      if (running() && isLive()) r.play();
      else if (!running()) r.pause();
    };
    document.addEventListener("visibilitychange", onVisibility);
    const io = typeof IntersectionObserver === "function"
      ? new IntersectionObserver((entries) => {
          onScreen = entries.some((e) => e.isIntersecting);
          onVisibility();
        })
      : null;
    io?.observe(root);

    const dress = () => {
      if (!r || !isLive()) return;
      r.wear(getWorn());
      wake(2600);
    };
    const undress = onWorn(dress);

    // The pointer is on him: he wakes up and plays, and rests again when it goes. A finger is not a pointer.
    const over = (e: PointerEvent) => {
      if (e.pointerType === "mouse" && isLive() && !prefersReducedMotion()) r?.setInput("hover", e.type === "pointerenter");
      else if (e.type === "pointerleave") r?.setInput("hover", false);
    };
    root.addEventListener("pointerenter", over);
    root.addEventListener("pointerleave", over);

    // The moves he asked for, one after the other, while he stands there with nothing else on.
    const runner = new MoveRunner();
    let moveTimer: ReturnType<typeof setTimeout> | null = null;
    // How he feels, when he says so: a face of his own for a while, or one that goes with the move he is on.
    let own: string | Record<string, unknown> | null = null;
    let withMove: string | null = null;
    let faceTimer: ReturnType<typeof setTimeout> | null = null;
    const feel = () => {
      r?.setFace(withMove ?? own);
      wake(1500);
    };
    const face = () => {
      if (faceTimer) clearTimeout(faceTimer);
      faceTimer = null;
      if (!r || !isLive()) return;
      const on = getMoving()?.face;
      own = on ? on.show : null;
      feel();
      if (on) faceTimer = setTimeout(() => { own = null; feel(); }, Math.min(on.left_s * 1000, 2 ** 31 - 1));
    };
    const moves = () => {
      if (moveTimer) clearTimeout(moveTimer);
      moveTimer = null;
      if (!r || !isLive()) return;
      const more = runner.tick(getMoving(), {
        free: () => running() && (r!.shape ? ["idle", "attention"].includes(r!.state.mood) : !!r!.state.free) && !r!.state.play && !r!.state.doing && !root.getAttribute("data-beat"),
        play: (name) => (r!.shape ? r!.fire("wiggle") : r!.setInput("play", name)), // his stories are Pebble's; another shape has only the wiggle
        fire: (name) => {
          fireBeat(name as BeatInput);
          return BEAT_CLIP_MS[name as keyof typeof BEAT_CLIP_MS] ?? 1500;
        },
        walk: walkTo,
        face: (show) => {
          if (show === withMove) return;
          withMove = show;
          feel();
        },
      }, performance.now());
      if (more) moveTimer = setTimeout(moves, 300);
    };
    const unmove = onMoving(() => {
      face();
      moves();
    });
    const lost = () => root.removeAttribute("data-alive"); // his still comes back
    canvas.addEventListener("webglcontextlost", lost);

    import("@/lib/clay/figure")
      .then(async ({ ClayFigure, giveSkin }) => {
        // On a weak machine (the kitchen Pi has four slow cores) he is pressed coarser, which can't be seen, away from
        // the page's own thread, and moves 20 times a second. Anywhere, only standing there breathing is 20 a second.
        const weak = (navigator.hardwareConcurrency || 8) <= 4;
        if (weak) await pressedAway(giveSkin);
        if (disposed) return;
        r = new ClayFigure(canvas, { detail: weak || canvas.clientWidth < 200 ? COARSE : 76, fps: weak ? 20 : undefined, calm: 20 });
        r.onError = lost;
        sync();
        meters();
        dress();
        face();
        moves();
        r.settle(0.6);
        root.setAttribute("data-alive", "ready");
        if (running()) r.play();
        if (!isLive()) wake(900);
        observer.observe(root, {
          attributes: true,
          attributeOldValue: true,
          attributeFilter: [
            "data-mood", "data-beat", "data-blink", "data-gaze", "data-glance", "data-hands",
            "data-locomotion", "data-prop", "data-lipsync", "class",
          ],
        });
      })
      .catch(lost); // no WebGL 2: a still Edward is better than none

    return () => {
      disposed = true;
      observer.disconnect();
      io?.disconnect();
      undress();
      root.removeEventListener("pointerenter", over);
      root.removeEventListener("pointerleave", over);
      unmove();
      canvas.removeEventListener("webglcontextlost", lost);
      document.removeEventListener("visibilitychange", onVisibility);
      cancelAnimationFrame(mouthFrame);
      for (const t of [settleTimer, fidgetTimer, moveTimer, faceTimer]) if (t) clearTimeout(t);
      root.removeAttribute("data-alive");
      r?.destroy();
      r = null;
    };
  }, [rootRef]);

  return (
    <canvas
      ref={canvasRef}
      className="pane-alive"
      aria-hidden="true"
      style={box}
    />
  );
}
