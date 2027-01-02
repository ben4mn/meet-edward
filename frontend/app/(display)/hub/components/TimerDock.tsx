"use client";

// A finished timer rings wherever the hub is — the home page, the grocery
// list, over a video — and stays up until someone taps it. One dock, in
// the shell.

import { useEffect, useRef } from "react";

import { doneTimers } from "../lib/counter";
import { chime, removeTimer, useTick, useTimers } from "../lib/timerStore";

const RING_EVERY_MS = 6000;

export function TimerDock() {
  const timers = useTimers();
  useTick(timers.length > 0, 500);
  const done = doneTimers(timers, Date.now());
  const lastRing = useRef(0);

  useEffect(() => {
    if (!done.length) return;
    if (Date.now() - lastRing.current > RING_EVERY_MS) {
      lastRing.current = Date.now();
      chime();
    }
  });

  if (!done.length) return null;
  return (
    <div className="hub-timerdock" role="alert">
      {done.map((t) => (
        <button key={t.id} className="hub-timerdock-item" onClick={() => removeTimer(t.id)}>
          <span className="hub-timerdock-title">{t.label} timer is done</span>
          <span className="hub-timerdock-hint">Tap to stop</span>
        </button>
      ))}
    </div>
  );
}
