/** The live pieces' stage faces (2026-09-28) — pure, tested in __tests__/stageLivePieces.test.tsx.
 *
 * The calendar and Listening pieces read the same endpoints the old tile
 * grid did, but on the stage they speak its language: sentence case, Inter,
 * plain words, the one clock format ("7:34 pm"), no emerald (it means
 * Edward), and status colours only for status.
 */

import { formatClock } from "@/lib/time";

import { isAllDayEvent, nextUpEvent } from "./calendarDay";
import type { CalendarEvent, ListeningEvent, WorkingResponse } from "./types";

// new Date(iso), not parseIso: apple-mcp's times can be naive local ones.
function clock(iso: string, tz: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  try {
    return formatClock(d, { tz }) || "";
  } catch {
    return "";
  }
}

/** "now", "in 18 min", "in 1 hr 20 min", "in 5 hr". */
export function untilWords(ms: number): string {
  const m = Math.round(ms / 60_000);
  if (m <= 0) return "now";
  if (m < 60) return `in ${m} min`;
  const h = Math.floor(m / 60);
  const mm = m % 60;
  return mm ? `in ${h} hr ${mm} min` : `in ${h} hr`;
}

export interface CalendarStageRow {
  id: string;
  label: string;
  /** "2:18 pm · Zoom", "all day". */
  detail: string;
  past: boolean;
}

export interface CalendarStageView {
  /** "1:1 with Priya · in 18 min", or null when nothing timed is ahead. */
  next: string | null;
  rows: CalendarStageRow[];
}

export function calendarStageView(events: readonly CalendarEvent[], now: Date, tz: string): CalendarStageView {
  const next = nextUpEvent(events, now, tz);
  const rows = events.map((e) => {
    const when = isAllDayEvent(e, tz) ? "all day" : clock(e.start, tz);
    const detail = [when, e.where].filter(Boolean).join(" · ");
    const end = new Date(e.end).getTime();
    return { id: e.id, label: e.title, detail, past: Number.isFinite(end) && end < now.getTime() };
  });
  return {
    next: next ? `${next.title} · ${untilWords(new Date(next.start).getTime() - now.getTime())}` : null,
    rows,
  };
}

/**
 * What Listening did with a message, in the owner's words (never triage's). Only
 * one that still waits on him is amber: `waits` is the backend's
 * (services/stage_facts.py::listening), Today's own rule.
 */
export function listeningWord(status: string | null | undefined, waits: boolean): { word: string; tone: "warn" | "mute" } {
  if (!waits && (status === "escalated" || status === "mention" || status === "calendar_urgent")) {
    return { word: "seen", tone: "mute" };
  }
  switch (status) {
    case "escalated":
      return { word: "needs you", tone: "warn" };
    case "mention":
      return { word: "mentioned you", tone: "warn" };
    case "calendar_urgent":
      return { word: "coming up", tone: "warn" };
    case "acted":
      return { word: "handled", tone: "mute" };
    case "noted":
      return { word: "noted", tone: "mute" };
    case "dismissed":
      return { word: "nothing needed", tone: "mute" };
    default:
      return { word: "reading", tone: "mute" };
  }
}

export interface ListeningRow {
  id: string;
  who: string;
  what: string;
  /** "3:28 pm" */
  when: string;
  word: string;
  tone: "warn" | "mute";
}

export function listeningRows(events: readonly ListeningEvent[], tz: string): ListeningRow[] {
  return events.map((e) => {
    const { word, tone } = listeningWord(e.triage_status, e.waits);
    return {
      id: e.id,
      who: e.contact_name || e.sender || e.source,
      what: e.summary || "",
      when: clock(e.created_at, tz),
      word,
      tone,
    };
  });
}

/** A listener's name in the owner's words (never the raw source id). */
const SOURCE_LABELS: Record<string, string> = {
  imessage: "Messages",
  sms: "Messages",
  gmail: "Gmail",
  mail: "Mail",
  email: "Mail",
  whatsapp: "WhatsApp",
  calendar: "Calendar",
  twilio: "Texts to Edward",
};

function sourceLabel(source: string): string {
  const key = (source || "").toLowerCase();
  if (SOURCE_LABELS[key]) return SOURCE_LABELS[key];
  const words = key.replace(/[_-]+/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : "Other";
}

export interface ListeningSource {
  key: string;
  /** "Messages", "Gmail". */
  label: string;
  count: number;
  /** How many of them need the owner (a warn word). */
  needs: number;
  latest: ListeningRow;
  /** Its recent messages, newest first. */
  rows: ListeningRow[];
}

/**
 * Listening by source ("tap a source to see its recent events"): one
 * entry a listener, the one with the newest message first; each with its
 * rows newest first.
 */
export function listeningSources(events: readonly ListeningEvent[], tz: string): ListeningSource[] {
  const at = (e: ListeningEvent) => {
    const t = new Date(e.created_at).getTime();
    return Number.isFinite(t) ? t : 0;
  };
  const sorted = [...events].sort((a, b) => at(b) - at(a));
  const groups = new Map<string, ListeningEvent[]>();
  for (const e of sorted) {
    const key = (e.source || "other").toLowerCase();
    const label = sourceLabel(key);
    const list = groups.get(label) ?? [];
    list.push(e);
    groups.set(label, list);
  }
  return Array.from(groups.entries()).map(([label, list]) => {
    const rows = listeningRows(list, tz);
    return {
      key: (list[0].source || "other").toLowerCase(),
      label,
      count: rows.length,
      needs: rows.filter((r) => r.tone === "warn").length,
      latest: rows[0],
      rows,
    };
  });
}

export interface WorkingView {
  rows: { key: string; title: string; detail: string; waits: boolean }[];
  /** The one quiet line when there is nothing to list. */
  empty: string | null;
  /** How many there are in all, when a small card may not show them all. */
  count: number | null;
}

/** "Working on": the live call, then coding sessions, then tasks, as the backend orders them. */
export function workingView(data: WorkingResponse | null | undefined, tz: string): WorkingView {
  if (!data || !Array.isArray(data.items)) return { rows: [], empty: "Looking…", count: null };
  const rows = data.items.map((it, i) => {
    const at = it.kind === "call" && it.since ? clock(it.since, tz) : "";
    return {
      key: `${it.kind}:${i}:${it.title}`,
      title: it.title,
      // A task is its title: when he next looks is on its own page.
      detail: at ? `since ${at}` : it.kind === "pursuit" ? "" : it.detail,
      waits: it.waits,
    };
  });
  const total = rows.length + (data.more ?? 0);
  const empty = rows.length ? null : data.errors?.length ? "I couldn't check just now." : "Nothing right now.";
  return { rows, empty, count: total > 3 ? total : null };
}
