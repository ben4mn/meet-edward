"use client";

// The Work room's Calls row says how much calling is left (
// 2026-12-20): "About 140 minutes left · renews Jan 11". One read of
// `GET /api/calls/usage` when the room opens; nothing on failure (the row
// keeps its usual line). Deliberately not lib/callsApi — the room's first
// load stays off the Calls panel's chunk (callsPanel.test.tsx).

import { useEffect, useState } from "react";
import { API_URL } from "@/lib/api";
import { normaliseUsage, usageView } from "@/lib/callUsage";

export interface CallingLine {
  line: string;
  low: boolean;
}

export function useCallingLine(enabled: boolean, tz?: string): CallingLine | null {
  const [line, setLine] = useState<CallingLine | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    fetch(`${API_URL}/api/calls/usage`, { credentials: "include", cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => {
        if (!live || !body) return;
        const v = usageView(normaliseUsage(body), { tz });
        setLine({ line: v.oneLine, low: v.state === "low" });
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [enabled, tz]);
  return line;
}
