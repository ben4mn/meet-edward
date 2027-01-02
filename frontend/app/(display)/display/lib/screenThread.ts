// The screen's own chat: what the owner types to Edward on /screen and what he
// says to him there. Each sitting is a chat of its own: before, one chat lived
// on for months, so a new ask landed under an old title and could not be found
// in the app. A follow-up within SITTING_MS stays in the chat it follows.

export const SCREEN_THREAD_KEY = "edward_display_conversation_id";
/** When that chat was last used here, and the words that opened it: `{at, about}`. */
export const SCREEN_SITTING_KEY = "edward_display_sitting";
/** How long after the last words a follow-up still belongs to the same chat. */
export const SITTING_MS = 30 * 60_000;

export interface Sitting {
  id: string;
  at: number;
  /** What the owner typed first; null when a call opened it. */
  about: string | null;
}

/** The chat a follow-up would join now; null when the next words open a new one. */
export function screenSitting(now: number = Date.now()): Sitting | null {
  try {
    const id = window.localStorage.getItem(SCREEN_THREAD_KEY);
    const raw = window.localStorage.getItem(SCREEN_SITTING_KEY);
    if (!id || !raw) return null;
    const kept = JSON.parse(raw) as { at?: unknown; about?: unknown } | null;
    if (typeof kept?.at !== "number" || Math.abs(now - kept.at) >= SITTING_MS) return null;
    return { id, at: kept.at, about: typeof kept.about === "string" && kept.about ? kept.about : null };
  } catch {
    return null; // storage blocked or unreadable: the next words start a chat
  }
}

export function screenThread(): string | null {
  return screenSitting()?.id ?? null;
}

/** This chat was just used on the screen. `about` names it when it is new. */
export function keepScreenThread(id: string | null | undefined, about?: string | null): void {
  if (!id) return;
  const before = screenSitting();
  const named = (before?.id === id ? before.about : null) ?? about ?? null;
  try {
    window.localStorage.setItem(SCREEN_THREAD_KEY, id);
    window.localStorage.setItem(SCREEN_SITTING_KEY, JSON.stringify({ at: Date.now(), about: named }));
  } catch {
    /* storage blocked */
  }
}

/** The next words open a new chat (the old one stays in the app). */
export function leaveScreenThread(): void {
  try {
    window.localStorage.removeItem(SCREEN_THREAD_KEY);
    window.localStorage.removeItem(SCREEN_SITTING_KEY);
  } catch {
    /* storage blocked */
  }
}

/** A key that is the owner starting to type to him: one printable character, no shortcut, not in another field. */
export function startsTyping(e: Pick<KeyboardEvent, "key" | "metaKey" | "ctrlKey" | "altKey" | "target">): boolean {
  if (e.metaKey || e.ctrlKey || e.altKey) return false;
  if (typeof e.key !== "string" || Array.from(e.key).length !== 1 || e.key === " ") return false;
  const t = e.target as HTMLElement | null;
  if (t && typeof t.closest === "function" && t.closest("input, textarea, select, [contenteditable='true'], [role='dialog']")) return false;
  return true;
}
