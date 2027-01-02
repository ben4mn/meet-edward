"use client";

// Settings → House → Version: what you are running, and what is new.
//
// APP_VERSION is baked into this bundle, so it reflects the build you have
// loaded right now. We also fetch the live /build-id (NetworkOnly) and, if it
// differs from the build this bundle was made with, say a newer one is out and
// offer a reload — handy for the installed PWA, which only picks up a new build
// when it has been idle a couple of minutes.

import React, { useEffect, useState } from "react";
import { Tag } from "lucide-react";
import { APP_VERSION, CHANGELOG } from "@/lib/changelog";
import { duoForced, setDuoMode } from "@/lib/useFoldState";
import { Button, Card, Notice, SectionLabel, Switch } from "@/components/ui";

const BAKED_BUILD = process.env.NEXT_PUBLIC_BUILD_ID ?? "";

export interface VersionPanelProps {
  isExpanded?: boolean;
  hideHeader?: boolean;
}

export function VersionPanel(_props: VersionPanelProps) {
  const [liveBuild, setLiveBuild] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    fetch("/build-id", { cache: "no-store" })
      .then((r) => r.json())
      .then((d) => {
        if (alive) setLiveBuild(typeof d?.build_id === "string" ? d.build_id : "");
      })
      .catch(() => {
        /* offline: just show the baked build */
      });
    return () => {
      alive = false;
    };
  }, []);

  const stale = Boolean(liveBuild && BAKED_BUILD && liveBuild !== BAKED_BUILD);

  const [duo, setDuo] = useState(false);
  useEffect(() => {
    setDuo(duoForced());
  }, []);

  return (
    <div className="space-y-5">
      <Card className="p-4">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex-none text-text-muted" aria-hidden>
            <Tag size={18} />
          </span>
          <div className="min-w-0">
            <p className="text-caption uppercase tracking-wide text-text-muted">{"You’re running"}</p>
            <p className="mt-0.5 text-title2 font-semibold tabular-nums text-text-primary">{APP_VERSION}</p>
            <p className="mt-1 break-all font-mono text-caption text-text-muted">
              build {BAKED_BUILD || "dev"}
            </p>
          </div>
        </div>

        {stale ? (
          <div className="mt-3">
            <Notice tone="info">
              {"A newer build is live. Reload to update."}
            </Notice>
            <Button variant="primary" size="sm" className="mt-2" onClick={() => window.location.reload()}>
              Reload now
            </Button>
          </div>
        ) : liveBuild ? (
          <p className="mt-3 text-footnote text-text-secondary">{"You’re on the latest build."}</p>
        ) : null}
      </Card>

      <Card className="p-4">
        <div className="flex items-center justify-between gap-3">
          <Switch
            checked={duo}
            onChange={(on) => {
              setDuo(on);
              setDuoMode(on);
            }}
            label="iPhone Duo"
          />
        </div>
        <p className="mt-2 text-footnote text-text-secondary">
          Lay Today out for the fold, and keep the search and controls clear of the top-right status circle and the
          side Dynamic Island. Turn this on when you are on your Duo; leave it off everywhere else.
        </p>
      </Card>

      <div>
        <SectionLabel>{"What’s new"}</SectionLabel>
        <div className="mt-2 space-y-3">
          {CHANGELOG.map((entry) => (
            <Card key={entry.version} className="p-4">
              <div className="flex items-baseline justify-between gap-3">
                <p className="min-w-0 font-medium text-text-primary">{entry.title}</p>
                <p className="flex-none tabular-nums text-caption text-text-muted">{entry.version}</p>
              </div>
              <ul className="mt-2 space-y-1.5">
                {entry.items.map((item, i) => (
                  <li key={i} className="flex gap-2 text-footnote text-text-secondary">
                    <span className="mt-2 h-1 w-1 flex-none rounded-full bg-text-muted" aria-hidden />
                    <span className="min-w-0">{item}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      </div>
    </div>
  );
}

export default VersionPanel;
