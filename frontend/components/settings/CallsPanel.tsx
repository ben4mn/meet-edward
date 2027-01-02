"use client";

// The Work room's Calls panel. The list: who, when, how it went, what he wanted
// and why he called (his own words). A tap opens the call at
// `/settings/calls?call=<id>` — the URL is the source of truth, and the same
// link is the deep link from pushes, Today and the chat's work rail: what
// started it, the summary, the transcript as two speakers, duration, cost and
// the conversation that asked.
//
// Its own chunk (settingsConfig imports it lazily), so neither Today, /chat
// nor the Edward tab's first load carries it. Read-only: calls are placed by
// his `call` tool. A call still ringing is re-read every few seconds.
//
// The list leads with his calling credits ("About 140 minutes of calling left
// this month", when it renews, this month so far, the phone line's balance; low
// is the warning colour, never emerald), and each call carries his review — "Did
// it work?", "What I learned". Rows get a quiet "Worked" / "Didn't work".
//
// 2026-12-21: people can ring him. The list leads with his number (a tap rings
// it); a call that came in says who rang and what it was about.

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ChevronRight } from "lucide-react";
import { Pill, SectionLabel } from "@/components/ui/primitives";
import { Notice } from "@/components/ui/Feedback";
import { Pulse } from "@/components/ui/Pulse";
import { cn } from "@/components/ui/cn";
import { useUserTimezone } from "@/lib/useTimezone";
import { usageView, type CallUsage } from "@/lib/callUsage";
import {
  callHref,
  chatHref,
  costWords,
  durationWords,
  goalMark,
  goalWords,
  normaliseTranscript,
  numberWords,
  personWords,
  telHref,
  outcomeTone,
  outcomeWords,
  sourceWords,
  stampWords,
  whenWords,
  type CallDetail,
  type CallRow,
} from "@/lib/calls";
import { CallNotFound, getCall, getCallUsage, getCalls } from "@/lib/callsApi";

const LIST_POLL_MS = 10_000;
const RINGING_POLL_MS = 4_000;

const COPY = {
  empty: "No calls yet. When I ring someone, or someone rings me, it shows here with what was said.",
  ringMe: "Ring me",
  listError: "I can't read my calls right now — trying again.",
  callError: "I can't read that call right now — trying again.",
  notFound: "I can't find that call. It may be from before I kept them.",
  ringing: "I'm on the call now. The transcript shows here when the call ends.",
  silent: "Nobody said anything I could write down.",
  why: "Why I called",
  wanted: "What I wanted",
  started: "What started it",
  went: "How it went",
  knew: "What I knew going in",
  transcript: "Transcript",
  back: "All calls",
  openChat: "Open the conversation",
  credits: "Calling credits",
  thisMonth: "This month",
  didItWork: "Did it work?",
  learned: "What I learned",
};

type TimeProps = { now?: Date; tz?: string };

function CallRowItem({ call, now, tz }: { call: CallRow } & TimeProps) {
  const when = whenWords(call.created_at, { now, tz });
  const mark = goalMark(call.goal_met);
  return (
    <li data-call-row={call.id} className="border-b border-border last:border-b-0">
      <Link
        href={callHref(call.id)}
        className="flex min-h-[44px] w-full items-start gap-3 px-3 py-3 text-left transition-colors duration-fast hover:bg-surface-3/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60"
      >
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
            <span className="text-callout tabular-nums text-text-primary">
              {call.inbound ? `${personWords(call)} rang me` : personWords(call)}
            </span>
            {when ? <span className="text-caption tabular-nums text-text-muted">{when}</span> : null}
          </div>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
            <Pill tone={outcomeTone(call)} className="whitespace-normal">
              {outcomeWords(call)}
            </Pill>
            {mark ? (
              <span data-goal-mark className={cn("text-caption", call.goal_met ? "text-text-secondary" : "text-text-muted")}>
                {call.goal_met ? "✓ " : ""}
                {mark}
              </span>
            ) : null}
          </p>
          {call.goal ? <p className="mt-1.5 line-clamp-2 text-footnote text-text-secondary">{call.goal}</p> : null}
          {call.inbound && call.summary ? (
            <p className="mt-1.5 line-clamp-3 text-footnote text-text-secondary">{call.summary}</p>
          ) : null}
          {call.reason ? (
            <p className="mt-1 line-clamp-3 text-footnote text-text-secondary">
              <span className="text-terminal-strong">{COPY.why}</span>
              <span aria-hidden className="text-text-muted"> · </span>
              {call.reason}
            </p>
          ) : null}
        </div>
        <ChevronRight aria-hidden className="mt-1 h-4 w-4 flex-none text-text-muted" />
      </Link>
    </li>
  );
}

/** How much calling is left, in his words (pure enough to test without the network). */
export function CallingCredits({ usage, now, tz }: { usage: CallUsage } & TimeProps) {
  const v = usageView(usage, { now, tz });
  const low = v.state === "low";
  const pct = v.meter ? Math.round(v.meter.fraction * 100) : null;
  return (
    <section
      data-credits={v.state}
      aria-label={COPY.credits}
      className="space-y-3 rounded-lg border border-border bg-surface px-4 py-3.5 shadow-e1"
    >
      <div className="space-y-0.5">
        <p className={cn("text-callout", low ? "text-warn" : v.state === "unknown" ? "text-text-secondary" : "text-text-primary")}>
          {v.headline}
        </p>
        {v.renews ? <p className="text-footnote text-text-muted">{v.renews}</p> : null}
      </div>
      {pct !== null ? (
        <div
          role="meter"
          aria-label="Calling left"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-1.5 w-full overflow-hidden rounded-full bg-surface-3"
        >
          <div className={cn("h-full rounded-full", low ? "bg-warn" : "bg-text-secondary")} style={{ width: `${pct}%` }} />
        </div>
      ) : null}
      <div className="space-y-1 border-t border-border pt-2.5 text-footnote">
        <p className="tabular-nums text-text-secondary">
          {usage.calls_this_month > 0 ? (
            <>
              <span className="text-text-muted">{COPY.thisMonth}</span>
              <span aria-hidden className="text-text-muted"> · </span>
            </>
          ) : null}
          {v.month}
        </p>
        {v.phoneLine ? <p className="tabular-nums text-text-secondary">{v.phoneLine}</p> : null}
      </div>
    </section>
  );
}

/** His own number, a tap from ringing him. */
export function RingMe({ number }: { number: string | null }) {
  const href = telHref(number);
  if (!href) return null;
  return (
    <a
      data-ring-me
      href={href}
      className="flex min-h-[44px] items-center justify-between gap-3 rounded-lg border border-border bg-surface px-4 text-callout text-text-primary shadow-e1 transition-colors duration-fast hover:bg-surface-3/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60"
    >
      <span>{COPY.ringMe}</span>
      <span className="tabular-nums text-text-secondary">{numberWords(number)}</span>
    </a>
  );
}

/** The rows, from a listing (pure enough to test without the network). */
export function CallsList({ calls, now, tz }: { calls: CallRow[] } & TimeProps) {
  if (!calls.length) {
    return (
      <p className="rounded-lg border border-border bg-surface px-3 py-4 text-footnote text-text-secondary shadow-e1">{COPY.empty}</p>
    );
  }
  return (
    <div className="rounded-lg border border-border bg-surface shadow-e1">
      <ul aria-label="My calls">
        {calls.map((call) => (
          <CallRowItem key={call.id} call={call} now={now} tz={tz} />
        ))}
      </ul>
    </div>
  );
}

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1.5">
      <SectionLabel as="h2">{label}</SectionLabel>
      {children}
    </section>
  );
}

function Transcript({ call }: { call: CallDetail }) {
  const lines = normaliseTranscript(call.transcript);
  if (!lines.length) {
    return <p className="text-footnote text-text-muted">{call.status === "ringing" ? COPY.ringing : COPY.silent}</p>;
  }
  return (
    <ol aria-label="What was said" className="space-y-2.5">
      {lines.map((line, i) => {
        const mine = line.who === "edward";
        const stamp = stampWords(line.t_s);
        if (line.who === "checked") {
          return (
            <li key={i} data-transcript-line="checked" className="break-words px-1 text-footnote text-text-muted">
              {line.text}
              {stamp ? <span className="tabular-nums"> · {stamp}</span> : null}
            </li>
          );
        }
        return (
          <li key={i} data-transcript-line={line.who} className={cn("flex flex-col", mine ? "items-end" : "items-start")}>
            <span className="mb-0.5 px-1 text-caption text-text-muted">
              {mine ? "Me" : "Them"}
              {stamp ? <span className="tabular-nums"> · {stamp}</span> : null}
            </span>
            <p
              className={cn(
                "max-w-[85%] whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-body",
                mine ? "rounded-br-sm bg-terminal-soft text-text-primary" : "rounded-bl-sm bg-surface-3 text-text-primary",
              )}
            >
              {line.text}
            </p>
          </li>
        );
      })}
    </ol>
  );
}

/** One call, read in full (pure enough to test without the network). */
function Review({ call }: { call: CallDetail }) {
  const goal = goalWords(call.goal_met, call.status);
  if (!goal) return null;
  return (
    <>
      <Section label={COPY.didItWork}>
        <div data-call-review className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Pill tone={goal.tone} className="whitespace-normal">
            {goal.text}
          </Pill>
        </div>
      </Section>
      {call.lesson ? (
        <Section label={COPY.learned}>
          <p className="text-body text-text-primary">{call.lesson}</p>
        </Section>
      ) : null}
    </>
  );
}

export function CallDetailView({
  call,
  now,
  tz,
}: { call: CallDetail } & TimeProps) {
  const when = whenWords(call.created_at, { now, tz });
  const started = sourceWords(call.source);
  const chat = chatHref(call.conversation_id);
  const outcome = outcomeWords(call);
  const duration = durationWords(call.duration_s);
  // The outcome already says how long an answered call took.
  const meta = [
    when,
    duration && !outcome.includes(duration) ? duration : null,
    costWords(call.cost_usd),
    call.who && call.to_number ? numberWords(call.to_number) : null,
  ]
    .filter(Boolean)
    .join(" · ");
  const failed = call.status === "failed" || call.call_result === "failed";
  return (
    <article data-call-detail={call.id} className="space-y-5">
      <header className="space-y-2">
        <h1 className="text-title2 tabular-nums text-text-primary">
          Call {call.inbound ? "from" : "to"} {personWords(call)}
        </h1>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-caption tabular-nums text-text-muted">
          <Pill tone={outcomeTone(call)} className="whitespace-normal">
            {outcome}
          </Pill>
          {meta ? <span>{meta}</span> : null}
        </div>
      </header>

      {failed && call.error ? <Notice tone="warn">It didn&apos;t go through: {call.error}</Notice> : null}

      {/* On the open Duo (.settings-wide-split, 560–767 px) what I wanted, why
          and how it went sit on one side of the hinge, the transcript on the
          other; everywhere else it is the same single column. */}
      <div className="settings-wide-split fold-open-split flex flex-col gap-5">
        <div className="settings-wide-aside space-y-5">
          {call.goal ? (
            <Section label={COPY.wanted}>
              <p className="text-body text-text-primary">{call.goal}</p>
            </Section>
          ) : null}

          {call.reason ? (
            <Section label={COPY.why}>
              <p className="border-l-2 border-terminal/60 pl-3 text-body text-text-primary">{call.reason}</p>
            </Section>
          ) : null}

          {started || chat ? (
            <Section label={COPY.started}>
              <div className="flex flex-wrap items-center gap-x-3 text-body text-text-secondary">
                {started ? <span>{started}</span> : null}
                {chat ? (
                  <Link
                    href={chat}
                    className="-my-2 inline-flex min-h-[44px] items-center text-footnote text-text-secondary underline underline-offset-2 hover:text-text-primary"
                  >
                    {COPY.openChat}
                  </Link>
                ) : null}
              </div>
            </Section>
          ) : null}

          {call.summary ? (
            <Section label={COPY.went}>
              <p className="text-body text-text-primary">{call.summary}</p>
            </Section>
          ) : null}

          <Review call={call} />
        </div>

        <div className="settings-wide-main space-y-5">
          <Section label={COPY.transcript}>
            <div className="rounded-lg border border-border bg-surface px-3 py-3 shadow-e1">
              <Transcript call={call} />
            </div>
          </Section>

          {call.context ? (
            <details className="group rounded-lg border border-border bg-surface shadow-e1">
              <summary className="flex min-h-[44px] cursor-pointer list-none items-center justify-between gap-2 px-3 text-footnote text-text-secondary">
                {COPY.knew}
                <ChevronRight aria-hidden className="h-4 w-4 flex-none text-text-muted transition-transform duration-fast group-open:rotate-90" />
              </summary>
              <p className="whitespace-pre-wrap break-words px-3 pb-3 text-footnote text-text-secondary">{call.context}</p>
            </details>
          ) : null}
        </div>
      </div>
    </article>
  );
}

/** Re-reads `load` while `again(result)` says so and the page is visible. */
function usePolled<T>(load: () => Promise<T>, again: (v: T | null, failure: unknown) => number | null) {
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const againRef = useRef(again);
  againRef.current = again;

  useEffect(() => {
    let live = true;
    let last: T | null = null;
    const tick = async () => {
      let failure: unknown = null;
      if (typeof document === "undefined" || document.visibilityState !== "hidden") {
        try {
          last = await load();
          if (!live) return;
          setValue(last);
          setError(null);
        } catch (e) {
          if (!live) return;
          failure = e ?? new Error("failed");
          setError(failure);
        }
      }
      const wait = againRef.current(last, failure);
      if (live && wait) timer.current = setTimeout(tick, wait);
    };
    void tick();
    return () => {
      live = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  return { value, error };
}

function CallingCreditsLive() {
  const tz = useUserTimezone();
  const [usage, setUsage] = useState<CallUsage | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    getCallUsage()
      .then((u) => live && setUsage(u))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);
  if (usage) return <CallingCredits usage={usage} tz={tz || undefined} />;
  if (failed) return <Notice tone="warn">{"I can't see my calling credits right now."}</Notice>;
  return (
    <div className="flex min-h-[88px] items-center rounded-lg border border-border bg-surface px-4 shadow-e1">
      <Pulse size="sm" label="Looking at my calling credits" />
    </div>
  );
}

function CallsListLive() {
  const tz = useUserTimezone();
  const load = useCallback(() => getCalls(30), []);
  const { value, error } = usePolled(load, (book, failure) =>
    failure ? 15_000 : book?.calls.some((c) => c.status === "ringing") ? LIST_POLL_MS : null,
  );
  if (!value) {
    return error ? <Notice tone="warn">{COPY.listError}</Notice> : <Pulse center label="Looking at my calls" />;
  }
  return (
    <div className="space-y-2">
      {error ? <Notice tone="warn">{COPY.listError}</Notice> : null}
      <RingMe number={value.number} />
      <CallsList calls={value.calls} tz={tz || undefined} />
    </div>
  );
}

function CallLive({ id }: { id: string }) {
  const tz = useUserTimezone();
  const load = useCallback(() => getCall(id), [id]);
  const { value, error } = usePolled(load, (call, failure) => {
    if (failure) return failure instanceof CallNotFound ? null : 15_000;
    return call?.status === "ringing" ? RINGING_POLL_MS : null;
  });
  if (error instanceof CallNotFound) {
    return (
      <div className="space-y-3">
        <Notice tone="info">{COPY.notFound}</Notice>
        <Link href="/settings/calls" className="inline-flex min-h-[44px] items-center text-footnote text-text-secondary underline underline-offset-2">
          {COPY.back}
        </Link>
      </div>
    );
  }
  if (!value) {
    return error ? <Notice tone="warn">{COPY.callError}</Notice> : <Pulse center label="Opening the call" />;
  }
  return (
    <div className="space-y-3">
      {error ? <Notice tone="warn">{COPY.callError}</Notice> : null}
      <CallDetailView call={value} tz={tz || undefined} />
    </div>
  );
}

function CallsBody() {
  const params = useSearchParams();
  const id = params?.get("call");
  if (id) return <CallLive key={id} id={id} />;
  // Two panes on the open Duo (560–767 px): the credits beside the calls.
  return (
    <div className="settings-wide-split fold-open-split flex flex-col gap-5">
      <div className="settings-wide-aside">
        <Section label={COPY.credits}>
          <CallingCreditsLive />
        </Section>
      </div>
      <div className="settings-wide-main">
        <Section label="My calls">
          <CallsListLive />
        </Section>
      </div>
    </div>
  );
}

export function CallsPanel() {
  return (
    <Suspense fallback={<Pulse center label="Looking at my calls" />}>
      <CallsBody />
    </Suspense>
  );
}

export default CallsPanel;
