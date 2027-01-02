"use client";

// The photos just picked, as they go up. Each is on the screen at once, from
// the phone itself, and ticks as it lands; one that did not go through says why,
// and the ones worth trying again have one button.

import React, { useState } from "react";
import { Check, ImageOff } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Feedback";
import { SectionLabel } from "@/components/ui/primitives";
import { cn } from "@/components/ui/cn";
import { plural } from "@/lib/album";
import type { AlbumApi } from "./albumApi";

export interface TrayItem {
  id: number;
  file: File;
  /** An object URL of the picked file. */
  preview: string | null;
  state: "waiting" | "sending" | "done" | "failed";
  /** Its name in the album, once it is there. */
  name?: string;
  reason?: string;
  /** Sending it again could work. */
  again?: boolean;
}

export function UploadTray({
  items,
  busy,
  api,
  onOpen,
  onRetry,
  onClear,
}: {
  items: TrayItem[];
  busy: boolean;
  api: AlbumApi;
  onOpen: (name: string) => void;
  onRetry: () => void;
  onClear: () => void;
}) {
  const failed = items.filter((t) => t.state === "failed");
  const tiles = items.filter((t) => t.state !== "failed");
  const done = items.filter((t) => t.state === "done").length;
  const again = failed.some((t) => t.again);
  if (items.length === 0) return null;
  return (
    <div className="space-y-4">
      {tiles.length > 0 ? (
        <section aria-label="Just added" className="space-y-2">
          <SectionLabel action={busy ? undefined : "Clear"} onAction={busy ? undefined : onClear}>
            {busy ? "Adding" : "Just added"} · {tiles.length}
          </SectionLabel>
          <div className="flex gap-2 overflow-x-auto overscroll-x-contain pb-1 [scrollbar-width:none]">
            {tiles.map((t, i) => (
              <Tile key={t.id} item={t} n={i + 1} api={api} onOpen={onOpen} />
            ))}
          </div>
          <p className="text-footnote text-text-muted" role="status">
            {busy
              ? "Keep this open until they're all in."
              : `${failed.length > 0 ? `${done} of ${items.length} are in. They'll` : done === 1 ? "It's in. It'll" : `All ${done} are in. They'll`} play in the kitchen. Tap one to add a caption.`}
          </p>
        </section>
      ) : null}
      {failed.length > 0 ? (
        <Notice
          tone="warn"
          title={`${plural(failed.length, "photo")} not added`}
          action={
            again && !busy ? (
              <Button size="sm" variant="secondary" onClick={onRetry}>
                Try again
              </Button>
            ) : undefined
          }
        >
          <ul className="mt-1 space-y-0.5">
            {failed.map((t) => (
              <li key={t.id} className="[overflow-wrap:anywhere]">
                {t.file.name} — {t.reason}
              </li>
            ))}
          </ul>
        </Notice>
      ) : null}
    </div>
  );
}

function Tile({ item, n, api, onOpen }: { item: TrayItem; n: number; api: AlbumApi; onOpen: (name: string) => void }) {
  // Only Safari can draw a HEIC; anywhere else the server's copy takes over.
  const [undrawable, setUndrawable] = useState(false);
  const landed = item.state === "done" && item.name;
  const src = item.preview && !undrawable ? item.preview : landed ? api.thumb(item.name as string) : null;
  return (
    <button
      type="button"
      disabled={!landed}
      aria-label={landed ? `Open photo ${n}, just added` : `Photo ${n}, ${item.state === "sending" ? "going up" : "waiting"}`}
      onClick={() => item.name && onOpen(item.name)}
      className="relative h-24 w-24 flex-none overflow-hidden rounded-md bg-surface-3 transition-transform duration-press active:scale-[.97] motion-safe:animate-scale-in"
    >
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt=""
          draggable={false}
          onError={() => (src === item.preview ? setUndrawable(true) : undefined)}
          className={cn("h-full w-full object-cover transition-opacity duration-base", !landed && "opacity-45")}
        />
      ) : (
        <span className="flex h-full items-center justify-center text-text-muted">
          <ImageOff className="h-5 w-5" aria-hidden />
        </span>
      )}
      {item.state === "sending" ? (
        <span aria-hidden className="absolute inset-0 flex items-center justify-center">
          <span className="h-3 w-3 rounded-full bg-white shadow-e2 motion-safe:animate-pulse" />
        </span>
      ) : null}
      {landed ? (
        <span aria-hidden className="absolute bottom-1 right-1 flex h-6 w-6 items-center justify-center rounded-full bg-white text-black motion-safe:animate-scale-in">
          <Check className="h-4 w-4" strokeWidth={3} />
        </span>
      ) : null}
    </button>
  );
}
