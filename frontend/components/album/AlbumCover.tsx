"use client";

// The top of the album: one photo given the room it deserves, a new one each day
// and "On this day" when there is one, with the album's own slideshow behind its
// Play; and a card when the other person has added photos since this phone last
// looked. Which photo is lib/album.ts::coverFor.

import React from "react";
import { ChevronRight, Play, X } from "lucide-react";
import { formatTaken, plural, spokenName, type AlbumCover, type AlbumPhoto } from "@/lib/album";
import type { AlbumApi } from "./albumApi";

export function AlbumCoverCard({
  cover,
  api,
  onOpen,
  onPlay,
}: {
  cover: AlbumCover;
  api: AlbumApi;
  onOpen: () => void;
  onPlay?: () => void;
}) {
  const { photo, line } = cover;
  return (
    <div className="relative aspect-[4/3] overflow-hidden rounded-xl bg-surface-3 shadow-e1 sm:aspect-[2/1]">
      <button
        type="button"
        aria-label={`${line}: open ${spokenName(photo)}`}
        onClick={onOpen}
        className="absolute inset-0 h-full w-full text-left transition-transform duration-slow ease-out active:scale-[1.02]"
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={api.full(photo.name)}
          alt=""
          draggable={false}
          decoding="async"
          className="h-full w-full bg-cover object-cover object-[50%_25%] [background-position:50%_25%] motion-safe:animate-fade-in"
          style={{ backgroundImage: `url("${api.thumb(photo.name)}")` }}
        />
        <span className="absolute inset-x-0 bottom-0 block bg-gradient-to-t from-black/75 to-transparent p-4 pr-32 pt-16 text-white">
          <span className="block text-footnote text-white/85">{line}</span>
          <span className="line-clamp-2 block text-title3">{photo.caption || formatTaken(photo.taken)}</span>
        </span>
      </button>
      {onPlay ? (
        <button
          type="button"
          aria-label="Play the album"
          onClick={onPlay}
          className="absolute bottom-3 right-3 inline-flex h-11 items-center gap-2 rounded-full bg-white px-4 text-callout text-black shadow-e2 transition-transform duration-press active:scale-95"
        >
          <Play className="h-4 w-4 fill-current" aria-hidden />
          Play
        </button>
      ) : null}
    </div>
  );
}

export function NewPhotosCard({
  who,
  photos,
  api,
  onOpen,
  onDismiss,
}: {
  who: string;
  photos: AlbumPhoto[];
  api: AlbumApi;
  onOpen: () => void;
  onDismiss: () => void;
}) {
  const words = `${who} added ${plural(photos.length, "photo")}`;
  return (
    <div className="flex items-center rounded-lg border border-border bg-surface shadow-e1 motion-safe:animate-fade-rise">
      <button
        type="button"
        aria-label={`${words} since you were last here. See ${photos.length === 1 ? "it" : "them"}`}
        onClick={onOpen}
        className="flex min-h-[64px] min-w-0 flex-1 items-center gap-3 p-3 text-left"
      >
        <span aria-hidden className="flex flex-none -space-x-5">
          {photos.slice(0, 3).map((p, i) => (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={p.name}
              src={api.thumb(p.name)}
              alt=""
              className="h-11 w-11 rounded-md border-2 border-surface object-cover"
              style={{ transform: `rotate(${(i - 1) * 5}deg)`, zIndex: 3 - i }}
            />
          ))}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-callout text-text-primary">{words}</span>
          <span className="block text-footnote text-text-muted">Since you were last here</span>
        </span>
        <ChevronRight className="h-4 w-4 flex-none text-text-muted" aria-hidden />
      </button>
      <button
        type="button"
        aria-label="Put this away"
        onClick={onDismiss}
        className="flex h-11 w-11 flex-none items-center justify-center text-text-muted active:text-text-primary"
      >
        <X className="h-4 w-4" aria-hidden />
      </button>
    </div>
  );
}
