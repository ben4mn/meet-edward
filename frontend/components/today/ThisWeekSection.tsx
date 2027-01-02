"use client";

// "This week, for you" — on Sundays, each of the owner's tasks with its last
// line, or how it ended this week (backend `today_service._this_week`). A view
// of the data, never a push: the owner reads it when he opens Today, and Edward
// still decides whether a roundup note is worth sending. Not a need, so it sits
// with "Working on". His own goals are not in it.

import React from "react";
import Link from "next/link";
import type { TodayThisWeek } from "./todayModel";
import { SectionLabel } from "@/components/ui/primitives";

export function ThisWeekSection({ week }: { week: TodayThisWeek | null }) {
  if (!week || week.items.length === 0) return null;
  return (
    <section aria-labelledby="this-week">
      <SectionLabel action={String(week.items.length)}>
        <span id="this-week">{week.title}</span>
      </SectionLabel>
      <ul className="mt-2 space-y-2">
        {week.items.map((i) => (
          <li key={i.id}>
            <Link
              href={i.href}
              className="flex min-h-[44px] flex-col rounded-lg border border-border bg-surface px-3.5 py-3 shadow-e1 transition-colors duration-fast hover:bg-surface-3/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60"
            >
              <p className="text-callout text-text-primary">{i.title}</p>
              {i.line ? <p className="mt-0.5 text-footnote text-text-secondary">{i.line}</p> : null}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
