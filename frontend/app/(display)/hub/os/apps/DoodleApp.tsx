"use client";

// Draw something with a finger and leave it on the photo frame, the way a
// note goes on a fridge. It stays until it is taken down.

import { useEffect, useRef, useState } from "react";
import { Undo2 } from "lucide-react";

import { setIdleHold } from "../../lib/hold";
import { setDoodle, useDoodle } from "../lib";

const INKS = ["#1d2025", "#e0402f", "#2f7de0", "#ff9d1a", "#8a5cf0"];
const W = 900;
const H = 560;
type Stroke = { ink: string; pts: [number, number][] };

function draw(ctx: CanvasRenderingContext2D, s: Stroke, from = 1) {
  ctx.strokeStyle = ctx.fillStyle = s.ink;
  ctx.lineWidth = 11;
  ctx.lineCap = ctx.lineJoin = "round";
  if (s.pts.length === 1) {
    ctx.beginPath();
    ctx.arc(s.pts[0][0], s.pts[0][1], 5.5, 0, 7);
    ctx.fill();
    return;
  }
  ctx.beginPath();
  ctx.moveTo(...s.pts[from - 1]);
  for (let i = from; i < s.pts.length; i++) ctx.lineTo(...s.pts[i]);
  ctx.stroke();
}

export function DoodleApp({ onFrame }: { onFrame: () => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const strokes = useRef<Stroke[]>([]);
  const down = useRef<number | null>(null);
  const [count, setCount] = useState(0);
  const [ink, setInk] = useState(INKS[0]);
  const up = useDoodle();

  const paint = () => {
    const ctx = ref.current?.getContext("2d");
    if (!ctx) return;
    ctx.fillStyle = "#fffdf6";
    ctx.fillRect(0, 0, W, H);
    strokes.current.forEach((s) => draw(ctx, s));
  };
  useEffect(paint, []);
  // A half-finished drawing is not idleness.
  useEffect(() => {
    setIdleHold("doodle", count > 0);
    return () => setIdleHold("doodle", false);
  }, [count]);

  const point = (e: { clientX: number; clientY: number }, r: DOMRect): [number, number] => {
    return [((e.clientX - r.left) / r.width) * W, ((e.clientY - r.top) / r.height) * H];
  };

  return (
    <div className="os-app os-doodle">
      <header className="os-head"><h1>Draw</h1></header>
      <div className="os-body">
      <canvas ref={ref} width={W} height={H} aria-label="Drawing"
        onPointerDown={(e) => {
          if (down.current !== null && !e.isPrimary) return; // a palm on the paper
          e.currentTarget.setPointerCapture(e.pointerId);
          down.current = e.pointerId;
          const s = { ink, pts: [point(e, e.currentTarget.getBoundingClientRect())] };
          strokes.current.push(s);
          const ctx = e.currentTarget.getContext("2d");
          if (ctx) draw(ctx, s);
          setCount(strokes.current.length);
        }}
        onPointerMove={(e) => {
          if (down.current !== e.pointerId) return;
          const s = strokes.current[strokes.current.length - 1];
          const from = s.pts.length;
          // Every point the finger passed since the last frame, so a quick curve stays round.
          const passed = e.nativeEvent.getCoalescedEvents?.() ?? [];
          const r = e.currentTarget.getBoundingClientRect();
          (passed.length ? passed : [e.nativeEvent]).forEach((p) => s.pts.push(point(p, r)));
          const ctx = e.currentTarget.getContext("2d");
          if (ctx) draw(ctx, s, from);
        }}
        onPointerUp={(e) => { if (down.current === e.pointerId) down.current = null; }}
        onPointerCancel={(e) => { if (down.current === e.pointerId) down.current = null; }}
      />
      <aside>
        <div className="os-inks">{INKS.map((c, i) => <button key={c} style={{ background: c }} aria-pressed={c === ink} onClick={() => setInk(c)} aria-label={["Black", "Red", "Blue", "Orange", "Purple"][i]} />)}</div>
        <button className="os-pill" disabled={!count} onClick={() => { strokes.current.pop(); setCount(strokes.current.length); paint(); }}><Undo2 aria-hidden /> Undo</button>
        <button className="os-pill" disabled={!count} onClick={() => { strokes.current = []; setCount(0); paint(); }}>Start over</button>
        <span />
        {up && <button className="os-pill" onClick={() => setDoodle(null)}>Take down the last one</button>}
        <button className="os-big" data-kind="light" disabled={!count} onClick={() => {
          if (!ref.current) return;
          setDoodle(ref.current.toDataURL("image/png"));
          onFrame();
        }}>Put it on the frame</button>
      </aside>
      </div>
    </div>
  );
}

/** The drawing, taped to the photo frame. */
export function FrameDoodle() {
  const src = useDoodle();
  if (!src) return null;
  // eslint-disable-next-line @next/next/no-img-element
  return <img className="os-taped" src={src} alt="A drawing someone left" />;
}
