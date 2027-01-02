// The Mac app's own settings, on the settings page, so there is one settings
// view. Inside Edward for Mac the page asks the app for its rows and hands
// changes back, over a WKWebView message handler
// (desktop/Sources/EdwardForMac/SettingsBridge.swift; the rows are EdwardCore's
// MacSettings). In a browser, or an older app, there is none and the page draws
// only what the server has.

import { useCallback, useEffect, useState } from "react";
import type { BoardRow } from "@/components/settings/settingsBoard";

export type MacRow = BoardRow & { section: string };
/** The app tells the page something of its own moved (an update, the menu). */
export const MAC_SETTINGS_EVENT = "edward:mac-settings";

interface Handler {
  postMessage(message: unknown): Promise<unknown>;
}

function handler(): Handler | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { webkit?: { messageHandlers?: Record<string, Handler | undefined> } };
  return w.webkit?.messageHandlers?.edwardMacSettings ?? null;
}

async function ask(message: Record<string, unknown>): Promise<MacRow[]> {
  const rows = (await handler()?.postMessage(message)) as MacRow[] | undefined;
  return Array.isArray(rows) ? rows : [];
}

export function useMacSettings(): { rows: MacRow[] | null; change: (id: string, value: string | boolean | null) => Promise<void> } {
  const [rows, setRows] = useState<MacRow[] | null>(null);
  useEffect(() => {
    if (!handler()) return;
    let here = true;
    const read = () =>
      void ask({}).then((r) => here && setRows(r), () => {
        /* the page stands without them */
      });
    read();
    window.addEventListener(MAC_SETTINGS_EVENT, read);
    return () => {
      here = false;
      window.removeEventListener(MAC_SETTINGS_EVENT, read);
    };
  }, []);
  const change = useCallback(async (id: string, value: string | boolean | null) => setRows(await ask({ id, value })), []);
  return { rows, change };
}
