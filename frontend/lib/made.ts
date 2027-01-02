// The widget render surface : small HTML pages Edward writes in
// his free time to ~/edward-home/widgets/<name>.html, served by the backend's
// /api/made routes and shown in the /made gallery.
//
// A widget is rendered in a sandboxed iframe (sandbox="allow-scripts", no
// allow-same-origin) pointed at `madeSrc(name)`, so this file never injects a
// widget's HTML into the app — it only lists them and builds the iframe src.

import { API_URL } from "./api";

export interface MadeWidget {
  /** Basename without the .html extension; the path segment for madeSrc. */
  name: string;
  /** Parsed from the file's <title>, else the name. */
  title: string;
  /** Z-suffixed UTC ISO; parse with lib/time.parseIso, never new Date(iso). */
  modified_at: string;
  /** Bytes on disk. */
  size: number;
}

/** The iframe src for one widget — same-origin, so /api is proxied as usual. */
export function madeSrc(name: string): string {
  return `${API_URL}/api/made/${encodeURIComponent(name)}.html`;
}

/** List what Edward has made, newest first. This is a secondary card, so a
 *  failure (401 included) never redirects — it just throws, and the caller
 *  (the gallery, the link to it) stays quiet; the page's AuthGuard and the main
 *  feed fetch own the real auth redirect. */
export async function getMadeWidgets(): Promise<MadeWidget[]> {
  const res = await fetch(`${API_URL}/api/made`, { credentials: "include" });
  if (!res.ok) throw new Error(`Couldn't load what Edward made (${res.status})`);
  const data = (await res.json()) as { widgets?: MadeWidget[] };
  return data.widgets ?? [];
}

/** Remove a widget (the owner's call; Edward never deletes). */
export async function deleteMadeWidget(name: string): Promise<void> {
  const res = await fetch(`${API_URL}/api/made/${encodeURIComponent(name)}.html`, {
    method: "DELETE",
    credentials: "include",
  });
  if (!res.ok) throw new Error(`Couldn't remove that one (${res.status})`);
}
