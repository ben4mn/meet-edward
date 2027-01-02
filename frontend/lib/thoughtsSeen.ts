// "New since you looked" ).
//
// His receipts — journal entries that reached someone — used to be a red
// count on the Edward tab and "Wants you · 68 new thoughts", cleared only by
// opening each thread. They are not a demand on the owner. Now they are a quiet
// emerald "new" mark on the rows that show them (Today's "What I did", the
// Edward tab's Lately rows), and once those rows have been on screen they
// are seen: POST /api/mind/thoughts/seen. The server forgets them after 48 h
// anyway (wake_state.UNREAD_WINDOW). Pure helpers plus one small hook.

import { useEffect } from "react";
import { API_URL } from "./api";

/** A journal entry's conversation id from its `/chat?c=<id>` link, else null. */
export function thoughtIdOf(href: string | null | undefined): string | null {
  if (!href || !href.startsWith("/chat?")) return null;
  try {
    const id = new URLSearchParams(href.slice(href.indexOf("?") + 1)).get("c");
    return id && id.trim() ? id : null;
  } catch {
    return null;
  }
}

/** The ids of the rows on screen whose thought is still unread. */
export function newThoughtIds(rows: ReadonlyArray<{ href?: string | null }>, unread: readonly string[]): string[] {
  if (!unread.length) return [];
  const want = new Set(unread);
  const out: string[] = [];
  for (const r of rows) {
    const id = thoughtIdOf(r.href);
    if (id && want.has(id) && !out.includes(id)) out.push(id);
  }
  return out;
}

const sent = new Set<string>();

/** Tests: forget what was sent. */
export function _resetSeen(): void {
  sent.clear();
}

/** Tell the server these were seen — each id once per page life. True when
 *  something was sent and accepted; a failure is tried again next time. */
export async function markThoughtsSeen(ids: readonly string[]): Promise<boolean> {
  const fresh = ids.filter((i) => i && !sent.has(i));
  if (!fresh.length) return false;
  fresh.forEach((i) => sent.add(i));
  try {
    const r = await fetch(`${API_URL}/api/mind/thoughts/seen`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: fresh }),
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return true;
  } catch {
    fresh.forEach((i) => sent.delete(i));
    return false;
  }
}

/** How long a "new" row must have been on screen before it counts as seen. */
export const SEEN_AFTER_MS = 2500;

/** Marks `ids` seen once they have been shown for SEEN_AFTER_MS while the
 *  page is visible, then asks presence to re-read mind/now (`onSeen`). The
 *  mark stays on the row until that answer drops it — a glance, not a flash. */
export function useMarkThoughtsSeen(ids: readonly string[], onSeen?: () => void): void {
  const key = ids.join("|");
  useEffect(() => {
    if (!key || typeof document === "undefined") return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const arm = () => {
      if (timer || document.visibilityState !== "visible") return;
      timer = setTimeout(() => {
        void markThoughtsSeen(key.split("|")).then((ok) => {
          if (ok) onSeen?.();
        });
      }, SEEN_AFTER_MS);
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible") arm();
      else if (timer) {
        clearTimeout(timer);
        timer = null;
      }
    };
    arm();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
    // onSeen is a stable presence refresh; the ids are the key.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
}
