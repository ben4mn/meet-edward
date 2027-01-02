"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { fetchHubSettings } from "./hubApi";
import { idleHeld } from "./hold";
import { screensaverAfterMs } from "./live";

const STORE_KEY = "hub.screensaverMinutes";

function storedMs(): number | null {
  try {
    return screensaverAfterMs(window.localStorage.getItem(STORE_KEY));
  } catch {
    return screensaverAfterMs(undefined);
  }
}

/**
 * The slideshow is the hub's screensaver (2026-12-20): after a
 * stretch nobody touches the screen, the page gives way to the photos, and a
 * tap there wakes to home.
 *
 * Photos are the kitchen screen's resting face. How long until they return is the
 * household's setting (`screensaver_minutes`, default 2, 0 = never;
 * remembered locally so a cold start does not wait on the network), unless a
 * page passes its own `afterMs`. A hold (lib/hold.ts: a video playing, the
 * keyboard up) re-arms the wait instead of leaving.
 */
export function useIdleRedirect(afterMs?: number, to = "/hub/idle") {
  const router = useRouter();
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [settingMs, setSettingMs] = useState<number | null>(() => screensaverAfterMs(undefined));

  useEffect(() => {
    setSettingMs(storedMs());
    let alive = true;
    fetchHubSettings()
      .then((s) => {
        if (!alive || s.screensaver_minutes === undefined) return;
        try {
          window.localStorage.setItem(STORE_KEY, String(s.screensaver_minutes));
        } catch {
          /* fine: next load asks again */
        }
        setSettingMs(screensaverAfterMs(s.screensaver_minutes));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const wait = afterMs ?? settingMs;

  useEffect(() => {
    // Never: the page stays until someone leaves it.
    if (wait === null) return;
    router.prefetch(to);

    const reset = () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        if (idleHeld()) reset();
        else router.replace(to);
      }, wait);
    };

    const opts = { passive: true } as const;
    window.addEventListener("pointerdown", reset, opts);
    window.addEventListener("keydown", reset);
    window.addEventListener("touchstart", reset, opts);
    reset();

    return () => {
      if (timer.current) clearTimeout(timer.current);
      window.removeEventListener("pointerdown", reset);
      window.removeEventListener("keydown", reset);
      window.removeEventListener("touchstart", reset);
    };
  }, [router, wait, to]);
}
