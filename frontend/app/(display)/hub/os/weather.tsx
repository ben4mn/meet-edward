"use client";

import { useEffect, useState } from "react";

import type { HubWeather, Sky } from "./lib";

let last: HubWeather | null = null;

/** The town changed: what was known is about somewhere else. */
export function forgetWeather(): void {
  last = null;
}

/** The weather, every fifteen minutes; null until it is known, never a guess. */
export function useWeather(): HubWeather | null {
  const [w, setW] = useState<HubWeather | null>(last);
  useEffect(() => {
    let alive = true;
    const ask = () =>
      fetch("/api/hub/weather", { credentials: "include" })
        .then((r) => (r.ok ? r.json() : null))
        .then((j) => {
          if (!alive || !j?.now) return;
          last = j as HubWeather;
          setW(last);
        })
        .catch(() => {});
    void ask();
    const id = setInterval(ask, 15 * 60_000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, []);
  return w;
}

const CLOUD = "M13 34a8.5 8.5 0 0 1 .6-17A12 12 0 0 1 36 15.5 9.3 9.3 0 0 1 36 34z";

export function SkyIcon({ sky, night = false }: { sky: Sky; night?: boolean }) {
  const sun = sky === "sun" || sky === "part";
  return (
    <svg viewBox="0 0 48 48" className="os-sky" aria-hidden>
      {sun && night && <path d="M30 8a15 15 0 1 0 9 23A14 14 0 0 1 30 8z" fill="#ffe9a8" transform={sky === "part" ? "translate(-3 -5) scale(.85)" : undefined} />}
      {sun && !night && <circle cx={sky === "sun" ? 24 : 17} cy={sky === "sun" ? 24 : 17} r={sky === "sun" ? 12 : 10} fill="#ffd34d" />}
      {sky !== "sun" && <path d={CLOUD} fill={sky === "storm" || sky === "rain" ? "#c3ccd8" : "#fff"} transform={sky === "part" ? "translate(2 4)" : undefined} />}
      {sky === "rain" && <path d="M16 38l-2 6M25 38l-2 6M34 38l-2 6" stroke="#7cc4ff" strokeWidth="3" strokeLinecap="round" />}
      {sky === "snow" && [15, 24, 33].map((x, i) => <circle key={x} cx={x} cy={i === 1 ? 43 : 40} r="2.4" fill="#fff" />)}
      {sky === "storm" && <path d="M26 30l-7 9h6l-3 8 9-11h-6l3-6z" fill="#ffd34d" />}
      {sky === "fog" && <path d="M10 39h28M14 44h20" stroke="#fff" strokeWidth="3" strokeLinecap="round" />}
    </svg>
  );
}
