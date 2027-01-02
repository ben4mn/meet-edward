"use client";

import { useEffect } from "react";

// Once per page load (not per browser session: a reload onto a new build reports again).
let reportedThisLoad = false;

/** Once per load, the panel says what it can do (its mic, its origin): the
 * only way to see why voice fails on a Pi from the Mac. */
export function useKioskReport(): void {
  useEffect(() => {
    if (reportedThisLoad) return;
    reportedThisLoad = true;
    // Its own chunk: the probe is not what a first paint needs.
    void import("./kiosk").then(({ basicReport, probeKiosk, reportKiosk }) => {
      // The plain facts first, so a probe that hangs or throws still leaves a report.
      try {
        reportKiosk(basicReport());
      } catch {
        /* the probe below says more */
      }
      probeKiosk().then(reportKiosk).catch((e) => reportKiosk({ note: `probe failed: ${String(e)}` }));
    });
  }, []);
}
