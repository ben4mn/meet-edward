"use client";

// "Waiting on you" in the Attention room: everything the pip on Today's tab and
// the landing's "N waiting on you" count, in one place — the sends held for the
// owner's OK (HeldSends: Send / Don't send), then Today's other needs, each with
// Open and its own Done. A Done waits for the server, then the row leaves and
// the tab's count is read afresh. One "Nothing waiting on you" only when neither
// has anything.

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { BellRing, Check } from "lucide-react";
import { Button, Card, EmptyState, Row, Skeleton } from "@/components/ui";
import { getToday, runTodayAction } from "@/lib/api";
import { normalizeTodayFeed } from "@/components/today/todayModel";
import { HeldSends } from "./HeldSends";
import { edwardTabStore } from "./useEdwardTabStatus";
import { overflowCount, waitingRows, type WaitingRow } from "./waitingModel";

type Load = { state: "loading" } | { state: "ok"; rows: WaitingRow[]; more: number } | { state: "failed" };

function Waiting({
  row,
  busy,
  error,
  onDone,
}: {
  row: WaitingRow;
  busy: boolean;
  error: string | null;
  onDone: (row: WaitingRow) => void;
}) {
  return (
    <div role="group" aria-label={row.title} className="flex gap-3 border-b border-border py-3 last:border-b-0">
      <div className="min-w-0 flex-1">
        <p className="text-callout text-text-primary">{row.title}</p>
        {row.detail ? <p className="mt-0.5 line-clamp-2 text-footnote text-text-muted">{row.detail}</p> : null}
        {error ? (
          <p role="alert" className="mt-1 text-footnote text-bad">
            {error}
          </p>
        ) : null}
        <div className="mt-2 flex flex-wrap gap-2">
          {row.done ? (
            <Button size="sm" variant="secondary" loading={busy} disabled={busy} onClick={() => onDone(row)}>
              <Check aria-hidden className="h-3.5 w-3.5" />
              Done
            </Button>
          ) : null}
          {row.href ? (
            <Link
              href={row.href}
              className="inline-flex min-h-[44px] items-center px-2 text-footnote font-medium text-text-secondary underline-offset-2 hover:underline"
            >
              Open
            </Link>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export function WaitingOnYou() {
  // null until the held sends are read: no "Nothing waiting" before then.
  const [held, setHeld] = useState<number | null>(null);
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    let cancelled = false;
    getToday()
      .then((raw) => {
        if (cancelled) return;
        const feed = normalizeTodayFeed(raw);
        setLoad({ state: "ok", rows: waitingRows(feed.needs), more: overflowCount(feed.overflow) });
      })
      .catch(() => !cancelled && setLoad({ state: "failed" }));
    return () => {
      cancelled = true;
    };
  }, []);

  const done = useCallback(async (row: WaitingRow) => {
    if (!row.done) return;
    setBusy((b) => ({ ...b, [row.id]: true }));
    setErrors((e) => {
      const next = { ...e };
      delete next[row.id];
      return next;
    });
    try {
      await runTodayAction(row.done);
      setLoad((l) => (l.state === "ok" ? { ...l, rows: l.rows.filter((r) => r.id !== row.id) } : l));
      // The pip and "N waiting on you" read the count afresh.
      void edwardTabStore.refresh({ maxAgeMs: 0 });
    } catch (e) {
      const reason = e instanceof Error && e.message ? e.message : "";
      setErrors((x) => ({ ...x, [row.id]: `That didn't go through. ${reason}`.trim() }));
    } finally {
      setBusy((b) => {
        const next = { ...b };
        delete next[row.id];
        return next;
      });
    }
  }, []);

  // Clear all: every Done in turn, never a held send (those go out from the
  // owner's number, answered one by one above).
  const clearAll = useCallback(async () => {
    if (load.state !== "ok") return;
    for (const row of load.rows) {
      if (row.done) await done(row);
    }
  }, [load, done]);

  const rows = load.state === "ok" ? load.rows : [];
  const clearable = rows.filter((r) => r.done).length;
  const more = load.state === "ok" ? load.more : 0;
  const nothing = load.state === "ok" && rows.length === 0 && more === 0 && held === 0;

  return (
    <div className="space-y-3">
      <HeldSends hideWhenEmpty onCount={setHeld} />
      {load.state === "loading" ? (
        <Card className="px-3 py-4">
          <Skeleton lines={1} />
        </Card>
      ) : load.state === "failed" ? (
        <Card className="px-3 py-0">
          <EmptyState>I can&apos;t check what&apos;s waiting on you right now.</EmptyState>
        </Card>
      ) : nothing ? (
        <Card className="px-3 py-0">
          <Row icon={<BellRing aria-hidden />} title="Nothing waiting on you" detail="When something needs you, it shows here and on Today." />
        </Card>
      ) : rows.length > 0 || more > 0 ? (
        <Card className="px-3 py-0">
          {rows.map((r) => (
            <Waiting key={r.id} row={r} busy={Boolean(busy[r.id])} error={errors[r.id] ?? null} onDone={done} />
          ))}
          {more > 0 ? (
            <Row href="/today" title={`${more} more on Today`} detail="Past what Today shows at once." />
          ) : null}
          {clearable > 1 ? (
            <div className="border-t border-border py-3">
              <Button size="sm" variant="secondary" disabled={Object.keys(busy).length > 0} onClick={() => void clearAll()}>
                Clear all
              </Button>
            </div>
          ) : null}
        </Card>
      ) : null}
    </div>
  );
}
