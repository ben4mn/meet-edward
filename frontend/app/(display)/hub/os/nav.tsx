"use client";

// One way back, always in the same place (design decision, 2026-12-31). Top left, in words, on every
// screen of the kitchen: over an app it says Home, over a photo it says
// Photos, over a video it says Back.
//
// The panel is 151 x 90 mm at 1280x720, so 8.5 px is a millimetre. The button
// is 72 px (8.5 mm) tall: a wet thumb finds it without looking twice.

import { createContext, useContext, useEffect, useRef } from "react";
import { ChevronLeft, Home } from "lucide-react";

export interface Step {
  /** Where the button goes, as a person would say it. */
  label: string;
  back: () => void;
}

export const StepContext = createContext<(step: Step | null) => void>(() => {});

/** An app that has gone one level deeper says so; the button then comes back out of it. */
export function useStep(on: boolean, label: string, back: () => void): void {
  const set = useContext(StepContext);
  const latest = useRef(back);
  latest.current = back;
  useEffect(() => {
    if (!on) return;
    set({ label, back: () => latest.current() });
    return () => set(null);
  }, [on, label, set]);
}

export function NavBack({ label, onBack, onHome }: { label: string; onBack: () => void; onHome?: () => void }) {
  return (
    <nav className="os-nav" aria-label="Go back">
      <button className="os-nav-back" onClick={onBack}>
        <ChevronLeft aria-hidden />
        <span key={label}>{label}</span>
      </button>
      {onHome && <button className="os-nav-home" onClick={onHome} aria-label="Home"><Home aria-hidden /></button>}
    </nav>
  );
}
