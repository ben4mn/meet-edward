"use client";

// The calendar, Listening, Working on and This Mac on the stage. They read what
// the old tiles read, but speak the stage's language (lib/stageLive.ts): a
// sentence-case title (the one Edward gave the piece, else "Today" /
// "Listening"), Inter, plain words, the one clock format, no emerald (it means
// Edward), status colours only for status, and nothing that ticks for show —
// owner-facing copy says Listening, never heartbeat or triage.

import React, { useEffect, useMemo, useRef, useState } from "react";

import { storyIcon } from "@/lib/storyIcons";
import { useUserTimezone } from "@/lib/useTimezone";

import { useFitRows } from "../hooks/useFitRows";
import { usePoll } from "../hooks/usePoll";
import { fetchCalendar, fetchListening, fetchStories, fetchVitals, fetchWorking } from "../lib/displayApi";
import { calendarStageView, listeningSources, workingView } from "../lib/stageLive";

export function CalendarStage({ title }: { title?: string | null }) {
  const tz = useUserTimezone();
  const { data } = usePoll(fetchCalendar, 60_000);
  // The "in 18 min" stays fresh; a text update, not motion.
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(id);
  }, []);
  const view = useMemo(() => calendarStageView(data?.events ?? [], now, tz), [data, now, tz]);
  // One fewer row, never a cut line (B13): a row that does not fit whole is not drawn.
  const rowsRef = useRef<HTMLDivElement>(null);
  useFitRows(rowsRef, ".st-list-row", view.rows.map((r) => `${r.id}:${r.label}:${r.detail ?? ""}`).join("|"));

  return (
    <div className="st-card st-calendar">
      <div className="st-card-title">{title || "Today"}</div>
      {view.next && <div className="st-card-next">Next: {view.next}</div>}
      <div className="st-list-rows" ref={rowsRef}>
        {view.rows.length === 0 && (
          <div className="st-meta">{data ? "Nothing on the calendar today." : "Reading the calendar…"}</div>
        )}
        {view.rows.map((r) => (
          <div key={r.id} className="st-list-row" data-past={r.past ? "true" : undefined}>
            <span className="st-list-label">{r.label}</span>
            {r.detail && <span className="st-list-detail">{r.detail}</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * Listening (the owner liked "the heartbeat view" but it was not
 * interactive): one row a source (Messages, Gmail…) with its newest
 * message and how many need him; tap one to see its recent messages, and
 * back. Only the source's rows change; nothing ticks for show.
 */
export function ListeningStage({ title }: { title?: string | null }) {
  const tz = useUserTimezone();
  const { data } = usePoll(fetchListening, 10_000);
  const sources = useMemo(() => listeningSources(data?.events ?? [], tz), [data, tz]);
  const [open, setOpen] = useState<string | null>(null);
  const source = open ? sources.find((s) => s.label === open) ?? null : null;

  return (
    <div className="st-card st-listening">
      <div className="st-card-title">{title || "Listening"}</div>
      {source ? (
        <>
          <button type="button" className="st-src-back" onClick={() => setOpen(null)} aria-label="Back to every source">
            <span aria-hidden>‹</span> {source.label}
          </button>
          <div className="st-list-rows">
            {source.rows.map((r) => (
              <div key={r.id} className="st-care-row">
                <div className="st-care-text">
                  <span className="st-list-label">{r.who}</span>
                  <span className="st-list-detail">{[r.what, r.when].filter(Boolean).join(" · ")}</span>
                </div>
                <span className="st-chip" data-tone={r.tone}>{r.word}</span>
              </div>
            ))}
          </div>
        </>
      ) : (
        <div className="st-list-rows">
          {sources.length === 0 && <div className="st-meta">{data ? "All quiet." : "Listening…"}</div>}
          {sources.map((s) => (
            <button key={s.label} type="button" className="st-care-row st-src-row" onClick={() => setOpen(s.label)}>
              <span className="st-care-text">
                <span className="st-list-label">{s.label}</span>
                <span className="st-list-detail">{[s.latest.who, s.latest.what, s.latest.when].filter(Boolean).join(" · ")}</span>
              </span>
              <span className="st-chip" data-tone={s.needs ? "warn" : "mute"}>
                {s.needs ? `${s.needs} need${s.needs === 1 ? "s" : ""} you` : `${s.count}`}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Working on (2026-12-22): the call on the line, his coding
 * sessions, his tasks. Titles, no ids; one quiet line when nothing runs.
 */
export function WorkingStage({ title }: { title?: string | null }) {
  const tz = useUserTimezone();
  const { data } = usePoll(fetchWorking, 10_000);
  const view = useMemo(() => workingView(data, tz), [data, tz]);
  const rowsRef = useRef<HTMLDivElement>(null);
  useFitRows(rowsRef, ".st-list-row", view.rows.map((r) => `${r.key}:${r.detail}:${r.waits}`).join("|"));
  return (
    <div className="st-card st-working">
      <div className="st-card-head">
        <div className="st-card-title">{title || "Working on"}</div>
        {view.count != null && <div className="st-card-aside">{view.count}</div>}
      </div>
      <div className="st-list-rows" ref={rowsRef}>
        {view.empty && <div className="st-meta">{view.empty}</div>}
        {view.rows.map((r) => (
          <div key={r.key} className="st-list-row">
            <span className="st-list-label">{r.title}</span>
            {r.waits ? (
              <span className="st-chip" data-tone="warn">needs you</span>
            ) : (
              r.detail && <span className="st-list-detail">{r.detail}</span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * What is going on (2026-12-29): his stories, each with the icon he gave it
 * and where it stands, the same ones Today shows.
 */
export function StoriesStage({ title }: { title?: string | null }) {
  const { data } = usePoll(fetchStories, 60_000);
  const stories = data?.stories ?? [];
  const rowsRef = useRef<HTMLDivElement>(null);
  useFitRows(rowsRef, ".st-story", stories.map((s) => `${s.id}:${s.title}:${s.line ?? ""}`).join("|"));
  return (
    <div className="st-card st-stories">
      <div className="st-card-title">{title || "What's going on"}</div>
      <div className="st-list-rows" ref={rowsRef}>
        {stories.length === 0 && <div className="st-meta">{data ? "Nothing going on just now." : "Looking…"}</div>}
        {stories.map((s) => {
          const Icon = storyIcon(s.icon);
          return (
            <div key={s.id} className="st-story">
              <span aria-hidden className={`st-story-tile story-hue story-hue-${s.hue % 5}`}>
                <Icon />
              </span>
              <span className="st-care-text">
                <span className="st-list-label">{s.title}</span>
                {s.line && <span className="st-list-detail">{s.line}</span>}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function pctWords(v: number | null | undefined): string {
  return v == null ? "—" : `${Math.round(v)}%`;
}

function upWords(seconds: number | null | undefined): string {
  if (seconds == null) return "—";
  const days = Math.floor(seconds / 86_400);
  const hrs = Math.floor((seconds % 86_400) / 3600);
  return days ? `${days} d ${hrs} h` : `${hrs} h`;
}

/**
 * The system view on the stage: the Mac in plain words. Three big
 * numbers (processor, memory, disk; amber past 85 %), what today cost and the credit left, and
 * a quiet line of the rest. Sentence case, Inter, no HUD.
 */
export function SystemStage({ title }: { title?: string | null }) {
  const { data: v } = usePoll(fetchVitals, 5_000);
  const gauges: { label: string; value: number | null | undefined }[] = [
    { label: "Processor", value: v?.cpu_pct },
    { label: "Memory", value: v?.mem_pct },
    { label: "Disk", value: v?.disk_pct },
  ];
  const left = v?.credit_left != null ? ` · $${Math.max(0, v.credit_left).toFixed(0)} left` : "";
  const spend = v?.cost_today != null ? `$${v.cost_today.toFixed(2)} today${left}` : null;
  const rest = v
    ? [
        `up ${upWords(v.uptime_seconds)}`,
        `${(v.convos_today ?? 0).toLocaleString()} chats today`,
        `${(v.memory_count ?? 0).toLocaleString()} memories`,
      ]
    : [];
  // Drawn small (an eight-piece stage) the numbers and their labels come
  // first (B13: the labels were cut at the card's edge): today's spend sits
  // on the title's line, and the quiet line goes when it would be cut.
  const cardRef = useRef<HTMLDivElement>(null);
  useFitRows(cardRef, ".st-meta", rest.join("|"));
  return (
    <div className="st-card st-system" ref={cardRef}>
      <div className="st-card-head">
        <div className="st-card-title">{title || "This Mac"}</div>
        {spend && <div className="st-card-aside">{spend}</div>}
      </div>
      <div className="st-gauges">
        {gauges.map((gauge) => (
          <div key={gauge.label} className="st-gauge" data-tone={gauge.value != null && gauge.value > 85 ? "warn" : undefined}>
            <span className="st-gauge-value">{pctWords(gauge.value)}</span>
            <span className="st-gauge-label">{gauge.label}</span>
          </div>
        ))}
      </div>
      {rest.length > 0 && <div className="st-meta">{rest.join(" · ")}</div>}
    </div>
  );
}
