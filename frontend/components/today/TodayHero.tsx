"use client";

// The presence hero at the top of Today (the calm home, 2026-12-26):
// the one live Edward (mood and beats from real signals) beside his
// greeting, and one glance line: what he listens to and what today cost.
// Tapping him opens the presence sheet: what he did and is doing.

import React, { useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { EdwardAvatar } from "@/components/EdwardAvatar";
import { useEdwardPresence } from "@/lib/presenceHooks";
import { usePresenceHero, usePresenceSheet } from "@/lib/presenceHero";
import { useGreeting } from "@/lib/useGreeting";
import { cn } from "@/lib/utils";
import { glanceLine, greetingWithout, heroBeat, isContinuation, keepTogether } from "./heroModel";
import { needTitle, type TodayDid, type TodayNeed, type TodayPresence } from "./todayModel";
import { nowStrip } from "@/lib/nowStrip";
import { NowEnded, useNowEnded } from "./NowEnded";
import Link from "next/link";
import { awayLine, useLastVisit, type AwayLineView } from "./awayLine";

/** "While you were away I drafted a reply to Jordan and moved the vet to
 *  Tuesday." — each clause his thread ((1E)). */
function AwaySentence({ view }: { view: AwayLineView }) {
  const n = view.clauses.length;
  return (
    <p data-away-line="" className="mt-2 text-callout text-text-secondary text-pretty">
      {view.lead}{" "}
      {view.clauses.map((c, i) => (
        <React.Fragment key={c.href + i}>
          {i > 0 ? (i === n - 1 && !view.more ? " and " : ", ") : null}
          <Link href={c.href} className="text-text-primary underline decoration-terminal/40 underline-offset-2 hover:decoration-terminal">
            {c.text}
          </Link>
        </React.Fragment>
      ))}
      {view.more ? `, and ${view.more} more` : ""}.
    </p>
  );
}

// "Now": loaded only while a wake runs, so the tool labels it reads
// never weigh on /today's first load. Until it arrives, the same headline
// from mind/now alone (no lines, no tools — never a guess).
const NowStrip = dynamic(() => import("./NowStrip"), {
  ssr: false,
  loading: () => null,
});

/** After the owner resolves something, wait this long (collapsing a run of
 *  taps) before asking for a fresh greeting. */
const GREETING_REFRESH_DELAY_MS = 800;

const asText = (n: TodayNeed) => ({ kind: n.kind, title: needTitle(n), detail: n.detail });

/** A minute clock, so "next look in 38 min" stays true while Today is open. */
export function useMinuteClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(id);
  }, []);
  return now;
}

/** The greeting, word by word: words already on screen stay put, new ones
 *  fade in (reduced motion: the global rule turns the fade into ≤120 ms). */
function StreamedLine({ text }: { text: string }) {
  const prev = useRef("");
  const generation = useRef(0);
  if (!isContinuation(prev.current, text)) generation.current += 1;
  prev.current = text;
  const words = text.split(/(\s+)/);
  return (
    <span key={generation.current}>
      {words.map((w, i) =>
        /^\s+$/.test(w) ? (
          w
        ) : (
          <span key={i} className="animate-fade-in">
            {w}
          </span>
        ),
      )}
    </span>
  );
}

export function TodayHero({
  presence: todayPresence,
  actions,
  tz,
  gone = [],
  live = [],
  centered = false,
}: {
  presence: TodayPresence | null;
  /** "What I did" rows: an acted look is named by its action. */
  actions: TodayDid[];
  tz: string | undefined;
  /** Needs that were on Today and are not any more (the owner resolved them). */
  gone?: TodayNeed[];
  /** Needs still waiting. */
  live?: TodayNeed[];
  /** The desktop home: he stands large in the middle, his line under him. */
  centered?: boolean;
}) {
  const ref = useRef<HTMLElement>(null);
  const heroLive = usePresenceHero(ref);
  const sheet = usePresenceSheet();
  const presence = useEdwardPresence();
  const [mountedAt] = useState(() => Date.now());
  const now = useMinuteClock();
  const { text, loading, refresh } = useGreeting(true, { tz });

  // Review 2026-09-26: once the owner resolves something the greeting names, it
  // stops saying so at once (the line on screen at that moment loses the
  // clause), and a fresh line is asked for.
  const textRef = useRef(text);
  textRef.current = text;
  const [staleLine, setStaleLine] = useState<string | null>(null);
  const goneKey = gone.map((n) => n.id).sort().join("|");
  useEffect(() => {
    if (!goneKey || !textRef.current) return;
    setStaleLine(textRef.current);
    const t = setTimeout(() => void refresh(), GREETING_REFRESH_DELAY_MS);
    return () => clearTimeout(t);
  }, [goneKey, refresh]);
  const shown =
    text && staleLine && staleLine.startsWith(text) ? greetingWithout(text, gone.map(asText), live.map(asText)) : text;

  const beat = heroBeat(presence.beat, mountedAt);
  // A wake running now, and he can be heard: the Now strip says what he is
  // doing. Offline, nothing about now is known (no strip).
  const waking = presence.online ? presence.mindNow?.waking ?? null : null;
  const nowShown = Boolean(waking && nowStrip({ waking, live: null, nowMs: Date.now() }));
  // The wake the strip showed here settles into a receipt when it ends.
  const ended = useNowEnded(waking, nowShown, presence.online ? presence.mindNow?.last ?? null : null, now.getTime());
  const lastVisit = useLastVisit();
  const away = actions ? awayLine({ did: actions, lastVisitMs: lastVisit, nowMs: now.getTime() }) : null;
  const parts = glanceLine({ presence: todayPresence, mindNow: presence.mindNow, mood: presence.mood, status: presence.status });

  return (
    <section ref={ref} aria-label="Edward" className="relative">
      {/* A faint wash of his light behind him, stronger while he works. */}
      <div
        aria-hidden
        className={cn(
          "pointer-events-none absolute h-44 w-44 rounded-full bg-terminal/[0.07] blur-3xl transition-opacity duration-slow",
          centered ? "left-1/2 top-0 -translate-x-1/2" : "-left-10 -top-10",
          presence.mood === "think" || presence.mood === "work" ? "opacity-100" : "opacity-60",
        )}
      />
      <div className={cn("relative flex", centered ? "flex-col items-center gap-5 text-center" : "items-center gap-4")}>
        <button
          type="button"
          onClick={sheet.open}
          aria-haspopup="dialog"
          aria-label={`${presence.label}. What I did and am doing`}
          title={presence.label}
          className="-m-1 flex-none rounded-full p-1 transition-transform duration-press ease-out active:scale-[.94] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60 focus-visible:ring-offset-2 focus-visible:ring-offset-primary-bg"
        >
          <EdwardAvatar
            size={centered ? 176 : 84}
            variant="full"
            live={heroLive}
            mood={presence.mood}
            beat={beat}
            beatKey={presence.beat?.key}
          />
        </button>
        <div className={cn("min-w-0", centered ? "w-full max-w-[34rem]" : "flex-1")}>
          {/* Not a live region: it streams word by word, and a screen reader
              would read each fragment. It is the first
              line of the page; the finished line is announced once below. */}
          <p data-greeting="" className={cn("font-semibold text-text-primary text-pretty", centered ? "text-title2" : "text-title3")}>
            {shown ? (
              <StreamedLine text={shown} />
            ) : (
              <span className="block space-y-2 pt-1" aria-label="Edward is saying hello">
                <span className="block h-3.5 w-11/12 rounded-full bg-surface-3 motion-safe:animate-pulse" />
                <span className="block h-3.5 w-3/5 rounded-full bg-surface-3 motion-safe:animate-pulse" />
              </span>
            )}
          </p>
          <span data-greeting-live="" className="sr-only" aria-live="polite" aria-atomic="true">
            {loading ? "" : shown}
          </span>
          {waking ? <NowStrip waking={waking} onOpen={sheet.open} /> : null}
          {ended ? <NowEnded view={ended} tz={tz} onOpen={sheet.open} /> : null}
          {away ? <AwaySentence view={away} /> : null}
          {parts.length ? (
            <p className="mt-1.5 text-footnote text-text-muted [overflow-wrap:anywhere]" suppressHydrationWarning>
              {centered
                ? parts.map(keepTogether).join(" · ")
                : parts.map((part) => (
                    <span key={part} className="block">
                      {part}
                    </span>
                  ))}
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}
