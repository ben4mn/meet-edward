"use client";

import { formatClock } from "@/lib/time";

import { fromIsoDay } from "../../lib/counter";
import { SKY_WORD, skyFor, type Sky } from "../lib";
import { SkyIcon, useWeather } from "../weather";

/** The sky itself, moving: one slow thing per kind of day. */
function Outside({ sky, day }: { sky: Sky; day: boolean }) {
  if (sky === "snow" || sky === "rain" || sky === "storm") {
    return (
      <div className="os-falling" data-kind={sky === "snow" ? "snow" : "rain"} aria-hidden>
        {Array.from({ length: 16 }, (_, i) => <i key={i} style={{ left: `${(i * 37) % 100}%`, animationDelay: `${-((i * 53) % 90) / 10}s` }} />)}
      </div>
    );
  }
  if (sky === "sun") return <div className="os-shine" data-night={!day || undefined} aria-hidden />;
  return (
    <svg className="os-drift" viewBox="0 0 1280 300" aria-hidden>
      {[[120, 90, 3.6], [620, 40, 5], [1010, 130, 3]].map(([x, y, k]) => (
        <path key={x} transform={`translate(${x} ${y}) scale(${k})`} d="M13 34a8.5 8.5 0 0 1 .6-17A12 12 0 0 1 36 15.5 9.3 9.3 0 0 1 36 34z" fill="#fff" />
      ))}
    </svg>
  );
}

export function WeatherApp() {
  const w = useWeather();
  if (!w) return <div className="os-app os-weather"><header className="os-head"><h1>Weather</h1></header><p className="os-empty">I can&apos;t see the weather yet.</p></div>;
  const sky = skyFor(w.now.code);
  const days = w.days.slice(0, 6);
  const low = Math.min(...days.map((d) => d.low));
  const high = Math.max(...days.map((d) => d.high));
  const span = Math.max(1, high - low);
  return (
    <div className="os-app os-weather" data-sky={sky} data-night={!w.now.day || undefined}>
      <Outside sky={sky} day={w.now.day} />
      <header className="os-head"><h1>{w.place}</h1></header>
      <div className="os-body">
        <section className="os-wnow">
          <p className="os-wtemp">{w.now.temp}°</p>
          <h2>{SKY_WORD[sky]}</h2>
          <p>Feels like {w.now.feels}°</p>
          <p>High {w.days[0]?.high}°, low {w.days[0]?.low}°</p>
        </section>
        <section className="os-wmore">
          <div className="os-hours">
            {w.hours.slice(0, 8).map((h, i) => (
              <div key={h.at}><small>{i === 0 ? "Now" : formatClock(new Date(h.at)).replace(":00", "")}</small><SkyIcon sky={skyFor(i === 0 ? w.now.code : h.code)} night={!(i === 0 ? w.now.day : h.day)} /><b>{i === 0 ? w.now.temp : h.temp}°</b></div>
            ))}
          </div>
          <ul>
            {days.map((d, i) => (
              <li key={d.date}>
                <span>{i === 0 ? "Today" : fromIsoDay(d.date).toLocaleDateString([], { weekday: "long" })}</span>
                <SkyIcon sky={skyFor(d.code)} />
                <small>{d.wet >= 20 ? `${d.wet}%` : ""}</small>
                <em>{d.low}°</em>
                <i><u style={{ left: `${((d.low - low) / span) * 100}%`, right: `${((high - d.high) / span) * 100}%` }} /></i>
                <b>{d.high}°</b>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
