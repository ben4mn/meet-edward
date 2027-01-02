// The dock's icons. Several are alive: the calendar shows today's date, the
// clock tells the time, Photos wears the photo that was just on the frame,
// Timers counts down.

import type { ReactNode } from "react";

import { fmtLeft } from "../lib/counter";

function Tile({ bg, ringing, children }: { bg: string; ringing?: boolean; children: ReactNode }) {
  return (
    <svg viewBox="0 0 80 80" className="os-tile" data-ringing={ringing || undefined} aria-hidden>
      <defs>
        <linearGradient id="os-gloss" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff" stopOpacity=".22" />
          <stop offset=".55" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="80" height="80" rx="21" fill={bg} />
      <rect width="80" height="80" rx="21" fill="url(#os-gloss)" />
      {children}
    </svg>
  );
}

export function CalendarIcon({ now }: { now: Date }) {
  return (
    <Tile bg="#fbfbfa">
      <text x="40" y="24" textAnchor="middle" fontSize="13" fontWeight="700" fill="#e0402f">
        {now.toLocaleDateString([], { weekday: "short" })}
      </text>
      <text x="40" y="62" textAnchor="middle" fontSize="40" fontWeight="500" fill="#17191d">
        {now.getDate()}
      </text>
    </Tile>
  );
}

export function ClockIcon({ now }: { now: Date }) {
  const m = now.getMinutes();
  const h = (now.getHours() % 12) + m / 60;
  return (
    <Tile bg="#343a45">
      <circle cx="40" cy="40" r="30" fill="#fbfbfa" />
      {Array.from({ length: 12 }, (_, i) => (
        <rect key={i} x="39" y="13" width="2" height={i % 3 ? 4 : 7} rx="1" fill="#17191d" transform={`rotate(${i * 30} 40 40)`} />
      ))}
      <rect x="38" y="24" width="4" height="18" rx="2" fill="#17191d" transform={`rotate(${h * 30} 40 40)`} />
      <rect x="38.7" y="16" width="2.6" height="26" rx="1.3" fill="#17191d" transform={`rotate(${m * 6} 40 40)`} />
      <circle cx="40" cy="40" r="3" fill="#ff7a1a" />
    </Tile>
  );
}

export function TimersIcon({ leftMs, part, ringing }: { leftMs: number | null; part: number; ringing: boolean }) {
  const c = 2 * Math.PI * 27;
  return (
    <Tile bg="#ff7a1a" ringing={ringing}>
      <circle cx="40" cy="40" r="27" fill="none" stroke="#fff" strokeOpacity=".32" strokeWidth="6" />
      <circle cx="40" cy="40" r="27" fill="none" stroke="#fff" strokeWidth="6" strokeLinecap="round"
        strokeDasharray={`${c * (leftMs === null ? 0.72 : part)} ${c}`} transform="rotate(-90 40 40)" />
      {leftMs === null ? (
        <path d="M40 27v14l9 5" fill="none" stroke="#fff" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" />
      ) : (
        <text x="40" y="45" textAnchor="middle" fontSize="15" fontWeight="700" fill="#fff">{fmtLeft(leftMs)}</text>
      )}
    </Tile>
  );
}

export function YouTubeIcon() {
  return (
    <Tile bg="#fbfbfa">
      <rect x="13" y="22" width="54" height="37" rx="11" fill="#f00f1d" />
      <path d="M35 32.5v16l14-8z" fill="#fff" />
    </Tile>
  );
}

export function WeatherIcon() {
  return (
    <Tile bg="#3c8fe0">
      <circle cx="31" cy="31" r="13" fill="#ffd34d" />
      <path d="M27 60a11 11 0 0 1 1-22 15 15 0 0 1 28-1 11.5 11.5 0 0 1 1 23z" fill="#fff" />
    </Tile>
  );
}

export function PhotosIcon({ url }: { url: string | null }) {
  return (
    <span className="os-tile os-tile-photo" style={url ? { backgroundImage: `url("${url}")` } : undefined} aria-hidden />
  );
}

export function GroceriesIcon() {
  return (
    <Tile bg="#f2c230">
      <path d="M18 34h44l-5 25a5 5 0 0 1-5 4H28a5 5 0 0 1-5-4z" fill="#3a2a05" />
      <path d="M28 34l8-16M52 34l-8-16" stroke="#3a2a05" strokeWidth="5" strokeLinecap="round" />
      <path d="M33 43v11M40 43v11M47 43v11" stroke="#f2c230" strokeWidth="3.5" strokeLinecap="round" />
    </Tile>
  );
}

export function DoodleIcon() {
  return (
    <Tile bg="#8a5cf0">
      <path d="M16 52c8-16 14-16 15-6s8 8 13-3" fill="none" stroke="#fff" strokeWidth="5" strokeLinecap="round" />
      <path d="M44 45l3-10 14-15a4 4 0 0 1 6 6L53 41z" fill="#ffd9f0" />
      <path d="M44 45l3-10 6 6z" fill="#2c1766" />
    </Tile>
  );
}

export function SettingsIcon() {
  return (
    <Tile bg="#6c727c">
      {[25, 40, 55].map((y, i) => (
        <g key={y}>
          <path d={`M18 ${y}h44`} stroke="#fff" strokeOpacity=".5" strokeWidth="4" strokeLinecap="round" />
          <circle cx={[48, 29, 53][i]} cy={y} r="6.5" fill="#fff" />
        </g>
      ))}
    </Tile>
  );
}
