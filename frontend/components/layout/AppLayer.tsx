"use client";

// Edward's changes to this app, drawn over it (lib/appLayer.ts). His styles go
// in <style> elements; each piece goes in an element of its own beside the one
// he named, in the sandboxed frame his answers' interfaces use. Asked for
// every 15 s while the app is on screen, so what he saves shows at once.
// Its own chunk (AppLayout loads it with import()).

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { usePathname, useRouter } from "next/navigation";
import { API_URL } from "@/lib/api";
import { AnswerUi, AnswerUiSend } from "@/components/chat/AnswerUi";
import {
  LAYER_POLL_MS,
  TRIAL_MS,
  cachedLayer,
  endTrial,
  isPlain,
  itemsOn,
  keepLayer,
  offVersion,
  pieceHost,
  readLayer,
  settle,
  shutsOwnerOut,
  startTrial,
  turnOff,
  type Layer,
  type LayerItem,
} from "@/lib/appLayer";
import { setVisibleInterval } from "@/lib/visibleInterval";

/** Tells Edward a version came off on a device (`edward app` says so). */
function tell(version: string, why: "hid" | "froze"): void {
  void fetch(`${API_URL}/api/app/trouble`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version, why }),
  }).catch(() => undefined);
}

async function ask(have: string | undefined): Promise<Layer | null> {
  try {
    const res = await fetch(`${API_URL}/api/app/layer${have ? `?have=${have}` : ""}`, { credentials: "include" });
    return res.ok ? readLayer(await res.json()) : null;
  } catch {
    return null; // offline: what is drawn stays
  }
}

export function AppLayer() {
  const path = usePathname() ?? "/";
  const [plain] = useState(() => isPlain(window.location.search));
  const [layer, setLayer] = useState<Layer | null>(() => (plain ? null : cachedLayer(window.localStorage)));

  // The version that broke the app here, if one did: not drawn (lib/appLayer.ts).
  const [found] = useState(() => (plain ? { version: null, froze: false } : offVersion(window.localStorage)));
  const [off, setOff] = useState<string | null>(found.version);

  const version = layer?.version;
  useEffect(() => {
    if (plain) return;
    let alive = true;
    const load = () =>
      void ask(version).then((fresh) => {
        if (!alive || !fresh) return;
        keepLayer(window.localStorage, fresh);
        setLayer(fresh);
      });
    load();
    const stop = setVisibleInterval(load, LAYER_POLL_MS);
    return () => {
      alive = false;
      stop();
    };
  }, [plain, version]);

  const items = useMemo(() => (off !== null && off === version ? [] : itemsOn(layer?.items ?? [], path)), [layer, version, off, path]);

  // Before the pieces' own effects are painted: a freeze leaves the mark for the next open.
  useLayoutEffect(() => {
    if (!version || items.length === 0) return;
    startTrial(window.localStorage, version);
    const over = () => endTrial(window.localStorage);
    const timer = setTimeout(over, TRIAL_MS);
    window.addEventListener("pagehide", over);
    document.addEventListener("visibilitychange", over);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("pagehide", over);
      document.removeEventListener("visibilitychange", over);
      over();
    };
  }, [version, items]);

  useEffect(() => {
    if (!version || items.length === 0) return;
    const check = () => {
      if (!shutsOwnerOut()) return;
      turnOff(window.localStorage, version);
      setOff(version);
      tell(version, "hid");
    };
    const soon = setTimeout(check, 1_500);
    const stop = setVisibleInterval(check, LAYER_POLL_MS);
    return () => {
      clearTimeout(soon);
      stop();
    };
  }, [version, items]);

  useEffect(() => {
    if (found.froze && found.version) tell(found.version, "froze");
  }, [found]);
  return (
    <>
      {items.map((i) =>
        i.kind === "css" ? <style key={i.name} data-edward-style={i.name} dangerouslySetInnerHTML={{ __html: i.text.replace(/<\/style/gi, "<\\/style") }} /> : <Piece key={i.name} item={i} />,
      )}
    </>
  );
}

/** One piece, kept beside its element while the page around it changes. */
function Piece({ item }: { item: LayerItem }) {
  const router = useRouter();
  const [host] = useState(() => pieceHost(item.name));
  const [placed, setPlaced] = useState(false);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | null = null;
    const place = () => {
      timer = null;
      setPlaced(settle(host, item));
    };
    place();
    const observer = new MutationObserver(() => {
      timer ??= setTimeout(place, 100);
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      if (timer) clearTimeout(timer);
      host.remove();
    };
  }, [host, item]);

  // Outside a chat his words go in the owner's box, for the owner to send.
  const send = useCallback((text: string) => router.push(`/chat?prompt=${encodeURIComponent(text)}`), [router]);
  if (!placed) return null;
  return createPortal(
    <AnswerUiSend.Provider value={send}>
      <AnswerUi key={item.text} html={item.text} closed />
    </AnswerUiSend.Provider>,
    host,
  );
}

export default AppLayer;
