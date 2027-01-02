"use client";

// The Work room's "Working on" row: what he is after over days in one line — "2
// going · 1 new find". One read of `GET /api/pursuits` when the room opens;
// nothing on failure (the row keeps its usual words). Deliberately not
// lib/pursuitsApi — the room's first load stays off the panel's chunk, as with
// the calling line.

import { useEffect, useState } from "react";
import { API_URL } from "@/lib/api";

export interface WorkingOnLine {
  line: string;
  /** A find he hasn't shown before is waiting. */
  fresh: boolean;
}

type Row = { status?: unknown; finds_new?: unknown };

/** Pure: the open ones counted, paused ones said, new finds after. */
export function workingOnLine(rows: Row[]): WorkingOnLine | null {
  const open = rows.filter((r) => r.status === "active" || r.status === "paused");
  if (!open.length) return null;
  const paused = open.filter((r) => r.status === "paused").length;
  const finds = open.reduce((n, r) => n + (typeof r.finds_new === "number" && r.finds_new > 0 ? r.finds_new : 0), 0);
  let line = `${open.length} going${paused ? ` (${paused} paused)` : ""}`;
  if (finds) line += ` · ${finds} new find${finds === 1 ? "" : "s"}`;
  return { line, fresh: finds > 0 };
}

export function useWorkingOnLine(enabled: boolean): WorkingOnLine | null {
  const [line, setLine] = useState<WorkingOnLine | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    fetch(`${API_URL}/api/pursuits`, { credentials: "include", cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => {
        if (!live || !body || !Array.isArray(body.pursuits)) return;
        setLine(workingOnLine(body.pursuits as Row[]));
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [enabled]);
  return line;
}
