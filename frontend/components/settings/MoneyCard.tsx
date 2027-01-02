"use client";

// Money: what's left of the month's credit and when it renews, today, the pace,
// a bar a day this grant period, and where it went in plain words. The words are
// lib/money.ts. `useMoney` reads `GET /api/health/spend?days=30` once; nothing
// is claimed on failure.

import React, { useEffect, useState } from "react";
import { API_URL } from "@/lib/api";
import { moneySummary, type MoneyBar, type MoneySpender, type MoneySummary } from "@/lib/money";
import { Card, SectionLabel, Skeleton } from "@/components/ui";
import { cn } from "@/lib/utils";

export type MoneyState = { summary: MoneySummary | null; loaded: boolean };

export function useMoney(enabled = true): MoneyState {
  const [state, setState] = useState<MoneyState>({ summary: null, loaded: false });
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    fetch(`${API_URL}/api/health/spend?days=30`, { credentials: "include", cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => {
        if (live) setState({ summary: body ? moneySummary(body.claude) : null, loaded: true });
      })
      .catch(() => {
        if (live) setState({ summary: null, loaded: true });
      });
    return () => {
      live = false;
    };
  }, [enabled]);
  return state;
}

const TONE_DOT = { ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", neutral: "bg-text-muted" } as const;

function DayBars({ bars, height = 88 }: { bars: MoneyBar[]; height?: number }) {
  const peak = Math.max(0.01, ...bars.map((b) => b.cost));
  const total = bars.reduce((s, b) => s + b.cost, 0);
  const top = bars.reduce((a, b) => (b.cost > a.cost ? b : a), bars[0]);
  return (
    <figure aria-label={`Spend each day, ${bars.length} days, $${total.toFixed(2)} in all`} className="space-y-1">
      {top && top.cost > 0 ? (
        <figcaption className="text-caption text-text-muted">
          Most in a day: ${top.cost.toFixed(2)} on {top.label}
        </figcaption>
      ) : null}
      <div className="flex items-end gap-[3px]" style={{ height }} aria-hidden>
        {bars.map((b) => (
          <div
            key={b.day}
            title={`${b.label}: $${b.cost.toFixed(2)}`}
            className={cn("flex-1 rounded-sm", b.isToday ? "bg-text-primary" : "bg-text-secondary/45")}
            style={{ height: Math.max(2, (height * b.cost) / peak) }}
          />
        ))}
      </div>
      <div className="flex justify-between text-caption text-text-muted" aria-hidden>
        <span>{bars[0]?.label}</span>
        <span>{bars[bars.length - 1]?.isToday ? "Today" : bars[bars.length - 1]?.label}</span>
      </div>
    </figure>
  );
}

function Spenders({ title, rows, empty }: { title: string; rows: MoneySpender[]; empty: string }) {
  return (
    <section className="space-y-2">
      <SectionLabel>{title}</SectionLabel>
      <Card className="px-4 py-1">
        {rows.length === 0 ? <p className="py-3 text-callout text-text-muted">{empty}</p> : null}
        {rows.map((r) => (
          <div key={r.label} className="flex min-h-[44px] flex-col justify-center gap-1 border-b border-border py-2 last:border-b-0">
            <div className="flex items-center justify-between gap-3">
              <span className="text-callout text-text-primary">{r.label}</span>
              <span className="text-footnote tabular-nums text-text-secondary">{r.text}</span>
            </div>
            <div className="h-1 rounded-full bg-text-secondary/35" style={{ width: `${Math.max(1, r.share * 100)}%` }} aria-hidden />
          </div>
        ))}
      </Card>
    </section>
  );
}

/** The whole Money view: the top of the Usage panel. */
export function MoneyCard() {
  const { summary: s, loaded } = useMoney();
  if (!loaded) {
    return (
      <Card>
        <Skeleton lines={3} />
      </Card>
    );
  }
  if (!s) return null; // unreadable: the Fuel card below says so
  return (
    <div className="space-y-6">
      <section className="space-y-2">
        <SectionLabel>{s.scope === "today" ? "Today" : "What\u2019s left"}</SectionLabel>
        <Card className="space-y-3 p-4">
          <div className="flex items-center gap-2">
            <span className={cn("h-2 w-2 flex-none rounded-full", TONE_DOT[s.tone])} aria-hidden />
            <span className="text-title3 font-semibold text-text-primary">{s.headline}</span>
          </div>
          {s.leftFraction !== null ? (
            <div className="h-2 overflow-hidden rounded-full bg-surface-3" role="img" aria-label={`${Math.round(s.leftFraction * 100)} percent ${s.scope === "today" ? "of today's budget" : "of the credit"} left`}>
              <div
                className={cn("h-full rounded-full", s.tone === "warn" ? "bg-warn" : s.tone === "bad" ? "bg-bad" : "bg-text-secondary")}
                style={{ width: `${Math.max(1, s.leftFraction * 100)}%` }}
              />
            </div>
          ) : null}
          {s.renews ? <p className="text-footnote text-text-muted">{s.renews}</p> : null}
          {s.today ? (
            <div className="flex items-center justify-between text-callout">
              <span className="text-text-secondary">Spent today</span>
              <span className="tabular-nums text-text-primary">{s.today.replace(" today", "")}</span>
            </div>
          ) : null}
          {s.pace ? <p className={cn("text-callout", s.tone === "warn" ? "text-warn" : "text-text-secondary")}>{s.pace}</p> : null}
          {s.warning ? <p className="text-callout text-warn">{s.warning}</p> : null}
        </Card>
      </section>
      {s.bars.length > 1 ? (
        <section className="space-y-2">
          <SectionLabel>Each day this period</SectionLabel>
          <Card className="space-y-2 p-4">
            <DayBars bars={s.bars} />
            <p className="text-caption text-text-muted">
              {[s.periodTotal, "Each day is your day, midnight to midnight."].filter(Boolean).join(". ")}
            </p>
          </Card>
        </section>
      ) : null}
      <Spenders title="Where it went today" rows={s.today_spenders} empty="Nothing spent yet today." />
      {s.period_spenders.length ? (
        <Spenders title="Where it went this period" rows={s.period_spenders} empty="Nothing spent yet this period." />
      ) : null}
    </div>
  );
}
