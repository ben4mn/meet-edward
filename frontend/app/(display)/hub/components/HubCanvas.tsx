"use client";

/**
 * The hub's one poll, and Edward's expression surface drawn over whatever
 * hub page is up.
 *
 * (2026-12-20): it used to ask /api/hub/canvas every 4 s on every
 * page (21,600 requests a day for a page almost never changed) while home,
 * the notes and the slideshow kept clocks of their own. Now every beat is
 * one GET /api/hub/live: the canvas and Edward's commands always, plus what
 * the page shows (`view`: home → the counter, idle → the slideshow's note
 * and next event), handed to `onLive`. The clock is lib/live.ts: 10 s while
 * someone is at the counter, 30 s once they leave, a minute at night on the
 * slideshow, backing off while the backend does not answer, paused on a
 * hidden tab. `refreshLive()` asks at once (after a tap changed something).
 *
 * When Edward has put something up — a movie, an image, an alert, a note,
 * an HTML scene — it fills the screen (components/CanvasView.tsx, its own
 * chunk). A tap dismisses it and tells Edward someone did.
 */

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { lazyComponent } from "@/lib/lazyComponent";

import { contentKey, isExpired, type CanvasContent } from "../lib/canvas";
import { dismissCanvas } from "../lib/hubApi";
import { AT_THE_COUNTER_MS, liveIntervalMs, liveUrl, takeCommands, type HubView } from "../lib/live";
import { addTimer } from "../lib/timerStore";
import type { HubLive } from "../lib/types";

const CanvasView = lazyComponent(() => import("./CanvasView").then((mod) => mod.CanvasView));

const CURSOR_KEY = "hub.commandCursor";

function loadCursor(): number {
  try {
    return Number(window.sessionStorage.getItem(CURSOR_KEY)) || 0;
  } catch {
    return 0;
  }
}

let poke: (() => void) | null = null;

/** Ask now rather than at the next beat (a tick, a note, a dose just changed). */
export function refreshLive(): void {
  poke?.();
}

export function HubCanvas({
  view = "page",
  start,
  days,
  night = false,
  onLive,
  onGo,
}: {
  view?: HubView;
  /** Today's date (local), for the calendar parts. */
  start?: string;
  days?: number;
  /** The slideshow's night hours: it asks once a minute then. */
  night?: boolean;
  onLive?: (live: HubLive) => void;
  /** Where Edward asked the hub to turn; true when this page took it there itself. */
  onGo?: (path: string) => boolean;
}) {
  const [content, setContent] = useState<CanvasContent | null>(null);
  const keyRef = useRef("");
  const router = useRouter();
  const onLiveRef = useRef(onLive);
  onLiveRef.current = onLive;
  const onGoRef = useRef(onGo);
  onGoRef.current = onGo;
  const nightRef = useRef(night);
  nightRef.current = night;

  useEffect(() => {
    let alive = true;
    let timer: number | null = null;
    let failures = 0;
    let inFlight = false;
    let again = false;
    // Arriving on a page is (nearly always) a touch.
    let lastTouch = Date.now();

    const schedule = () => {
      if (timer !== null) window.clearTimeout(timer);
      timer = null;
      if (!alive || document.visibilityState !== "visible") return;
      const ms = liveIntervalMs({ view, sinceTouchMs: Date.now() - lastTouch, night: nightRef.current, failures });
      timer = window.setTimeout(() => void tick(), ms);
    };

    const tick = async () => {
      if (inFlight) {
        again = true;
        return;
      }
      inFlight = true;
      try {
        const res = await fetch(liveUrl({ view, after: loadCursor(), start, days }), { credentials: "include" });
        if (!res.ok) throw new Error(`live ${res.status}`);
        const live = (await res.json()) as HubLive;
        failures = 0;
        if (!alive) return;
        if (live.canvas) {
          // What Edward asked the hub to do (a page to turn to, a timer):
          // each once; the backend never replays one older than a minute.
          const { todo, cursor } = takeCommands(live.canvas.commands, loadCursor());
          if (todo.length) {
            try {
              window.sessionStorage.setItem(CURSOR_KEY, String(cursor));
            } catch {
              /* a replay within the minute is the worst case */
            }
            for (const cmd of todo) {
              if (cmd.type === "timer") addTimer(cmd.label, cmd.seconds);
              else if (cmd.type === "go" && !onGoRef.current?.(cmd.path)) router.push(cmd.path);
            }
          }
          const c = live.canvas.content;
          const next = c && !isExpired(c, Date.now()) ? c : null;
          const k = contentKey(next);
          if (k !== keyRef.current) {
            keyRef.current = k;
            setContent(next);
          }
        }
        onLiveRef.current?.(live);
      } catch {
        // Keep whatever is up; the hub tolerates a flaky backend and asks less often.
        failures += 1;
      } finally {
        inFlight = false;
        if (again && alive) {
          again = false;
          void tick();
        } else {
          schedule();
        }
      }
    };

    const onVisible = () => {
      if (document.visibilityState === "visible") void tick();
      else schedule();
    };
    const onTouch = () => {
      const wasAway = Date.now() - lastTouch >= AT_THE_COUNTER_MS;
      lastTouch = Date.now();
      // Someone came back: the next beat comes sooner.
      if (wasAway && view !== "idle") schedule();
    };

    poke = () => void tick();
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("pointerdown", onTouch, { passive: true });
    void tick();
    return () => {
      alive = false;
      if (timer !== null) window.clearTimeout(timer);
      if (poke) poke = null;
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("pointerdown", onTouch);
    };
  }, [view, start, days, router]);

  // Local expiry between polls so a 30s alert really leaves at 30s.
  useEffect(() => {
    if (!content?.expires_at) return;
    const ms = Date.parse(content.expires_at) - Date.now();
    if (ms <= 0) return;
    const id = window.setTimeout(() => {
      keyRef.current = "";
      setContent(null);
    }, ms);
    return () => window.clearTimeout(id);
  }, [content]);

  if (!content) return null;

  const dismiss = () => {
    keyRef.current = "";
    setContent(null);
    dismissCanvas().catch(() => {});
  };

  return <CanvasView content={content} onDismiss={dismiss} />;
}
