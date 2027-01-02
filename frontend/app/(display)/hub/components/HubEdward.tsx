"use client";

// The kitchen's Edward with his presence (2026-09-26 perf pass: its own
// chunk, so the Pi hydrates the home screen without the presence model —
// os/HubOS.tsx loads it with lib/lazyComponent and starts the fetch as it runs).
//
// Edward's real presence (the same signals /screen reads). The hub is the
// household's screen: the owner's unread thoughts, held approvals and Chrome link
// are not shown here — an amber light at the pet station means a late dose,
// nothing else. `mood` is what he is doing on this screen right now (thinking
// about what was just typed), and wins over his presence while it lasts.

import React, { useEffect, useState } from "react";

import { useUserTimezone } from "@/lib/useTimezone";

import { useEdwardState } from "../../display/hooks/useEdwardState";
import type { Mood } from "@/lib/edwardMood";

import { GreetingEdward } from "./GreetingEdward";

// The counter's Edward needs no lip sync (hub voice is /hub/ask's own view),
// so he reads his presence every 15 s and his mind every 30 s, not 2 s and
// 10 s like /screen (36 of home's 68 requests a minute were these).
const HUB_POLL_MS = { signals: 15_000, mindNow: 30_000 };

export function HubEdward({ waveKey, size, live, mood, wakeMs = 0 }: {
  waveKey: number; size?: number; live?: boolean; mood?: Mood;
  /** Stand still (his picture, in his real mood) this long first, so arriving is smooth. */
  wakeMs?: number;
}) {
  const edward = useEdwardState(useUserTimezone(), { audience: "household", pollMs: HUB_POLL_MS });
  const [awake, setAwake] = useState(wakeMs === 0);
  useEffect(() => {
    if (awake) return;
    const id = setTimeout(() => setAwake(true), wakeMs);
    return () => clearTimeout(id);
  }, [awake, wakeMs]);
  return (
    <GreetingEdward
      mood={mood ?? edward.presence.mood}
      label={edward.presence.known ? edward.presence.label : "Edward"}
      waveKey={waveKey}
      size={size}
      live={awake && live !== false}
      animated={awake}
    />
  );
}
