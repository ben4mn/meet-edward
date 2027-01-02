"use client";

// The calendar, a week at a time in big type. A finger pulls the next week
// in beside this one, a full day scrolls, and touching an event opens it
// whole. What is typed under Add goes to Edward in plain words, since he is
// who writes the calendar.

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";

import { formatClock } from "@/lib/time";

import { usePoll } from "../../../display/hooks/usePoll";
import { LazyKeyboard } from "../../components/LazyKeyboard";
import { addDays, fromIsoDay } from "../../lib/counter";
import { askHub, fetchHubCalendar } from "../../lib/hubApi";
import type { HubCalendar, HubCalEvent } from "../../lib/types";
import { EventSheet, inLine, toneOf, type Picked } from "../EventSheet";
import { DOW } from "../Home";
import { useMore, useSwipe } from "../touch";

const over = (e: HubCalEvent, now: number) => !e.all_day && new Date(e.end).getTime() < now;

/** One day, top to bottom. Today opens on what is still to come. */
function Day({ date, today, events, onOpen }: { date: string; today: string; events: HubCalEvent[]; onOpen: (p: Picked) => void }) {
  const ref = useMore<HTMLElement>();
  const now = Date.now();
  const placed = useRef(false);
  const any = events.length > 0;
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || placed.current || !any) return;
    placed.current = true;
    if (date !== today) return;
    const next = el.querySelector<HTMLElement>(".os-block:not([data-past]):not([data-allday])");
    const head = el.querySelector<HTMLElement>("h2");
    // Only when it would be cut off: a day that fits stays at its top.
    if (next && head && next.offsetTop + next.offsetHeight > el.clientHeight) el.scrollTop = next.offsetTop - head.offsetHeight - 8;
  }, [any, date, today, ref]);
  const d = fromIsoDay(date);
  return (
    <section ref={ref} data-today={date === today || undefined}>
      <h2>{DOW[d.getDay()]} <b>{d.getDate()}</b></h2>
      {events.map((e) => (
        <button key={e.id} className="os-block" data-tone={toneOf(e)} data-past={over(e, now) || undefined} data-allday={e.all_day || undefined} onClick={() => onOpen({ date, id: e.id })}>
          {!e.all_day && <small>{formatClock(new Date(e.start))}</small>}
          <span>{e.title}</span>
          {e.where && <small>{e.where}</small>}
        </button>
      ))}
    </section>
  );
}

export function CalendarApp({ today }: { today: string }) {
  const [start, setStart] = useState(today);
  // This week and the ones either side, so a pull shows days, not blanks.
  const { data } = usePoll<HubCalendar>(() => fetchHubCalendar(addDays(start, -7), 21), 60_000, [start]);
  const known = useRef(new Map<string, HubCalEvent[]>());
  if (data?.available) data.days.forEach((d) => known.current.set(d.date, d.events));
  const { track, turn, handlers } = useSwipe<HTMLDivElement>((n) => setStart((s) => addDays(s, 7 * n)), { pages: true });
  const [open, setOpen] = useState<Picked | null>(null);
  const close = useCallback(() => setOpen(null), []);
  const week = (s: string) => Array.from({ length: 7 }, (_, i) => addDays(s, i)).map((date) => ({ date, events: known.current.get(date) ?? [] }));
  const [typing, setTyping] = useState(false);
  const [draft, setDraft] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const add = async () => {
    const words = draft.trim();
    if (!words) return;
    setTyping(false);
    setDraft("");
    setSaid(`Adding "${words}"…`);
    const answer = await askHub(`From the kitchen calendar's Add button, put this on our shared calendar: ${words}`, null)
      .then((r) => r.reply)
      .catch(() => "I couldn't add that just now. Try again in a minute.");
    if (alive.current) setSaid(answer);
  };

  const fmt = (d: string) => fromIsoDay(d).toLocaleDateString([], { month: "short", day: "numeric" });

  return (
    <div className="os-app os-cal">
      <header className="os-head">
        <h1>{start === today ? "This week" : `${fmt(start)} to ${fmt(addDays(start, 6))}`}</h1>
        <button className="os-round" onClick={() => turn(-1)} aria-label="Week before"><ChevronLeft aria-hidden /></button>
        <button className="os-round" onClick={() => turn(1)} aria-label="Week after"><ChevronRight aria-hidden /></button>
        {start !== today && <button className="os-pill" onClick={() => setStart(today)}>Today</button>}
        <button className="os-pill" onClick={(e) => { e.currentTarget.blur(); setTyping(true); }}><Plus aria-hidden /> Add</button>
      </header>
      {said && <button className="os-said" onClick={() => setSaid(null)}>{said}</button>}
      {data && !data.available ? <p className="os-empty">I can&apos;t read the calendar right now.</p> : (
        <div className="os-weeks" {...handlers}>
          <div className="os-track" ref={track}>
            {[-1, 0, 1].map((side) => {
              const from = addDays(start, side * 7);
              return (
                <div key={from} className="os-week" data-side={side || undefined} aria-hidden={side !== 0 || undefined} style={{ transform: side ? `translateX(calc(${side * 100}% + ${side * 60}px))` : undefined }}>
                  {week(from).map((d) => <Day key={d.date} date={d.date} today={today} events={d.events} onOpen={setOpen} />)}
                </div>
              );
            })}
          </div>
        </div>
      )}
      {open && <EventSheet line={inLine([-7, 0, 7].flatMap((n) => week(addDays(start, n))))} picked={open} today={today} from="Calendar" onPick={setOpen} onClose={close} />}
      {typing && (
        <LazyKeyboard title="What's happening, and when?" value={draft} onChange={setDraft} onSubmit={() => void add()} onClose={() => setTyping(false)} submitLabel="Add" placeholder="dinner with dana friday at 7" />
      )}
    </div>
  );
}
