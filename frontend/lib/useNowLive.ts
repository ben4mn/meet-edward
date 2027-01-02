"use client";

// GET /api/screen/live for Today's Now strip: polled every
// NOW_POLL_MS only while `active` (a wake runs, per mind/now) and the page is
// visible — never otherwise. Any failure reads as "no lines yet": the strip
// then shows only what mind/now already said.

import { useEffect, useState } from "react";
import { API_URL } from "./api";
import { NOW_POLL_MS, type NowLive, type NowLiveLine, type NowLiveReceipt } from "./nowStrip";

function normalize(raw: unknown): NowLive | null {
  if (!raw || typeof raw !== "object") return null;
  const t = (raw as { thinking?: unknown }).thinking;
  if (!t || typeof t !== "object") return { thinking: null };
  const th = t as Record<string, unknown>;
  const arr = (v: unknown) => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []);
  return {
    thinking: {
      about: typeof th.about === "string" ? th.about : null,
      since: typeof th.since === "string" ? th.since : undefined,
      lines: arr(th.lines) as NowLiveLine[],
      receipts: arr(th.receipts) as NowLiveReceipt[],
    },
  };
}

export function useNowLive(active: boolean): NowLive | null {
  const [live, setLive] = useState<NowLive | null>(null);
  useEffect(() => {
    if (!active) {
      setLive(null);
      return;
    }
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let ctrl: AbortController | null = null;
    const tick = async () => {
      timer = null;
      if (stopped || document.visibilityState !== "visible") return;
      ctrl = new AbortController();
      try {
        const r = await fetch(`${API_URL}/api/screen/live`, { credentials: "include", cache: "no-store", signal: ctrl.signal });
        if (r.ok && !stopped) setLive(normalize(await r.json()));
      } catch {
        // unreachable or aborted: keep what we had
      }
      if (!stopped && document.visibilityState === "visible") timer = setTimeout(tick, NOW_POLL_MS);
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible" && !timer) void tick();
      else if (document.visibilityState !== "visible" && timer) {
        clearTimeout(timer);
        timer = null;
      }
    };
    void tick();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      ctrl?.abort();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [active]);
  return live;
}
