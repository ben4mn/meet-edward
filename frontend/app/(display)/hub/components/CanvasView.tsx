"use client";

/**
 * What Edward put over the hub, drawn (its own chunk — the kiosk
 * loads it only when there is something on the canvas, which is rarely).
 *
 * A video is for cooking along (2026-11-09): it plays beside a strip with
 * the clock, the kitchen timers and the way back (the same button, in the
 * same place, as in every app: os/nav.tsx), and it holds the
 * screensaver off (lib/hold.ts) — a recipe must not turn into a slideshow.
 *
 * HTML scenes run in a sandboxed iframe with no network and no access to
 * the hub's cookie: `sandbox="allow-scripts"` only, content via srcDoc.
 */

import { useEffect } from "react";
import { formatClock } from "@/lib/time";

import { rendererFor, type CanvasContent } from "../lib/canvas";
import { fmtLeft } from "../lib/counter";
import { setIdleHold } from "../lib/hold";
import { addTimer, removeTimer, useTick, useTimers } from "../lib/timerStore";
import { NavBack } from "../os/nav";

const QUICK_TIMERS = [
  { label: "1 min", seconds: 60 },
  { label: "5 min", seconds: 300 },
  { label: "10 min", seconds: 600 },
  { label: "20 min", seconds: 1200 },
];

function CookStrip({ title, onClose }: { title: string | null; onClose: () => void }) {
  const timers = useTimers();
  useTick(true, 1000);
  const now = Date.now();
  return (
    <aside className="hub-cook">
      <NavBack label="Back" onBack={onClose} />
      <div className="hub-cook-clock">{formatClock(new Date(now))}</div>
      {title && <div className="hub-cook-title">{title}</div>}
      <div className="hub-cook-timers">
        {[...timers]
          .sort((a, b) => a.endsAt - b.endsAt)
          .slice(0, 3)
          .map((t) => (
            <button key={t.id} className="hub-cook-timer" data-done={t.endsAt <= now} onClick={() => removeTimer(t.id)} aria-label={`Clear the ${t.label} timer`}>
              <span>{t.endsAt <= now ? "Done" : fmtLeft(t.endsAt - now)}</span>
              <small>{t.label}</small>
            </button>
          ))}
      </div>
      <div className="hub-cook-quick" aria-label="Start a timer">
        {QUICK_TIMERS.map((q) => (
          <button key={q.label} onClick={() => addTimer(q.label, q.seconds)}>
            {q.label}
          </button>
        ))}
      </div>
    </aside>
  );
}

export function CanvasView({ content, onDismiss }: { content: CanvasContent; onDismiss: () => void }) {
  const renderer = rendererFor(content);
  const isVideo = renderer === "iframe-video" || renderer === "video";

  // A video playing, or a recipe page being read, is not idleness.
  const holds = isVideo || renderer === "iframe-web";
  useEffect(() => {
    setIdleHold("canvas-video", holds);
    return () => setIdleHold("canvas-video", false);
  }, [holds]);

  if (isVideo) {
    return (
      <div className="hub-canvas hub-canvas-cook" data-kind="video" role="dialog" aria-label={content.title ?? "Video"}>
        <CookStrip title={content.title} onClose={onDismiss} />
        <div className="hub-cook-stage">
          {renderer === "iframe-video" ? (
            <iframe className="hub-canvas-media" src={content.embed_url ?? ""} allow="autoplay; encrypted-media; fullscreen; picture-in-picture" allowFullScreen title={content.title ?? "video"} />
          ) : (
            <video className="hub-canvas-media" src={content.source ?? ""} autoPlay playsInline controls />
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="hub-canvas" data-kind={content.kind} role="dialog" aria-label="Edward's screen">
      {renderer === "img" && <img className="hub-canvas-media" src={content.source ?? ""} alt={content.title ?? "Edward"} onClick={onDismiss} />}
      {/* A site in its own frame: it may run and scroll, never turn the hub itself to another address. */}
      {renderer === "iframe-web" && <iframe className="hub-canvas-media hub-canvas-web" sandbox="allow-scripts allow-same-origin allow-forms allow-popups" src={content.source ?? ""} title={content.title ?? "website"} />}
      {renderer === "iframe-html" && <iframe className="hub-canvas-media" sandbox="allow-scripts" srcDoc={content.body ?? ""} title={content.title ?? "scene"} />}
      {(renderer === "alert" || renderer === "text") && (
        <button className={`hub-canvas-text ${renderer === "alert" ? "is-alert" : ""}`} onClick={onDismiss}>
          {content.title && <span className="hub-canvas-title">{content.title}</span>}
          <span className="hub-canvas-body">{content.body}</span>
          <span className="hub-canvas-hint">tap to dismiss</span>
        </button>
      )}
      <NavBack label="Back" onBack={onDismiss} />
    </div>
  );
}
