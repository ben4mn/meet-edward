"use client";

// The photo album the kitchen screen plays. One component for the owner's
// Settings panel (/api/hub) and any other door onto the album: add photos, see
// one whole, play them, browse by date, pick several at once, arrange by
// tapping, filter by favourites, tags and who added them, ask Edward to tag what
// is in them, and set the kitchen slideshow.
//
// Rules that hold:
// - One file per request, in order: twenty parallel POSTs over the tunnel
//   is how photos go missing. A new build's reload waits for the batch.
// - Arranging is tap, then tap. No drag library, nothing that fights the
//   page's scroll on a phone.
// - Leaf imports only: the photo door must not pull framer-motion through the
//   components/ui barrel.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowDownUp, Check, CheckCheck, Eye, EyeOff, Heart, Plus, Sparkles, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Card, EmptyState, Segment } from "@/components/ui/primitives";
import { Meter, Notice } from "@/components/ui/Feedback";
import { cn } from "@/components/ui/cn";
import { useBuildReloadHold } from "@/lib/buildReload";
import {
  whoAdded,
  byMonth,
  coverFor,
  filterChips,
  filterKey,
  filterPhotos,
  moveBefore,
  moveToEnd,
  moveToFront,
  newFromOther,
  normalizeAlbum,
  orderPhotos,
  plural,
  renamePhoto,
  spokenName,
  taggingProgress,
  type Album,
  type AlbumFilter,
  type AlbumPerson,
  type AlbumPhoto,
  type UploadRejected,
} from "@/lib/album";
import { enc, makeAlbumApi } from "./albumApi";
import { AlbumSay, SAY_MS, UNDO_MS, type Said } from "./AlbumSay";
import { AlbumCoverCard, NewPhotosCard } from "./AlbumCover";
import { PhotoViewer } from "./PhotoViewer";
import { SlideshowSettings } from "./SlideshowSettings";
import { UploadTray, type TrayItem } from "./UploadTray";

// `image/*` alone hides HEIC on some Android pickers; iOS needs the
// explicit types to offer originals.
const ACCEPT = "image/*,.heic,.HEIC,.heif,.HEIF";
const TAG_POLL_MS = 5000;
const MOVED_FLASH_MS = 1200;
const LONG_PRESS_MS = 420;
const UNSAVED = "That didn't save. Try again";

type Scope = "grid" | "cover" | "added" | "new";
type Look = "order" | "date";

function stampSeen(key: string): void {
  try {
    localStorage.setItem(key, new Date().toISOString());
  } catch {
    /* no storage: nothing is ever "new", which is fine */
  }
}

/** Today on this device, "YYYY-MM-DD". */
function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function readSeen(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

/** The bar takes the focus, so a keyboard goes on from where it appeared. */
const takeFocus = (el: HTMLElement | null) => el?.focus({ preventScroll: true });

const PHOTO_MARK = "edwardPhoto";
const markedHere = () => Boolean((window.history.state as Record<string, unknown> | null)?.[PHOTO_MARK]);

let trayId = 0;

/** Three to a row, on the narrowest phone too. */
const BAR_BUTTON = "min-w-0 flex-1 px-1.5 max-[359px]:[&_svg]:hidden";

/** What arranging and selecting stand on. The app's own scroller already ends
 *  above its dock; the photo door has none and only the phone's edge to clear. */
const BAR =
  "sticky bottom-[calc(var(--album-safe,0px)+8px)] z-20 outline-none space-y-2.5 rounded-xl border border-border bg-surface-elevated p-3 shadow-e2 motion-safe:animate-fade-rise";

export interface AlbumManagerProps {
  /** "/api/photo-door" or "/api/hub". */
  apiBase: string;
  /** The server said 401: the photo door, or the owner's login. */
  onUnauthorized: () => void;
}

type PhotoPatch = Partial<Pick<AlbumPhoto, "favorite" | "hidden" | "caption" | "tags">>;

const stub = (name: string): AlbumPhoto => normalizeAlbum({ photos: [name] }).photos[0];

export function AlbumManager({ apiBase, onUnauthorized }: AlbumManagerProps) {
  const unauthorized = useRef(onUnauthorized);
  unauthorized.current = onUnauthorized;
  const api = useMemo(() => makeAlbumApi(apiBase, () => unauthorized.current()), [apiBase]);

  const [album, setAlbum] = useState<Album | null>(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState<AlbumFilter>({ kind: "all" });
  const [view, setView] = useState<{ name: string; names: string[]; scope: Scope; playing?: boolean } | null>(null);
  const [look, setLook] = useState<Look>("order");
  const [selected, setSelected] = useState<string[] | null>(null);
  const [said, setSaid] = useState<Said | null>(null);
  const [undo, setUndo] = useState<Said | null>(null);
  const [dropping, setDropping] = useState(false);
  const [arranging, setArranging] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const [moved, setMoved] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [tray, setTray] = useState<TrayItem[]>([]);
  const [rotating, setRotating] = useState<string | null>(null);
  const [tagStart, setTagStart] = useState<number | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const orderSeq = useRef(0);
  const opener = useRef<HTMLElement | null>(null);
  const cells = useRef<HTMLDivElement>(null);
  const press = useRef<{ timer: ReturnType<typeof setTimeout>; x: number; y: number } | null>(null);
  const pressed = useRef(false);

  // What the other person added since this phone was last here.
  const me: AlbumPerson = apiBase.endsWith("/photo-door") ? "household" : "owner";
  const seenKey = `edward-album-seen:${me}`;
  const [since, setSince] = useState<string | null>(() => readSeen(seenKey));
  const loaded = album !== null;
  useEffect(() => {
    // A first visit starts the clock; after that only looking moves it.
    if (loaded && !readSeen(seenKey)) stampSeen(seenKey);
  }, [loaded, seenKey]);
  const sawNew = () => {
    stampSeen(seenKey);
    setSince(null);
  };

  const sayId = useRef(0);
  const say = useCallback((text: string) => setSaid({ id: ++sayId.current, text }), []);
  useEffect(() => {
    if (!said) return;
    const t = setTimeout(() => setSaid(null), SAY_MS);
    return () => clearTimeout(t);
  }, [said]);

  // Deleted here, and really deleted once Undo has gone (or the page closes):
  // until then no answer from the server may bring one back on the page.
  const doomed = useRef(new Set<string>());
  const accept = useCallback((raw: unknown) => {
    const next = normalizeAlbum(raw);
    setAlbum({ ...next, photos: next.photos.filter((p) => !doomed.current.has(p.name)) });
  }, []);

  // Twenty photos take minutes with no tap; a reload would drop the rest.
  useBuildReloadHold(progress !== null);

  const load = useCallback(async () => {
    try {
      const r = await api.call("/album");
      if (!r.ok) throw new Error();
      accept(await r.json());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [api, accept]);

  useEffect(() => {
    void load();
  }, [load]);

  // While Edward is tagging, look again every few seconds.
  const tagging = album?.tagging;
  const running = Boolean(tagging?.enabled && tagging.running);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => void load(), TAG_POLL_MS);
    return () => clearInterval(t);
  }, [running, load]);
  useEffect(() => {
    if (!running) setTagStart(null);
    else setTagStart((s) => Math.max(s ?? 0, tagging?.untagged ?? 0));
  }, [running, tagging?.untagged]);

  useEffect(() => {
    if (!moved) return;
    const t = setTimeout(() => setMoved(null), MOVED_FLASH_MS);
    return () => clearTimeout(t);
  }, [moved]);

  const photos = useMemo(() => album?.photos ?? [], [album]);
  const chips = useMemo(() => filterChips(photos, album?.tags ?? {}), [photos, album?.tags]);
  // A filter whose chip is gone (the last hidden photo was shown again) falls back to All.
  const active: AlbumFilter = !arranging && chips.some((c) => c.key === filterKey(filter)) ? filter : { kind: "all" };
  const matching = filterPhotos(photos, active);
  const months = look === "date" && !arranging ? byMonth(matching) : null;
  // In the order they are seen, so a swipe goes to the photo beside it.
  const shown = months ? months.flatMap((m) => m.photos) : matching;
  const cover = coverFor(photos, localToday());
  const fresh = newFromOther(photos, me, since);

  // ---- changes -------------------------------------------------------------

  const patchLocal = (name: string, patch: Partial<AlbumPhoto>) =>
    setAlbum((a) => (a ? { ...a, photos: a.photos.map((p) => (p.name === name ? { ...p, ...patch } : p)) } : a));

  const patchPhoto = async (name: string, patch: PhotoPatch) => {
    patchLocal(name, patch.tags ? { ...patch, tags_auto: false } : patch);
    try {
      const r = await api.send(`/photos/${enc(name)}`, "PATCH", patch);
      if (!r.ok) throw new Error();
      const saved = normalizeAlbum({ photos: [await r.json()] }).photos[0];
      if (saved) patchLocal(name, saved);
      // The chips count tags; ask the album for the new counts.
      if (patch.tags) void load();
    } catch {
      say(UNSAVED);
      void load();
    }
  };

  const saveOrder = async (names: string[]) => {
    const seq = ++orderSeq.current;
    setAlbum((a) => (a ? { ...a, photos: orderPhotos(a.photos, names) } : a));
    try {
      const r = await api.send("/album/order", "PUT", { names });
      if (!r.ok) throw new Error();
      const body = await r.json();
      // Only the last move's answer may redraw the grid.
      if (seq === orderSeq.current) accept(body);
    } catch {
      say(UNSAVED);
      if (seq === orderSeq.current) void load();
    }
  };

  const move = (name: string, how: (names: string[]) => string[]) => {
    const names = photos.map((p) => p.name);
    const next = how(names);
    setPicked(null);
    if (next === names) return;
    setMoved(name);
    void saveOrder(next);
  };

  const rotate = async (name: string, direction: "left" | "right") => {
    setRotating(name);
    try {
      const r = await api.send(`/photos/${enc(name)}/rotate`, "POST", { direction });
      if (!r.ok) throw new Error();
      const body = (await r.json()) as { name?: string };
      const next = body.name;
      // The turned photo has a new name: follow it everywhere it is shown.
      if (next && next !== name) {
        setAlbum((a) => (a ? { ...a, photos: renamePhoto(a.photos, name, next) } : a));
        setTray((list) => list.map((t) => (t.name === name ? { ...t, name: next, preview: null } : t)));
        setView((v) =>
          v ? { ...v, name: v.name === name ? next : v.name, names: v.names.map((n) => (n === name ? next : n)) } : v,
        );
        setPicked((p) => (p === name ? next : p));
      }
    } catch {
      say("I couldn't turn that one");
      void load();
    } finally {
      setRotating(null);
    }
  };

  /** Off the page now, off the server when Undo has gone. */
  const remove = (names: string[]) => {
    if (names.length === 0) return;
    finishDeleting.current();
    names.forEach((n) => doomed.current.add(n));
    const before = album?.photos ?? [];
    setAlbum((a) => (a ? { ...a, photos: a.photos.filter((p) => !names.includes(p.name)) } : a));
    const timer = setTimeout(() => finishDeleting.current(), UNDO_MS);
    deleting.current = { names, timer };
    const takeBack = () => {
      clearTimeout(timer);
      deleting.current = null;
      names.forEach((n) => doomed.current.delete(n));
      const back = before.filter((p) => names.includes(p.name));
      setAlbum((a) => (a ? { ...a, photos: orderPhotos([...a.photos, ...back], before.map((p) => p.name)) } : a));
      // They never left the server, which also knows what was turned or added since.
      void load();
    };
    setUndo({ id: ++sayId.current, text: names.length === 1 ? "Deleted" : `Deleted ${names.length} photos`, undo: takeBack });
  };

  const deleting = useRef<{ names: string[]; timer: ReturnType<typeof setTimeout> } | null>(null);
  const finishDeleting = useRef<() => void>(() => undefined);
  finishDeleting.current = () => {
    const job = deleting.current;
    if (!job) return;
    deleting.current = null;
    clearTimeout(job.timer);
    setUndo(null);
    void (async () => {
      const sent = await Promise.all(
        // All at once: this may be the last thing the page does.
        job.names.map((n) =>
          api.call(`/photos/${enc(n)}`, { method: "DELETE", keepalive: true }).then((r) => r.ok || r.status === 404, () => false),
        ),
      );
      job.names.forEach((n) => doomed.current.delete(n));
      const kept = sent.filter((ok) => !ok).length;
      if (kept > 0) say(`I couldn't delete ${kept === 1 ? "that one" : `${kept} of them`}. Still here`);
      await load();
    })();
  };
  useEffect(() => {
    const leave = () => finishDeleting.current();
    window.addEventListener("pagehide", leave);
    return () => {
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, []);

  const change = (id: number, patch: Partial<TrayItem>) =>
    setTray((list) => list.map((t) => (t.id === id ? { ...t, ...patch } : t)));

  const send = async (items: TrayItem[]) => {
    setProgress({ done: 0, total: items.length });
    for (let i = 0; i < items.length; i++) {
      const { id, file } = items[i];
      change(id, { state: "sending", reason: undefined });
      const form = new FormData();
      form.append("files", file);
      try {
        // No Content-Type: the browser must set the multipart boundary.
        const r = await api.call("/photos", { method: "POST", body: form });
        if (!r.ok) {
          const tooBig = r.status === 413;
          change(id, { state: "failed", again: !tooBig, reason: tooBig ? "it's too big" : "it didn't go through" });
        } else {
          const body = (await r.json()) as { saved?: { name?: string }[]; rejected?: UploadRejected[] };
          const name = body.saved?.[0]?.name;
          if (name) {
            // On the page, and tappable, the moment it lands.
            change(id, { state: "done", name });
            setAlbum((a) => (a && !a.photos.some((p) => p.name === name) ? { ...a, photos: [stub(name), ...a.photos] } : a));
          } else change(id, { state: "failed", again: false, reason: body.rejected?.[0]?.reason ?? "it wasn't added" });
        }
      } catch {
        change(id, { state: "failed", again: true, reason: "it didn't go through" });
      }
      setProgress({ done: i + 1, total: items.length });
    }
    setProgress(null);
    if (inputRef.current) inputRef.current.value = "";
    await load();
  };

  const clearTray = () => {
    for (const t of tray) if (t.preview) URL.revokeObjectURL(t.preview);
    setTray([]);
  };

  const upload = async (files: FileList | File[] | null) => {
    if (!files || files.length === 0 || progress) return;
    clearTray();
    const items = Array.from(files).map(
      (file): TrayItem => ({
        id: ++trayId,
        file,
        // Her own copy, on the screen before a byte has left the phone.
        preview: typeof URL.createObjectURL === "function" && !/\.(txt|pdf|mov|mp4)$/i.test(file.name) ? URL.createObjectURL(file) : null,
        state: "waiting",
      }),
    );
    setTray(items);
    await send(items);
  };

  // ---- several at once -----------------------------------------------------

  const toggle = (name: string) =>
    setSelected((list) => (list?.includes(name) ? list.filter((n) => n !== name) : [...(list ?? []), name]));

  const leaveSelecting = () => {
    setSelected(null);
  };

  /** The same change to each, one request at a time like the uploads. */
  const patchSelected = async (patch: PhotoPatch) => {
    const names = selected ?? [];
    leaveSelecting();
    for (const n of names) patchLocal(n, patch);
    let ok = true;
    for (const n of names) {
      const r = await api.send(`/photos/${enc(n)}`, "PATCH", patch).catch(() => null);
      ok = ok && Boolean(r?.ok);
    }
    if (!ok) {
      say("Some of those didn't save. Try again");
      void load();
    }
  };

  const startTagging = async () => {
    const untagged = tagging?.untagged ?? 0;
    setTagStart(untagged);
    setAlbum((a) => (a ? { ...a, tagging: { ...a.tagging, running: true } } : a));
    try {
      const r = await api.send("/album/tag", "POST");
      if (!r.ok) throw new Error();
    } catch {
      say("I can't look at them right now");
      void load();
    }
  };

  // ---- opening a photo -----------------------------------------------------

  const stepping = useRef(false);
  const mark = () => window.history.pushState({ ...window.history.state, [PHOTO_MARK]: true }, "");
  const stepBack = () => {
    if (stepping.current) return;
    stepping.current = true;
    window.history.back();
  };

  /** `names` stays as it was when it opened: taking the heart off a
   *  favourite must not pull the photo out from under a finger. The phone's Back
   *  closes the photo, so opening one is a step in the history. */
  const openViewer = (name: string, scope: Scope, list: AlbumPhoto[], playing = false) => {
    opener.current = document.activeElement as HTMLElement | null;
    setView({ name, scope, playing, names: list.map((p) => p.name) });
    // Our own step back may still be on its way (closed, then opened another
    // at once): it marks this one when it lands.
    if (!stepping.current && !markedHere()) mark();
  };

  const closeViewer = () => {
    setView(null);
    if (markedHere()) stepBack();
    if (view?.scope === "new") sawNew();
    if (view?.scope !== "grid" || view.playing) return opener.current?.focus?.({ preventScroll: true });
    // Back to the album, at the photo last shown.
    const cell = cellNamed(view.name) ?? cells.current?.querySelector<HTMLElement>("[data-photo]");
    cell?.focus({ preventScroll: true });
    if (!cellOf(view.name)) cell?.scrollIntoView?.({ block: "center" });
  };

  const closing = useRef(closeViewer);
  closing.current = closeViewer;
  const viewOpen = view !== null;
  const stepped = useRef(false);
  useEffect(() => {
    const onMove = () => {
      if (stepping.current) {
        stepping.current = false;
        if (viewOpen && !markedHere()) mark();
      } else if (viewOpen && !markedHere()) closing.current();
      // Forward, onto a photo that was closed: there is nothing there.
      else if (!viewOpen && markedHere()) stepBack();
    };
    // Reloaded with a photo open: its step in the history is left over.
    if (!stepped.current && !viewOpen && markedHere()) stepBack();
    stepped.current = true;
    window.addEventListener("popstate", onMove);
    return () => window.removeEventListener("popstate", onMove);
  }, [viewOpen]);

  // ---- the grid ------------------------------------------------------------

  // A photo dropped anywhere on the page is for the album; without this the
  // browser would leave the app to show it.
  const drop = useRef(upload);
  drop.current = upload;
  useEffect(() => {
    const files = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const over = (e: DragEvent) => {
      if (!files(e)) return;
      e.preventDefault();
      setDropping(true);
    };
    const out = (e: DragEvent) => {
      if (!e.relatedTarget) setDropping(false);
    };
    const land = (e: DragEvent) => {
      setDropping(false);
      if (!files(e)) return;
      e.preventDefault();
      void drop.current(e.dataTransfer?.files ?? null);
    };
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", out);
    window.addEventListener("drop", land);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", out);
      window.removeEventListener("drop", land);
    };
  }, []);

  const busyPicking = arranging || selected !== null;
  useEffect(() => {
    if (!busyPicking || viewOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setArranging(false);
      setPicked(null);
      setSelected(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busyPicking, viewOpen]);

  const cellNamed = (name: string) =>
    Array.from(cells.current?.querySelectorAll<HTMLElement>("[data-photo]") ?? []).find((c) => c.dataset.photo === name);

  const cellOf = (name: string): DOMRect | null => {
    const r = cellNamed(name)?.getBoundingClientRect();
    return r && r.bottom > 0 && r.top < window.innerHeight ? r : null;
  };

  // Hold a photo to start picking several.
  const holdStart = (e: React.PointerEvent, name: string) => {
    pressed.current = false;
    if (arranging || selected) return;
    press.current = {
      x: e.clientX,
      y: e.clientY,
      timer: setTimeout(() => {
        pressed.current = true;
        press.current = null;
        navigator.vibrate?.(10);
        setSelected([name]);
      }, LONG_PRESS_MS),
    };
  };
  const holdEnd = (e?: React.PointerEvent) => {
    const p = press.current;
    if (!p || (e && Math.hypot(e.clientX - p.x, e.clientY - p.y) < 10)) return;
    clearTimeout(p.timer);
    press.current = null;
  };

  const tapCell = (name: string) => {
    if (pressed.current) {
      // The tap that ends a hold has already picked it.
      pressed.current = false;
      return;
    }
    if (selected) return toggle(name);
    if (!arranging) return openViewer(name, "grid", shown);
    if (!picked) return setPicked(name);
    if (picked === name) return setPicked(null);
    move(picked, (names) => moveBefore(names, picked, name));
  };

  const leaveArranging = () => {
    setArranging(false);
    setPicked(null);
  };

  const uploading = progress !== null;
  const addedPhotos = tray.map((t) => photos.find((p) => p.name === t.name)).filter((p): p is AlbumPhoto => Boolean(p));
  const allPicked = shown.length > 0 && shown.every((p) => selected?.includes(p.name));
  const picks = photos.filter((p) => selected?.includes(p.name));
  const allLoved = picks.length > 0 && picks.every((p) => p.favorite);
  const allHidden = picks.length > 0 && picks.every((p) => p.hidden);

  // ---- the viewer ----------------------------------------------------------

  const viewList = (view?.names ?? []).map((n) => photos.find((p) => p.name === n)).filter((p): p is AlbumPhoto => Boolean(p));
  const viewing = view ? photos.find((p) => p.name === view.name) : undefined;

  const removeViewed = (name: string) => {
    const i = viewList.findIndex((p) => p.name === name);
    const neighbour = viewList[i + 1] ?? viewList[i - 1];
    if (view && neighbour) setView({ ...view, name: neighbour.name });
    else closeViewer();
    remove([name]);
  };

  const showInKitchen = async (name: string) => {
    const r = await api.send(`/photos/${enc(name)}/show`, "POST").catch(() => null);
    say(
      r?.ok
        ? "It's up in the kitchen for ten minutes"
        : r?.status === 409
          ? "Something's playing in the kitchen. Try in a bit"
          : "I can't reach the kitchen screen right now",
    );
  };

  const cell = (p: AlbumPhoto, i: number) => {
    const isPicked = arranging && picked === p.name;
    const isSelected = Boolean(selected?.includes(p.name));
    const called = [spokenName(p), `${i + 1} of ${shown.length}`, p.favorite && "favourite", p.hidden && "hidden"].filter(Boolean).join(", ");
    return (
      <button
        key={p.name}
        type="button"
        data-photo={p.name}
        aria-label={
          selected
            ? `Select ${called}`
            : !arranging
              ? `Open ${called}`
              : isPicked
                ? `Put ${called} back`
                : picked
                  ? `Move it before ${called}`
                  : `Pick up ${called}`
        }
        aria-pressed={selected ? isSelected : arranging ? isPicked : undefined}
        onClick={() => tapCell(p.name)}
        onPointerDown={(e) => holdStart(e, p.name)}
        onPointerMove={holdEnd}
        onPointerUp={() => holdEnd()}
        onPointerCancel={() => holdEnd()}
        onContextMenu={(e) => {
          // A long press on Android would open the image's own menu.
          if (pressed.current || press.current) e.preventDefault();
        }}
        className={cn(
          "relative aspect-square select-none overflow-hidden rounded-md bg-surface-3 transition-[transform,box-shadow,opacity] duration-fast ease-out active:scale-[.97] [-webkit-touch-callout:none]",
          isPicked && "z-10 scale-[.9] shadow-e2 ring-2 ring-text-primary ring-offset-2 ring-offset-primary-bg",
          isSelected && "scale-[.92] ring-2 ring-text-primary ring-offset-2 ring-offset-primary-bg",
          arranging && picked && !isPicked && "opacity-80",
          moved === p.name && "ring-2 ring-text-primary",
        )}
      >
        <Thumb src={api.thumb(p.name)} dim={p.hidden} busy={rotating === p.name} />
        {p.favorite ? (
          <span className="absolute right-1 top-1 flex h-6 w-6 items-center justify-center rounded-full bg-black/45 text-white">
            <Heart className="h-3.5 w-3.5 fill-[#ff5c7a] text-[#ff5c7a]" aria-hidden />
          </span>
        ) : null}
        {p.hidden ? (
          <span className="absolute bottom-1 left-1 inline-flex items-center gap-1 rounded-full bg-black/60 px-1.5 py-0.5 text-caption text-white">
            <EyeOff className="h-3 w-3" aria-hidden />
            Hidden
          </span>
        ) : null}
        {selected ? (
          <span
            aria-hidden
            className={cn(
              "absolute left-1 top-1 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white",
              isSelected ? "bg-white text-black" : "bg-black/35",
            )}
          >
            {isSelected ? <Check className="h-4 w-4" strokeWidth={3} /> : null}
          </span>
        ) : null}
        {arranging ? (
          <span
            aria-hidden
            className="absolute left-1 top-1 flex h-6 min-w-6 items-center justify-center rounded-full bg-black/60 px-1.5 text-caption tabular-nums text-white"
          >
            {i + 1}
          </span>
        ) : null}
      </button>
    );
  };

  const GRID = "grid grid-cols-3 gap-1.5 sm:grid-cols-4 md:grid-cols-5";
  const browsing = !arranging && !selected;

  return (
    <div className="space-y-6">
      {dropping ? (
        <div className="pointer-events-none fixed inset-3 z-[190] flex items-center justify-center rounded-xl border-2 border-dashed border-text-primary bg-primary-bg/85">
          <p className="text-title3 text-text-primary">Drop them here</p>
        </div>
      ) : null}

      {cover ? (
        <AlbumCoverCard
          cover={cover}
          api={api}
          onOpen={() => openViewer(cover.photo.name, "cover", photos)}
          onPlay={photos.filter((p) => !p.hidden).length > 1 ? () => openViewer(cover.photo.name, "cover", photos, true) : undefined}
        />
      ) : null}

      {fresh.length > 0 ? (
        <NewPhotosCard
          who={whoAdded(me === "owner" ? "household" : "owner")}
          photos={fresh}
          api={api}
          onOpen={() => openViewer(fresh[0].name, "new", fresh)}
          onDismiss={sawNew}
        />
      ) : null}

      <div className="space-y-2">
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          multiple
          className="hidden"
          onChange={(e) => void upload(e.target.files)}
        />
        <Button className="w-full md:w-auto md:min-w-[220px]" size="lg" icon={<Plus aria-hidden />} loading={uploading} onClick={() => inputRef.current?.click()}>
          {uploading ? `Uploading ${progress.done} of ${progress.total}…` : "Add photos"}
        </Button>
        {uploading ? (
          <Meter label="Photos uploaded" value={progress.done} max={progress.total} />
        ) : photos.length > 0 ? null : (
          <p className="text-footnote text-text-muted">
            These play on the kitchen screen when nobody is using it. Add as many as you like at once.
          </p>
        )}
      </div>

      <UploadTray
        items={tray.filter((t) => t.state !== "done" || photos.some((p) => p.name === t.name))}
        busy={uploading}
        api={api}
        onOpen={(name) => openViewer(name, "added", addedPhotos)}
        onRetry={() => void send(tray.filter((t) => t.state === "failed" && t.again))}
        onClear={clearTray}
      />

      <section aria-label="In the album" className="space-y-3">
        <div className="flex min-h-[44px] items-center justify-between gap-2">
          <h2 className="whitespace-nowrap text-overline text-text-muted">{photos.length > 0 ? `In the album · ${photos.length}` : "In the album"}</h2>
          {browsing && photos.length > 0 ? (
            <div className="-mr-2 flex">
              {look === "order" && active.kind === "all" && photos.length > 1 ? (
                <Button size="sm" variant="ghost" icon={<ArrowDownUp aria-hidden />} onClick={() => setArranging(true)}>
                  Arrange
                </Button>
              ) : null}
              <Button size="sm" variant="ghost" icon={<CheckCheck aria-hidden />} onClick={() => setSelected([])}>
                Select
              </Button>
            </div>
          ) : null}
        </div>

        {failed && !album ? (
          <Notice tone="bad" action={<Button size="sm" variant="secondary" onClick={() => void load()}>Try again</Button>}>
            I can&apos;t open the album right now.
          </Notice>
        ) : !album ? (
          <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-4" aria-hidden>
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="aspect-square rounded-md bg-surface-3" />
            ))}
          </div>
        ) : photos.length === 0 ? (
          <Card>
            <EmptyState title="Nothing here yet.">Add a few and the kitchen screen starts showing them.</EmptyState>
          </Card>
        ) : (
          <>
            {photos.length > 1 && !arranging ? (
              <Segment<Look>
                label="Sort the album"
                value={look}
                onChange={setLook}
                options={[
                  { value: "order", label: "Our order" },
                  { value: "date", label: "By date" },
                ]}
              />
            ) : null}

            {arranging ? null : chips.length > 1 ? (
              <div
                role="group"
                aria-label="Show"
                className="flex gap-2 overflow-x-auto overscroll-x-contain py-1 [scrollbar-width:none] md:flex-wrap"
              >
                {chips.map((c) => {
                  const on = c.key === filterKey(active);
                  return (
                    <button
                      key={c.key}
                      type="button"
                      aria-pressed={on}
                      aria-label={`${c.label} ${c.count}`}
                      onClick={() => {
                        setFilter(c.filter);
                        // What is not on the page is never acted on.
                        const next = new Set(filterPhotos(photos, c.filter).map((p) => p.name));
                        setSelected((list) => list && list.filter((n) => next.has(n)));
                      }}
                      className={cn(
                        "relative inline-flex h-9 flex-none items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-footnote font-medium transition-[background-color,color,transform] duration-press after:absolute after:-inset-y-1 after:inset-x-0 after:content-[''] active:scale-[.97]",
                        on ? "bg-text-primary text-primary-bg" : "bg-surface-3 text-text-secondary",
                      )}
                    >
                      {c.label}
                      <span className={cn("tabular-nums", on ? "opacity-70" : "text-text-muted")}>{c.count}</span>
                    </button>
                  );
                })}
              </div>
            ) : null}

            {browsing && tagging?.enabled && (running || tagging.untagged > 0) ? (
              <Card className="space-y-2.5">
                <div className="flex items-center gap-3">
                  <span className="flex h-8 w-8 flex-none items-center justify-center rounded-sm bg-terminal-soft text-terminal-strong">
                    <Sparkles className="h-4 w-4" aria-hidden />
                  </span>
                  <p className="min-w-0 flex-1 text-footnote text-text-secondary" role="status">
                    {running
                      ? tagging.untagged > 0
                        ? `I'm looking through your photos. ${plural(tagging.untagged, "photo")} to go.`
                        : "I'm finishing up the tags."
                      : `${plural(tagging.untagged, "photo")} ${tagging.untagged === 1 ? "isn't" : "aren't"} tagged yet. I can name the pets and people in them.`}
                  </p>
                  {running ? null : (
                    <Button size="sm" variant="secondary" className="flex-none" onClick={() => void startTagging()}>
                      Tag my photos
                    </Button>
                  )}
                </div>
                {running ? (
                  <Meter
                    label="Photos tagged"
                    tone="edward"
                    value={taggingProgress(tagStart ?? tagging.untagged, tagging.untagged)}
                  />
                ) : null}
              </Card>
            ) : null}

            <div ref={cells} className="space-y-4">
              {months ? (
                months.map((m) => (
                  <section key={m.key} aria-label={m.label} className="space-y-2">
                    <h3 className="text-callout text-text-primary">
                      {m.label} <span className="font-normal text-text-muted">{m.photos.length}</span>
                    </h3>
                    <div className={GRID}>{m.photos.map((p) => cell(p, shown.indexOf(p)))}</div>
                  </section>
                ))
              ) : (
                <div className={GRID}>{shown.map(cell)}</div>
              )}
            </div>

            {selected ? (
              <div className={BAR} ref={takeFocus} tabIndex={-1}>
                <div className="flex items-center justify-between gap-2">
                  <p className="text-callout text-text-primary" role="status">
                    {selected.length === 0 ? "Tap the ones you want" : `${selected.length} selected`}
                  </p>
                  <div className="flex gap-2">
                    <Button size="sm" variant="ghost" onClick={() => setSelected(allPicked ? [] : shown.map((p) => p.name))}>
                      {allPicked ? "None" : "All"}
                    </Button>
                    <Button size="sm" onClick={leaveSelecting}>
                      Done
                    </Button>
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    className={BAR_BUTTON}
                    disabled={picks.length === 0}
                    icon={<Heart aria-hidden />}
                    onClick={() => void patchSelected({ favorite: !allLoved })}
                  >
                    {allLoved ? "Unfavourite" : "Favourite"}
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    className={BAR_BUTTON}
                    disabled={picks.length === 0}
                    icon={allHidden ? <Eye aria-hidden /> : <EyeOff aria-hidden />}
                    onClick={() => void patchSelected({ hidden: !allHidden })}
                  >
                    {allHidden ? "Show" : "Hide"}
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    className={BAR_BUTTON}
                    disabled={picks.length === 0}
                    icon={<Trash2 aria-hidden />}
                    onClick={() => {
                      leaveSelecting();
                      remove(picks.map((p) => p.name));
                    }}
                  >
                    Delete
                  </Button>
                </div>
              </div>
            ) : null}

            {arranging ? (
              <div className={BAR} ref={takeFocus} tabIndex={-1}>
                <div className="flex items-center justify-between gap-3">
                  <p className="text-footnote text-text-primary" role="status">
                    {picked ? "Tap where it should go. It lands just before the photo you tap." : "Tap a photo to pick it up."}
                  </p>
                  <Button size="sm" className="flex-none" onClick={leaveArranging}>
                    Done
                  </Button>
                </div>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    className={BAR_BUTTON}
                    disabled={!picked}
                    onClick={() => picked && move(picked, (n) => moveToFront(n, picked))}
                  >
                    Move to front
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    className={BAR_BUTTON}
                    disabled={!picked}
                    onClick={() => picked && move(picked, (n) => moveToEnd(n, picked))}
                  >
                    Move to end
                  </Button>
                </div>
              </div>
            ) : null}
          </>
        )}

        {album && album.skipped_unsupported > 0 ? (
          <p className="px-0.5 text-footnote text-text-muted">
            {plural(album.skipped_unsupported, "file")} in the album can&apos;t be shown.
          </p>
        ) : null}
      </section>

      <SlideshowSettings api={api} say={say} tags={album?.tags ?? {}} />

      {view && viewing ? (
        <PhotoViewer
          photo={viewing}
          list={viewList}
          api={api}
          busy={rotating === viewing.name}
          isFirst={photos[0]?.name === viewing.name}
          playing={view.playing}
          cellOf={cellOf}
          onClose={closeViewer}
          onGo={(name) => setView({ ...view, name })}
          say={say}
          onKitchen={() => showInKitchen(viewing.name)}
          onPatchOther={(name, patch) => void patchPhoto(name, patch)}
          onPatch={(patch) => void patchPhoto(viewing.name, patch)}
          onRotate={(direction) => void rotate(viewing.name, direction)}
          onDelete={() => removeViewed(viewing.name)}
          onFront={() => move(viewing.name, (n) => moveToFront(n, viewing.name))}
        />
      ) : null}

      <AlbumSay said={said} undo={undo} over={viewOpen} atTop={viewOpen || busyPicking} onUndone={() => setUndo(null)} />
    </div>
  );
}

function Thumb({ src, dim, busy }: { src: string; dim?: boolean; busy?: boolean }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt=""
      loading="lazy"
      draggable={false}
      className={cn(
        "h-full w-full object-cover transition-opacity duration-fast",
        dim && "opacity-40 grayscale",
        busy && "opacity-40",
      )}
    />
  );
}
