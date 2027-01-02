// Settings → House → Edward for Mac: the latest DMG the Mac offers
// (GET /api/desktop/release; desktop/scripts/publish-release.sh writes it).
// Pure, so the panel's words are pinned in __tests__/desktopRelease.test.ts.

export interface DesktopRelease {
  available: boolean;
  file?: string;
  version?: string;
  built_at?: string;
  notarized?: boolean;
  /** "signed" (Developer ID) or "adhoc" (no Apple certificate yet). */
  signing?: string;
  size?: number;
}

export interface ReleaseCopy {
  canDownload: boolean;
  headline: string;
  size: string;
  builtAt: string | null;
  /** What to do the first time it is opened; empty when macOS just opens it. */
  firstOpen: string;
}

export function describeRelease(r: DesktopRelease): ReleaseCopy {
  if (!r.available) {
    return { canDownload: false, headline: "No build to download yet", size: "", builtAt: null, firstOpen: "" };
  }
  const signed = r.signing !== "adhoc";
  const mb = (r.size ?? 0) / (1024 * 1024);
  let firstOpen = "";
  if (!signed) {
    firstOpen =
      "This build isn't signed by Apple yet. Drag Edward to Applications, open it once, then go to System Settings → Privacy & Security and choose Open Anyway.";
  } else if (!r.notarized) {
    firstOpen = "The first time, Control-click Edward in Applications and choose Open.";
  }
  return {
    canDownload: true,
    headline: `Edward for Mac ${r.version ?? ""}`.trim(),
    size: mb > 0 ? `${mb.toFixed(1)} MB` : "",
    builtAt: r.built_at ?? null,
    firstOpen,
  };
}
