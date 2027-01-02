"use client";

// Today on the iPhone Duo . This whole component is its own
// chunk — TodayView loads it with next/dynamic only when useFoldState() is
// not "normal", so it never touches /today's first-load budget (pinned in
// __tests__/firstLoadBundle.test.ts). The normal layout is untouched.
//
// It re-arranges the pieces Today already uses (TodayHero, NeedsSection,
// NeedCard) into two fold-aware layouts and keeps
// controls clear of the cameras, the home indicator and the hinge/crease
// (the .fold-* helpers in app/globals.css: safe-area insets and, where the
// Viewport Segments API is exposed, a real crease gutter).
//
//   closed (cover, ~466×678): Edward + his line, every need (the first two
//     whole, the rest one line with their action — F2), a big voice
//     button, then what he is working on and what he did.
//   open   (inner, ~669×951): two panes — what needs the owner on the left, what
//     Edward is working on and did on the right, meeting at the crease.

import React, { useRef } from "react";
import { CheckCheck, MessageSquare, Mic } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Card, EmptyState, SectionLabel } from "@/components/ui/primitives";
import type { FoldState } from "@/lib/useFoldState";
import { TodayHero } from "../TodayHero";
import { NeedsSection } from "../NeedsSection";
import { NeedCard, type NeedCardProps } from "../NeedCard";
import { DidSection } from "../DidSection";
import { WorkingOnSection } from "../WorkingOnSection";
import { coverNeeds, foldSections } from "./coverModel";
import type { TodayAction, TodayDid, TodayNeed, TodayOverflow, TodayPresence, TodayWorkingOn } from "../todayModel";

export interface TodayFoldProps {
  /** Which Duo screen (never "normal" — TodayView keeps the normal tree). */
  fold: Exclude<FoldState, "normal">;
  presence: TodayPresence | null;
  did: TodayDid[];
  /** What he is working at over days, his own goals too (the Duo
   *  dropped it; the ordinary phone layout shows it). */
  workingOn?: TodayWorkingOn[];
  needs: TodayNeed[];
  overflow: TodayOverflow | undefined;
  /** Needs still waiting (resolving ones removed), highest priority first. */
  live: TodayNeed[];
  /** Needs the owner has resolved (so the greeting stops naming them). */
  gone: TodayNeed[];
  resolving: ReadonlySet<string>;
  busy: Readonly<Record<string, string>>;
  errors: Readonly<Record<string, string>>;
  onAction: (need: TodayNeed, a: TodayAction) => void;
  onAnswered?: NeedCardProps["onAnswered"];
  now: Date;
  tz: string | undefined;
}

/** Talk / open chat. The owner's own actions, so neutral (emerald is Edward's). */
function QuickActions({ size = "md" }: { size?: "md" | "lg" }) {
  return (
    <div className="flex flex-col gap-2.5">
      <Button variant="primary" size={size} href="/chat?voice=1" icon={<Mic />} className="w-full justify-center">
        Talk to me
      </Button>
      <Button variant="secondary" size="md" href="/chat" icon={<MessageSquare />} className="w-full justify-center">
        Open chat
      </Button>
    </div>
  );
}

function NothingNeedsYou() {
  return (
    <Card className="px-4">
      <EmptyState icon={<CheckCheck />} title="Nothing needs you" className="py-6">
        I&rsquo;ll put things here when they do.
      </EmptyState>
    </Card>
  );
}

export function TodayFold({
  fold,
  presence,
  did,
  workingOn = [],
  needs,
  overflow,
  live,
  gone,
  resolving,
  busy,
  errors,
  onAction,
  onAnswered,
  now,
  tz,
}: TodayFoldProps) {
  // NeedsSection wants a refs array (the desktop j/k focus); a touch Duo has
  // no keyboard, so a throwaway ref is enough and nothing reads it back.
  const linkRefs = useRef<(HTMLAnchorElement | null)[]>([]);

  const has = {
    working: workingOn.some((w) => w.status === "active" || w.status === "paused"),
    did: did.length > 0,
  };
  const layout = foldSections(fold, has);
  const mine = (key: string) =>
    key === "working" ? (
      <WorkingOnSection key={key} items={workingOn} />
    ) : key === "did" ? (
      <DidSection key={key} did={did} now={now} tz={tz} />
    ) : null;

  if (fold === "closed") {
    const cards = coverNeeds(live);
    return (
      <div className="fold-root fold-cover mx-auto flex min-h-full w-full max-w-[520px] flex-col gap-7">
        <h1 className="sr-only">Today</h1>
        {/* On the narrow cover the hero runs full width: the shell's status
            strip clears the corner circle, so nothing here is inset for it
            (a right inset only squished the message). */}
        <TodayHero presence={presence} actions={did} tz={tz} gone={gone} live={live} />

        {layout.main.map((key) =>
          key === "needs" ? (
            <section key={key} aria-labelledby="fold-need">
              <SectionLabel action={live.length ? String(live.length) : null}>
                <span id="fold-need">For you</span>
              </SectionLabel>
              {/* Every need, one thumb: the first two whole, the rest
                  one line with their primary action — nothing behind the hinge. */}
              <div className="mt-2 space-y-2">
                {cards.length ? (
                  cards.map(({ need, compact }) => (
                    <NeedCard
                      key={need.id}
                      need={need}
                      compact={compact}
                      busyAction={busy[need.id] ?? null}
                      error={errors[need.id] ?? null}
                      onAction={onAction}
                      onAnswered={onAnswered}
                      now={now}
                      tz={tz}
                    />
                  ))
                ) : (
                  <NothingNeedsYou />
                )}
              </div>
            </section>
          ) : key === "voice" ? (
            // The big glanceable action — a thumb-sized way straight into voice.
            <QuickActions key={key} size="lg" />
          ) : (
            // what he is after and what he did, on the closed phone too.
            mine(key)
          ),
        )}
      </div>
    );
  }

  // open (inner screen): the hero across the top (full width — the shell's
  // status strip clears the top-right status circle), then two panes —
  // what needs the owner on the left; what he is after and what he did on the right — meeting at the
  // crease. Wide enough to fill the Duo
  // held open in landscape (~890px), never so wide it stops feeling held.
  return (
    <div className="fold-root mx-auto w-full max-w-[960px]">
      <h1 className="sr-only">Today</h1>
      <div className="mb-7">
        <TodayHero presence={presence} actions={did} tz={tz} gone={gone} live={live} />
      </div>
      <div className="fold-open-split grid grid-cols-2 items-start">
        {/* Left: what needs the owner. */}
        <div className="min-w-0">
          <NeedsSection
            needs={needs}
            overflow={overflow}
            resolving={resolving}
            busy={busy}
            errors={errors}
            onAction={onAction}
            onAnswered={onAnswered}
            linkRefs={linkRefs}
            now={now}
            tz={tz}
          />
        </div>
        {/* Right: what Edward has been up to. "Talk to me / Open chat" left
            this pane (F5): the dock has both, and the best spot on the
            inner screen is his work, not two buttons. */}
        <div className="min-w-0 space-y-7">{layout.right.map(mine)}</div>
      </div>
    </div>
  );
}
