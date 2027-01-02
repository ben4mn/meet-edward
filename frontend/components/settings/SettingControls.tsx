"use client";

// The settings page's hands-on controls: a slider with named stops, the
// night bar for quiet hours, the credit bar with its warning marks, and the
// button that is held rather than tapped. Each shows the value as it moves
// and hands it over once, when the finger lifts.

import React, { useEffect, useRef, useState } from "react";
import { Button, CONTROL } from "@/components/ui";
import { cn } from "@/lib/utils";
import { dayWords, hourWords, quietWindow, type BoardCredit, type BoardRow } from "./settingsBoard";

export type SetValue = (value: string | boolean | null) => void;

const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));

/** What the finger left gives way to the answer: the new value, or a refusal's old one. */
function useLetGo(row: BoardRow, busy: boolean, setHeld: (v: null) => void) {
  useEffect(() => {
    if (!busy) setHeld(null);
  }, [row, busy, setHeld]);
}

function Headline({ children, aside }: { children: React.ReactNode; aside?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <strong className="text-title2 text-text-primary">{children}</strong>
      {aside ? <span className="text-right text-footnote text-text-muted">{aside}</span> : null}
    </div>
  );
}

/** Named stops from less to more. `under` draws what the stop in hand means. */
export function Stops({ row, set, busy, under }: { row: BoardRow; set: SetValue; busy: boolean; under?: (value: string) => React.ReactNode }) {
  const at = Math.max(0, row.options.findIndex((o) => o.value === row.value));
  const [held, setHeld] = useState<number | null>(null);
  useLetGo(row, busy, setHeld);
  const i = clamp(held ?? at, 0, row.options.length - 1);
  const last = Math.max(1, row.options.length - 1);
  const put = () => {
    if (held !== null && held !== at) set(row.options[held].value);
  };
  return (
    <div>
      {under?.(row.options[i].value)}
      <Headline>{row.options[i].label}</Headline>
      <input
        type="range"
        className="set-stops"
        min={0}
        max={last}
        step={1}
        value={i}
        disabled={busy}
        style={{ "--at": i / last } as React.CSSProperties}
        aria-label={row.title}
        aria-valuetext={row.options[i].label}
        onChange={(e) => setHeld(Number(e.target.value))}
        onPointerUp={put}
        onKeyUp={put}
        onBlur={put}
      />
      <div className="flex justify-between text-footnote text-text-muted" aria-hidden>
        <span>{row.ends?.[0]}</span>
        <span>{row.ends?.[1]}</span>
      </div>
    </div>
  );
}

/** The free-time slider's day: a tick for each time he gets up. */
export function DayOfWakes({ hours }: { hours: number }) {
  const ticks = hours > 0 ? Array.from({ length: Math.min(24, Math.floor(24 / hours)) }, (_, i) => (i + 0.5) * hours) : [];
  return (
    <div className="mb-3" aria-hidden>
      <div className="relative h-8 border-b-2 border-border">
        {ticks.map((t, i) => (
          <i key={i} className="set-tick" style={{ left: `${(t / 24) * 100}%` }} />
        ))}
      </div>
      <div className="mt-1 flex justify-between text-caption text-text-muted">
        <span>midnight</span>
        <span>noon</span>
        <span>midnight</span>
      </div>
    </div>
  );
}

const NOON = 12;
const fromNoon = (h: number) => (h - NOON + 24) % 24;

/** Quiet hours on a night that runs from noon to noon. */
export function NightBar({ row, set, busy, onDrag }: { row: BoardRow; set: SetValue; busy: boolean; onDrag?: (on: boolean) => void }) {
  const saved = quietWindow(row.value);
  const usual = quietWindow(row.default) ?? [22, 7];
  const [held, setHeld] = useState<[number, number] | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const hand = useRef<0 | 1 | null>(null);
  const now = useRef<[number, number] | null>(null);
  useLetGo(row, busy, setHeld);
  const [a, b] = held ?? saved ?? usual;
  const off = !saved;
  // Hours that cross noon have no place on this bar: they are typed.
  if (fromNoon(a) >= fromNoon(b)) return <Hours row={row} set={set} busy={busy} />;

  const moved = (which: 0 | 1, h: number): [number, number] =>
    which === 0 ? [(NOON + clamp(h, 0, fromNoon(b) - 1)) % 24, b] : [a, (NOON + clamp(h, fromNoon(a) + 1, 23)) % 24];
  const drag = (e: React.PointerEvent) => {
    const r = box.current?.getBoundingClientRect();
    if (hand.current === null || !r) return;
    now.current = moved(hand.current, Math.round(((e.clientX - r.left) / r.width) * 24));
    setHeld(now.current);
  };
  const drop = () => {
    if (hand.current === null) return;
    hand.current = null;
    onDrag?.(false);
    const [x, y] = now.current ?? [a, b];
    now.current = null;
    if (!saved || x !== saved[0] || y !== saved[1]) set(`${x}-${y}`);
  };
  const handle = (which: 0 | 1, label: string) => {
    const h = which ? b : a;
    return (
      <button
        type="button"
        role="slider"
        className="set-night-hand"
        disabled={off || busy}
        style={{ left: `${(fromNoon(h) / 24) * 100}%` }}
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={23}
        aria-valuenow={h}
        aria-valuetext={hourWords(h)}
        onPointerDown={(e) => {
          hand.current = which;
          e.currentTarget.setPointerCapture?.(e.pointerId);
          onDrag?.(true);
        }}
        onPointerMove={drag}
        onPointerUp={drop}
        onPointerCancel={drop}
        onKeyDown={(e) => {
          const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
          if (!by) return;
          e.preventDefault();
          const [x, y] = moved(which, fromNoon(h) + by);
          if (x !== a || y !== b) set(`${x}-${y}`);
        }}
      />
    );
  };
  return (
    <div>
      <Headline aside={off ? undefined : `${fromNoon(b) - fromNoon(a)} hours`}>{off ? "No quiet hours" : `${hourWords(a)} to ${hourWords(b)}`}</Headline>
      <div ref={box} className={cn("set-night", off && "is-off")}>
        <s style={{ left: 0, width: `${(fromNoon(a) / 24) * 100}%` }} />
        <s style={{ right: 0, width: `${100 - (fromNoon(b) / 24) * 100}%` }} />
        {handle(0, "Quiet from")}
        {handle(1, "Quiet until")}
      </div>
      <div className="mt-2 flex justify-between text-caption text-text-muted" aria-hidden>
        <span>noon</span>
        <span>6 pm</span>
        <span>midnight</span>
        <span>6 am</span>
        <span>noon</span>
      </div>
      <Button variant="ghost" size="sm" disabled={busy} className="-ml-3 mt-1" onClick={() => set(off ? usual.join("-") : "off")}>
        {off ? "Turn quiet hours on" : "Turn quiet hours off"}
      </Button>
    </div>
  );
}

function Hours({ row, set, busy }: { row: BoardRow; set: SetValue; busy: boolean }) {
  const [from, to] = quietWindow(row.value) ?? [22, 7];
  const pick = (label: string, value: number, change: (h: number) => void) => (
    <label className="flex-1 text-footnote text-text-muted">
      {label}
      <select value={value} disabled={busy} onChange={(e) => change(Number(e.target.value))} className={cn(CONTROL, "mt-1 min-h-[44px]")}>
        {Array.from({ length: 24 }, (_, h) => (
          <option key={h} value={h}>
            {hourWords(h)}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <div>
      <div className="flex gap-3">
        {pick("From", from, (h) => set(`${h}-${to}`))}
        {pick("Until", to, (h) => set(`${from}-${h}`))}
      </div>
      <Button variant="ghost" size="sm" disabled={busy} className="-ml-3 mt-1" onClick={() => set("off")}>
        Turn quiet hours off
      </Button>
    </div>
  );
}

/** What is left of the month's credit, with the marks where he warns. */
export function CreditBar({ row, credit, set, busy }: { row: BoardRow; credit: BoardCredit; set: SetValue; busy: boolean }) {
  const saved = (row.value ?? "").split(",").map(Number).filter((n) => n > 0);
  const [held, setHeld] = useState<number[] | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const hand = useRef<number | null>(null);
  const now = useRef<number[] | null>(null);
  useLetGo(row, busy, setHeld);
  const marks = held ?? saved;
  const of = Math.max(credit.of, credit.left, ...saved, 1);
  const moved = (i: number, v: number) => marks.map((m, k) => (k === i ? clamp(Math.round(v), (marks[i + 1] ?? 0) + 1, (marks[i - 1] ?? of + 1) - 1) : m));
  const step = (v: number) => (v < 5 ? v : Math.round(v / 5) * 5);
  const drop = () => {
    if (hand.current === null) return;
    hand.current = null;
    const put = now.current;
    now.current = null;
    if (put && put.join() !== saved.join()) set(put.join(","));
  };
  return (
    <div>
      <Headline aside={[`of $${Math.round(credit.of)}`, credit.renews_on ? `until ${dayWords(credit.renews_on)}` : ""].filter(Boolean).join(", ")}>
        ${Math.round(credit.left)} left
      </Headline>
      <div ref={box} className="set-credit">
        <i style={{ width: `${clamp((credit.left / of) * 100, 0, 100)}%` }} />
        {marks.map((m, i) => (
          <button
            key={i}
            type="button"
            role="slider"
            disabled={busy}
            style={{ left: `${(m / of) * 100}%` }}
            aria-label="Warn at"
            aria-valuemin={1}
            aria-valuemax={Math.round(of)}
            aria-valuenow={m}
            aria-valuetext={`$${m}`}
            onPointerDown={(e) => {
              // Marks can stand close together: the finger takes the nearest.
              const r = box.current?.getBoundingClientRect();
              const v = r ? ((e.clientX - r.left) / r.width) * of : m;
              hand.current = marks.reduce((best, x, k) => (Math.abs(x - v) < Math.abs(marks[best] - v) ? k : best), i);
              e.currentTarget.setPointerCapture?.(e.pointerId);
            }}
            onPointerMove={(e) => {
              const r = box.current?.getBoundingClientRect();
              if (hand.current === null || !r) return;
              now.current = moved(hand.current, step(((e.clientX - r.left) / r.width) * of));
              setHeld(now.current);
            }}
            onPointerUp={drop}
            onPointerCancel={drop}
            onKeyDown={(e) => {
              const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
              if (!by) return;
              e.preventDefault();
              const put = moved(i, m + by);
              if (put.join() !== marks.join()) set(put.join(","));
            }}
          >
            <span>${m}</span>
          </button>
        ))}
      </div>
      <p className="text-footnote text-text-muted">I tell you when it falls to each mark. Drag them.</p>
    </div>
  );
}

const HOLD_MS = 1100;

/** Held until it fills; let go early and nothing happened. */
export function HoldButton({ words, busy, onDone }: { words: string; busy: boolean; onDone: () => void }) {
  const [on, setOn] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const stop = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    setOn(false);
  };
  const start = () => {
    if (timer.current || busy) return;
    setOn(true);
    timer.current = setTimeout(() => {
      stop();
      onDone();
    }, HOLD_MS);
  };
  useEffect(() => () => void (timer.current && clearTimeout(timer.current)), []);
  return (
    <button
      type="button"
      disabled={busy}
      className={cn("set-hold", on && "is-held")}
      onPointerDown={start}
      onPointerUp={stop}
      onPointerLeave={stop}
      onPointerCancel={stop}
      onContextMenu={(e) => e.preventDefault()}
      onKeyDown={(e) => {
        if (e.key === " " || e.key === "Enter") {
          e.preventDefault();
          start();
        }
      }}
      onKeyUp={stop}
      onBlur={stop}
    >
      <span>{words}</span>
      <span aria-hidden className="set-hold-over">
        {words}
      </span>
    </button>
  );
}
