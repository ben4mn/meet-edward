"use client";

// The /made gallery : every widget Edward has made, full size,
// each in a SANDBOXED iframe (sandbox="allow-scripts", no allow-same-origin),
// newest first. Reached from Settings → Improving myself. The owner can remove one (Edward
// never deletes). Its own route and chunk, so no first-load budget concern.

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Trash2 } from "lucide-react";
import { Card, EmptyState, SectionLabel } from "@/components/ui/primitives";
import { EdwardPulse } from "@/components/ui/Pulse";
import { MadeFrame } from "@/components/made/MadeFrame";
import { deleteMadeWidget, getMadeWidgets, type MadeWidget } from "@/lib/made";

type Phase = "loading" | "ready" | "error";

export function MadeGallery() {
  const [widgets, setWidgets] = useState<MadeWidget[]>([]);
  const [phase, setPhase] = useState<Phase>("loading");

  const load = useCallback(() => {
    setPhase((p) => (p === "ready" ? p : "loading"));
    return getMadeWidgets()
      .then((w) => {
        setWidgets(w);
        setPhase("ready");
      })
      .catch(() => setPhase("error"));
  }, []);

  useEffect(() => {
    let alive = true;
    getMadeWidgets()
      .then((w) => {
        if (!alive) return;
        setWidgets(w);
        setPhase("ready");
      })
      .catch(() => alive && setPhase("error"));
    return () => {
      alive = false;
    };
  }, []);

  const remove = useCallback(
    async (w: MadeWidget) => {
      if (!window.confirm(`Remove "${w.title}"? Edward won't make it again unless he chooses to.`)) return;
      setWidgets((prev) => prev.filter((x) => x.name !== w.name));
      try {
        await deleteMadeWidget(w.name);
      } catch {
        // Put it back and resync if the delete didn't take.
        void load();
      }
    },
    [load],
  );

  return (
    <div className="relative min-h-0 flex-1 overflow-y-auto overscroll-y-none bg-primary-bg">
      <div className="mx-auto w-full max-w-5xl px-4 pb-10 pt-4 md:pt-8">
        <Link
          href="/settings/wishlist"
          className="inline-flex min-h-[44px] items-center gap-1.5 text-footnote text-text-secondary transition-colors hover:text-text-primary"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden />
          Improving myself
        </Link>

        <h1 className="mt-2 text-title2 font-semibold text-text-primary">What Edward made</h1>
        <p className="mt-1 text-footnote text-text-muted">
          Small things he builds in his free time. Each runs sandboxed — it can&rsquo;t reach the app or the network.
        </p>

        <div className="mt-6">
          {phase === "loading" ? (
            <div className="flex justify-center py-16" role="status" aria-label="Loading">
              <EdwardPulse label="Loading" />
            </div>
          ) : phase === "error" ? (
            <Card>
              <EmptyState title="I couldn&rsquo;t load these">
                <button type="button" onClick={() => void load()} className="text-text-secondary underline hover:text-text-primary">
                  Try again
                </button>
              </EmptyState>
            </Card>
          ) : widgets.length === 0 ? (
            <Card>
              <EmptyState>Nothing yet — he makes things in his free time.</EmptyState>
            </Card>
          ) : (
            <>
              <SectionLabel action={`${widgets.length}`}>All of them</SectionLabel>
              <div className="mt-3 grid grid-cols-1 gap-4 lg:grid-cols-2">
                {widgets.map((w) => (
                  <MadeFrame key={w.name} widget={w} frameClassName="h-[22rem]">
                    <button
                      type="button"
                      onClick={() => void remove(w)}
                      aria-label={`Remove ${w.title}`}
                      className="-my-1 inline-flex h-7 w-7 items-center justify-center rounded-md text-text-muted transition-colors hover:bg-surface-3 hover:text-bad"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  </MadeFrame>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
