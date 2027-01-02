"use client";

// "Working on" (2026-11-08; one name everywhere since 2026-12-21) — Edward's pursuits: goals he works at
// over days (a price to watch, a thing to find, a slow build).
//
// Deliberately NOT a need. The owner does not have to do anything about these; the
// section exists so he can see that Edward is holding something and how it is
// going. Since 2026-12-20 (pursuit-hunt) each card opens it in the Work room
// ("Working on": his finds, his log, Look now / Pause / Stop), and a new find
// shows as one line ("Found: … · $55"). One line each, his own last note
// underneath, and when he looks again. A pursuit that has finished shows its
// result instead of a next look.
//
// Emerald is Edward (design system §3): his presence and his acts. These are
// his acts, so the pip is emerald — but it never animates, because nothing
// loops in a list.

import React from "react";
import Link from "next/link";
import type { TodayWorkingOn } from "./todayModel";
import { SectionLabel } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";
import { boardLine, foundText, noteText, splitOwnGoal, workingOnHref } from "./workingOnModel";

export function WorkingOnSection({ items }: { items: TodayWorkingOn[] }) {
  const open = items.filter((w) => w.status === "active" || w.status === "paused");
  if (open.length === 0) return null;

  return (
    <section aria-labelledby="working-on">
      <SectionLabel action={String(open.length)}>
        <span id="working-on">Working on</span>
      </SectionLabel>
      <ul className="mt-2 space-y-2">
        {open.map((w) => {
          const goal = splitOwnGoal(w.goal);
          const note = noteText(w.last_note);
          const found = foundText(w);
          return (
          <li key={w.id}>
            <Link
              href={workingOnHref(w.id)}
              className="flex min-h-[44px] items-start gap-2.5 rounded-lg border border-border bg-surface px-3.5 py-3 shadow-e1 transition-colors duration-fast hover:bg-surface-3/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60"
            >
              <span
                aria-hidden
                className={cn(
                  "mt-1.5 h-1.5 w-1.5 flex-none rounded-full",
                  w.status === "paused" ? "bg-text-muted" : "bg-terminal",
                )}
              />
              <div className="min-w-0 flex-1">
                <p className="text-callout text-text-primary">{w.title}</p>
                <p className="mt-0.5 text-footnote text-text-secondary">
                  {/* A goal of his own wears his colour, once. */}
                  {goal.mine ? <span className="mr-1.5 font-medium text-terminal-strong">For myself</span> : null}
                  <span>{goal.text}</span>
                </p>
                {found ? <p className="mt-1.5 truncate text-footnote font-medium text-text-primary">{found}</p> : null}
                {note ? <p className="mt-1.5 truncate text-footnote text-text-muted">{note}</p> : null}
                {/* the board in one line — waiting on the owner, a pause, next, last told. */}
                <p data-board-line className="mt-1.5 truncate text-caption text-text-muted">
                  {boardLine(w)}
                </p>
              </div>
            </Link>
          </li>
          );
        })}
      </ul>
    </section>
  );
}
