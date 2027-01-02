// Edward's changes to this app (2026-12-29, backend services/app_layer.py):
// the .css and .html files he keeps in ~/edward-home/app, drawn over the web
// app within seconds of a save. Pure: what is on which page, and where a
// piece goes. The component is components/layout/AppLayer.tsx.

export interface LayerItem {
  name: string;
  kind: "css" | "html";
  /** The pages it is on; none is every page. */
  on: string[];
  place: "before" | "after" | "start" | "end" | null;
  /** The element a piece goes beside or into. */
  at: string | null;
  text: string;
}

export interface Layer {
  version: string;
  items: LayerItem[];
}

export const LAYER_POLL_MS = 15_000;
const CACHE_KEY = "edward:app-layer";
const MARK = "data-edward-app";
const STYLE_MARK = "data-edward-style";

/** The answer, checked; null for "nothing new" or anything that isn't one. */
export function readLayer(data: unknown): Layer | null {
  const d = data as Partial<Layer> | null;
  if (!d || typeof d.version !== "string" || !Array.isArray(d.items)) return null;
  return {
    version: d.version,
    items: d.items.filter((i) => i && typeof i.name === "string" && typeof i.text === "string" && Array.isArray(i.on)),
  };
}

/** What is drawn on a page. */
export function itemsOn(items: readonly LayerItem[], path: string): LayerItem[] {
  return items.filter(
    (i) => i.on.length === 0 || i.on.some((p) => path === p || path.startsWith(`${p.replace(/\/$/, "")}/`)),
  );
}

/** `?plain=1` shows the app as it was built. */
export function isPlain(search: string): boolean {
  return new URLSearchParams(search).get("plain") === "1";
}

export function cachedLayer(storage: Pick<Storage, "getItem">): Layer | null {
  try {
    return readLayer(JSON.parse(storage.getItem(CACHE_KEY) ?? "null"));
  } catch {
    return null;
  }
}

export function keepLayer(storage: Pick<Storage, "setItem">, layer: Layer): void {
  try {
    storage.setItem(CACHE_KEY, JSON.stringify(layer));
  } catch {
    /* full or refused: it is asked for again */
  }
}

// ---- a change that breaks the app takes itself off -------------------------------
// The installed app has no address bar, so the owner could not type ?plain=1, and a
// piece that never stops running froze it again at every open, even after
// Edward had undone it (tried 2026-12-29). So a version that hides every way
// in, or that the app did not live through, is not drawn again on that device
// until Edward changes something.

const TRIAL_KEY = "edward:app-layer-trial";
const OFF_KEY = "edward:app-layer-off";
/** A version drawn this long with the page still running is not a freeze. */
export const TRIAL_MS = 8_000;

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const quietly = <T,>(f: () => T, otherwise: T): T => {
  try {
    return f();
  } catch {
    return otherwise;
  }
};

/** The version that is off on this device, and whether it was found out just
 *  now: one still on trial from the last open froze the app. */
export function offVersion(storage: Store): { version: string | null; froze: boolean } {
  return quietly(() => {
    const died = storage.getItem(TRIAL_KEY);
    if (died) {
      storage.setItem(OFF_KEY, died);
      storage.removeItem(TRIAL_KEY);
    }
    return { version: storage.getItem(OFF_KEY), froze: Boolean(died) };
  }, { version: null, froze: false });
}

export function startTrial(storage: Store, version: string): void {
  quietly(() => storage.setItem(TRIAL_KEY, version), undefined);
}

export function endTrial(storage: Store): void {
  quietly(() => storage.removeItem(TRIAL_KEY), undefined);
}

export function turnOff(storage: Store, version: string): void {
  quietly(() => storage.setItem(OFF_KEY, version), undefined);
}

/** To say something, or to get to the switch. */
const WAYS_IN = 'textarea, a[href^="/settings"]';
const CONTROLS = "a[href], button, input, textarea";

function reachable(selector: string): boolean {
  return Array.from(document.querySelectorAll<HTMLElement>(selector)).some((el) => {
    if (el.closest(`[${MARK}]`)) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) return false;
    const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return hit !== null && (hit === el || el.contains(hit));
  });
}

/** Whether his changes took the owner's way in: nothing to type in or tap that is
 *  there without them. A page that has none of its own is not his doing. */
export function shutsOwnerOut(can: (selector: string) => boolean = reachable): boolean {
  const mine = Array.from(document.querySelectorAll<HTMLElement>(`style[${STYLE_MARK}], [${MARK}]`));
  const have = [can(WAYS_IN), can(CONTROLS)];
  if (have[0]) return false;
  const was = mine.map((el) => el.style.display);
  const media = mine.map((el) => el.getAttribute("media"));
  try {
    // Off for a moment, before anything is painted.
    mine.forEach((el) => (el.tagName === "STYLE" ? el.setAttribute("media", "not all") : (el.style.display = "none")));
    return can(WAYS_IN) || (!have[1] && can(CONTROLS));
  } finally {
    mine.forEach((el, n) => {
      if (el.tagName !== "STYLE") el.style.display = was[n];
      else if (media[n] === null) el.removeAttribute("media");
      else el.setAttribute("media", media[n] as string);
    });
  }
}

/** A piece's own element. React draws into it; the app's React never knows. */
export function pieceHost(name: string): HTMLElement {
  const host = document.createElement("div");
  host.setAttribute(MARK, name);
  return host;
}

/** Whether `host` sits right beside `anchor`, other pieces between aside. */
function beside(anchor: Element, host: Element, side: "previousElementSibling" | "nextElementSibling"): boolean {
  let at = anchor[side];
  while (at?.hasAttribute(MARK)) {
    if (at === host) return true;
    at = at[side];
  }
  return false;
}

/** Puts a piece where it goes, only when it isn't there (React may have
 *  drawn that part of the page again). False when nothing matches. */
export function settle(host: HTMLElement, item: LayerItem, root: ParentNode = document): boolean {
  let anchor: Element | null = null;
  try {
    anchor = item.at ? root.querySelector(item.at) : null;
  } catch {
    /* not a selector */
  }
  if (!anchor || anchor.closest(`[${MARK}]`)) {
    host.remove();
    return false;
  }
  if (item.place === "after") {
    if (!beside(anchor, host, "nextElementSibling")) anchor.after(host);
  } else if (item.place === "before") {
    if (!beside(anchor, host, "previousElementSibling")) anchor.before(host);
  } else if (host.parentElement !== anchor) {
    if (item.place === "start") anchor.prepend(host);
    else anchor.append(host);
  }
  return true;
}
