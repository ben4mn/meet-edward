"use client";

// The real Edward, alive on the page: the clay engine his app uses (lib/clay), over a still of him. The still is what
// you see until the engine is ready, and for good where WebGL 2 or motion isn't wanted.

import { useEffect, useRef, useState } from "react";
import type { ClayFigure, Skin } from "@/lib/clay/figure";

const DETAIL = 76;
let skin: Promise<void> | null = null;

/** His skin is pressed once, in a worker, for every Edward on the page. */
function pressed(give: (detail: number, skin: Skin) => void): Promise<void> {
  return (skin ??= new Promise<void>((done) => {
    try {
      const worker = new Worker(new URL("../../lib/clay/press.worker.js", import.meta.url));
      const end = () => {
        worker.terminate();
        done();
      };
      worker.onmessage = ({ data }: MessageEvent<Skin>) => {
        give(DETAIL, data);
        end();
      };
      worker.onerror = end;
      worker.postMessage(DETAIL);
    } catch {
      done();
    }
  }));
}

export interface EdwardProps {
  mood?: "idle" | "think" | "work" | "listen" | "speak" | "attention" | "sleepy" | "resting";
  /** What he holds: magnifier, wrench, clipboard, suitcase, envelope, broom. */
  prop?: string;
  /** A feeling, or several ("proud + shy"). */
  face?: string | null;
  /** A shape he is wearing; null is himself. */
  shape?: Record<string, unknown> | null;
  /** A move to make now. Change `n` to ask for the same one again. */
  move?: { name: string; n: number } | null;
  /** He sits, with nothing under him to throw a shadow on. */
  sit?: boolean;
  /** Which way he faces, in degrees; null: his own choice. */
  turn?: number | null;
  still?: string;
  className?: string;
  label?: string;
}

const STORIES = new Set(["look", "hips", "behind", "clasp", "tune", "toss", "scuff", "bead", "dance", "sit", "flex", "moth", "sneeze"]);

export function Edward({ mood = "idle", prop = "none", face = null, shape = null, move = null, sit = false, turn = null, still = "idle", className, label = "Edward, a small round clay robot" }: EdwardProps) {
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const figure = useRef<ClayFigure | null>(null);
  const [alive, setAlive] = useState(false);

  useEffect(() => {
    const el = root.current;
    const view = canvas.current;
    if (!el || !view) return;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
    let gone = false;
    let asked = false;
    let near = false;
    const lost = (why?: unknown) => {
      console.warn("Edward stays a still:", why);
      setAlive(false);
      figure.current?.pause();
    };
    const run = () => {
      const f = figure.current;
      if (!f) return;
      if (near && !document.hidden && !calm.matches) f.play();
      else f.pause();
    };
    const wake = async () => {
      asked = true;
      try {
        const { ClayFigure, giveSkin } = await import("@/lib/clay/figure");
        await pressed(giveSkin);
        if (gone) return;
        const f = new ClayFigure(view, { detail: DETAIL, calm: 24, noShadow: sit });
        if (sit) f.setInput("locomotion", "sit");
        f.onError = lost;
        f.setInput("live", true);
        f.settle(0.6);
        figure.current = f;
        setAlive(true);
        run();
      } catch {
        // No WebGL 2: his still stays.
      }
    };
    const io = new IntersectionObserver(
      ([entry]) => {
        near = entry.isIntersecting;
        if (near && !asked) void wake();
        run();
      },
      { rootMargin: "120px" },
    );
    io.observe(el);
    const over = (e: PointerEvent) => {
      if (e.pointerType === "mouse" && !calm.matches) figure.current?.setInput("hover", e.type === "pointerenter");
    };
    el.addEventListener("pointerenter", over);
    el.addEventListener("pointerleave", over);
    document.addEventListener("visibilitychange", run);
    view.addEventListener("webglcontextlost", lost);
    calm.addEventListener("change", run);
    return () => {
      gone = true;
      io.disconnect();
      el.removeEventListener("pointerenter", over);
      el.removeEventListener("pointerleave", over);
      document.removeEventListener("visibilitychange", run);
      view.removeEventListener("webglcontextlost", lost);
      calm.removeEventListener("change", run);
      figure.current?.destroy();
      figure.current = null;
    };
  }, [sit]);

  useEffect(() => {
    const f = figure.current;
    if (!alive || !f) return;
    f.setInput("mood", mood);
    f.setInput("prop", prop);
    (f.state as { turn?: number | null }).turn = turn;
    f.wear(shape);
    f.setFace(face);
    if (!f.playing) f.settle(2.6);
  }, [alive, mood, prop, shape, face, turn]);

  useEffect(() => {
    const f = figure.current;
    if (!alive || !f || !move) return;
    if (STORIES.has(move.name)) f.setInput("play", move.name);
    else f.fire(move.name);
  }, [alive, move]);

  return (
    <div ref={root} className={`edward ${className ?? ""}`} data-alive={alive || undefined} role="img" aria-label={label}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={`/edward/${still}.webp`} alt="" width={504} height={532} />
      <canvas ref={canvas} aria-hidden="true" />
    </div>
  );
}
