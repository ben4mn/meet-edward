"use client";

// One opened record of the flow that is not a conversation: a wake of Edward's
// mind, an errand, a phone call. It reads top to bottom as it happened: what
// started it, what he thought, what he did, what he decided. His conversations
// open in the chat, which shows the same things on its work rail. Data: GET
// /api/flow/{kind}/{id}.

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ChevronRight, MessageCircle } from "lucide-react";

import { askAbout, fetchRecord, flowHref, metaLine, whyQuestion, type FlowBlock, type FlowRecord } from "@/lib/flow";
import { READING_COLUMN } from "@/lib/chatColumn";
import { failedPhrase, receiptPhrase } from "@/lib/toolLabels";
import { formatClock, formatDateTime } from "@/lib/time";
import { useUserTimezone } from "@/lib/useTimezone";
import { setVisibleInterval } from "@/lib/visibleInterval";
import { cn } from "@/lib/utils";
import { EdwardAvatar } from "@/components/EdwardAvatar";
import { Button, EmptyState, Skeleton, useToast } from "@/components/ui";
import { MarkdownContent } from "./MarkdownContent";

/** While he is still on it. */
export const LIVE_POLL_MS = 3_000;
/** A thought longer than this shows its start; one tap shows the rest. */
const LONG_THOUGHT = 420;

/** `undefined` while it loads, null when there is no such record. */
function useRecord(ref: string): { record: FlowRecord | null | undefined; failed: boolean; reload: () => Promise<void> } {
  const [state, setState] = useState<{ ref: string; record: FlowRecord | null } | null>(null);
  const [failed, setFailed] = useState(false);
  const refRef = useRef(ref);
  refRef.current = ref;
  const reload = useCallback(async () => {
    try {
      const got = await fetchRecord(ref);
      if (refRef.current !== ref) return;
      setFailed(false);
      // A wake that has just ended has no row for a few seconds: what he
      // was thinking stays up until it does.
      setState((s) => (got === null && s?.ref === ref && s.record?.live ? s : { ref, record: got }));
    } catch {
      if (refRef.current === ref) setFailed(true);
    }
  }, [ref]);
  useEffect(() => {
    setFailed(false);
    void reload();
  }, [reload]);
  const record = state?.ref === ref ? state.record : undefined;
  const live = record?.live ?? false;
  useEffect(() => (live ? setVisibleInterval(() => void reload(), LIVE_POLL_MS) : undefined), [live, reload]);
  return { record, failed, reload };
}

function Thought({ heading, text }: { heading: string | null; text: string }) {
  const long = text.length > LONG_THOUGHT;
  const [open, setOpen] = useState(false);
  return (
    <div>
      {heading ? <p className="mb-0.5 text-footnote font-semibold text-terminal-strong">{heading}</p> : null}
      {text ? (
        <p className="whitespace-pre-wrap text-body text-text-secondary">
          {long && !open ? `${text.slice(0, text.lastIndexOf(" ", LONG_THOUGHT))}… ` : text}
          {long ? (
            <button
              type="button"
              onClick={() => setOpen((o) => !o)}
              aria-expanded={open}
              className="relative ml-1 text-footnote font-medium text-text-primary underline-offset-2 after:absolute after:-inset-3 after:content-[''] hover:underline"
            >
              {open ? "Show less" : "Show all of it"}
            </button>
          ) : null}
        </p>
      ) : null}
    </div>
  );
}

function Block({ block, tz }: { block: FlowBlock; tz: string }) {
  switch (block.type) {
    case "thought":
      return <Thought heading={block.heading} text={block.text} />;
    case "said":
      return (
        <div className={cn("flex", block.me ? "justify-start" : "justify-end")}>
          <div className={cn("max-w-[85%] rounded-lg px-3.5 py-2", block.me ? "bg-surface-3" : "bg-info/15")}>
            <p className="text-caption text-text-muted">{block.who}</p>
            <p className="whitespace-pre-wrap text-body text-text-primary">{block.text}</p>
          </div>
        </div>
      );
    case "did":
      return (
        <div className="flex items-baseline gap-2.5 text-body text-text-primary">
          <span aria-hidden className="h-1.5 w-1.5 flex-none -translate-y-0.5 rounded-full bg-terminal" />
          <span className="min-w-0 flex-1 whitespace-pre-wrap">{block.text}</span>
          {block.at ? <span className="flex-none text-caption tabular-nums text-text-muted">{formatDateTime(block.at, { tz })}</span> : null}
        </div>
      );
    case "goal":
      return <p className="whitespace-pre-wrap text-body text-text-primary">{block.text}</p>;
    case "decided":
      return (
        <div className="rounded-lg border border-border bg-surface px-4 py-3 shadow-e1">
          <p className="mb-1 text-caption text-text-muted">What came of it</p>
          <MarkdownContent content={block.text} />
        </div>
      );
  }
}

/** What he used, in the work rail's words: "opened 2 pages · checked your calendar". */
function usedLine(tools: FlowRecord["meta"]["tools"]): string {
  return tools
    .map((t) => {
      const calls = Array<null>(t.times).fill(null);
      return t.failed === t.times ? failedPhrase(t.name, calls) : receiptPhrase(t.name, calls);
    })
    .join(" · ");
}

function Ask({ record }: { record: FlowRecord }) {
  const router = useRouter();
  const { toast } = useToast();
  const [busy, setBusy] = useState(false);
  const go = async (prompt?: string) => {
    setBusy(true);
    try {
      const cid = await askAbout(record.ref);
      router.push(`/chat?c=${encodeURIComponent(cid)}${prompt ? `&prompt=${encodeURIComponent(prompt)}` : ""}`);
    } catch {
      setBusy(false);
      toast({ title: "I couldn't open that just now", body: "Try again in a moment.", tone: "bad" });
    }
  };
  return (
    <div className="flex flex-wrap gap-2">
      <Button variant="secondary" size="sm" disabled={busy} onClick={() => void go(whyQuestion(record.kind))}>
        {whyQuestion(record.kind)}
      </Button>
      <Button variant="secondary" size="sm" disabled={busy} icon={<MessageCircle aria-hidden />} onClick={() => void go()}>
        Ask me about this
      </Button>
    </div>
  );
}

export function RecordView({ recordRef }: { recordRef: string }) {
  const { record, failed, reload } = useRecord(recordRef);
  const tz = useUserTimezone();
  const router = useRouter();

  // Opened while it ran, a wake is known by its turn; once it is over the
  // list knows it by its row. The URL follows, so the row stays lit.
  const canonical = record?.ref;
  useEffect(() => {
    if (canonical && canonical !== recordRef) router.replace(flowHref({ ref: canonical }), { scroll: false });
  }, [canonical, recordRef, router]);

  if (!record) {
    return (
      <div className={cn(READING_COLUMN, "py-10")}>
        {failed ? (
          <EmptyState title="I couldn't load this just now." action={<Button size="sm" onClick={() => void reload()}>Try again</Button>} />
        ) : record === null ? (
          <EmptyState title="I can't find that one.">I keep what I thought for about a month.</EmptyState>
        ) : (
          <div aria-busy="true" aria-label="Loading">
            <Skeleton lines={6} lineClassName="h-4" />
          </div>
        )}
      </div>
    );
  }

  const used = usedLine(record.meta.tools);
  const meta = metaLine(record.meta);
  return (
    <article data-record={record.ref} className={cn(READING_COLUMN, "space-y-6 py-6")}>
      <header className="space-y-1.5">
        <p className="flex items-center gap-2 text-caption text-text-muted">
          {record.kind === "own" || record.kind === "rest" ? <EdwardAvatar size={20} mood={record.live ? "think" : "idle"} animated={record.live} /> : null}
          <span className={cn(record.live && "font-medium text-terminal-strong")}>{record.who}</span>
          <span aria-hidden>·</span>
          <time dateTime={record.at} className="tabular-nums">
            {record.live ? `since ${formatClock(record.at, { tz })}` : formatDateTime(record.at, { tz })}
          </time>
        </p>
        <h1 className="text-balance text-title2 text-text-primary">{record.title}</h1>
        {record.started ? <p className="text-footnote text-text-muted">What started it: {record.started}</p> : null}
      </header>

      {record.blocks.length > 0 ? (
        <div className="space-y-4">
          {record.blocks.map((b, i) => (
            <Block key={i} block={b} tz={tz} />
          ))}
        </div>
      ) : (
        <p className="text-body text-text-muted">{record.live ? "I've only just started on this." : "I didn't write anything down for this one."}</p>
      )}

      {record.can_ask ? <Ask record={record} /> : null}

      {record.connected.length > 0 ? (
        <section aria-label="Connected">
          <h2 className="mb-1 text-overline text-text-muted">Connected</h2>
          {record.connected.map((c) => (
            <Link
              key={c.ref}
              href={flowHref(c)}
              className="flex min-h-[44px] items-center gap-2 rounded-md text-body text-text-primary outline-none hover:text-text-secondary focus-visible:ring-2 focus-visible:ring-terminal/60"
            >
              <span className="min-w-0 flex-1 truncate">{c.title}</span>
              <ChevronRight className="h-4 w-4 flex-none text-text-muted" aria-hidden />
            </Link>
          ))}
        </section>
      ) : null}

      {used || meta ? (
        <footer className="space-y-0.5 border-t border-border pt-3 text-caption font-normal text-text-muted">
          {used ? <p>{used[0].toUpperCase() + used.slice(1)}</p> : null}
          {meta ? <p>{meta}</p> : null}
        </footer>
      ) : null}
    </article>
  );
}
