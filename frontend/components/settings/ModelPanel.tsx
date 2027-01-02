"use client";

// Settings → Mind → Model: a read-only card saying which model does which
// kind of thinking (lib/modelCatalog.ts). How much of his work the chat shows
// is a per-device preference that lives in the Mind room, not here.

import React, { useCallback, useEffect, useState } from "react";
import { getModelRouting } from "@/lib/api";
import { whoThinksWhat, type RoleRow } from "@/lib/modelCatalog";
import { Button, Card, EmptyState, Notice, SectionLabel, Skeleton } from "@/components/ui";

export function ModelPanel(_props: { isExpanded?: boolean; hideHeader?: boolean }) {
  const [roles, setRoles] = useState<RoleRow[] | null>(null);
  const [error, setError] = useState(false);

  const load = useCallback(async () => {
    try {
      setRoles(whoThinksWhat(await getModelRouting()));
      setError(false);
    } catch {
      setError(true);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (error && !roles) {
    return (
      <Notice
        tone="bad"
        title="I can't read my settings right now."
        action={
          <Button variant="ghost" size="sm" onClick={load}>
            Try again
          </Button>
        }
      />
    );
  }

  if (!roles) {
    return (
      <Card>
        <Skeleton lines={3} />
      </Card>
    );
  }

  return (
    <section className="space-y-2">
      <SectionLabel>Who thinks what</SectionLabel>
      <Card className="px-4 py-1">
        {roles.length === 0 ? <EmptyState>I can&apos;t tell which models I&apos;m on right now.</EmptyState> : null}
        {roles.map((r) => (
          <div key={r.role} className="border-b border-border py-2 last:border-b-0">
            <div className="flex min-h-[28px] items-center justify-between gap-3">
              <span className="text-footnote text-text-secondary">{r.role}</span>
              <span className="min-w-0 truncate text-right text-footnote text-text-primary">
                {r.model}
                {r.effort ? <span className="text-text-muted"> · {r.effort} effort</span> : null}
              </span>
            </div>
            {r.detail ? <p className="mt-0.5 text-caption text-text-muted">{r.detail}</p> : null}
          </div>
        ))}
      </Card>
      <p className="px-0.5 text-caption text-text-muted">All of these are set on the Mac.</p>
    </section>
  );
}
