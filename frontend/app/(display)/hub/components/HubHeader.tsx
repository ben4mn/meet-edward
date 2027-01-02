"use client";

import { useEffect, useState } from "react";

import { formatClock } from "@/lib/time";

import { WhoToggle } from "./WhoToggle";
import { useWho } from "../lib/useWho";

export function useClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 10_000);
    return () => clearInterval(id);
  }, []);
  return now;
}

/**
 * Shared chrome: what page this is, the clock, and who is logging. The way
 * back is the rail (components/HubRail.tsx), so there is no back button.
 */
export function HubHeader({
  title,
  onPick,
  children,
}: {
  title?: string;
  /** Called with the person tapped, before the store changes. */
  onPick?: (person: string) => void;
  children?: React.ReactNode;
}) {
  const clock = useClock();
  const { who, setWho } = useWho();

  return (
    <header className="hub-header hub-topbar">
      <div className="hub-topbar-title">
        {title ?? clock.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
      </div>
      <div className="hub-alerts">{children}</div>
      <div className="hub-topbar-clock">
        {/* The app's one clock, "7:34 pm" (2026-09-27). */}
        <span className="hub-clock">{formatClock(clock)}</span>
        {title && (
          <span className="hub-date">
            {clock.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}
          </span>
        )}
      </div>
      <WhoToggle
        who={who}
        onPick={(person) => {
          onPick?.(person);
          setWho(person);
        }}
      />
    </header>
  );
}
