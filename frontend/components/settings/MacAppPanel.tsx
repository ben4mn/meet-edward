"use client";

// Settings → House → Edward for Mac: download the latest build of the Mac
// app (his body on your desktop) for another Mac. The DMG is served by the
// mini (GET /api/desktop/download); what to say about it is lib/desktopRelease.ts.

import React, { useEffect, useState } from "react";
import { Download, Laptop } from "lucide-react";
import { describeRelease, type DesktopRelease } from "@/lib/desktopRelease";
import { formatDateTime } from "@/lib/time";
import { Card, Notice } from "@/components/ui";
import { buttonClasses } from "@/components/ui/Button";

export interface MacAppPanelProps {
  isExpanded?: boolean;
  hideHeader?: boolean;
}

export function MacAppPanel(_props: MacAppPanelProps) {
  const [release, setRelease] = useState<DesktopRelease | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    fetch("/api/desktop/release", { credentials: "include", cache: "no-store" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d: DesktopRelease) => alive && setRelease(d))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, []);

  if (failed) return <Notice tone="warn">{"I couldn't check for a Mac build just now."}</Notice>;
  if (!release) return <p className="text-footnote text-text-muted">Checking for a build…</p>;
  const copy = describeRelease(release);

  return (
    <div className="space-y-5">
      <Card className="p-4">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex-none text-text-muted" aria-hidden>
            <Laptop size={18} />
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-title3 font-semibold text-text-primary">{copy.headline}</p>
            {copy.canDownload ? (
              <p className="mt-0.5 text-footnote text-text-secondary">
                {[copy.size, copy.builtAt ? `built ${formatDateTime(copy.builtAt)}` : ""].filter(Boolean).join(" · ")}
              </p>
            ) : (
              <p className="mt-0.5 text-footnote text-text-secondary">
                {"When one is published from the Mac, it shows up here."}
              </p>
            )}
          </div>
        </div>
        {copy.canDownload ? (
          <a
            href="/api/desktop/download"
            download
            className={`mt-4 ${buttonClasses({ variant: "primary", size: "md" })}`}
          >
            <Download size={16} aria-hidden />
            Download for Mac
          </a>
        ) : null}
      </Card>

      {copy.firstOpen ? <Notice tone="info">{copy.firstOpen}</Notice> : null}

      <Card className="p-4 space-y-2 text-footnote text-text-secondary">
        <p>{"I live on the Mac; the Mac app is my body on your desktop. Sign in with your Edward password the first time."}</p>
        <p>{"Click me for a quick chat, and use Settings… in my menu-bar icon to choose where I stand and how much I move."}</p>
      </Card>
    </div>
  );
}
