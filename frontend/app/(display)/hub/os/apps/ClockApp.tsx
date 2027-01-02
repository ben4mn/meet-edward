"use client";

// The clock across the room: a plain dial, the whole day as a ring with
// what is on it, other cities, and a stopwatch.

import { useEffect, useRef, useState } from "react";

import { formatClock } from "@/lib/time";

import { usePoll } from "../../../display/hooks/usePoll";
import { setIdleHold } from "../../lib/hold";
import { fetchHubCalendar } from "../../lib/hubApi";
import type { HubCalendar } from "../../lib/types";
import { toneOf } from "../EventSheet";
import { Segments } from "../Segments";

type Face = "dial" | "day" | "world" | "stopwatch";
const FACES: [Face, string][] = [["dial", "Clock"], ["day", "My day"], ["world", "World"], ["stopwatch", "Stopwatch"]];
const CITIES: [string, string][] = [["New York", "America/New_York"], ["Los Angeles", "America/Los_Angeles"], ["London", "Europe/London"], ["Tokyo", "Asia/Tokyo"]];

function useSecond(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    let id = 0;
    const beat = () => {
      setNow(new Date());
      id = window.setTimeout(beat, 1000 - (Date.now() % 1000));
    };
    id = window.setTimeout(beat, 1000 - (Date.now() % 1000));
    return () => window.clearTimeout(id);
  }, []);
  return now;
}

const at = (r: number, deg: number): [number, number] => [200 + r * Math.sin((deg * Math.PI) / 180), 200 - r * Math.cos((deg * Math.PI) / 180)];

function Dial({ now }: { now: Date }) {
  const s = now.getSeconds();
  const m = now.getMinutes() + s / 60;
  const h = (now.getHours() % 12) + m / 60;
  return (
    <svg viewBox="0 0 400 400" className="os-dial" role="img" aria-label={formatClock(now)}>
      {Array.from({ length: 60 }, (_, i) => (
        <rect key={i} x={i % 5 ? 199 : 197.5} y="6" width={i % 5 ? 2 : 5} height={i % 5 ? 9 : 20} rx="2" fill="#fff" opacity={i % 5 ? 0.35 : 1} transform={`rotate(${i * 6} 200 200)`} />
      ))}
      {[12, 3, 6, 9].map((n) => {
        const [x, y] = at(138, n * 30);
        return <text key={n} x={x} y={y + 16} textAnchor="middle" fontSize="38" fontWeight="600" fill="#fff">{n}</text>;
      })}
      <g className="os-hand" data-hand="hour"><rect x="194" y="98" width="12" height="112" rx="6" fill="#fff" transform={`rotate(${h * 30} 200 200)`} /></g>
      <g className="os-hand" data-hand="minute"><rect x="196" y="40" width="8" height="170" rx="4" fill="#fff" transform={`rotate(${m * 6} 200 200)`} /></g>
      <g transform={`rotate(${s * 6} 200 200)`}><rect x="198.7" y="24" width="2.6" height="208" rx="1.3" fill="#ff7a1a" /></g>
      <circle cx="200" cy="200" r="8" fill="#ff7a1a" />
    </svg>
  );
}

/** Midnight at the bottom, noon at the top: the day goes round like the sun. */
function DayRing({ now, today }: { now: Date; today: string }) {
  const { data } = usePoll<HubCalendar>(() => fetchHubCalendar(today, 1), 60_000, [today]);
  const events = (data?.days?.[0]?.events ?? []).filter((e) => !e.all_day);
  const deg = (d: Date) => ((d.getHours() + d.getMinutes() / 60) / 24) * 360 + 180;
  const here = at(168, deg(now));
  const next = events.find((e) => new Date(e.start) > now);
  const gap = next ? Math.round((new Date(next.start).getTime() - now.getTime()) / 60_000) : 0;
  return (
    <div className="os-dayring">
      <svg viewBox="0 0 400 400" className="os-dial" role="img" aria-label="Today, around the clock">
        <circle cx="200" cy="200" r="168" fill="none" stroke="#fff" strokeOpacity=".12" strokeWidth="26" />
        {events.map((e) => {
          const a = deg(new Date(e.start));
          const b = a + Math.max(5, Math.min(180, ((new Date(e.end).getTime() - new Date(e.start).getTime()) / 86_400_000) * 360));
          const [x1, y1] = at(168, a);
          const [x2, y2] = at(168, b);
          return <path key={e.id} className="os-arc" pathLength={1} data-tone={toneOf(e)} d={`M${x1} ${y1}A168 168 0 0 1 ${x2} ${y2}`} fill="none" strokeWidth="26" strokeLinecap="round" />;
        })}
        <circle cx={here[0]} cy={here[1]} r="19" fill="#ffd34d" stroke="#0c0e12" strokeWidth="6" />
        {([["noon", 0], ["6 pm", 90], ["midnight", 180], ["6 am", 270]] as [string, number][]).map(([n, a]) => {
          const [x, y] = at(a % 180 ? 128 : 124, a);
          return <text key={n} x={x} y={y + 6} textAnchor="middle" fontSize="17" fill="#fff" opacity=".7">{n}</text>;
        })}
        <text x="200" y="213" textAnchor="middle" fontSize="38" fontWeight="600" fill="#fff">{formatClock(now)}</text>
      </svg>
      <div>
        {next ? (
          <>
            <p>{gap >= 60 ? `${Math.floor(gap / 60)} hr${gap % 60 ? ` ${gap % 60} min` : ""}` : `${gap} min`} until</p>
            <h2>{next.title}</h2>
            <p>{formatClock(new Date(next.start))}{next.where && `, ${next.where}`}</p>
          </>
        ) : (
          <h2>The rest of today is yours.</h2>
        )}
      </div>
    </div>
  );
}

function World({ now }: { now: Date }) {
  return (
    <div className="os-world">
      {CITIES.map(([city, zone]) => {
        const local = new Date(now.toLocaleString("en-US", { timeZone: zone }));
        const diff = Math.round((local.getTime() - now.getTime()) / 3_600_000);
        const night = local.getHours() < 6 || local.getHours() >= 19;
        return (
          <section key={zone} data-night={night || undefined}>
            <h2>{city}</h2>
            <p>{formatClock(local)}</p>
            <small>{local.getDate() === now.getDate() ? "Today" : local > now ? "Tomorrow" : "Yesterday"}, {diff === 0 ? "same time" : `${Math.abs(diff)} hr ${diff > 0 ? "ahead" : "behind"}`}</small>
          </section>
        );
      })}
    </div>
  );
}

function Stopwatch() {
  const [base, setBase] = useState(0);
  const [since, setSince] = useState<number | null>(null);
  const [laps, setLaps] = useState<number[]>([]);
  const out = useRef<HTMLParagraphElement>(null);
  const total = () => base + (since === null ? 0 : Date.now() - since);
  const say = (ms: number) => `${Math.floor(ms / 60_000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}.${Math.floor(ms / 100) % 10}`;
  useEffect(() => {
    setIdleHold("stopwatch", since !== null);
    if (since === null) return;
    // The digits are written to the element: ten renders a second is a lot for the Pi.
    const id = setInterval(() => {
      if (out.current) out.current.textContent = say(base + Date.now() - since);
    }, 100);
    return () => {
      clearInterval(id);
      setIdleHold("stopwatch", false);
    };
  }, [since, base]);
  const running = since !== null;
  return (
    <div className="os-stop">
      <p ref={out}>{say(total())}</p>
      <div>
        <button className="os-big" data-kind="quiet" disabled={!running && !base} onClick={() => (running ? setLaps([total(), ...laps]) : (setBase(0), setLaps([])))}>{running ? "Lap" : "Reset"}</button>
        <button className="os-big" data-kind={running ? "stop" : "go"} onClick={() => (running ? (setBase(total()), setSince(null)) : setSince(Date.now()))}>{running ? "Stop" : "Start"}</button>
      </div>
      <ol reversed>{laps.slice(0, 4).map((l, i) => <li key={l}>Lap {laps.length - i} <b>{say(l - (laps[i + 1] ?? 0))}</b></li>)}</ol>
    </div>
  );
}

export function ClockApp({ today }: { today: string }) {
  const [face, setFace] = useState<Face>("dial");
  const now = useSecond();
  return (
    <div className="os-app os-clock">
      <header className="os-head"><Segments label="Clock" value={face} options={FACES} onPick={setFace} /></header>
      <div className="os-clock-body" key={face}>
        {face === "dial" && (
          <div className="os-dialwrap">
            <Dial now={now} />
            <div><p className="os-digital">{formatClock(now)}</p><p>{now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</p></div>
          </div>
        )}
        {face === "day" && <DayRing now={now} today={today} />}
        {face === "world" && <World now={now} />}
        {face === "stopwatch" && <Stopwatch />}
      </div>
    </div>
  );
}
