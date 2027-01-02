"use client";

// One event, whole: its day, its time, all of its name and where it is. The
// month and the week only have room for the start of it. A finger, or the
// arrows, goes on through the ones beside it.

import { ChevronLeft, ChevronRight, MapPin } from "lucide-react";

import { formatClock } from "@/lib/time";

import { dayLabel, fromIsoDay } from "../lib/counter";
import type { HubCalDay, HubCalEvent } from "../lib/types";
import { useStep } from "./nav";
import { useSwipe } from "./touch";

export interface Picked { date: string; id: string }
export interface Listed { date: string; e: HubCalEvent }

/** Which of three colours an event wears: ours, a holiday, a birthday. */
export function toneOf(e: HubCalEvent): string {
  if (e.shared) return "ours";
  return /birthday/i.test(e.calendar) ? "birthday" : "other";
}

/** Days, as the one line of events a finger moves along. One that lasts several days is one stop. */
export function inLine(days: HubCalDay[]): Listed[] {
  const seen = new Set<string>();
  return days.flatMap((d) => d.events.filter((e) => !(e.all_day && seen.has(e.id)) && seen.add(e.id)).map((e) => ({ date: d.date, e })));
}

export function whenOf(e: HubCalEvent): string {
  if (e.all_day) return "All day";
  const from = formatClock(new Date(e.start));
  const to = formatClock(new Date(e.end));
  return from === to ? from : `${from} to ${to}`;
}

export function EventSheet({ line, picked, today, from, onPick, onClose }: {
  line: Listed[]; picked: Picked; today: string; from: string; onPick: (p: Picked) => void; onClose: () => void;
}) {
  useStep(true, from, onClose);
  const at = Math.max(line.findIndex((l) => l.e.id === picked.id && l.date === picked.date), line.findIndex((l) => l.e.id === picked.id));
  const { track, turn, handlers } = useSwipe<HTMLElement>((n) => onPick({ date: line[at + n].date, id: line[at + n].e.id }), { can: (n) => at >= 0 && !!line[at + n] });
  const one = line[at];
  if (!one) return null;
  const { e, date } = one;
  const label = dayLabel(date, today);
  const long = fromIsoDay(date).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
  return (
    <div className="os-sheet" role="dialog" aria-label={e.title} onClick={(ev) => ev.target === ev.currentTarget && onClose()} {...handlers}>
      <button className="os-round" onClick={() => turn(-1)} disabled={at === 0} aria-label="Event before"><ChevronLeft aria-hidden /></button>
      <article ref={track} data-tone={toneOf(e)}>
        <div key={`${date}${e.id}`}>
          <p>{label === "Today" || label === "Tomorrow" ? `${label}, ${long}` : long}</p>
          <h1>{e.title}</h1>
          <p className="os-sheet-when">{whenOf(e)}</p>
          {e.where && <p className="os-sheet-where"><MapPin aria-hidden /> <span>{e.where}</span></p>}
          {!e.shared && e.calendar && <p>{e.calendar}</p>}
        </div>
        <button className="os-big" onClick={onClose}>Done</button>
      </article>
      <button className="os-round" onClick={() => turn(1)} disabled={at === line.length - 1} aria-label="Event after"><ChevronRight aria-hidden /></button>
    </div>
  );
}
