"use client";

// Edward's fuel: what today cost on the Claude API, the credit left, and who
// spent it. The wording is pure and pinned in lib/fuel.ts (describeFuel);
// this is the thin shell around it.

import { setVisibleInterval } from "@/lib/visibleInterval";
import React, { useCallback, useEffect, useState } from "react";
import { getFuel } from "@/lib/api";
import { describeFuel, howFuelWorks, type FuelPayload } from "@/lib/fuel";
import { Button, Card, Notice, Skeleton, cn } from "@/components/ui";

const POLL_MS = 120_000;

export function FuelCard() {
  const [data, setData] = useState<FuelPayload | null>(null);
  const [error, setError] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await getFuel());
      setError(false);
    } catch {
      setError(true);
    }
  }, []);

  useEffect(() => {
    load();
    return setVisibleInterval(load, POLL_MS);
  }, [load]);

  if (!data) {
    return (
      <Card className="space-y-4 p-4">
        {error ? (
          <Notice
            tone="bad"
            title="I can't read my fuel gauge right now."
            action={
              <Button variant="ghost" size="sm" onClick={load}>
                Try again
              </Button>
            }
          />
        ) : (
          <>
            <Skeleton lines={1} lineClassName="h-5 w-4/5" />
            <Skeleton lines={2} />
          </>
        )}
      </Card>
    );
  }

  const f = describeFuel(data);
  const top = f.spenders.reduce((m, s) => Math.max(m, s.cost), 0) || 1;
  return (
    <Card className="space-y-4 p-4">
      <p className={cn("text-title3 text-text-primary", f.tone === "bad" && "text-bad")}>{f.headline}</p>

      {f.spenders.length ? (
        <div className="space-y-2 border-t border-border pt-3">
          <p className="text-overline text-text-muted">Who spent today</p>
          <ul className="space-y-2">
            {f.spenders.map((s) => (
              <li key={s.label} className="grid grid-cols-[minmax(0,1fr)_56px_92px] items-center gap-3 text-footnote md:grid-cols-[200px_minmax(0,1fr)_92px]">
                <span className="truncate text-text-secondary">{s.label}</span>
                <span aria-hidden className="h-1 rounded-full bg-surface-3">
                  <span
                    className="block h-full rounded-full bg-text-muted/70"
                    style={{ width: `${Math.max(4, Math.min(100, (s.cost / top) * 100))}%` }}
                  />
                </span>
                <span className="text-right tabular-nums text-text-primary">{s.text}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <details className="group border-t border-border pt-2">
        <summary className="relative flex min-h-[36px] cursor-pointer list-none items-center after:absolute after:inset-x-0 after:-inset-y-1 after:content-[''] text-caption font-medium text-text-muted transition-colors duration-fast hover:text-text-primary [&::-webkit-details-marker]:hidden">
          How this works
        </summary>
        <p className="pb-1 text-[12px] leading-4 text-text-muted">{howFuelWorks(data.claude)}</p>
      </details>
    </Card>
  );
}
