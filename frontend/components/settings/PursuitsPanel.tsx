"use client";

// The Work room's "Working on" panel. Each thing Edward is after over days — a
// recurring search, a deal watch, a promise he is keeping — with how often he
// looks, when he looked and looks next, what it has cost and how many new finds.
// A tap opens it at `/settings/pursuits?p=<id>` (the URL is the source of truth;
// Today's card links here): what done looks like, his finds as cards (photo,
// price against the market, why it is good, the listing), the sellers he is
// dealing with, his own log, and the owner's taps — Look now (202: he looks
// within five minutes), Pause / Resume, Stop (two taps; it says what else ended
// with it, 2026-12-21) and Pass on a find. What waits on the owner leads the
// page: his question, since when, and the card he answers it on, the one Today
// and the chat draw.
//
// Its own chunk (settingsConfig imports it lazily), so neither Today, /chat
// nor the Edward tab's first load carries it. The owner's taps are neutral; status
// chips use status tones; emerald stays Edward's (the "New" mark on a find
// is his act).

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ChevronRight, ExternalLink } from "lucide-react";
import { Pill, SectionLabel } from "@/components/ui/primitives";
import { Notice } from "@/components/ui/Feedback";
import { Pulse } from "@/components/ui/Pulse";
import { buttonClasses } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { QuestionCard } from "@/components/questions/QuestionCard";
import { answeredLine, type Answered, type answerQuestion } from "@/lib/answerQuestion";
import { useUserTimezone } from "@/lib/useTimezone";
import {
  askedInWords,
  cadenceWords,
  counterpartyWords,
  endedLine,
  findsView,
  groupPursuits,
  isOpen,
  lastToldWords,
  logLines,
  lookedWords,
  marketWords,
  nextWords,
  pausedWords,
  pursuitHref,
  spendWords,
  statusTone,
  statusWords,
  waitingLine,
  waitingWords,
  type Ended,
  type Find,
  type Pursuit,
} from "@/lib/pursuits";
import {
  getPursuit,
  getPursuits,
  lookNow as apiLookNow,
  PursuitNotFound,
  setFindState,
  setPursuitStatus,
} from "@/lib/pursuitsApi";

const COPY = {
  empty: "I'm not working on anything over days right now. Ask me to keep looking for something and it shows here.",
  listError: "I can't read what I'm working on right now — trying again.",
  oneError: "I can't open that right now — trying again.",
  notFound: "I can't find that one. It may have been deleted.",
  back: "Back to Working on",
  doneWhen: "Done when",
  finds: "What I found",
  noFinds: "Nothing worth showing you yet.",
  people: "Who I'm dealing with",
  log: "My notes",
  result: "What came of it",
  looking: "I'll look within five minutes.",
  failed: "I couldn't do that just now. Try again?",
  passFailed: "I couldn't set that aside just now.",
  open: "Now",
  finished: "Finished",
  forYou: "For you",
  forMe: "For myself",
  waiting: "Waiting on you",
  answered: "I'm on it.",
  answeredBefore: "You'd already answered this one.",
  ended: "Ended with it",
  endedNothing: "Stopped. Nothing else hung off it.",
  still: "Couldn't stop",
  related: "Looks related",
  relatedWhy: "Nothing ties these to it, so I left them. Tell me if they should go too.",
};

const STOP_CONFIRM_MS = 6_000;
const LOG_SHOWN = 6;

type TimeProps = { now?: Date; tz?: string };

const NEUTRAL = buttonClasses({ variant: "secondary", size: "md", className: "min-h-[44px]" });
const QUIET = buttonClasses({ variant: "ghost", size: "md", className: "min-h-[44px]" });

function newFindsWords(n: number): string | null {
  if (!(n > 0)) return null;
  return n === 1 ? "1 new find" : `${n} new finds`;
}

function PursuitRow({ p }: { p: Pursuit }) {
  const fresh = newFindsWords(p.finds_new);
  const open = isOpen(p);
  // the board's lines — what waits on the owner leads, then a pause's end,
  // what he does next, and when the owner last heard.
  const board = open ? [waitingLine(p), pausedWords(p) === "Paused" ? null : pausedWords(p), nextWords(p), lastToldWords(p)].filter(Boolean) : [];
  return (
    <li data-pursuit-row={p.id} className="border-b border-border last:border-b-0">
      <Link
        href={pursuitHref(p.id)}
        className="flex min-h-[44px] w-full items-start gap-3 px-3 py-3 text-left transition-colors duration-fast hover:bg-surface-3/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60"
      >
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="text-callout text-text-primary">{p.title}</span>
            <Pill tone={statusTone(p.status)}>{statusWords(p.status)}</Pill>
          </div>
          <p className="mt-0.5 line-clamp-2 text-footnote text-text-secondary">
            {p.mine ? <span className="mr-1.5 font-medium text-terminal-strong">For myself</span> : null}
            {p.goal.replace(/^For myself:\s*/, "")}
          </p>
          {!open && p.result ? <p data-result className="mt-1.5 text-footnote text-text-primary">{p.result}</p> : null}
          <p className="mt-1.5 text-caption tabular-nums text-text-muted">
            {lookedWords(p)}
            <span aria-hidden> · </span>
            {spendWords(p.spent_usd, p.budget_usd)}
          </p>
          {fresh ? <p className="mt-1 text-caption font-medium text-text-primary">{fresh}</p> : null}
          {board.map((line, i) => (
            <p key={i} data-board-line className={cn("mt-1 line-clamp-2 text-caption", i === 0 && p.waiting_on_owner ? "font-medium text-text-primary" : "text-text-secondary")}>
              {line}
            </p>
          ))}
        </div>
        <ChevronRight aria-hidden className="mt-1 h-4 w-4 flex-none text-text-muted" />
      </Link>
    </li>
  );
}

/** The rows, from a listing (pure enough to test without the network). */
function Group({ id, label, rows }: { id: string; label: string; rows: Pursuit[] }) {
  if (!rows.length) return null;
  return (
    <section data-group={id} className="space-y-1.5">
      <SectionLabel as="h2" action={String(rows.length)}>
        {label}
      </SectionLabel>
      <div className="rounded-lg border border-border bg-surface shadow-e1">
        <ul aria-label={label}>
          {rows.map((p) => (
            <PursuitRow key={p.id} p={p} />
          ))}
        </ul>
      </div>
    </section>
  );
}

export function PursuitsList({ pursuits }: { pursuits: Pursuit[] }) {
  // "For you" and "For myself"; Finished newest first, each with its result.
  const { forYou, forMe, finished: closed } = groupPursuits(pursuits);
  if (!pursuits.length) {
    return <p className="rounded-lg border border-border bg-surface px-3 py-4 text-footnote text-text-secondary shadow-e1">{COPY.empty}</p>;
  }
  return (
    <div className="space-y-4">
      {forYou.length || forMe.length ? (
        <>
          <Group id="owner" label={COPY.forYou} rows={forYou} />
          <Group id="mine" label={COPY.forMe} rows={forMe} />
        </>
      ) : (
        <p className="rounded-lg border border-border bg-surface px-3 py-4 text-footnote text-text-secondary shadow-e1">{COPY.empty}</p>
      )}
      {closed.length ? (
        <details data-finished className="group rounded-lg border border-border bg-surface shadow-e1">
          <summary className="flex min-h-[44px] cursor-pointer list-none items-center justify-between gap-2 px-3 text-footnote text-text-secondary">
            {COPY.finished} ({closed.length})
            <ChevronRight aria-hidden className="h-4 w-4 flex-none text-text-muted transition-transform duration-fast group-open:rotate-90" />
          </summary>
          <ul aria-label="Finished">
            {closed.map((p) => (
              <PursuitRow key={p.id} p={p} />
            ))}
          </ul>
        </details>
      ) : null}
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

function FindCard({ find, onPass, canPass }: { find: Find; onPass?: () => void; canPass: boolean }) {
  const market = marketWords(find);
  return (
    <li data-find={find.key} className="rounded-lg border border-border bg-surface px-3.5 py-3 shadow-e1">
      <div className="flex items-start gap-3">
        {find.image ? (
          <div className="h-20 w-20 flex-none overflow-hidden rounded-md bg-surface-3">
            {/* eslint-disable-next-line @next/next/no-img-element -- a seller's photo on another host, shown as is */}
            <img src={find.image} alt={find.title} loading="lazy" decoding="async" referrerPolicy="no-referrer" width={80} height={80} className="h-full w-full object-cover" />
          </div>
        ) : null}
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-start justify-between gap-3">
            <p className="min-w-0 text-callout text-text-primary">{find.title}</p>
            {find.state === "new" ? (
              <span className="flex flex-none items-center gap-1 text-caption text-terminal-strong">
                <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-terminal" />
                New
              </span>
            ) : null}
          </div>
          {find.price ? <p className="text-title3 tabular-nums text-text-primary">{find.price}</p> : null}
          {market ? <p className="text-footnote tabular-nums text-text-secondary">{market}</p> : null}
        </div>
      </div>
      {find.why ? <p className="mt-2 text-footnote text-text-secondary">{find.why}</p> : null}
      {find.source ? <p className="mt-1 text-caption text-text-muted">{find.source}</p> : null}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {find.url ? (
          <a href={find.url} target="_blank" rel="noopener noreferrer" className={NEUTRAL}>
            <ExternalLink aria-hidden />
            Open listing
          </a>
        ) : null}
        {canPass && onPass ? (
          <button type="button" data-pass onClick={onPass} className={QUIET}>
            Pass
          </button>
        ) : null}
      </div>
    </li>
  );
}

export interface PursuitActions {
  lookNow?: (id: string) => Promise<unknown>;
  setStatus?: (id: string, status: "active" | "paused" | "given_up") => Promise<Pursuit>;
  setFind?: (id: string, key: string, state: "dismissed" | "new") => Promise<Pursuit>;
  answer?: typeof answerQuestion;
  /** The task as it is once he answered. */
  read?: (id: string) => Promise<Pursuit>;
}

/** What waits on the owner, as the card he answers it on. */
function WaitingOnYou({ p, answer, onAnswered }: { p: Pursuit; answer?: typeof answerQuestion; onAnswered: (said: string) => void }) {
  const words = waitingWords(p);
  const q = p.waiting_on_owner;
  if (!q || !words) return null;
  const answered = (done: Answered) =>
    onAnswered(`${answeredLine({ ...q, answer: done.answer })} ${done.already ? COPY.answeredBefore : COPY.answered}`);
  return (
    <section data-waiting-on-owner className="space-y-2 rounded-lg border border-border bg-surface px-3.5 py-3 shadow-e1">
      <SectionLabel as="h2">{words}</SectionLabel>
      <p className="text-body text-text-primary">{q.question}</p>
      <QuestionCard key={q.id} question={q} answer={answer} onAnswered={answered} />
    </section>
  );
}

/** What a Stop ended (2026-12-21): each thing by name, what could not be
 *  taken back, and what only looks related, left for the owner to judge. */
function EndedWith({ ended, now, tz }: { ended: Ended } & TimeProps) {
  const groups = [
    { label: COPY.ended, items: ended.stopped, note: null },
    { label: COPY.still, items: ended.still, note: null },
    { label: COPY.related, items: ended.related, note: COPY.relatedWhy },
  ].filter((g) => g.items.length);
  return (
    <section data-ended aria-live="polite" className="space-y-3 rounded-lg border border-border bg-surface px-3.5 py-3 shadow-e1">
      {ended.stopped.length || ended.still.length ? null : <p className="text-footnote text-text-secondary">{COPY.endedNothing}</p>}
      {groups.map((g) => (
        <div key={g.label} className="space-y-1.5">
          <SectionLabel as="h2">{g.label}</SectionLabel>
          {g.note ? <p className="text-caption text-text-muted">{g.note}</p> : null}
          <ul className="space-y-1.5">
            {g.items.map((i) => (
              <li key={`${i.kind}:${i.id}`} className="text-footnote text-text-primary">
                {endedLine(i, { now, tz })}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

/** One, opened (pure enough to test with the calls injected). */
export function PursuitDetailView({
  pursuit,
  now,
  tz,
  lookNow = apiLookNow,
  setStatus = setPursuitStatus,
  setFind = setFindState,
  answer,
  read = getPursuit,
}: { pursuit: Pursuit } & TimeProps & PursuitActions) {
  const [p, setP] = useState(pursuit);
  const [said, setSaid] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);
  // Its own state: the page's next read of the task carries no such lists.
  const [ended, setEnded] = useState<Ended | null>(null);
  const stopTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => setP(pursuit), [pursuit]);
  useEffect(
    () => () => {
      if (stopTimer.current) clearTimeout(stopTimer.current);
    },
    [],
  );

  const open = isOpen(p);
  const { shown, passed } = findsView(p.finds);
  const log = logLines(p.notes, { now, tz });

  const run = async (what: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await what();
    } catch {
      setProblem(COPY.failed);
    } finally {
      setBusy(false);
    }
  };

  const onLook = () =>
    run(async () => {
      await lookNow(p.id);
      setSaid(COPY.looking);
    });
  const onPauseResume = () =>
    run(async () => {
      const next = await setStatus(p.id, p.status === "paused" ? "active" : "paused");
      setP(next);
      setSaid(null);
    });
  const onStop = () => {
    if (!confirmStop) {
      setConfirmStop(true);
      if (stopTimer.current) clearTimeout(stopTimer.current);
      stopTimer.current = setTimeout(() => setConfirmStop(false), STOP_CONFIRM_MS);
      return;
    }
    if (stopTimer.current) clearTimeout(stopTimer.current);
    setConfirmStop(false);
    void run(async () => {
      const next = await setStatus(p.id, "given_up");
      setP(next);
      setEnded(next.ended);
    });
  };
  const onAnswered = async (line: string) => {
    setSaid(line);
    // Unread, the card still says what he answered.
    await read(p.id).then(setP, () => {});
  };
  const onPass = async (key: string) => {
    const before = p;
    setProblem(null);
    setP({ ...p, finds: p.finds.map((f) => (f.key === key ? { ...f, state: "dismissed" } : f)) });
    try {
      await setFind(p.id, key, "dismissed");
    } catch {
      setP(before);
      setProblem(COPY.passFailed);
    }
  };

  const facts = [cadenceWords(p.cadence_seconds, p.watch), open ? lookedWords(p) : null, spendWords(p.spent_usd, p.budget_usd)]
    .filter(Boolean)
    .join(" · ");
  const terms = [p.ceiling_usd != null ? `Up to $${Number.isInteger(p.ceiling_usd) ? p.ceiling_usd : p.ceiling_usd.toFixed(2)}` : null, p.terms]
    .filter(Boolean)
    .join(" · ");

  return (
    <article data-pursuit-detail={p.id} className="space-y-5">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-title2 text-text-primary">{p.title}</h1>
          <Pill tone={statusTone(p.status)}>{statusWords(p.status)}</Pill>
        </div>
        <p className="text-caption tabular-nums text-text-muted">{facts}</p>
        {terms ? <p className="text-footnote text-text-secondary">{terms}</p> : null}
        {p.sources.length ? (
          <ul aria-label="Where I look" className="flex flex-wrap gap-1.5">
            {p.sources.map((s) => (
              <li key={s} className="rounded-full border border-border px-2 py-0.5 text-caption text-text-secondary">
                {s}
              </li>
            ))}
          </ul>
        ) : null}
      </header>

      {open ? <WaitingOnYou p={p} answer={answer} onAnswered={(line) => void onAnswered(line)} /> : null}

      <Board p={p} />

      {open ? (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={onLook} disabled={busy} className={NEUTRAL}>
              Look now
            </button>
            <button type="button" onClick={onPauseResume} disabled={busy} className={NEUTRAL}>
              {p.status === "paused" ? "Resume" : "Pause"}
            </button>
            <button type="button" onClick={onStop} disabled={busy} className={QUIET}>
              {confirmStop ? "Tap again to stop" : "Stop"}
            </button>
          </div>
          {said ? <p className="text-footnote text-text-secondary">{said}</p> : null}
        </div>
      ) : null}
      {problem ? <Notice tone="warn">{problem}</Notice> : null}
      {ended && !open ? <EndedWith ended={ended} now={now} tz={tz} /> : null}

      {/* What he found leads: on a phone it is what the owner opened this for. */}
      {shown.length || passed.length || p.finds.length ? (
        <Section label={COPY.finds}>
          {shown.length ? (
            <ul className="space-y-3">
              {shown.map((f) => (
                <FindCard key={f.key} find={f} canPass={open} onPass={() => void onPass(f.key)} />
              ))}
            </ul>
          ) : (
            <p className="text-footnote text-text-muted">{COPY.noFinds}</p>
          )}
          {passed.length ? (
            <details data-passed className="group mt-3 rounded-lg border border-border bg-surface shadow-e1">
              <summary className="flex min-h-[44px] cursor-pointer list-none items-center justify-between gap-2 px-3 text-footnote text-text-secondary">
                Passed on ({passed.length})
                <ChevronRight aria-hidden className="h-4 w-4 flex-none text-text-muted transition-transform duration-fast group-open:rotate-90" />
              </summary>
              <ul className="space-y-1 px-3 pb-3">
                {passed.map((f) => (
                  <li key={f.key} data-passed-find={f.key} className="text-footnote text-text-muted">
                    {f.title}
                    {f.price ? ` · ${f.price}` : ""}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </Section>
      ) : null}

      <div className="settings-wide-split fold-open-split flex flex-col gap-5">
        <div className="settings-wide-aside space-y-5">
          <Section label={COPY.doneWhen}>
            <p className="text-body text-text-primary">
              {p.mine ? <span className="mr-1.5 font-medium text-terminal-strong">For myself</span> : null}
              {p.goal.replace(/^For myself:\s*/, "")}
            </p>
          </Section>
          {!open && p.result ? (
            <Section label={COPY.result}>
              <p className="text-body text-text-primary">{p.result}</p>
            </Section>
          ) : null}
          {p.counterparties.length ? (
            <Section label={COPY.people}>
              <ul className="space-y-1.5">
                {p.counterparties.map((c) => (
                  <li key={c.name} className="text-footnote text-text-secondary">
                    <span className="text-text-primary">{counterpartyWords(c)}</span>
                    {c.note ? <span className="block text-text-muted">{c.note}</span> : null}
                  </li>
                ))}
              </ul>
            </Section>
          ) : null}
        </div>

        <div className="settings-wide-main space-y-5">
          {log.length ? (
            <Section label={COPY.log}>
              <LogList lines={log} />
            </Section>
          ) : null}
        </div>
      </div>
    </article>
  );
}

/** a status board's lines — a pause's end, what is next, when the owner last
 *  heard and what it said, and where he asked (the thread, when it is one of his). */
function Board({ p }: { p: Pursuit }) {
  const lines = [pausedWords(p), nextWords(p), lastToldWords(p)].filter(Boolean) as string[];
  const asked = askedInWords(p);
  if (!lines.length && !asked) return null;
  return (
    <section data-board className="space-y-1">
      {lines.map((line, i) => (
        <p key={i} className="text-footnote text-text-primary">
          {line}
        </p>
      ))}
      {asked && p.asked_in?.link ? (
        <Link
          href={p.asked_in.link}
          className="inline-flex min-h-[44px] items-center gap-1 text-footnote text-text-secondary underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60"
        >
          {asked}
          <ChevronRight aria-hidden className="h-4 w-4 flex-none text-text-muted" />
        </Link>
      ) : asked ? (
        <p className="text-footnote text-text-secondary">{asked}</p>
      ) : null}
    </section>
  );
}

function LogLineItem({ when, text }: { when: string | null; text: string }) {
  return (
    <li data-log-line className="text-footnote text-text-secondary">
      {when ? <span className="mr-2 tabular-nums text-text-muted">{when}</span> : null}
      {text}
    </li>
  );
}

function LogList({ lines }: { lines: { when: string | null; text: string }[] }) {
  const head = lines.slice(0, LOG_SHOWN);
  const rest = lines.slice(LOG_SHOWN);
  return (
    <div className="rounded-lg border border-border bg-surface px-3 py-3 shadow-e1">
      <ol className="space-y-1.5">
        {head.map((l, i) => (
          <LogLineItem key={i} {...l} />
        ))}
      </ol>
      {rest.length ? (
        <details className="group mt-2">
          <summary className="flex min-h-[44px] cursor-pointer list-none items-center gap-2 text-footnote text-text-secondary">
            {rest.length} earlier
            <ChevronRight aria-hidden className="h-4 w-4 text-text-muted transition-transform duration-fast group-open:rotate-90" />
          </summary>
          <ol className="space-y-1.5">
            {rest.map((l, i) => (
              <LogLineItem key={i} {...l} />
            ))}
          </ol>
        </details>
      ) : null}
    </div>
  );
}

/** Reads `load` once, and again every `every` ms while the page is visible. */
function useRead<T>(load: () => Promise<T>, every: number) {
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const tick = async () => {
      if (typeof document === "undefined" || document.visibilityState !== "hidden") {
        try {
          const v = await load();
          if (!live) return;
          setValue(v);
          setError(null);
        } catch (e) {
          if (!live) return;
          setError(e ?? new Error("failed"));
          if (e instanceof PursuitNotFound) return;
        }
      }
      if (live) timer = setTimeout(tick, every);
    };
    void tick();
    return () => {
      live = false;
      if (timer) clearTimeout(timer);
    };
  }, [load, every]);
  return { value, error };
}

function ListLive() {
  const load = useCallback(() => getPursuits(), []);
  const { value, error } = useRead(load, 60_000);
  if (!value) return error ? <Notice tone="warn">{COPY.listError}</Notice> : <Pulse center label="Looking at what I'm working on" />;
  return (
    <div className="space-y-2">
      {error ? <Notice tone="warn">{COPY.listError}</Notice> : null}
      <PursuitsList pursuits={value} />
    </div>
  );
}

function OneLive({ id }: { id: string }) {
  const tz = useUserTimezone();
  const load = useCallback(() => getPursuit(id), [id]);
  const { value, error } = useRead(load, 60_000);
  if (error instanceof PursuitNotFound) {
    return (
      <div className="space-y-3">
        <Notice tone="info">{COPY.notFound}</Notice>
        <Link href="/settings/pursuits" className="inline-flex min-h-[44px] items-center text-footnote text-text-secondary underline underline-offset-2">
          {COPY.back}
        </Link>
      </div>
    );
  }
  if (!value) return error ? <Notice tone="warn">{COPY.oneError}</Notice> : <Pulse center label="Opening it" />;
  return <PursuitDetailView pursuit={value} tz={tz || undefined} />;
}

function PursuitsBody() {
  const params = useSearchParams();
  const id = params?.get("p");
  if (id) return <OneLive key={id} id={id} />;
  return <ListLive />;
}

export function PursuitsPanel() {
  return (
    <Suspense fallback={<Pulse center label="Looking at what I'm working on" />}>
      <PursuitsBody />
    </Suspense>
  );
}

export default PursuitsPanel;
