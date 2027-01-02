// What the panel can do and what Edward told it to do (2026-11-09, ).
//
// The kiosk is a Pi nobody can look inside from the Mac, so it reports
// its own microphone situation (POST /api/hub/kiosk) and the Ask page uses
// the same probe to offer the keyboard when it cannot hear. Pure helpers
// are tested in __tests__/hubKiosk.test.ts.

export interface KioskReport {
  secure?: boolean;
  media?: boolean;
  mics?: number;
  mic_permission?: "granted" | "denied" | "prompt";
  ua?: string;
  origin?: string;
  width?: number;
  height?: number;
  voice_error?: string;
  /** What the probe itself ran into (a device query that never answered). */
  note?: string;
}

// The commands and their cursor live with the one poll (lib/live.ts).
export type { HubCommand } from "./live";
export { takeCommands } from "./live";

/** Why this screen cannot hear, in Edward's words; null when it can. */
export function micProblem(r: KioskReport): string | null {
  if (r.secure === false || r.media === false) {
    return "I can't use the microphone on this address. The screen has to be opened securely before I can listen here.";
  }
  if (r.mics === undefined && r.note?.includes("audio devices")) return "I can't reach a microphone on this screen, so I can't hear you here.";
  if (r.mics === 0) return "There is no microphone on this screen, so I can't hear you here.";
  if (r.mic_permission === "denied") return "I'm not allowed to use the microphone on this screen.";
  return null;
}

const PROBE_WAIT_MS = 4000;

/** A browser call that may never answer (a Pi whose audio stack is stuck). */
function within<T>(p: Promise<T>, ms: number): Promise<T> {
  return Promise.race([p, new Promise<T>((_, no) => window.setTimeout(() => no(new Error("no answer")), ms))]);
}

/** What the page knows without asking the audio stack anything. */
export function basicReport(): KioskReport {
  return {
    secure: window.isSecureContext,
    media: Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
    ua: navigator.userAgent,
    origin: window.location.origin,
    width: window.innerWidth,
    height: window.innerHeight,
  };
}

/** Ask the browser what it has. Never prompts for the microphone, never waits forever. */
export async function probeKiosk(): Promise<KioskReport> {
  const notes: string[] = [];
  const report: KioskReport = {
    secure: window.isSecureContext,
    media: Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
    ua: navigator.userAgent,
    origin: window.location.origin,
    width: window.innerWidth,
    height: window.innerHeight,
  };
  try {
    if (navigator.mediaDevices?.enumerateDevices) {
      const devices = await within(navigator.mediaDevices.enumerateDevices(), PROBE_WAIT_MS);
      report.mics = devices.filter((d) => d.kind === "audioinput").length;
    }
  } catch (e) {
    notes.push(`listing audio devices: ${e instanceof Error ? e.message : String(e)}`);
  }
  try {
    const status = await within(navigator.permissions.query({ name: "microphone" as PermissionName }), PROBE_WAIT_MS);
    report.mic_permission = status.state;
  } catch (e) {
    notes.push(`mic permission: ${e instanceof Error ? e.message : String(e)}`);
  }
  if (notes.length) report.note = notes.join("; ");
  return report;
}

export function reportKiosk(report: KioskReport): void {
  fetch("/api/hub/kiosk", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(report),
  }).catch(() => {});
}
