// Today's feed on an empty chat, shared between the hero (which fetches it)
// and the ways in under the composer (one centred group, two
// components reading one fetch).

import { useSyncExternalStore } from "react";
import type { TodayFeed } from "@/components/today/todayModel";

let sharedFeed: TodayFeed | null = null;
const listeners = new Set<() => void>();

export function publishChatFeed(f: TodayFeed | null): void {
  sharedFeed = f;
  for (const l of Array.from(listeners)) l();
}

export function useChatFeed(): TodayFeed | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => {
        listeners.delete(l);
      };
    },
    () => sharedFeed,
    () => null,
  );
}
