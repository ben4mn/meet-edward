"use client";

// Home: the clock and one day on the left, the month on the right. Touch a
// day and the left side turns to it; the calendar app is one tap further.

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, MapPin } from "lucide-react";

import { formatClock } from "@/lib/time";

import { usePoll } from "../../display/hooks/usePoll";
import { refreshLive } from "../components/HubCanvas";
import { addDays, addMonths, dayLabel, fromIsoDay } from "../lib/counter";
import { fetchHubCalendar, markMessageSeen } from "../lib/hubApi";
import type { HubCalendar, HubCalEvent, HubLive } from "../lib/types";
import { useWho } from "../lib/useWho";
import { EventSheet, inLine, toneOf, type Picked } from "./EventSheet";
import type { AppId } from "./HubOS";
import { SKY_WORD, homeGrid, skyFor } from "./lib";
import { useSwipe } from "./touch";
import { SkyIcon, useWeather } from "./weather";

export const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** The time, whose digits roll when they change. */
function Rolling({ text }: { text: string }) {
  return <>{text.split("").map((ch, i) => <span key={`${i}${ch}`} className="os-roll">{ch === " " ? "\u00a0" : ch}</span>)}</>;
}

function EventRow({ e, now, onOpen }: { e: HubCalEvent; now: number; onOpen: () => void }) {
  const past = !e.all_day && new Date(e.end).getTime() < now;
  const on = !e.all_day && !past && new Date(e.start).getTime() <= now;
  return (
    <li><button className="os-event" data-tone={toneOf(e)} data-past={past || undefined} onClick={onOpen}>
      <span className="os-event-time">{on ? "Now" : e.all_day ? "All day" : formatClock(new Date(e.start))}</span>
      <span className="os-event-title">{e.title}</span>
      {e.where && <span className="os-event-where"><MapPin aria-hidden /> {e.where}</span>}
    </button></li>
  );
}

// Made once: a formatter per cell cost the Pi a frame or two on every render.
const LONG = new Intl.DateTimeFormat(undefined, { month: "long", day: "numeric" });
const SHORT_MONTH = new Intl.DateTimeFormat(undefined, { month: "short" });

/** One day of the month. The same day with the same things on it is not drawn again. */
const Cell = memo(function Cell({ iso, rolling, out, today, picked, events, max, onPick }: {
  iso: string; rolling: boolean; out: boolean; today: boolean; picked: boolean; events: HubCalEvent[]; max: number; onPick: (iso: string) => void;
}) {
  const date = fromIsoDay(iso);
  return (
    <button className="os-cell" data-out={out || undefined} data-today={today || undefined} aria-pressed={picked} onClick={() => onPick(iso)}
      aria-label={`${LONG.format(date)}, ${events.length} on`}>
      <span className="os-num">{date.getDate() === 1 && rolling ? `${SHORT_MONTH.format(date)} 1` : date.getDate()}</span>
      {events.slice(0, max).map((e) => <span key={e.id} className="os-tag" data-tone={toneOf(e)}>{e.title}</span>)}
      {events.length > max && <span className="os-more">+{events.length - max}</span>}
    </button>
  );
}, (a, b) => (Object.keys(a) as (keyof typeof a)[]).every((k) => k === "events" || a[k] === b[k])
  && a.events.length === b.events.length && a.events.every((e, i) => e.id === b.events[i].id && e.title === b.events[i].title));

export const Home = memo(function Home({ now, today, live, onOpen }: { now: Date; today: string; live: HubLive | null; onOpen: (id: AppId) => void }) {
  const [anchor, setAnchor] = useState(today);
  const [day, setDay] = useState(today);
  // Past midnight, home is on the new day.
  useEffect(() => {
    setAnchor(today);
    setDay(today);
  }, [today]);

  const grid = useMemo(() => homeGrid(anchor, today), [anchor, today]);
  const { data } = usePoll<HubCalendar>(() => fetchHubCalendar(grid.first, 42), 60_000, [grid.first]);
  const known = useRef(new Map<string, HubCalEvent[]>());
  if (data?.available) data.days.forEach((d) => known.current.set(d.date, d.events));

  const { who } = useWho();
  const me = who.toLowerCase();
  const note = live?.messages?.find((m) => !m.seen_by.includes(me)) ?? null;
  const [gone, setGone] = useState<string | null>(null);

  const weather = useWeather();
  const t = now.getTime();
  const all = known.current.get(day);
  // Home is what is still to come; the calendar app keeps the whole day.
  const events = all?.filter((e) => e.all_day || day !== today || new Date(e.end).getTime() > t);
  // The month comes in from the side it was turned from.
  const [way, setWay] = useState(0);
  const turn = (n: number) => {
    setWay(n);
    setAnchor((a) => addMonths(a, n));
  };
  const months = useSwipe<HTMLDivElement>(turn);
  // The day on the left goes on to the next one the same way, and takes the month along.
  const [dayWay, setDayWay] = useState(0);
  const gridWith = (d: string) => (grid.days.includes(d) ? grid : homeGrid(d, today));
  const days = useSwipe<HTMLDivElement>((n) => {
    const to = addDays(day, n);
    setDayWay(n);
    if (!grid.days.includes(to)) {
      setWay(n);
      setAnchor(to);
    }
    setDay(to);
  }, { can: (n) => gridWith(addDays(day, n)).days.includes(addDays(day, n)) });
  const pick = useCallback((iso: string) => {
    setDayWay(0);
    setDay(iso);
  }, []);
  const [open, setOpen] = useState<Picked | null>(null);
  const close = useCallback(() => setOpen(null), []);
  // The months either side are read before a finger asks for them.
  const { first } = grid;
  useEffect(() => {
    const id = window.setTimeout(() => {
      for (const n of [1, -1]) {
        const next = homeGrid(addMonths(anchor, n), today).first;
        if (!known.current.has(addDays(next, 20))) fetchHubCalendar(next, 42).then((c) => { if (c.available) c.days.forEach((d) => known.current.has(d.date) || known.current.set(d.date, d.events)); }).catch(() => {});
      }
    }, 2500);
    return () => window.clearTimeout(id);
  }, [anchor, today, first]);
  const month = fromIsoDay(anchor);

  return (
    <main className="os-face">
      <section className="os-day">
        <button className="os-time" onClick={() => onOpen("clock")} aria-label={`${formatClock(now)}, open the clock`}><Rolling text={formatClock(now)} /></button>
        <div className="os-date">
          <span>{now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</span>
          {weather && (
            <button onClick={() => onOpen("weather")} aria-label={`Weather: ${weather.now.temp}°, ${SKY_WORD[skyFor(weather.now.code)]}`}>
              <SkyIcon sky={skyFor(weather.now.code)} night={!weather.now.day} /> {weather.now.temp}°
            </button>
          )}
        </div>

        <div className="os-agendas" {...days.handlers}>
        <div className="os-agenda" key={day} ref={days.track} data-way={dayWay || undefined}>
          <h2>{dayLabel(day, today)}{day !== today && <small>{fromIsoDay(day).toLocaleDateString([], { month: "short", day: "numeric" })}</small>}</h2>
          {data && !data.available ? (
            <p>I can&apos;t read the calendar right now.</p>
          ) : !events ? null : events.length === 0 ? (
            <p>{all?.length ? "That's everything for today." : "Nothing on. Enjoy it."}</p>
          ) : (
            <ul>{events.map((e) => <EventRow key={e.id} e={e} now={t} onOpen={() => setOpen({ date: day, id: e.id })} />)}</ul>
          )}
        </div>
        </div>

        {note && note.id !== gone && (
          <div className="os-note" data-edward={note.sender === "edward" || undefined}>
            <p><b>{note.sender === "edward" ? "Edward" : note.sender.charAt(0).toUpperCase() + note.sender.slice(1)}</b> {note.body}</p>
            <button onClick={() => { setGone(note.id); void markMessageSeen(note.id, me).then(refreshLive); }}>Got it</button>
          </div>
        )}
      </section>

      <section className="os-month" aria-label="Calendar" {...months.handlers}>
        <header>
          <h1>{month.toLocaleDateString([], { month: "long" })} <span>{month.getFullYear()}</span></h1>
          {(!grid.rolling || day !== today) && (
            <button className="os-pill" onClick={() => { setWay(anchor > today ? -1 : 1); setAnchor(today); pick(today); }}>Today</button>
          )}
          <button className="os-round" onClick={() => turn(-1)} aria-label="Month before"><ChevronLeft aria-hidden /></button>
          <button className="os-round" onClick={() => turn(1)} aria-label="Month after"><ChevronRight aria-hidden /></button>
        </header>
        <div className="os-dow" aria-hidden>{DOW.map((d) => <span key={d}>{d}</span>)}</div>
        <div className="os-grid" key={grid.first} ref={months.track} data-way={way || undefined}>
          {grid.days.map((d) => {
            const evs = (known.current.get(d) ?? []).filter((e) => e.all_day || d !== today || new Date(e.end).getTime() > t);
            return (
              <Cell key={d} iso={d} rolling={grid.rolling} out={grid.rolling ? d < today : fromIsoDay(d).getMonth() !== grid.month} today={d === today}
                picked={d === day} events={evs} max={grid.days.length > 35 ? 1 : 2} onPick={pick} />
            );
          })}
        </div>
      </section>
      {open && <EventSheet line={inLine(grid.days.map((date) => ({ date, events: known.current.get(date) ?? [] })))} picked={open} today={today} from="Home" onPick={setOpen} onClose={close} />}
    </main>
  );
});
