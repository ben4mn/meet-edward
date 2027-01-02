"use client";

// The Work room's Sessions view: every coding session — the owner's and
// Edward's, one row each: whose, where, its state in plain words, what it is
// doing, cost of budget, when it started. A tap opens the end of its log, a
// message box and Stop (two taps). The owner's taps work on their own sessions
// too.
//
// Its own chunk (the room page and the panel import it lazily) so neither
// Today nor the Edward tab's first load carries it. The listing is the
// backend's cache — it never waits on another machine — and is re-read every 15 s
// while the page is visible.

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Pill } from "@/components/ui/primitives";
import { Notice } from "@/components/ui/Feedback";
import { Textarea } from "@/components/ui/Field";
import { Pulse } from "@/components/ui/Pulse";
import { cn } from "@/components/ui/cn";
import { useUserTimezone } from "@/lib/useTimezone";
import { getSessionLog, getSessions, messageSession, stopSession } from "@/lib/agentsApi";
import {
  costWords,
  doingLine,
  opWords,
  orderSessions,
  ownerWords,
  sessionsHeadline,
  startedWords,
  stateTone,
  stateWords,
  unreachableWords,
  whereWords,
  type AgentSession,
  type SessionsListing,
} from "./sessionsModel";

const POLL_MS = 15_000;
const STOP_CONFIRM_MS = 4_000;

export interface SessionActions {
  loadLog?: (ref: string) => Promise<string>;
  stop?: (ref: string) => Promise<void>;
  message?: (ref: string, text: string) => Promise<void>;
}

function SessionDetail({ s, actions }: { s: AgentSession; actions: SessionActions }) {
  const [log, setLog] = useState<string | null>(null);
  const [logError, setLogError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"send" | "stop" | null>(null);
  const [armed, setArmed] = useState(false);
  const [said, setSaid] = useState<string | null>(null);

  useEffect(() => {
    if (!actions.loadLog || s.stale) return;
    let live = true;
    actions.loadLog(s.ref).then(
      (t) => live && setLog(t),
      (e: unknown) => live && setLogError(e instanceof Error ? e.message : "I couldn't read its log."),
    );
    return () => {
      live = false;
    };
  }, [actions, s.ref, s.stale]);

  useEffect(() => {
    if (!armed) return;
    const id = setTimeout(() => setArmed(false), STOP_CONFIRM_MS);
    return () => clearTimeout(id);
  }, [armed]);

  const send = async () => {
    const msg = text.trim();
    if (!msg || !actions.message) return;
    setBusy("send");
    try {
      await actions.message(s.ref, msg);
      setText("");
      setSaid("Sent. It picks it up in a moment.");
    } catch (e) {
      setSaid(e instanceof Error ? `I couldn't send that: ${e.message}` : "I couldn't send that.");
    } finally {
      setBusy(null);
    }
  };

  const stop = async () => {
    if (!armed) {
      setArmed(true);
      return;
    }
    if (!actions.stop) return;
    setArmed(false);
    setBusy("stop");
    try {
      await actions.stop(s.ref);
      setSaid("Stopping it. Its conversation is kept.");
    } catch (e) {
      setSaid(e instanceof Error ? `I couldn't stop it: ${e.message}` : "I couldn't stop it.");
    } finally {
      setBusy(null);
    }
  };

  const op = opWords(s.last_op);
  return (
    <div data-session-detail="" className="mt-3 space-y-3 border-t border-border pt-3">
      <p className="text-footnote text-text-secondary">
        {s.task}
        {s.branch ? <span className="text-text-muted"> · {s.branch}</span> : null}
      </p>
      {s.stale ? (
        <p className="text-footnote text-text-muted">
          Its host isn&apos;t answering, so I can&apos;t read its log or reach it until it wakes.
        </p>
      ) : (
        <pre
          aria-label="The end of its log"
          className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md bg-surface-3/70 px-3 py-2 font-mono text-caption text-text-secondary"
        >
          {log ?? logError ?? "Reading its log…"}
        </pre>
      )}
      {s.can_message ? (
        <div className="space-y-2">
          <Textarea
            aria-label={`Message the ${s.name || "session"}`}
            rows={2}
            value={text}
            placeholder={s.state === "blocked" ? "Answer it…" : "Tell it something…"}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" onClick={send} loading={busy === "send"} disabled={!text.trim() || busy !== null}>
              Send
            </Button>
            {s.can_stop ? (
              <Button size="sm" variant={armed ? "danger" : "secondary"} onClick={stop} loading={busy === "stop"} disabled={busy !== null}>
                {armed ? "Tap again to stop" : "Stop"}
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
      {said || op ? (
        <p role="status" className="text-footnote text-text-secondary">
          {said ?? op}
        </p>
      ) : null}
    </div>
  );
}

function SessionRow({
  s,
  open,
  onToggle,
  actions,
  now,
  tz,
}: {
  s: AgentSession;
  open: boolean;
  onToggle: () => void;
  actions: SessionActions;
  now?: Date;
  tz?: string;
}) {
  const cost = costWords(s);
  const started = startedWords(s, { now, tz });
  const meta = [whereWords(s), cost, started].filter(Boolean).join(" · ");
  const doing = doingLine(s);
  return (
    <li data-session-row={s.ref} className="border-b border-border px-3 py-3 last:border-b-0">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex min-h-[44px] w-full items-start gap-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60"
      >
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-callout text-text-primary">{s.name || s.task || s.ref}</span>
            <Pill tone={s.owner === "edward" ? "edward" : "neutral"}>{ownerWords(s)}</Pill>
          </div>
          <p className="mt-1 text-footnote">
            <Pill tone={stateTone(s)} className="whitespace-normal">
              {stateWords(s)}
            </Pill>
          </p>
          {doing ? <p className="mt-1 line-clamp-2 text-footnote text-text-secondary">{doing}</p> : null}
          <p className={cn("mt-0.5 text-caption tabular-nums", s.stale ? "text-warn" : "text-text-muted")}>{meta}</p>
        </div>
        <ChevronDown
          aria-hidden
          className={cn("mt-1 h-4 w-4 flex-none text-text-muted transition-transform duration-fast", open && "rotate-180")}
        />
      </button>
      {open ? <SessionDetail s={s} actions={actions} /> : null}
    </li>
  );
}

/** The rows, from a listing (pure enough to test without the network). */
export function SessionsList({
  sessions,
  openRef,
  actions = {},
  now,
  tz,
}: {
  sessions: AgentSession[];
  openRef?: string | null;
  actions?: SessionActions;
  now?: Date;
  tz?: string;
}) {
  const [open, setOpen] = useState<string | null>(openRef ?? null);
  const rows = orderSessions(sessions);
  if (!rows.length) {
    return (
      <p className="rounded-lg border border-border bg-surface px-3 py-4 text-footnote text-text-secondary shadow-e1">
        Nothing&apos;s running. When you or I start a coding session, it shows here.
      </p>
    );
  }
  return (
    <div className="rounded-lg border border-border bg-surface shadow-e1">
      <p className="border-b border-border px-3 py-2 text-caption text-text-muted">{sessionsHeadline(rows)}</p>
      <ul aria-label="Coding sessions">
        {rows.map((s) => (
          <SessionRow
            key={s.ref}
            s={s}
            open={open === s.ref}
            onToggle={() => setOpen((o) => (o === s.ref ? null : s.ref))}
            actions={actions}
            now={now}
            tz={tz}
          />
        ))}
      </ul>
    </div>
  );
}

/** The live view: reads the listing, re-reads it every 15 s while visible. */
export default function SessionsView({ openRef }: { openRef?: string | null }) {
  const tz = useUserTimezone();
  const [listing, setListing] = useState<SessionsListing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await getSessions();
      setListing(next);
      setError(null);
      // The first listing may still be on its way from the hosts: look again soon.
      return next.refreshing ? 3_000 : POLL_MS;
    } catch (e) {
      setError(e instanceof Error ? e.message : "unknown");
      return POLL_MS;
    }
  }, []);

  useEffect(() => {
    let live = true;
    const tick = async () => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") {
        timer.current = setTimeout(tick, POLL_MS);
        return;
      }
      const wait = await load();
      if (live) timer.current = setTimeout(tick, wait);
    };
    void tick();
    return () => {
      live = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  const actions = React.useMemo<SessionActions>(
    () => ({
      loadLog: async (ref) => (await getSessionLog(ref)).log || "Nothing in its log yet.",
      stop: async (ref) => {
        await stopSession(ref);
        setTimeout(() => void load(), 2_500);
      },
      message: async (ref, text) => {
        await messageSession(ref, text);
        setTimeout(() => void load(), 2_500);
      },
    }),
    [load],
  );

  if (!listing) {
    return error ? (
      <Notice tone="warn">I can&apos;t read the sessions right now — trying again.</Notice>
    ) : (
      <Pulse center label="Looking at the sessions" />
    );
  }
  const away = unreachableWords(listing);
  return (
    <div className="space-y-2">
      {away ? <Notice tone="info">{away}</Notice> : null}
      <SessionsList sessions={listing.sessions} openRef={openRef} actions={actions} tz={tz || undefined} />
    </div>
  );
}
