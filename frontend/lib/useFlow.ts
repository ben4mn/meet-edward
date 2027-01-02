"use client";

// The flow as the conversation list shows it: a first page kept fresh
// (every 20 s while the tab is visible, and whenever the chat list changes:
// a turn ended, a rename, a delete, a card answered), older pages on demand, and a search
// that waits until the owner stops typing. An answer for a filter he has left is
// dropped.

import { useCallback, useEffect, useRef, useState } from "react";

import { useChatList } from "@/lib/ChatContext";
import { appendPage, fetchFlow, mergeFresh, type FlowItem, type FlowShow } from "@/lib/flow";
import { ANSWERED_EVENT } from "@/lib/questions";
import { setVisibleInterval } from "@/lib/visibleInterval";

export const FLOW_POLL_MS = 20_000;
export const SEARCH_WAIT_MS = 250;

export interface Flow {
  /** null until the first answer for this filter and search. */
  items: FlowItem[] | null;
  /** The search these items answer (what he is typing may be ahead). */
  q: string;
  failed: boolean;
  hasMore: boolean;
  loadingMore: boolean;
  refresh: () => Promise<void>;
  loadMore: () => Promise<void>;
}

export function useFlow(show: FlowShow, typed: string): Flow {
  const { conversations } = useChatList();
  const [q, setQ] = useState(typed.trim());
  useEffect(() => {
    const t = setTimeout(() => setQ(typed.trim()), typed.trim() ? SEARCH_WAIT_MS : 0);
    return () => clearTimeout(t);
  }, [typed]);

  const key = `${show}\n${q}`;
  const keyRef = useRef(key);
  keyRef.current = key;
  const [state, setState] = useState<{ key: string; items: FlowItem[]; next: string | null; deeper: boolean } | null>(null);
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const page = await fetchFlow({ show, q });
      if (keyRef.current !== key) return;
      setFailedKey(null);
      setState((s) => {
        // Once the owner has scrolled deeper, the cursor of his last page stands.
        if (s?.key !== key || !s.deeper) return { key, items: page.items, next: page.next, deeper: false };
        return { ...s, items: mergeFresh(page.items, s.items) };
      });
    } catch {
      if (keyRef.current === key) setFailedKey(key);
    }
  }, [show, q, key]);

  useEffect(() => {
    void refresh();
  }, [refresh, conversations]);
  useEffect(() => setVisibleInterval(() => void refresh(), FLOW_POLL_MS), [refresh]);
  // The owner answered a card: his reply is in the list by the time he looks for it.
  useEffect(() => {
    const now = () => void refresh();
    window.addEventListener(ANSWERED_EVENT, now);
    return () => window.removeEventListener(ANSWERED_EVENT, now);
  }, [refresh]);

  const mine = state?.key === key ? state : null;
  const next = mine?.next ?? null;
  const loadMore = useCallback(async () => {
    if (!next) return;
    setLoadingMore(true);
    try {
      const page = await fetchFlow({ show, q, before: next });
      setState((s) => (s?.key === key ? { key, items: appendPage(s.items, page.items), next: page.next, deeper: true } : s));
    } catch {
      if (keyRef.current === key) setFailedKey(key);
    } finally {
      setLoadingMore(false);
    }
  }, [next, show, q, key]);

  return { items: mine?.items ?? null, q, failed: failedKey === key, hasMore: next !== null, loadingMore, refresh, loadMore };
}
