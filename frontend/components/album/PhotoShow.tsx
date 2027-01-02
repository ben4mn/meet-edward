"use client";

// The album, played on the phone: one photo melting into the next, each
// drifting a little closer, its caption underneath. A tap stops on the
// photo that is showing, a swipe turns the page, a pull down leaves; the
// heart is there for the favourites on the way. The phone stays awake.

import React, { useEffect, useRef, useState } from "react";
import { Heart, X } from "lucide-react";
import { cn } from "@/components/ui/cn";
import { formatTaken, stepIndex, swipeStep, type AlbumPhoto } from "@/lib/album";
import type { AlbumApi } from "./albumApi";

const EACH_MS = 5000;
const HINT_MS = 2600;

export function PhotoShow({
  photos,
  start,
  api,
  onStop,
  onLove,
  onLeave,
}: {
  photos: AlbumPhoto[];
  start: string;
  api: AlbumApi;
  /** She tapped: `name` is the photo that was showing. */
  onStop: (name: string) => void;
  onLove: (photo: AlbumPhoto) => void;
  /** Out of the photos altogether. */
  onLeave: () => void;
}) {
  const [at, setAt] = useState(() => Math.max(0, photos.findIndex((p) => p.name === start)));
  const [under, setUnder] = useState<number | null>(null);
  const [hint, setHint] = useState(true);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const moved = useRef(false);
  const stop = useRef<HTMLButtonElement>(null);
  const list = useRef(photos);
  list.current = photos;

  useEffect(() => stop.current?.focus(), []);

  useEffect(() => {
    const t = setTimeout(() => setHint(false), HINT_MS);
    return () => clearTimeout(t);
  }, []);

  // The next photo is on the phone before it is shown; a slow one is waited for.
  useEffect(() => {
    const next = stepIndex(at, list.current.length, 1);
    if (next < 0 || next === at) return;
    let live = true;
    const img = new Image();
    img.src = api.full(list.current[next].name);
    const arrived = typeof img.decode === "function" ? img.decode().catch(() => undefined) : Promise.resolve();
    const t = setTimeout(() => {
      void arrived.then(() => {
        if (!live) return;
        setUnder(at);
        setAt(next);
      });
    }, EACH_MS);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [at, api]);

  useEffect(() => {
    let lock: WakeLockSentinel | null = null;
    let gone = false;
    const hold = () => {
      if (document.visibilityState !== "visible") return;
      navigator.wakeLock
        ?.request("screen")
        .then((l) => (gone ? void l.release() : (lock = l)))
        .catch(() => undefined);
    };
    hold();
    document.addEventListener("visibilitychange", hold);
    return () => {
      gone = true;
      document.removeEventListener("visibilitychange", hold);
      void lock?.release().catch(() => undefined);
    };
  }, []);

  const photo = photos[at] ?? photos[0];
  const below = under === null ? null : photos[under];

  const turn = (delta: 1 | -1) => {
    setUnder(at);
    setAt(stepIndex(at, photos.length, delta));
  };

  const turning = useRef(turn);
  turning.current = turn;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") turning.current(1);
      else if (e.key === "ArrowLeft") turning.current(-1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!photo) return null;

  return (
    <div
      className="absolute inset-0 z-20 touch-none overflow-hidden bg-black text-white"
      onPointerDown={(e) => {
        moved.current = false;
        touch.current = { x: e.clientX, y: e.clientY };
      }}
      onPointerUp={(e) => {
        const from = touch.current;
        touch.current = null;
        if (!from) return;
        const step = swipeStep(e.clientX - from.x, e.clientY - from.y);
        moved.current = step !== 0 || e.clientY - from.y > 80;
        if (step) turn(step);
        else if (moved.current) onLeave();
      }}
    >
      <button
        ref={stop}
        type="button"
        aria-label="Stop the slideshow"
        // A mouse's drag ends in a click too; that one was a swipe.
        onClick={() => (moved.current ? undefined : onStop(photo.name))}
        className="absolute inset-0 h-full w-full outline-none"
      >
        {below && below.name !== photo.name ? <Layer key={below.name} photo={below} api={api} /> : null}
        <Layer key={photo.name} photo={photo} api={api} on />
        <span className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/70 to-transparent px-16 pb-[calc(env(safe-area-inset-bottom)+28px)] pt-20 text-center">
          <span key={photo.name} className="block motion-safe:animate-fade-rise">
            {photo.caption ? <span className="block text-title3">{photo.caption}</span> : null}
            <span className="mt-1 block text-footnote text-white/70">{formatTaken(photo.taken)}</span>
          </span>
        </span>
        <span
          className={cn(
            "pointer-events-none absolute left-1/2 top-[calc(env(safe-area-inset-top)+12px)] -translate-x-1/2 rounded-full bg-black/55 px-3 py-1.5 text-footnote transition-opacity duration-slow",
            hint ? "opacity-100" : "opacity-0",
          )}
        >
          Tap to stop
        </span>
      </button>
      <button
        type="button"
        aria-label="Close the slideshow"
        onClick={onLeave}
        className="absolute left-2 top-[calc(env(safe-area-inset-top)+4px)] flex h-11 w-11 items-center justify-center rounded-full bg-black/30 active:scale-95"
      >
        <X className="h-5 w-5" aria-hidden />
      </button>
      <button
        type="button"
        aria-label="Favourite"
        aria-pressed={photo.favorite}
        onClick={() => onLove(photo)}
        className="absolute bottom-[calc(env(safe-area-inset-bottom)+20px)] right-3 flex h-12 w-12 items-center justify-center rounded-full bg-black/30 transition-transform duration-press active:scale-90"
      >
        <Heart
          key={String(photo.favorite)}
          className={cn("h-6 w-6 motion-safe:animate-scale-in", photo.favorite && "fill-[#ff5c7a] text-[#ff5c7a]")}
          aria-hidden
        />
      </button>
    </div>
  );
}

function Layer({ photo, api, on }: { photo: AlbumPhoto; api: AlbumApi; on?: boolean }) {
  return (
    <span className={cn("absolute inset-0 block bg-black", on && "animate-fade-in [animation-duration:900ms] motion-reduce:[animation-duration:120ms]")}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={api.full(photo.name)} alt="" draggable={false} className="h-full w-full object-contain motion-safe:animate-drift" />
    </span>
  );
}
