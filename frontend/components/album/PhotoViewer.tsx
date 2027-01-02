"use client";

// One photo, whole, on the phone's full screen (2026-11-09; rebuilt
// 2026-12-26). The photo has the screen: a tap clears everything else off
// it, a pinch or a double tap looks closely, a swipe goes on, pulling it
// down puts it back in the album. What can be done to a photo is along the
// bottom; its words and its turning are one tap further, under Details.
// Always dark: a photo reads best on black whatever the app's theme.
//
// Leaf imports only (the photo door must not pull framer-motion).

import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  ArrowUpToLine,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  Heart,
  Play,
  Plus,
  RotateCcw,
  RotateCw,
  Share,
  SlidersHorizontal,
  Trash2,
  Tv,
  X,
} from "lucide-react";
import { cn } from "@/components/ui/cn";
import { addTag, factsLine, removeTag, spokenName, stepIndex, type AlbumPhoto } from "@/lib/album";
import { sharePhoto } from "@/lib/sharePhoto";
import type { AlbumApi } from "./albumApi";
import { PhotoShow } from "./PhotoShow";
import { PhotoStage, type StageHandle } from "./PhotoStage";

const HINT_KEY = "edward-album-zoom-hint";

export interface PhotoViewerProps {
  photo: AlbumPhoto;
  /** The photos being looked through, in the order they are seen. */
  list: AlbumPhoto[];
  api: AlbumApi;
  /** A rotate is on its way for this photo. */
  busy: boolean;
  isFirst: boolean;
  /** Open it playing. */
  playing?: boolean;
  /** Where a photo sits in the album right now, if it is on screen. */
  cellOf: (name: string) => DOMRect | null;
  onClose: () => void;
  onGo: (name: string) => void;
  onPatchOther: (name: string, patch: { favorite: boolean }) => void;
  onPatch: (patch: Partial<Pick<AlbumPhoto, "favorite" | "hidden" | "caption" | "tags">>) => void;
  onRotate: (direction: "left" | "right") => void;
  onDelete: () => void;
  onFront: () => void;
  /** Up on the kitchen screen, now. */
  onKitchen: () => Promise<void>;
  /** One line back (AlbumSay). */
  say: (text: string) => void;
}

const isField = (el: EventTarget | null) =>
  el instanceof HTMLElement && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT");

export function PhotoViewer(props: PhotoViewerProps) {
  const { photo, list, api, busy, isFirst, cellOf, onClose, onGo, onPatch, onPatchOther, onRotate, onDelete, onFront, onKitchen, say } = props;
  const [mounted, setMounted] = useState(false);
  const [bare, setBare] = useState(false);
  const [details, setDetails] = useState(false);
  const [playing, setPlaying] = useState(Boolean(props.playing));
  const [zoom, setZoom] = useState(1);
  const [hearts, setHearts] = useState(0);
  const [sharing, setSharing] = useState(false);
  const [keyboard, setKeyboard] = useState(0);
  const backdrop = useRef<HTMLDivElement>(null);
  const chrome = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const stage = useRef<StageHandle>(null);
  const leaving = useRef(false);
  const [from] = useState(() => (props.playing ? null : cellOf(photo.name)));

  const index = list.findIndex((p) => p.name === photo.name);
  const count = list.length;
  const many = count > 1;
  // With two photos the other one is on one side only: an element can't be in two places.
  const at = (delta: 1 | -1) => (index < 0 ? undefined : list[stepIndex(index, count, delta)]);
  const after = many && !(count === 2 && index === 1) ? at(1) : undefined;
  const before = many && !(count === 2 && index === 0) ? at(-1) : undefined;

  const step = (delta: 1 | -1) => {
    const next = list[stepIndex(index, count, delta)];
    if (next && many) onGo(next.name);
  };

  const pull = useCallback((amount: number) => {
    if (backdrop.current) backdrop.current.style.opacity = String(1 - amount * 0.8);
    if (chrome.current) chrome.current.style.opacity = amount > 0 ? String(Math.max(0, 1 - amount * 4)) : "";
  }, []);

  const close = () => {
    if (leaving.current) return;
    leaving.current = true;
    if (backdrop.current) {
      backdrop.current.style.transition = "opacity 190ms";
      backdrop.current.style.opacity = "0";
    }
    if (chrome.current) chrome.current.style.opacity = "0";
    if (stage.current) stage.current.leave(cellOf(photo.name), onClose);
    else onClose();
  };

  const handlers = useRef({ close, step, details, playing });
  handlers.current = { close, step, details, playing };

  useEffect(() => setMounted(true), []);

  // The page behind stays put while a photo is open.
  useEffect(() => {
    const was = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = was;
    };
  }, []);

  useEffect(() => {
    if (mounted && !playing) closeRef.current?.focus();
  }, [mounted, playing]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Tab") {
        setBare(false);
        return keepInside(e);
      }
      if (isField(e.target)) {
        // Escape in the caption or tag box leaves the box (saving it), not the photo.
        if (e.key === "Escape") (e.target as HTMLElement).blur();
        return;
      }
      const h = handlers.current;
      if (h.playing) {
        if (e.key === "Escape") setPlaying(false);
        return;
      }
      if (e.key === "Escape") h.details ? setDetails(false) : h.close();
      else if (e.key === "ArrowRight") stage.current ? stage.current.glide(1) : h.step(1);
      else if (e.key === "ArrowLeft") stage.current ? stage.current.glide(-1) : h.step(-1);
      else if (e.key === "+" || e.key === "=") stage.current?.zoomBy(1.6);
      else if (e.key === "-") stage.current?.zoomBy(1 / 1.6);
      else if (e.key === "0") stage.current?.reset();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // The phone's keyboard covers a fixed sheet; lift it by as much.
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const measure = () => setKeyboard(vv.scale > 1.01 ? 0 : Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop)));
    vv.addEventListener("resize", measure);
    vv.addEventListener("scroll", measure);
    return () => {
      vv.removeEventListener("resize", measure);
      vv.removeEventListener("scroll", measure);
    };
  }, []);

  useEffect(() => setHearts(0), [photo.name]);

  // Said once, on the first photo this phone opens.
  useEffect(() => {
    if (props.playing) return;
    try {
      if (localStorage.getItem(HINT_KEY)) return;
      localStorage.setItem(HINT_KEY, "1");
      const mouse = window.matchMedia?.("(pointer: fine)").matches;
      say(mouse ? "Scroll or double-click to look closer" : "Pinch or double-tap to look closer");
    } catch {
      /* no storage, no hint */
    }
  }, [props.playing, say]);

  if (!mounted) return null;

  const love = () => {
    if (!photo.favorite) setHearts((n) => n + 1);
    onPatch({ favorite: !photo.favorite });
  };

  const hide = () => {
    say(photo.hidden ? "Back in the kitchen slideshow" : "Kept here, but not shown in the kitchen");
    onPatch({ hidden: !photo.hidden });
  };

  const share = async () => {
    setSharing(true);
    const how = await sharePhoto(api.full(photo.name), photo.name);
    setSharing(false);
    if (how === "downloaded") say("Saved to your downloads");
    if (how === "again") say("It's ready. Tap Share once more");
    if (how === "failed") say("I couldn't get that photo. Try again");
  };

  const showing = list.filter((p) => !p.hidden);
  const covered = bare && !details;

  return createPortal(
    <div
      role="dialog"
      data-album-viewer=""
      aria-modal="true"
      aria-label={`Photo: ${spokenName(photo)}`}
      onMouseMove={bare && !playing ? (e) => Math.abs(e.movementX) + Math.abs(e.movementY) > 3 && !touching() && setBare(false) : undefined}
      className="fixed inset-0 z-[200] flex flex-col text-white"
      style={keyboard ? { paddingBottom: keyboard } : undefined}
    >
      <div ref={backdrop} aria-hidden className="absolute inset-0 bg-black motion-safe:animate-fade-in" />

      <div className="relative min-h-0 flex-1">
        <PhotoStage
          ref={stage}
          photo={photo}
          before={before}
          after={after}
          api={api}
          busy={busy}
          from={from}
          onStep={step}
          onTap={() => (details ? setDetails(false) : setBare((b) => !b))}
          onDismiss={close}
          onPullUp={() => setDetails(true)}
          onPull={pull}
          onZoom={setZoom}
        />

        {hearts > 0 ? (
          <span key={hearts} aria-hidden className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <Heart className="h-24 w-24 animate-heart-pop fill-[#ff5c7a] text-[#ff5c7a] drop-shadow-lg motion-reduce:hidden" />
          </span>
        ) : null}

        <div
          ref={chrome}
          className={cn(
            "pointer-events-none absolute inset-0 flex flex-col justify-between transition-opacity duration-fast [&_button]:pointer-events-auto",
            covered && "invisible opacity-0",
          )}
        >
          <div className="flex items-center justify-between bg-gradient-to-b from-black/70 to-transparent px-2 pb-6 pt-[calc(env(safe-area-inset-top)+4px)]">
            <Round refTo={closeRef} label="Close" onClick={close}>
              <X className="h-5 w-5" aria-hidden />
            </Round>
            <p className="text-footnote tabular-nums text-white/80" aria-live="polite">
              {index >= 0 && count > 0 ? `${index + 1} of ${count}` : ""}
              {photo.hidden ? " " : ""}
              {photo.hidden ? <span className="ml-1 rounded-full bg-white/20 px-2 py-0.5 text-caption">Hidden</span> : null}
            </p>
            {showing.length > 1 ? (
              <Round label="Play slideshow" onClick={() => setPlaying(true)}>
                <Play className="h-5 w-5 fill-current" aria-hidden />
              </Round>
            ) : (
              <span className="w-11" aria-hidden />
            )}
          </div>

          <div className="pointer-events-none space-y-2">
            <div className="flex justify-center px-4">
              {zoom > 1.05 ? (
                <button
                  type="button"
                  aria-label="Show the whole photo"
                  onClick={() => stage.current?.reset()}
                  className="relative rounded-full bg-black/70 px-3.5 py-2 text-footnote tabular-nums after:absolute after:-inset-2 after:content-['']"
                >
                  {zoom.toFixed(1)}×
                </button>
              ) : null}
            </div>
            {details ? null : (
              <div className="bg-gradient-to-t from-black/85 via-black/60 to-transparent pb-[calc(env(safe-area-inset-bottom)+6px)] pt-10">
                {photo.caption ? (
                  <button
                    type="button"
                    aria-label={`Edit the caption: ${photo.caption}`}
                    onClick={() => setDetails(true)}
                    className="mx-auto block max-w-xl px-5 pb-3 text-center text-callout [overflow-wrap:anywhere]"
                  >
                    {photo.caption}
                  </button>
                ) : null}
                {many ? <Strip list={list} name={photo.name} api={api} onGo={onGo} /> : null}
                <div className="mx-auto grid max-w-xl grid-cols-5 px-1">
                  <Action label="Favourite" text="Favourite" pressed={photo.favorite} onClick={love}>
                    <Heart className={cn("h-[22px] w-[22px]", photo.favorite && "fill-[#ff5c7a] text-[#ff5c7a]")} aria-hidden />
                  </Action>
                  <Action label="Share or save" text="Share" disabled={sharing} onClick={() => void share()}>
                    <Share className={cn("h-[22px] w-[22px]", sharing && "motion-safe:animate-pulse")} aria-hidden />
                  </Action>
                  <Action label="Details" text="Details" onClick={() => setDetails(true)}>
                    <SlidersHorizontal className="h-[22px] w-[22px]" aria-hidden />
                  </Action>
                  <Action label={photo.hidden ? "Show in slideshow" : "Hide from slideshow"} text={photo.hidden ? "Show" : "Hide"} onClick={hide}>
                    {photo.hidden ? <Eye className="h-[22px] w-[22px]" aria-hidden /> : <EyeOff className="h-[22px] w-[22px]" aria-hidden />}
                  </Action>
                  <Action
                    label="Delete this photo"
                    text="Delete"
                    onClick={onDelete}
                  >
                    <Trash2 className="h-[22px] w-[22px]" aria-hidden />
                  </Action>
                </div>
              </div>
            )}
          </div>

          {many ? (
            <>
              <StepButton side="left" onClick={() => stage.current?.glide(-1)} />
              <StepButton side="right" onClick={() => stage.current?.glide(1)} />
            </>
          ) : null}
        </div>
      </div>

      {details ? (
        <Details
          key={photo.name}
          photo={photo}
          busy={busy}
          isFirst={isFirst}
          onPatch={onPatch}
          onRotate={onRotate}
          onFront={() => {
            onFront();
            say("First in the kitchen order now");
          }}
          onKitchen={onKitchen}
          onDone={() => setDetails(false)}
        />
      ) : null}

      {playing ? (
        <PhotoShow
          photos={showing.length > 0 ? showing : list}
          start={photo.name}
          api={api}
          onLove={(p) => onPatchOther(p.name, { favorite: !p.favorite })}
          onLeave={close}
          onStop={(name) => {
            setPlaying(false);
            setBare(false);
            if (name !== photo.name) onGo(name);
          }}
        />
      ) : null}
    </div>,
    document.body,
  );
}

/** A finger's tap also fires a mouse move; only a real mouse brings the bars back. */
const touching = () => !window.matchMedia?.("(pointer: fine)").matches;

/** Tab goes round inside the photo and its Undo, never into the page behind.
 *  Undo is drawn outside the dialog, so the order is kept by hand. */
function keepInside(e: KeyboardEvent) {
  const stops = Array.from(
    document.querySelectorAll<HTMLElement>("[data-album-viewer] :is(button:not([disabled]), input), [data-album-say] button"),
  ).filter((el) => el.tabIndex >= 0 && (typeof el.checkVisibility !== "function" || el.checkVisibility({ visibilityProperty: true })));
  if (stops.length === 0) return;
  e.preventDefault();
  const at = stops.indexOf(document.activeElement as HTMLElement);
  stops[at < 0 ? 0 : (at + (e.shiftKey ? -1 : 1) + stops.length) % stops.length].focus();
}

function Round({
  label,
  refTo,
  onClick,
  children,
}: {
  label: string;
  refTo?: React.Ref<HTMLButtonElement>;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      ref={refTo}
      type="button"
      aria-label={label}
      onClick={onClick}
      className="flex h-11 w-11 items-center justify-center rounded-full text-white transition-[background-color,transform] duration-press hover:bg-white/10 active:scale-95 active:bg-white/20"
    >
      {children}
    </button>
  );
}

/** A mouse has nothing to swipe with; a finger does, so phones don't draw these. */
function StepButton({ side, onClick }: { side: "left" | "right"; onClick: () => void }) {
  const Icon = side === "left" ? ChevronLeft : ChevronRight;
  return (
    <button
      type="button"
      aria-label={side === "left" ? "Previous photo" : "Next photo"}
      onClick={onClick}
      className={cn(
        "absolute top-1/2 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full bg-black/45 text-white transition-[background-color,transform] duration-press ring-1 ring-white/25 hover:bg-black/70 active:scale-95 [@media(pointer:coarse)]:sr-only",
        side === "left" ? "left-3" : "right-3",
      )}
    >
      <Icon className="h-5 w-5" aria-hidden />
    </button>
  );
}

const STRIP_SIDE = 40;

/** The photos around this one, small, along the bottom. Only the nearest
 *  are drawn: an album of three hundred is still a light strip. */
function Strip({ list, name, api, onGo }: { list: AlbumPhoto[]; name: string; api: AlbumApi; onGo: (name: string) => void }) {
  const row = useRef<HTMLDivElement>(null);
  const index = list.findIndex((p) => p.name === name);
  const lo = Math.max(0, index - STRIP_SIDE);
  const near = list.slice(lo, index + STRIP_SIDE + 1);
  const seen = useRef(false);
  useLayoutEffect(() => {
    const el = row.current;
    const on = el?.querySelector<HTMLElement>("[aria-current]");
    if (!el || !on) return;
    const left = on.offsetLeft - (el.clientWidth - on.offsetWidth) / 2;
    if (typeof el.scrollTo === "function") el.scrollTo({ left, behavior: seen.current ? "smooth" : "auto" });
    seen.current = true;
  }, [name]);
  return (
    <div
      ref={row}
      role="group"
      aria-label="Photos nearby"
      className="pointer-events-auto relative flex gap-1 overflow-x-auto overscroll-x-contain px-[calc(50%-24px)] pb-2 [scrollbar-width:none] [@media(max-height:480px)]:hidden"
    >
      {near.map((p, i) => {
        const on = p.name === name;
        return (
          <button
            key={p.name}
            type="button"
            tabIndex={-1}
            aria-label={`Go to ${lo + i + 1}, ${spokenName(p)}`}
            aria-current={on ? "true" : undefined}
            onClick={() => onGo(p.name)}
            className={cn(
              "h-12 flex-none overflow-hidden rounded-[6px] bg-white/10 transition-[width,opacity] duration-fast",
              on ? "w-12 opacity-100 ring-2 ring-inset ring-white" : "w-9 opacity-60",
            )}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={api.thumb(p.name)} alt="" loading="lazy" draggable={false} className={cn("h-full w-full object-cover", on && "p-0.5")} />
          </button>
        );
      })}
    </div>
  );
}

function Action({
  label,
  text,
  pressed,
  disabled,
  onClick,
  children,
}: {
  label: string;
  text: string;
  pressed?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "flex min-h-[54px] flex-col items-center justify-center gap-1.5 rounded-md px-0.5 text-[11px] font-medium leading-none transition-[color,transform,background-color] duration-press active:scale-95 active:bg-white/10 disabled:opacity-35",
        "text-white/85",
      )}
    >
      {children}
      <span aria-hidden>{text}</span>
    </button>
  );
}

const FIELD =
  "h-11 w-full rounded-md border border-white/15 bg-white/10 px-3 text-[16px] text-white outline-none placeholder:text-white/50 focus:border-white/40";

/** The caption, the tags, the turning and the facts. Keyed by the photo, so
 *  a draft never follows along to the next one. */
function Details({
  photo,
  busy,
  isFirst,
  onPatch,
  onRotate,
  onFront,
  onKitchen,
  onDone,
}: Pick<PhotoViewerProps, "photo" | "busy" | "isFirst" | "onPatch" | "onRotate" | "onFront" | "onKitchen"> & { onDone: () => void }) {
  const [caption, setCaption] = useState(photo.caption);
  const [tag, setTag] = useState("");
  const grab = useRef<number | null>(null);
  const [asking, setAsking] = useState(false);
  const facts = factsLine(photo);

  const saved = useRef(photo.caption);
  const saveCaption = () => {
    const next = caption.trim();
    if (next === saved.current) return;
    saved.current = next;
    onPatch({ caption: next });
  };
  // Swiping on or closing with words still in a box keeps them.
  const keep = useRef(saveCaption);
  keep.current = () => {
    saveCaption();
    if (tag.trim()) add();
  };
  useEffect(() => () => keep.current(), []);

  const add = () => {
    const next = addTag(photo.tags, tag);
    setTag("");
    if (next !== photo.tags) onPatch({ tags: next });
  };

  return (
    <section
      aria-label="Details"
      className="relative max-h-[60dvh] flex-none overflow-y-auto overscroll-contain rounded-t-xl border-t border-white/10 bg-[#16181c] motion-safe:animate-sheet-up"
    >
      <div className="mx-auto max-w-xl space-y-3 px-4 pb-[calc(env(safe-area-inset-bottom)+16px)] pt-2">
        {/* It came up with a pull; it goes down with one. */}
        <div
          className="flex touch-none items-center justify-between"
          onPointerDown={(e) => (grab.current = e.clientY)}
          onPointerMove={(e) => {
            if (grab.current === null || e.clientY - grab.current < 40) return;
            grab.current = null;
            onDone();
          }}
          onPointerUp={() => (grab.current = null)}
        >
          <span aria-hidden className="absolute left-1/2 top-2 h-1 w-9 -translate-x-1/2 rounded-full bg-white/25" />
          <p className="text-callout">Details</p>
          <button
            type="button"
            onClick={onDone}
            className="-mr-2 h-11 rounded-md px-3 text-callout active:bg-white/10"
          >
            Done
          </button>
        </div>
        <input
          aria-label="Caption"
          placeholder="Add a caption"
          value={caption}
          maxLength={140}
          enterKeyHint="done"
          onChange={(e) => setCaption(e.target.value)}
          onBlur={saveCaption}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
          }}
          className={FIELD}
        />
        <div className="flex flex-wrap items-center gap-1.5">
          {photo.tags.map((t) => (
            <span key={t} className="inline-flex h-9 items-center rounded-full bg-white/15 pl-3 text-footnote text-white">
              {t}
              <button
                type="button"
                aria-label={`Remove the tag ${t}`}
                onClick={() => onPatch({ tags: removeTag(photo.tags, t) })}
                className="relative flex h-9 w-8 items-center justify-center text-white/60 after:absolute after:-inset-y-1 after:inset-x-0 after:content-[''] active:text-white"
              >
                <X className="h-3.5 w-3.5" aria-hidden />
              </button>
            </span>
          ))}
          <form
            className="flex min-w-[9rem] flex-1 items-center gap-1"
            onSubmit={(e) => {
              e.preventDefault();
              add();
            }}
          >
            <input
              aria-label="Add a tag"
              placeholder="Add a tag"
              value={tag}
              maxLength={40}
              autoCapitalize="none"
              enterKeyHint="done"
              onChange={(e) => setTag(e.target.value)}
              className={cn(FIELD, "h-9 rounded-full")}
            />
            {tag.trim() ? (
              <button
                type="submit"
                aria-label="Add this tag"
                className="relative flex h-9 w-9 flex-none items-center justify-center rounded-full bg-white text-black after:absolute after:-inset-1 after:content-[''] active:scale-95"
              >
                <Plus className="h-4 w-4" aria-hidden />
              </button>
            ) : null}
          </form>
        </div>
        {photo.tags_auto && photo.tags.length > 0 ? (
          <p className="text-caption text-white/60">Edward picked these tags. Change them and they stay yours.</p>
        ) : null}
        <button
          type="button"
          disabled={asking}
          onClick={async () => {
            setAsking(true);
            await onKitchen();
            setAsking(false);
          }}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-md bg-white text-callout text-black transition-transform duration-press active:scale-[.98] disabled:opacity-60"
        >
          <Tv className="h-[18px] w-[18px]" aria-hidden />
          Show in the kitchen now
        </button>
        <div className="grid grid-cols-3 gap-2">
          <Tool label="Rotate left" text="Turn left" disabled={busy} onClick={() => onRotate("left")}>
            <RotateCcw className="h-4 w-4" aria-hidden />
          </Tool>
          <Tool label="Rotate right" text="Turn right" disabled={busy} onClick={() => onRotate("right")}>
            <RotateCw className="h-4 w-4" aria-hidden />
          </Tool>
          <Tool label="Move to front" text={isFirst ? "It's first" : "Put first"} disabled={isFirst} onClick={onFront}>
            <ArrowUpToLine className="h-4 w-4" aria-hidden />
          </Tool>
        </div>
        {facts ? <p className="text-caption text-white/60">{facts}</p> : null}
      </div>
    </section>
  );
}

function Tool({
  label,
  text,
  disabled,
  onClick,
  children,
}: {
  label: string;
  text: string;
  disabled?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="flex h-11 items-center justify-center gap-2 rounded-md bg-white/10 text-footnote font-medium text-white transition-transform duration-press active:scale-[.97] active:bg-white/20 disabled:opacity-40"
    >
      {children}
      {text}
    </button>
  );
}
