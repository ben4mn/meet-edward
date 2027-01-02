"use client";

// Timers: turn the dial with a finger, name it if you like, start. What is
// running sits beside it as rings that empty.

import { useRef, useState } from "react";
import { X } from "lucide-react";

import { formatClock } from "@/lib/time";

import { fmtLeft } from "../../lib/counter";
import { addTimer, extendTimer, removeTimer, useTick, useTimers } from "../../lib/timerStore";
import { dialMinutes } from "../lib";

const FOR = ["Pasta", "Rice", "Eggs", "Oven", "Laundry", "Tea"];
const QUICK = [1, 5, 10, 20, 30, 45];
const R = 168;
const ROUND = 2 * Math.PI * R;

export function TimersApp() {
  const [min, setMin] = useState(12);
  const [name, setName] = useState<string | null>(null);
  const drag = useRef(false);
  const timers = useTimers();
  useTick(timers.length > 0, 500);
  const now = Date.now();

  const turn = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const dx = e.clientX - (r.left + r.width / 2);
    const dy = e.clientY - (r.top + r.height / 2);
    // The middle is the number, not the dial.
    if (!drag.current && Math.hypot(dx, dy) < r.width * 0.28) return;
    // A first touch goes where the finger is; only a drag is stopped at the top.
    const next = dialMinutes(dx, dy, drag.current ? min : 30);
    drag.current = true;
    setMin(next);
  };
  const a = (min / 60) * 2 * Math.PI;

  return (
    <div className="os-app os-timers">
      <header className="os-head"><h1>Timers</h1></header>
      <div className="os-body">
      <section className="os-setter">
        <svg viewBox="0 0 400 400" className="os-knob" role="slider" tabIndex={0} aria-label="Minutes" aria-valuemin={1} aria-valuemax={60} aria-valuenow={min}
          onKeyDown={(e) => {
            const step = e.key === "ArrowUp" || e.key === "ArrowRight" ? 1 : e.key === "ArrowDown" || e.key === "ArrowLeft" ? -1 : 0;
            if (step) setMin(Math.max(1, Math.min(60, min + step)));
          }}
          onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); turn(e); }}
          onPointerMove={(e) => drag.current && turn(e)}
          onPointerUp={() => { drag.current = false; }}
          onPointerCancel={() => { drag.current = false; }}>
          <circle cx="200" cy="200" r={R} fill="none" stroke="#fff" strokeOpacity=".1" strokeWidth="38" />
          {Array.from({ length: 12 }, (_, i) => <rect key={i} x="198.5" y="62" width="3" height="12" rx="1.5" fill="#fff" opacity=".4" transform={`rotate(${i * 30} 200 200)`} />)}
          <circle cx="200" cy="200" r={R} fill="none" stroke="#ff7a1a" strokeWidth="38" strokeLinecap="round" strokeDasharray={`${(min / 60) * ROUND} ${ROUND}`} transform="rotate(-90 200 200)" />
          <circle cx={200 + R * Math.sin(a)} cy={200 - R * Math.cos(a)} r="15" fill="#fff" />
          <text x="200" y="222" textAnchor="middle" fontSize="104" fontWeight="500" fill="#fff">{min}</text>
          <text x="200" y="258" textAnchor="middle" fontSize="22" fill="#fff" opacity=".65">{min === 1 ? "minute" : "minutes"}</text>
        </svg>
        <button className="os-big" data-kind="timer" onClick={() => { addTimer(name ?? `${min} min`, min * 60); setName(null); }}>
          Start{name ? ` ${name.toLowerCase()}` : ""}
        </button>
      </section>

      <section className="os-running">
        <h2>What for?</h2>
        <div className="os-chips">{FOR.map((f) => <button key={f} aria-pressed={f === name} onClick={() => setName(f === name ? null : f)}>{f}</button>)}</div>
        <h2>Quick start</h2>
        <div className="os-chips">{QUICK.map((q) => <button key={q} onClick={() => { addTimer(name ?? `${q} min`, q * 60); setName(null); }}>{q} min</button>)}</div>
        <h2>Running</h2>
        {timers.length === 0 && <p className="os-dim">Nothing yet. You can start as many as you like.</p>}
        <ul>
          {[...timers].sort((x, y) => x.endsAt - y.endsAt).map((t) => {
            const left = t.endsAt - now;
            const part = Math.max(0, Math.min(1, left / 1000 / (t.total || Math.max(1, left / 1000))));
            return (
              <li key={t.id} data-done={left <= 0 || undefined}>
                <svg viewBox="0 0 60 60" aria-hidden>
                  <circle cx="30" cy="30" r="25" fill="none" stroke="#fff" strokeOpacity=".14" strokeWidth="7" />
                  <circle cx="30" cy="30" r="25" fill="none" stroke="#ff7a1a" strokeWidth="7" strokeLinecap="round" strokeDasharray={`${part * 157} 157`} transform="rotate(-90 30 30)" />
                </svg>
                <span><b>{left <= 0 ? "Done" : fmtLeft(left)}</b><small>{t.label}, ends {formatClock(new Date(t.endsAt))}</small></span>
                <button className="os-pill" onClick={() => extendTimer(t.id, 60)}>+1 min</button>
                <button className="os-round" onClick={() => removeTimer(t.id)} aria-label={`Stop ${t.label}`}><X aria-hidden /></button>
              </li>
            );
          })}
        </ul>
      </section>
      </div>
    </div>
  );
}
