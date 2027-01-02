"use client";

// The conversation's title, published by the chat page for the phone's presence
// bar. On the phone the presence bar
// carries the title on its first line and Edward's state on the second, instead
// of a second 44 px title bar under it. A module-level store, like the shell's
// (components/layout/shellStores.ts): the bar lives in the layout, the title in
// the page.

import { useEffect, useSyncExternalStore } from "react";
import type { HeaderSource } from "./conversationHeader";

export interface ChatTitle {
  title: string;
  source?: HeaderSource | null;
}

function titleStore() {
  let value: ChatTitle | null = null;
  const listeners = new Set<() => void>();
  return {
    get: () => value,
    set(next: ChatTitle | null) {
      const same =
        value === next ||
        (value != null &&
          next != null &&
          value.title === next.title &&
          value.source?.label === next.source?.label &&
          value.source?.edward === next.source?.edward);
      if (same) return;
      value = next;
      for (const l of Array.from(listeners)) l();
    },
    subscribe(l: () => void) {
      listeners.add(l);
      return () => {
        listeners.delete(l);
      };
    },
  };
}

export const chatTitleStore = titleStore();

const serverNull = () => null;

export function useChatTitle(): ChatTitle | null {
  return useSyncExternalStore(chatTitleStore.subscribe, chatTitleStore.get, serverNull);
}

/** The page publishes its title while mounted; null (an empty chat) clears it, and so does leaving. */
export function usePublishChatTitle(next: ChatTitle | null): void {
  const title = next?.title ?? null;
  const label = next?.source?.label ?? null;
  const edward = next?.source?.edward ?? false;
  useEffect(() => {
    chatTitleStore.set(title ? { title, source: label ? { label, edward } : null } : null);
  }, [title, label, edward]);
  useEffect(() => () => chatTitleStore.set(null), []);
}
