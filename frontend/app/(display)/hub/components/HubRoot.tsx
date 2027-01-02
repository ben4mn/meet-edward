"use client";

import "../counter.css";
import "../os/os.css";

import { useRouter } from "next/navigation";

import { usePresenceBeacon } from "@/lib/usePresenceBeacon";
import { HubCanvas } from "./HubCanvas";
import { TimerDock } from "./TimerDock";
import { NavBack } from "../os/nav";
import { useKioskReport } from "../lib/useKioskReport";
import { useWho } from "../lib/useWho";
import { themeFor } from "../lib/whoTheme";

// ADAPT: the hub is laid out for one device, a 1280x720 touchscreen kiosk at the pet station.
//   How it works here: a Raspberry Pi with a 7" display runs Chromium in kiosk mode against /hub
//   (a thin client; over plain-HTTP LAN it needs --unsafely-treat-insecure-origin-as-secure for the mic and Wake Lock).
//   To adapt: any browser in kiosk mode on /hub works; for another screen size, ask Claude to rework hub.css.

/**
 * The shell of the two pages that are not apps on the home screen: the pet
 * board (a late dose's push opens it) and Edward's vitals. Tinted for
 * whoever is logging, with the same way home as everywhere else
 * (os/nav.tsx), the timer dock and the canvas.
 */
export function HubRoot({ className, children }: { className?: string; children: React.ReactNode }) {
  const { who, people } = useWho();
  const router = useRouter();
  usePresenceBeacon({ kind: "pi-hub" });
  useKioskReport();

  return (
    <div
      className={className ? `hub-root hub-shell ${className}` : "hub-root hub-shell"}
      data-who={themeFor(who, people)}
    >
      <NavBack label="Home" onBack={() => router.push("/hub")} />
      <div className="hub-stage">{children}</div>
      <TimerDock />
      <HubCanvas />
    </div>
  );
}
